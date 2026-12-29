import hashlib
from datetime import datetime
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.urls import reverse

from ingest.handlers import Outcome, handles
from ingest.parsers.util import parse_coords
from techtree.models import Resource

from .models import CREDIT_DETAILS, PlanetStatus, TreasurySnapshot, TreasuryTransaction, payee_name


def _resources(data: dict) -> dict:
    """Merge amounts, production, storage and bunker per resource key."""
    merged: dict[str, dict] = {}

    def entry(name):
        resource = Resource.for_name(name)
        return merged.setdefault(resource.key, {"name": resource.name, "order": resource.order})

    for name, values in data.get("resources", {}).items():
        entry(name).update({"amount": values.get("amount"), "per_hour": values.get("per_hour")})
        # credits of the game API: tax, welfare and the player's rate over all planets
        entry(name).update({k: values[k] for k in CREDIT_DETAILS if values.get(k) is not None})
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
    """The member's planets known before ``before``: coordinates -> newest name.

    Sources: their earlier snapshots with coordinates (the full sidebar names the planet), the
    planets of their fleet overview, planets the galaxy shows as theirs (system view or planet
    detail view, owner name = username), and the home planet in their profile. The phone layout
    of the game names no planet in the sidebar, so a new colony becomes known through the other
    sources there.
    """
    # Read-only lookups in other apps; imported here to keep the apps' import graph flat.
    from fleet.models import FleetSnapshot
    from universe.models import Occupation

    seen: list[tuple] = []  # (time, coordinates, name)
    snapshots = PlanetStatus.objects.filter(user=user, seen_at__lt=before)
    for row in snapshots.values_list("seen_at", "galaxy", "system", "position", "planet_name"):
        seen.append((row[0], row[1:4], row[4]))
    fleets = FleetSnapshot.objects.filter(user=user, observed_at__lt=before)
    for row in fleets.values_list("observed_at", "galaxy", "system", "position", "planet_name"):
        seen.append((row[0], row[1:4], row[4]))
    occupations = Occupation.objects.filter(owner__name__iexact=user.username, seen_at__lt=before)
    for row in occupations.values_list(
        "seen_at", "planet__galaxy", "planet__system", "planet__position", "planet_name"
    ):
        seen.append((row[0], row[1:4], row[4]))
    planets: dict[tuple, str] = {}
    for _, coords, name in sorted(seen, key=lambda entry: entry[0]):
        planets[coords] = name or planets.get(coords, "")
    home = parse_coords(user.home_planet)
    if home and home not in planets:
        planets[home] = ""
    return planets


def _find_planet(data: dict, user, when) -> tuple[tuple | None, str, str]:
    """(coordinates, planet name, how they were found) for a sidebar without coordinates.

    The compact sidebar (since about 2026-12-11) names no planet. The desktop sidebar may name it
    without coordinates, a page may name it ("Wirtschaftsübersicht von …"); otherwise a member with
    exactly one known planet is on it. Own planets the same page lists ("AUSBAUSTATUS") help to
    match the name and may show that there are several; as that list holds only planets with work
    in progress, they alone never make a planet the only one.
    """
    planets = _known_planets(user, when)
    known_before = bool(planets)
    for planet in data.get("own_planets", []):
        planets[(planet["galaxy"], planet["system"], planet["position"])] = planet["name"]
    name = data.get("active_planet_name") or data.get("page_planet_name", "")
    if name:
        found = [coords for coords, known in planets.items() if known.lower() == name.lower()]
        if len(found) == 1:
            return found[0], name, "über den Planetennamen"
        if len(planets) == 1 and known_before and not next(iter(planets.values())):
            return next(iter(planets)), name, "einziger bekannter Planet"
        if found:
            return None, name, f"Planet „{name}“ ist unter deinen bekannten Planeten nicht eindeutig."
        return (
            None,
            name,
            (
                f"Planet „{name}“ ist iudb noch nicht bekannt. Füge einmal die Galaxie-Ansicht seines Systems, "
                "seine Detailansicht oder die Flottenseite mit diesem Planeten ein."
            ),
        )
    if len(data.get("planet_credits", [])) > 1:  # the economy page lists all of the member's planets
        return None, "", "Aktiver Planet nicht erkannt; du hast mehrere Planeten."
    if len(planets) == 1 and known_before:
        ((coords, known),) = planets.items()
        return coords, known, "einziger bekannter Planet"
    if not known_before:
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
    for row in data.get("planet_credits", []):
        if row["name"].lower() == planet_name.lower() and "Credits" in data["resources"]:
            details = {key: value for key, value in row.items() if key != "name"}
            data = {**data, "resources": {**data["resources"]}}
            data["resources"]["Credits"] = {**data["resources"]["Credits"], **details}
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
            "fp_planet_per_hour": data.get("fp_planet_per_hour"),
            "population_free": population.get("free"),
            "geology": data.get("geology") or {},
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


def _fill_from_previous(values: dict, data: dict, paste) -> dict:
    """Complete a part of the treasury from the game API with the previous snapshot.

    The game loads balance, transactions, alliance tax and own tax statement as separate
    responses (``partial``), so each one would leave the others empty in the newest snapshot.
    The alliance tax comes from the previous snapshot of anyone; the own tax statement only from
    one of the same member.
    """
    earlier = TreasurySnapshot.objects.filter(seen_at__lte=paste.submitted_at).exclude(paste=paste)
    previous = earlier.first()
    if previous is None:
        return values
    if values["balance"] is None:
        values["balance"] = previous.balance
    if not data.get("tax"):
        for field in ("tax_model", "tax_rate", "tax_interval"):
            values[field] = getattr(previous, field)
    if data.get("own_tax") is None:
        own = earlier.filter(user=paste.submitted_by).first() if paste.submitted_by_id else None
        if own is not None:
            for field in ("period_start", "next_settlement", "income"):
                values[field] = getattr(own, field)
            if own.extra.get("tax_history"):
                values["extra"] = {**values["extra"], "tax_history": own.extra["tax_history"]}
    return values


@handles("alliance_treasury")
def save_alliance_treasury(record, paste):
    data = record.data
    tax, own = data.get("tax") or {}, data.get("own_tax") or {}
    values = {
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
    }
    if data.get("partial"):
        values = _fill_from_previous(values, data, paste)
    _, created = TreasurySnapshot.objects.update_or_create(paste=paste, defaults=values)

    users = {user.username.lower(): user for user in get_user_model().objects.filter(is_active=True)}
    new = 0
    # The page lists the newest entry first; store oldest first so the primary key keeps the order.
    for entry in reversed(data.get("transactions", [])):
        if entry.get("at") is None or entry.get("amount") is None:
            continue
        member = users.get(payee_name(entry["member"]).lower())  # a payout "A → B" belongs to B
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
        if not made and member is not None and transaction.member_id != member.pk:
            transaction.member = member
            transaction.save(update_fields=["member"])

    message = f"Allianzkasse: {new} neue Buchungen"
    status = "created" if created else ("updated" if new else "unchanged")
    return Outcome(status, message, url=reverse("treasury"))
