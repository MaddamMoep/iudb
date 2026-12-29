"""Flight times, computed from the speeds of the ships.

The game does not show its formula. This one was derived on 2026-12-29 from 285 flights of the
members (exact departure and arrival in ``/fleet/flights``), with seven ship types:

- Within a system: ``1,500,000 · ln(positions + 6) / speed_sol`` seconds, exact for all flights.
- Between systems of a galaxy: ``15,000,000 · (positions + reach(systems)) ** 0.25 / speed_gal``,
  where ``positions`` is the difference of the two position numbers. ``reach`` has no known closed
  form: measured for 1 and 2 systems, a fitted curve from 3 on. It is at most 2 seconds off
  for the known distances (up to 23, 47 and 49 systems) and a guess within minutes beyond.
- A lower speed setting takes longer in proportion. A fleet is as fast as its slowest ship.
- Routes through a stargate (``inStargatePassage``) take a different time and are not covered,
  nor are flights to another galaxy: no sample yet.
"""

from __future__ import annotations

from dataclasses import dataclass
from math import ceil, log

from techtree.models import TechItem

Coords = tuple[int, int, int]

_REACH = {1: 13.6538, 2: 21.6410}
_CURVE = ((0.75, -5.78119573), (1.0, 7.69946338), (1.75, 2.21340375), (2.0, 0.32262262))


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
    return _REACH.get(systems) or sum(factor * systems**power for power, factor in _CURVE)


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
