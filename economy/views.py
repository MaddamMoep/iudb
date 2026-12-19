from collections import defaultdict

from django.db.models import Count, Max, Q, Sum
from django.shortcuts import render

from accounts.permissions import economy_required

from .models import PlanetStatus, TreasurySnapshot, TreasuryTransaction

# Transactions shown on the treasury page.
TRANSACTION_LIMIT = 200

# Storage is shown as nearly full from this share on.
NEARLY_FULL = 0.9

# Sort keys of the overview besides the resource keys. A leading "-" reverses the order.
# Natural order: members A-Z, oldest "Stand" first (what needs a new paste), the rest highest first.
FIXED_SORTS = {"mitglied", "stand", "fp"}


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


def _sort_value(status, key: str, fp_rates: dict):
    """What a flat overview sorts by: the time of the snapshot, the member's FP/h or the
    production per hour of a resource. None when unknown."""
    if key == "stand":
        return status.seen_at
    if key == "fp":
        return fp_rates[status.user_id]
    return (status.resources.get(key) or {}).get("per_hour")


def _member_group(user, planets, columns, row, fp_rates) -> dict:
    """One member in the grouped overview. With several planets the template shows a summary
    row (sums, oldest snapshot, FP/h, full storage on any planet) that opens the planet rows."""
    if len(planets) == 1:
        return {"user": user, "rows": [row(planets[0])], "totals": []}
    rows = [row(status, first=False) for status in planets]
    totals = _sum(planets, columns)
    for index, item in enumerate(totals):
        # a nearly full storage stays visible while the planet rows are closed
        item["full"] = any(r["cells"][index] and r["cells"][index]["full"] for r in rows)
    return {
        "user": user,
        "rows": rows,
        "totals": totals,
        "oldest": min(status.seen_at for status in planets),
        "fp_per_hour": fp_rates[user.pk],
    }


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
    fp_rates = {}
    for user, planets in by_user.items():
        # FP/h is the player's global rate: the newest planet snapshot counts, not a sum
        rated = [status for status in planets if status.fp_per_hour is not None]
        fp_rates[user.pk] = max(rated, key=lambda status: status.seen_at).fp_per_hour if rated else None

    sort = request.GET.get("sort", "mitglied")
    key = sort.removeprefix("-")
    if key not in FIXED_SORTS and key not in dict(columns):
        sort = key = "mitglied"
    reverse = sort.startswith("-")

    def row(status, first=True):
        return {
            "status": status,
            "cells": [_cell(status.resources.get(column)) for column, _ in columns],
            "first": first,
            "fp_per_hour": fp_rates[status.user_id] if first else None,
        }

    members = []
    if key == "mitglied":
        for user in sorted(by_user, key=lambda user: user.username.lower(), reverse=reverse):
            members.append(_member_group(user, by_user[user], columns, row, fp_rates))
    else:
        values = {status.pk: _sort_value(status, key, fp_rates) for status in statuses}
        known = [status for status in statuses if values[status.pk] is not None]
        known.sort(key=lambda status: values[status.pk], reverse=(key != "stand") != reverse)
        unknown = [status for status in statuses if values[status.pk] is None]  # always at the end
        members = [{"user": status.user, "rows": [row(status)], "totals": []} for status in known + unknown]

    sort_links = {name: (f"-{name}" if sort == name else name) for name in [*FIXED_SORTS, *dict(columns)]}
    total = _sum(statuses, columns)
    for item in total:
        item["per_day"] = item["per_hour"] * 24
    context = {
        "columns": columns,
        "members": members,
        "total": total,
        "fp_total": sum(rate or 0 for rate in fp_rates.values()),
        "planet_count": len(statuses),
        "sort": key,
        "sort_links": sort_links,
        "column_links": [(column, name, sort_links[column]) for column, name in columns],
        "grouped": key == "mitglied",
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
