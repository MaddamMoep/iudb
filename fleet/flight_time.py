"""Flight times, computed from the speeds of the ships.

The game does not show its formula. The part within a system was derived on 2026-12-29 from 285
flights of the members (exact departure and arrival in ``/fleet/flights``), the part between systems
comes from a member's spreadsheet of the old game (IceWars). ``positions`` and ``systems`` are the
differences of the numbers; the result is rounded up to full seconds.

- Within a system: ``1,500,000 · ln(positions + 6) / speed_sol`` seconds.
- Between systems of a galaxy: ``15,000,000 · (positions + reach) ** 0.25 / speed_gal`` seconds with
  ``reach = 5 · systems · max(systems, 3) / ln(systems + 2)``. Exact for the flights in
  ``tests/test_flight_time.py`` (1 to 49 systems).
- A lower speed setting takes longer in proportion. A fleet is as fast as its slowest ship.
- Routes through a stargate (``inStargatePassage``) take a different time and are not covered,
  nor are flights to another galaxy: no sample yet.
"""

from __future__ import annotations

from dataclasses import dataclass
from math import ceil, log

from techtree.models import TechItem

Coords = tuple[int, int, int]


@dataclass(frozen=True)
class Speed:
    sol: int  # within a system
    gal: int  # between the systems of a galaxy


# Ships without a page in the game, by the start of the name: speeds measured from their flights.
_MEASURED = {"eisbär": Speed(400, 3000), "gorgol 9": Speed(400, 3000), "weihnachtsschlitten": Speed(400, 3000)}


def speed_of(name: str, item: TechItem | None = None) -> Speed | None:
    """The speeds of a ship, from its page or the shipyard JSON; None if they are not known."""
    rows = ((item.attributes if item else None) or {}).get("ship_tables", {}).get("Flugdaten", [])
    values = {str(row[0]).lower(): row[1] for row in rows if len(row) == 2 and isinstance(row[1], int)}
    sol, gal = values.get("geschwindigkeit sol"), values.get("geschwindigkeit gal")
    if sol and gal:
        return Speed(sol, gal)
    return next((speed for start, speed in _MEASURED.items() if name.lower().startswith(start)), None)


def slowest(speeds: list[Speed]) -> Speed:
    return Speed(min(s.sol for s in speeds), min(s.gal for s in speeds))


def _reach(systems: int) -> float:
    return 5 * systems * max(systems, 3) / log(systems + 2)


def flight_seconds(origin: Coords, target: Coords, speed: Speed, percent: int = 100) -> int | None:
    """Seconds of a direct flight; 0 on the same planet, None to another galaxy."""
    if origin[0] != target[0]:
        return None
    if origin == target:
        return 0
    systems, positions = abs(origin[1] - target[1]), abs(origin[2] - target[2])
    if systems == 0:
        seconds = 1_500_000 * log(positions + 6) / speed.sol
    else:
        seconds = 15_000_000 * (positions + _reach(systems)) ** 0.25 / speed.gal
    return ceil(seconds * 100 / percent)
