"""When the ships in a planet's build queue are done.

The game gives an end only for ships in production. A yard starts the next ship of an order the
moment one is done, so the waiting ships follow from the build time of one ship: checked with an
order of nine scouts on 2026-12-29, each started when the one before it ended."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta


@dataclass
class ShipOrderState:
    name: str
    yard: str
    ordered: int
    done: int
    running: int
    waiting: int
    next_at: datetime | None  # the next ship
    ends_at: datetime | None  # the whole order; None if nothing of it runs yet
    estimated: bool  # ``ends_at`` counts waiting ships


def _ends(order: dict) -> list[datetime]:
    """The end of each ship as far as it can be told, soonest first."""
    running = sorted(datetime.fromisoformat(value) for value in order["running"])
    if not running or not order["unit_seconds"]:
        return running
    step = timedelta(seconds=order["unit_seconds"])
    ends = list(running)
    # as many ships at a time as run now
    for index in range(order["waiting"]):
        ends.append(ends[index] + step)
    return ends


def order_state(order: dict, now: datetime) -> ShipOrderState | None:
    """An order at ``now``, None when all its ships should be done."""
    ends = _ends(order)
    open_ends = [end for end in ends if end > now]
    unknown = len(order["running"]) + order["waiting"] - len(ends)  # nothing of the order runs yet
    if not open_ends and not unknown:
        return None
    parallel = len(order["running"])
    running = min(parallel, len(open_ends))
    return ShipOrderState(
        name=order["name"],
        yard=order["yard_name"],
        ordered=order["ordered"],
        done=order["done"] + len(ends) - len(open_ends),
        running=running,
        waiting=len(open_ends) - running + unknown,
        next_at=min(open_ends) if open_ends else None,
        ends_at=max(open_ends) if open_ends and not unknown else None,
        estimated=order["waiting"] > 0,
    )


def ship_queue(ships: list[dict], now: datetime) -> list[ShipOrderState]:
    """The open ship orders of a planet (``MemberPlanet.queue_ships``), soonest ship first.

    Entries stored before the format was known (2026-12-29) are left out."""
    states = [order_state(order, now) for order in ships if "yard_name" in order]
    found = [state for state in states if state is not None]
    return sorted(found, key=lambda s: (s.next_at is None, s.next_at or now, s.name))
