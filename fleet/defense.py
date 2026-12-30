"""Joint defense: who sends what against an attack, and when it has to leave.

``latest_departure``, ``helpers``, ``pledge`` and ``totals`` serve the waves of an own attack as well
(``fleet.strike``).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from ingest.parsers.util import parse_coords

from .flight_time import flight_seconds, speed_of
from .models import OUTBOUND, Attack, Flight, Pledge, Wave
from .reach import Reach, reach


@dataclass
class PledgeState:
    pledge: Pledge
    departure: datetime | None  # latest start; None: flight time not known
    flight: Flight | None  # already on its way

    @property
    def at_target(self) -> bool:
        return self.pledge.origin == self.pledge.attack.coords


def latest_departure(attack: Attack | Wave, origin: str, ship: str, item) -> datetime | None:
    speed, coords = speed_of(ship, item), parse_coords(origin)
    seconds = flight_seconds(coords, attack.target, speed) if speed and coords else None
    return None if seconds is None else attack.arrival_at - timedelta(seconds=seconds)


def flights_to(attack: Attack) -> list[Flight]:
    """Members' flights on their way to the target that arrive before the attack."""
    flights = Flight.objects.active().filter(
        galaxy=attack.galaxy,
        system=attack.system,
        position=attack.position,
        direction=OUTBOUND,
        arrival_at__lte=attack.arrival_at,
        user__is_active=True,
    )
    return list(flights.select_related("user"))


def pledge_states(attack: Attack, flights: list[Flight]) -> list[PledgeState]:
    """The promised ships, the one that must leave first on top; unknown flight times last."""
    states = []
    for pledge in attack.pledges.filter(user__is_active=True).select_related("user", "item"):
        pledge.attack = attack
        flight = next(
            (
                f
                for f in flights
                if f.user_id == pledge.user_id
                and f.origin == pledge.origin
                and any(s.get("name") == pledge.ship for s in f.ships)
            ),
            None,
        )
        departure = latest_departure(attack, pledge.origin, pledge.ship, pledge.item)
        states.append(PledgeState(pledge, departure, flight))
    states.sort(key=lambda s: (s.departure is None, s.departure or attack.arrival_at))
    return states


def totals(states: list[PledgeState]) -> list[tuple[str, int]]:
    counts: dict[str, int] = {}
    for state in states:
        counts[state.pledge.ship] = counts.get(state.pledge.ship, 0) + state.pledge.count
    return sorted(counts.items(), key=lambda entry: entry[0].lower())


def helpers(attack: Attack | Wave, now: datetime) -> list[Reach]:
    """The members' ships for the target: who must leave first on top, then those without a known
    flight time, then the ones too late. Each row knows its promised count."""
    promised = {(p.user_id, p.origin, p.ship): p.count for p in attack.pledges.all()}
    rows = reach(attack.target, now, attack.arrival_at)
    for row in rows:
        row.pledged = promised.get((row.snapshot.user_id, row.snapshot.coords, row.ship), 0)
    rows.sort(key=lambda row: (row.too_late, row.departure is None, row.departure or now))
    return rows


def pledge(attack: Attack | Wave, user, origin: str, ship: str, count: int, now: datetime) -> str:
    """Promise ``count`` ships (0 takes the promise back). Returns a German error, "" if done."""
    if count == 0:
        attack.pledges.filter(user=user, origin=origin, ship=ship).delete()
        return ""
    rows = (r for r in helpers(attack, now) if r.snapshot.user_id == user.pk and r.snapshot.coords == origin)
    row = next((r for r in rows if r.ship == ship), None)
    if row is None:
        return "Dieses Schiff steht laut iudb nicht auf deinem Planeten."
    if count > row.count:
        return f"Laut iudb stehen dort nur {row.count} × {ship}."
    if row.too_late:
        return f"{ship} käme von {origin} zu spät an."
    attack.pledges.update_or_create(user=user, origin=origin, ship=ship, defaults={"count": count, "item": row.item})
    return ""


def alerts(user) -> list[dict]:
    """Open attacks and drills for the start page, each with the user's next departure."""
    found = []
    for attack in Attack.objects.open():
        mine = [s for s in pledge_states(attack, flights_to(attack)) if s.pledge.user_id == user.pk]
        waiting = [s.departure for s in mine if s.departure and not s.flight and not s.at_target]
        found.append({"attack": attack, "pledged": bool(mine), "departure": min(waiting) if waiting else None})
    return found
