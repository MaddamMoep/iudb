"""Who can be at a planet by when: the members' ships with flight time and latest departure."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from .flight_time import Coords, flight_seconds, speed_of
from .models import FleetSnapshot


@dataclass
class Reach:
    snapshot: FleetSnapshot
    ship: str
    count: int
    flight: timedelta | None  # None: speed not known or another galaxy
    reason: str = ""  # why there is no flight time
    arrival: datetime | None = None  # if it starts now
    departure: datetime | None = None  # latest start for the wanted arrival
    item: object = None  # tech item of the ship
    pledged: int = 0  # promised for an attack, see ``fleet.defense``

    @property
    def too_late(self) -> bool:
        return self.departure is not None and self.departure < self.arrival - self.flight


def reach(target: Coords, now: datetime, arrive_by: datetime | None = None) -> list[Reach]:
    """The ships on the members' planets, the quickest first; those without a flight time last."""
    rows = []
    snapshots = FleetSnapshot.objects.filter(user__is_active=True).select_related("user")
    for snapshot in snapshots.prefetch_related("ships__item"):
        origin = (snapshot.galaxy, snapshot.system, snapshot.position)
        for ship in snapshot.ships.all():
            row = Reach(snapshot, ship.name, ship.count, None, item=ship.item)
            speed = speed_of(ship.name, ship.item)
            seconds = flight_seconds(origin, target, speed) if speed else None
            if speed is None:
                row.reason = "Tempo unbekannt"
            elif seconds is None:
                row.reason = "andere Galaxie"
            else:
                row.flight = timedelta(seconds=seconds)
                row.arrival = now + row.flight
                row.departure = arrive_by - row.flight if arrive_by else None
            rows.append(row)
    rows.sort(key=lambda r: (r.flight is None, r.flight or timedelta(), r.snapshot.user.username.lower(), r.ship))
    return rows
