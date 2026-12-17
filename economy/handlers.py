import hashlib
from datetime import datetime
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.urls import reverse

from ingest.handlers import Outcome, handles
from ingest.parsers.util import parse_coords
from techtree.models import Resource

from .models import PlanetStatus, TreasurySnapshot, TreasuryTransaction


def _resources(data: dict) -> dict:
    """Merge amounts, production, storage and bunker per resource key."""
    merged: dict[str, dict] = {}

    def entry(name):
        resource = Resource.for_name(name)
        return merged.setdefault(resource.key, {"name": resource.name, "order": resource.order})

    for name, values in data.get("resources", {}).items():
        entry(name).update({"amount": values.get("amount"), "per_hour": values.get("per_hour")})
    for field in ("storage", "bunker"):
        for name, value in data.get(field, {}).items():
            for part in name.split("/"):  # "Eis/Wasser" is shared storage
                item = entry(part.strip())
                if field == "storage" and value is None:
                    item["unlimited"] = True
                else:
                    item[field] = value
    return merged


def _known_planets(user, before) -> dict[tuple, str]:
    """The member's planets known before ``before``: coordinates -> newest name. From their
    earlier snapshots (which named the planet) and the home planet in their profile."""
    planets: dict[tuple, str] = {}
    snapshots = PlanetStatus.objects.filter(user=user, seen_at__lt=before).order_by("seen_at", "pk")
    for galaxy, system, position, name in snapshots.values_list("galaxy", "system", "position", "planet_name"):
        planets[(galaxy, system, position)] = name or planets.get((galaxy, system, position), "")
    home = parse_coords(user.home_planet)
    if home and home not in planets:
        planets[home] = ""
    return planets


def _find_planet(data: dict, user, when) -> tuple[tuple | None, str, str]:
    """(coordinates, planet name, how they were found) for a sidebar without coordinates.

    The compact sidebar (since about 2026-12-11) names no planet. A page may name it
    ("Wirtschaftsübersicht von …"); otherwise a member with exactly one known planet is on it.
    """
    planets = _known_planets(user, when)
    name = data.get("page_planet_name", "")
    if name:
        found = [coords for coords, known in planets.items() if known.lower() == name.lower()]
        if len(found) == 1:
            return found[0], name, "über den Planetennamen"
        if len(planets) == 1 and not next(iter(planets.values())):
            return next(iter(planets)), name, "einziger bekannter Planet"
        return None, name, f"Planet „{name}“ ist unter deinen bekannten Planeten nicht eindeutig."
    if len(planets) == 1:
        ((coords, known),) = planets.items()
        return coords, known, "einziger bekannter Planet"
    if not planets:
        return None, "", "Aktiver Planet nicht erkannt; trag deinen Heimatplaneten im Profil ein."
    return None, "", "Aktiver Planet nicht erkannt; du hast mehrere Planeten."


@handles("planet_status")
def save_planet_status(record, paste):
    data = record.data
    if paste.submitted_by is None:
        return Outcome("skipped", "Unbekannt, wer den Text eingefügt hat.")
    how = ""
    if "galaxy" in data:
        coords, planet_name = (data["galaxy"], data["system"], data["position"]), data.get("planet_name", "")
    else:
        coords, planet_name, how = _find_planet(data, paste.submitted_by, paste.submitted_at)
        if coords is None:
            return Outcome("skipped", how)
    population = data.get("population") or {}
    _, created = PlanetStatus.objects.update_or_create(
        paste=paste,
        defaults={
            "user": paste.submitted_by,
            "galaxy": coords[0],
            "system": coords[1],
            "position": coords[2],
            "planet_name": planet_name,
            "resources": _resources(data),
            "satisfaction": data.get("satisfaction"),
            "fp_per_hour": data.get("fp_per_hour"),
            "population_free": population.get("free"),
            "seen_at": paste.submitted_at,
        },
    )
    PlanetStatus.mark_latest(*coords)
    message = f"Rohstoffe von {coords[0]}:{coords[1]}:{coords[2]}" + (f" ({how})" if how else "")
    return Outcome("created" if created else "updated", message)


def _decimal(value) -> Decimal | None:
    return None if value in (None, "") else Decimal(value)


def _moment(value) -> datetime | None:
    return datetime.fromisoformat(value) if value else None


def _transaction_key(entry: dict) -> str:
    parts = [entry["at"], entry["kind"], entry["member"], entry["amount"], entry["balance"] or ""]
    return hashlib.sha1("|".join(parts).encode()).hexdigest()


@handles("alliance_treasury")
def save_alliance_treasury(record, paste):
    data = record.data
    tax, own = data.get("tax") or {}, data.get("own_tax") or {}
    _, created = TreasurySnapshot.objects.update_or_create(
        paste=paste,
        defaults={
            "user": paste.submitted_by,
            "seen_at": paste.submitted_at,
            "balance": _decimal(data.get("balance")),
            "tax_model": (tax.get("model") or "")[:100],
            "tax_rate": tax.get("rate"),
            "tax_interval": (tax.get("interval") or "")[:50],
            "period_start": _moment(own.get("period_start")),
            "next_settlement": _moment(own.get("next_settlement")),
            "income": _decimal(own.get("income")),
            "extra": {
                **data.get("extra", {}),
                **({"tax_history": data["tax_history"]} if data.get("tax_history") else {}),
            },
        },
    )

    users = {user.username.lower(): user for user in get_user_model().objects.filter(is_active=True)}
    new = 0
    # The page lists the newest entry first; store oldest first so the primary key keeps the order.
    for entry in reversed(data.get("transactions", [])):
        if entry.get("at") is None or entry.get("amount") is None:
            continue
        member = users.get(entry["member"].lower())
        transaction, made = TreasuryTransaction.objects.get_or_create(
            key=_transaction_key(entry),
            defaults={
                "kind": entry["kind"][:50],
                "member_name": entry["member"][:100],
                "member": member,
                "booked_at": _moment(entry["at"]),
                "amount": Decimal(entry["amount"]),
                "balance": _decimal(entry["balance"]),
                "paste": paste,
            },
        )
        new += made
        if not made and member is not None and transaction.member_id is None:
            transaction.member = member
            transaction.save(update_fields=["member"])

    message = f"Allianzkasse: {new} neue Buchungen"
    status = "created" if created else ("updated" if new else "unchanged")
    return Outcome(status, message, url=reverse("treasury"))
