from collections import defaultdict

from django.db.models import Count, Max, Q, Sum
from django.shortcuts import render

from accounts.permissions import economy_required

from .models import PlanetStatus, TreasurySnapshot, TreasuryTransaction

# Transactions shown on the treasury page.
TRANSACTION_LIMIT = 200

# Storage is shown as nearly full from this share on.
NEARLY_FULL = 0.9


def _cell(values: dict | None) -> dict | None:
    if not values:
        return None
    amount, storage = values.get("amount"), values.get("storage")
    full = bool(amount is not None and storage and not values.get("unlimited") and amount >= storage * NEARLY_FULL)
    return {**values, "full": full}


def _columns(statuses) -> list[tuple[str, str]]:
    seen: dict[str, tuple[int, str]] = {}
    for status in statuses:
        for key, values in status.resources.items():
            seen.setdefault(key, (values.get("order", 100), values.get("name", key)))
    return [(key, name) for key, (_, name) in sorted(seen.items(), key=lambda item: (item[1][0], item[1][1]))]


def _sum(statuses, columns):
    totals = []
    for key, _ in columns:
        amounts = [s.resources.get(key, {}).get("amount") for s in statuses]
        rates = [s.resources.get(key, {}).get("per_hour") for s in statuses]
        totals.append(
            {
                "amount": sum(a for a in amounts if a is not None),
                "per_hour": sum(r for r in rates if r is not None),
            }
        )
    return totals


@economy_required
def overview(request):
    statuses = list(
        PlanetStatus.objects.filter(is_latest=True)
        .select_related("user")
        .order_by("user__username", "galaxy", "system", "position")
    )
    columns = _columns(statuses)
    by_user = defaultdict(list)
    for status in statuses:
        by_user[status.user].append(status)
    members = []
    for user, planets in by_user.items():
        rows = [
            {"status": status, "cells": [_cell(status.resources.get(key)) for key, _ in columns]} for status in planets
        ]
        # FP/h is the player's global rate: the newest planet snapshot counts, not a sum
        rated = [status for status in planets if status.fp_per_hour is not None]
        fp = max(rated, key=lambda status: status.seen_at).fp_per_hour if rated else None
        members.append({"user": user, "rows": rows, "totals": _sum(planets, columns), "fp_per_hour": fp})
    total = _sum(statuses, columns)
    for item in total:
        item["per_day"] = item["per_hour"] * 24
    context = {
        "columns": columns,
        "members": members,
        "total": total,
        "fp_total": sum(member["fp_per_hour"] or 0 for member in members),
        "planet_count": len(statuses),
    }
    return render(request, "economy/overview.html", context)


@economy_required
def treasury(request):
    latest = TreasurySnapshot.objects.first()
    members = (
        TreasuryTransaction.objects.values("member_name")
        .annotate(
            deposits=Sum("amount", filter=Q(amount__gt=0)),
            withdrawals=Sum("amount", filter=Q(amount__lt=0)),
            total=Sum("amount"),
            count=Count("pk"),
            last=Max("booked_at"),
        )
        .order_by("-total", "member_name")
    )
    # Newest tax statement per member who pasted the page.
    statements: dict[int, TreasurySnapshot] = {}
    for snapshot in TreasurySnapshot.objects.filter(
        Q(income__isnull=False) | Q(period_start__isnull=False), user__isnull=False
    ).select_related("user"):
        statements.setdefault(snapshot.user_id, snapshot)
    context = {
        "latest": latest,
        "members": members,
        "statements": sorted(statements.values(), key=lambda s: s.user.username.lower()),
        "transactions": TreasuryTransaction.objects.select_related("member")[:TRANSACTION_LIMIT],
        "transaction_count": TreasuryTransaction.objects.count(),
        "limit": TRANSACTION_LIMIT,
    }
    return render(request, "economy/treasury.html", context)
