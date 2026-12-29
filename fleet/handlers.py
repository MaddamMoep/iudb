from datetime import datetime, timedelta

from django.urls import reverse
from django.utils import timezone

from ingest.handlers import Outcome, handles
from techtree.models import TechItem

from .models import (
    FleetSnapshot,
    Flight,
    ForeignFleet,
    PlanetWatch,
    ShipOrder,
    ShipStock,
    ShipyardSnapshot,
    Yard,
    YardSnapshot,
)


def reference_time(stand: str, submitted_at: datetime) -> datetime:
    """The moment the page showed: clock time "Stand" on the day of the paste (or the day before
    when copied shortly before midnight and pasted after). Falls back to the paste time."""
    try:
        parts = [int(p) for p in stand.split(":")]
    except ValueError:
        return submitted_at
    if len(parts) < 2:
        return submitted_at
    hour, minute, second = (parts + [0])[:3]
    local = timezone.localtime(submitted_at)
    candidates = []
    for days in (0, 1):
        day = (local - timedelta(days=days)).date()
        moment = timezone.make_aware(datetime(day.year, day.month, day.day, hour, minute, second))
        if moment <= submitted_at + timedelta(minutes=5):
            candidates.append(moment)
    return max(candidates) if candidates else submitted_at


def _ship_name(ship: dict) -> tuple[str, object]:
    """(display name, tech item) of a ship. The game API names ships by game id only
    ("lurch_systemtransporter_klasse_2"); the tech tree knows the German name."""
    return TechItem.find_ship(ship["name"], ship.get("game_id") or "")


def _store_planet(user, coords, name, ships, observed_at, paste) -> bool:
    """Replace the ships of one planet; an older page does not replace a newer one."""
    galaxy, system, position = coords
    snapshot = FleetSnapshot.objects.filter(user=user, galaxy=galaxy, system=system, position=position).first()
    if snapshot is not None and snapshot.observed_at > observed_at:
        return False
    if snapshot is None:
        snapshot = FleetSnapshot(user=user, galaxy=galaxy, system=system, position=position)
    snapshot.planet_name, snapshot.observed_at, snapshot.paste = name[:100], observed_at, paste
    snapshot.save()
    snapshot.ships.all().delete()
    for ship in ships:
        if not ship.get("count"):
            continue
        ship_name, item = _ship_name(ship)
        ShipStock.objects.create(
            snapshot=snapshot,
            name=ship_name[:150],
            item=item,
            status=(ship.get("status") or "")[:100],
            count=ship["count"],
            crew=ship.get("crew"),
        )
    return True


def _arrival(mission: dict, observed_at: datetime) -> datetime | None:
    """Absolute arrival time (game API) or the page time plus the remaining flight time (text page)."""
    if mission.get("arrival_at"):
        return datetime.fromisoformat(mission["arrival_at"])
    seconds = mission.get("remaining_seconds")
    return None if seconds is None else observed_at + timedelta(seconds=seconds)


def _store_flights(user, data, origins: set[str], observed_at, paste) -> int | None:
    """Replace the flights starting at the page's planets, unless a newer page is stored; a
    complete list of flights (game API) replaces all of the member's flights.

    Returns the number of stored flights, or None if a newer page is stored."""
    existing = Flight.objects.filter(user=user)
    if not data.get("flights_complete"):
        existing = existing.filter(origin__in=origins)
    if existing.filter(observed_at__gt=observed_at).exists():
        return None
    existing.delete()
    count = 0
    for mission in data.get("missions") or []:
        arrival_at = _arrival(mission, observed_at)
        if arrival_at is None:
            continue
        ships = []
        for ship in mission.get("ships") or []:
            ships.append({**ship, "name": _ship_name(ship)[0]} if ship.get("game_id") else ship)
        galaxy, system, position = mission["target"]
        Flight.objects.create(
            user=user,
            mission=mission["mission"][:100],
            direction=(mission.get("direction") or "")[:50],
            origin="{}:{}:{}".format(*mission["origin"]),
            galaxy=galaxy,
            system=system,
            position=position,
            arrival_at=arrival_at,
            ships=ships,
            crew=mission.get("crew"),
            fuel=(mission.get("fuel") or "")[:100],
            cargo=mission.get("cargo"),
            scan_seconds=mission.get("scan_seconds"),
            recall=(mission.get("recall") or "")[:200],
            observed_at=observed_at,
            paste=paste,
        )
        count += 1
    return count


def _store_scan_capability(ships, observed_at) -> None:
    """Whether a ship type can fly geo surveys, on its tech item; an older page does not undo a newer one."""
    for ship in ships:
        _, item = _ship_name(ship)
        if item is None or (item.can_scan_seen_at and item.can_scan_seen_at > observed_at):
            continue
        if item.can_scan != ship["can_scan"] or item.can_scan_seen_at != observed_at:
            item.can_scan, item.can_scan_seen_at = ship["can_scan"], observed_at
            item.save(update_fields=["can_scan", "can_scan_seen_at"])


def _ship_type(ship: dict) -> TechItem:
    """The tech item of a ship from the game API, created as a placeholder if there is none.

    Gift ships (Weihnachtsschlitten, from the advent calendar) are in no shipyard and no research,
    so the fleet is the only source that knows them. A placeholder named after the game id
    ("eisbaer") takes the German name of its prototype research, so it is found by that name."""
    name, item = _ship_name(ship)
    if item is None:
        item = TechItem.find(ship["name"], TechItem.Kind.SHIP, ship["game_id"])
    if item is None:
        name = name[:1].upper() + name[1:]
        return TechItem.get_or_placeholder(name, TechItem.Kind.SHIP, ship["game_id"])
    if item.is_placeholder and item.name != name:
        item.name, item.slug = name[:150], TechItem.free_slug(name, TechItem.Kind.SHIP)
        item.save(update_fields=["name", "slug"])
    return item


def _store_cargo_capacity(ships, observed_at) -> None:
    """The holds of a ship type, on its tech item; an older page does not undo a newer one.

    Kept apart from the "Ladekapazität" table of the ship's own page, which wins."""
    for ship in ships:
        item = _ship_type(ship)
        known = item.attributes.get("fleet_cargo") or {}
        if known and datetime.fromisoformat(known["seen_at"]) > observed_at:
            continue
        cargo = {"seen_at": observed_at.isoformat(), "capacity": ship["capacity"]}
        if known != cargo:
            item.attributes = {**item.attributes, "fleet_cargo": cargo}
            item.save(update_fields=["attributes"])


@handles("fleet_overview")
def save_fleet_overview(record, paste):
    user = paste.submitted_by
    data = record.data
    if user is None:
        return Outcome("skipped", "Ohne Mitglied nicht zuzuordnen.")
    observed_at = reference_time(data.get("stand") or "", paste.submitted_at)

    planets = [p for p in data.get("planets") or [] if p.get("coords")]
    coords = data.get("coords")
    if coords and not any(p["coords"] == coords for p in planets):
        # the shown planet has no ships left: an empty block
        planets.append({"name": data.get("planet_name") or "", "coords": coords, "ships": []})
    if data.get("complete"):
        # all of the member's ships (game API): planets missing from the list have none left
        listed = {tuple(p["coords"]) for p in planets}
        for snapshot in FleetSnapshot.objects.filter(user=user):
            if (snapshot.galaxy, snapshot.system, snapshot.position) not in listed:
                where = [snapshot.galaxy, snapshot.system, snapshot.position]
                planets.append({"name": snapshot.planet_name, "coords": where, "ships": []})
    # first the ship types: the stocks below link to them
    _store_cargo_capacity(data.get("cargo_capacity") or [], observed_at)
    stored = [p for p in planets if _store_planet(user, p["coords"], p["name"], p["ships"], observed_at, paste)]
    _store_scan_capability(data.get("scan_capable") or [], observed_at)

    # A record without "missions" (all ships from the game API) leaves the flights alone.
    flights = None
    if "missions" in data:
        origins = {"{}:{}:{}".format(*p["coords"]) for p in planets}
        origins |= {"{}:{}:{}".format(*m["origin"]) for m in data["missions"]}
        flights = _store_flights(user, data, origins, observed_at, paste)

    ships = sum(s["count"] or 0 for p in stored for s in p["ships"])
    if not stored and flights is None:
        return Outcome("unchanged", "Neuere Flottenübersicht vorhanden.")
    parts = []
    if planets:
        parts.append(f"{ships} Schiffe")
    if flights is not None:
        parts.append(f"{flights} Flugaufträge")
    return Outcome("updated", ", ".join(parts), reverse("member_ships"))


@handles("ship_orders")
def save_ship_orders(record, paste):
    """Replace the member's build orders, unless a newer shipyard page is stored.

    The page shows no clock time; the remaining times count from the paste time.
    """
    user = paste.submitted_by
    if user is None:
        return Outcome("skipped", "Ohne Mitglied nicht zuzuordnen.")
    data = record.data
    observed_at = paste.submitted_at
    snapshot = ShipyardSnapshot.objects.filter(user=user).first()
    if snapshot is not None and snapshot.observed_at > observed_at:
        return Outcome("unchanged", "Neuere Werftseite vorhanden.")
    if snapshot is None:
        snapshot = ShipyardSnapshot(user=user)
    snapshot.planet_name = (data.get("active_planet") or "")[:100]
    snapshot.running, snapshot.waiting = data.get("running"), data.get("waiting")
    snapshot.observed_at, snapshot.paste = observed_at, paste
    snapshot.save()
    snapshot.orders.all().delete()

    orders = data.get("orders") or []
    for order in orders:
        finish = [
            observed_at + timedelta(seconds=ship["remaining_seconds"])
            for ship in order.get("ships") or []
            if ship.get("remaining_seconds") is not None
        ]
        ShipOrder.objects.create(
            snapshot=snapshot,
            number=order["number"],
            ship=order["ship"][:150],
            item=TechItem.find(order["ship"], TechItem.Kind.SHIP),
            planet_name=(order.get("planet") or "")[:100],
            shipyard=(order.get("shipyard") or "")[:100],
            ordered=order.get("ordered"),
            done=order.get("done"),
            in_progress=order.get("in_progress"),
            waiting=order.get("waiting"),
            next_finish_at=min(finish) if finish else None,
            last_finish_at=max(finish) if finish else None,
        )
    ships = sum(order.get("ordered") or 0 for order in orders)
    return Outcome("updated", f"{len(orders)} Bauaufträge, {ships} Schiffe bestellt", reverse("member_ships"))


def _count(value) -> int | None:
    return value if isinstance(value, int) and value >= 0 else None


def _yard_rows(planets) -> list[tuple]:
    return [
        (
            _count(planet.get("planet_id")),
            (planet.get("name") or "")[:100],
            yard["type"][:100],
            _count(yard.get("slots")),
            _count(yard.get("occupied")),
            _count(yard.get("available")),
        )
        for planet in planets
        for yard in planet.get("yards") or []
    ]


@handles("shipyard_slots")
def save_shipyard_slots(record, paste):
    """Replace the member's shipyards from the shipyard JSON, unless a newer JSON is stored."""
    user = paste.submitted_by
    if user is None:
        return Outcome("skipped", "Ohne Mitglied nicht zuzuordnen.")
    observed_at = paste.submitted_at
    rows = _yard_rows(record.data.get("planets") or [])
    snapshot = YardSnapshot.objects.filter(user=user).first()
    if snapshot is not None and snapshot.observed_at > observed_at:
        return Outcome("unchanged", "Neueres Werft-JSON vorhanden.")
    if snapshot is not None and snapshot.paste_id == paste.pk:
        stored = snapshot.yards.values_list(
            "planet_game_id", "planet_name", "yard_type", "slots", "occupied", "available"
        )
        if sorted(stored, key=str) == sorted(rows, key=str):
            return Outcome("unchanged", "Werftplätze unverändert.", reverse("member_ships"))
    if snapshot is None:
        snapshot = YardSnapshot(user=user)
    snapshot.observed_at, snapshot.paste = observed_at, paste
    snapshot.save()
    snapshot.yards.all().delete()

    types = {row[2] for row in rows}
    buildings = {}
    for item in TechItem.objects.filter(game_id__in=types, kind=TechItem.Kind.BUILDING).order_by("-pk"):
        buildings[item.game_id] = item  # the oldest item wins, as in TechItem.find
    for planet_id, planet_name, yard_type, slots, occupied, available in rows:
        Yard.objects.create(
            snapshot=snapshot,
            planet_game_id=planet_id,
            planet_name=planet_name,
            yard_type=yard_type,
            building=buildings.get(yard_type),
            slots=slots,
            occupied=occupied,
            available=available,
        )
    total = sum(row[3] or 0 for row in rows)
    return Outcome("updated", f"{len(rows)} Werften, {total} Bauplätze", reverse("member_ships"))


@handles("planet_movements")
def save_planet_movements(record, paste):
    """Replace the foreign fleets at one planet, unless a newer response is stored. The own
    flights come from ``/fleet/flights``."""
    user, data = paste.submitted_by, record.data
    if user is None or not data["coords"]:
        return Outcome("skipped", "Ohne Mitglied oder Planet nicht zuzuordnen.")
    galaxy, system, position = data["coords"]
    where = {"user": user, "galaxy": galaxy, "system": system, "position": position}
    watch = PlanetWatch.objects.filter(**where).first() or PlanetWatch(**where)
    if watch.observed_at and watch.observed_at > paste.submitted_at:
        return Outcome("unchanged", "Neuere Flottenbewegungen vorhanden.", reverse("incoming_fleets"))
    foreign = [f for f in data["foreign"] if f["arrival_at"]]
    names = [f["target_name"] for f in foreign if f["target"] == data["coords"] and f["target_name"]]
    watch.planet_name = names[0] if names else watch.planet_name
    watch.warning_minutes, watch.scanners = data["warning_minutes"], data["scanners"]
    watch.observed_at, watch.paste = paste.submitted_at, paste
    watch.save()
    watch.fleets.all().delete()
    ForeignFleet.objects.bulk_create(
        ForeignFleet(
            watch=watch,
            origin="{}:{}:{}".format(*f["origin"]) if f["origin"] else "",
            origin_name=f["origin_name"],
            mission=f["mission"],
            diplomacy=f["diplomacy"],
            incoming=f["incoming"],
            unloading=f["unloading"],
            recalled=f["recalled"],
            arrival_at=f["arrival_at"],
        )
        for f in foreign
    )
    return Outcome("updated", f"{watch.coords}: {len(foreign)} fremde Flotten", reverse("incoming_fleets"))
