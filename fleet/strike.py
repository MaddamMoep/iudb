"""An own attack planned together: who has to start when, wave by wave, and what is known of the target.

Everyone in a wave aims at the same arrival. Leaving up to the plan's window earlier is fine: then
all arrivals of the wave still lie within one window of each other.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime
from math import ceil

from django.db.models import Sum

from core.models import SiteSettings
from scans.models import Planet
from techtree.models import TechItem
from universe.models import Occupation, SolarSystem
from universe.visibility import BASE_REACH, Sight, sights, telescopes, watchers

from . import defense
from .models import OUTBOUND, Flight, Strike, Wave, WavePledge

NEAR = 10  # systems around the target in which planets of the same alliance are listed
CLOSEST = 3  # member planets suggested for a telescope


@dataclass
class WaveState:
    """A promise with its start; ``flight`` once the ships are on their way."""

    pledge: WavePledge
    wave: Wave
    departure: datetime | None  # latest start; None: flight time not known
    flight: Flight | None

    @property
    def first_departure(self) -> datetime | None:
        return self.departure - self.wave.strike.window if self.departure else None

    @property
    def at_target(self) -> bool:
        return self.pledge.origin == self.wave.strike.coords

    @property
    def off(self) -> str:
        """How a flight misses its wave, "" if it fits."""
        if self.flight is None or self.wave.earliest_at <= self.flight.arrival_at <= self.wave.arrival_at:
            return ""
        return "zu früh" if self.flight.arrival_at < self.wave.earliest_at else "zu spät"


def flights_by_wave(strike: Strike, waves: list[Wave]) -> dict[int, list[Flight]]:
    """Members' flights to the target, each with the wave whose arrival is closest to its own."""
    result: dict[int, list[Flight]] = defaultdict(list)
    flights = Flight.objects.active().filter(
        galaxy=strike.galaxy,
        system=strike.system,
        position=strike.position,
        direction=OUTBOUND,
        user__is_active=True,
    )
    for flight in flights.select_related("user") if waves else []:
        wave = min(waves, key=lambda w: abs(w.arrival_at - flight.arrival_at))
        result[wave.pk].append(flight)
    return result


def wave_states(wave: Wave, flights: list[Flight]) -> list[WaveState]:
    """The promises of a wave, the one that must leave first on top; unknown flight times last."""
    by_ship = {(f.user_id, f.origin, ship.get("name")): f for f in flights for ship in f.ships}
    states = [
        WaveState(
            pledge,
            wave,
            defense.latest_departure(wave, pledge.origin, pledge.ship, pledge.item),
            by_ship.get((pledge.user_id, pledge.origin, pledge.ship)),
        )
        for pledge in wave.pledges.filter(user__is_active=True).select_related("user", "item")
    ]
    states.sort(key=lambda s: (s.departure is None, s.departure or wave.arrival_at))
    return states


def pledge(wave: Wave, user, origin: str, ship: str, count: int, now: datetime) -> str:
    """Promise ships like for a defense, but not the same ones for two waves of the plan."""
    others = WavePledge.objects.filter(wave__strike=wave.strike, user=user, origin=origin, ship=ship).exclude(wave=wave)
    taken = others.aggregate(total=Sum("count"))["total"] or 0
    if count and taken:
        row = next(
            (
                r
                for r in defense.helpers(wave, now)
                if (r.snapshot.user_id, r.snapshot.coords, r.ship) == (user.pk, origin, ship)
            ),
            None,
        )
        if row is not None and count + taken > row.count:
            return f"{taken} × {ship} sind schon für eine andere Welle zugesagt, laut iudb stehen dort {row.count}."
    return defense.pledge(wave, user, origin, ship, count, now)


# --- what is known about the target --------------------------------------------------------------


@dataclass
class Option:
    building: TechItem
    needed: int  # so many more of them
    total: int  # with those the planet has: the amount for a build plan


@dataclass
class Lookout:
    """A member planet that would see the target with more telescopes."""

    sight: Sight
    missing: int  # systems
    options: list[Option]  # one kind of building each, the smallest reach first


@dataclass
class TargetInfo:
    planet: Planet | None = None
    occupation: Occupation | None = None
    diplomacy: str = ""  # own, ally, nap, war or ""
    system_seen_at: datetime | None = None
    watchers: list = field(default_factory=list)
    lookouts: list[Lookout] = field(default_factory=list)  # only if nobody sees the target
    owner_planets: list[Occupation] = field(default_factory=list)
    alliance_planets: list[Occupation] = field(default_factory=list)  # of others in the owner's alliance, nearby
    in_their_sight: list[Sight] = field(default_factory=list)  # member planets within their base reach

    @property
    def friendly(self) -> bool:
        return self.diplomacy in ("own", "ally", "nap")


def _reach_in(sight: Sight, galaxy: int) -> int:
    return max((last - sight.system for g, _, last in sight.ranges if g == galaxy), default=BASE_REACH)


def _options(sight: Sight, missing: int, buildings) -> list[Option]:
    options = []
    for reach, building in buildings:
        needed = ceil(missing / reach)
        total = sight.telescopes.get(building.pk, 0) + needed
        limit = building.attributes.get("limit")
        if not limit or total <= limit:
            options.append(Option(building, needed, total))
    return options


def _lookouts(found: list[Sight], galaxy: int, system: int) -> list[Lookout]:
    buildings = telescopes()
    result = []
    for sight in found:
        if sight.galaxy == galaxy:
            missing = abs(sight.system - system) - _reach_in(sight, galaxy)
            result.append(Lookout(sight, missing, _options(sight, missing, buildings)))
    result.sort(key=lambda entry: entry.missing)
    return result[:CLOSEST]


def target_info(strike: Strike) -> TargetInfo:
    galaxy, system, position = strike.target
    info = TargetInfo()
    info.planet = (
        Planet.objects.filter(galaxy=galaxy, system=system, position=position).select_related("latest_geoscan").first()
    )
    view = SolarSystem.objects.filter(galaxy=galaxy, system=system).first()
    info.system_seen_at = view.scanned_at if view else None
    found = sights()
    info.watchers = watchers(found, galaxy, system)
    if not info.watchers:
        info.lookouts = _lookouts(found, galaxy, system)
    if info.planet is not None:
        info.occupation = (
            Occupation.objects.filter(planet=info.planet).select_related("owner__alliance", "planet").first()
        )
    owner = info.occupation.owner if info.occupation else None
    if owner is None:
        return info
    planets = Occupation.objects.select_related("planet", "owner").order_by(
        "planet__galaxy", "planet__system", "planet__position"
    )
    info.owner_planets = list(planets.filter(owner=owner).exclude(pk=info.occupation.pk))
    if owner.alliance:
        info.diplomacy = owner.alliance.status_for(SiteSettings.load().alliance_tag)
        near = planets.filter(owner__alliance=owner.alliance, planet__galaxy=galaxy).exclude(owner=owner)
        info.alliance_planets = list(near.filter(planet__system__range=(max(system - NEAR, 0), system + NEAR)))
    theirs = [info.occupation, *info.owner_planets, *info.alliance_planets]
    info.in_their_sight = [
        sight
        for sight in found
        if any(o.planet.galaxy == sight.galaxy and abs(o.planet.system - sight.system) <= BASE_REACH for o in theirs)
    ]
    return info


def alerts(user, now: datetime) -> list[dict]:
    """Open plans for the start page, each with the user's next departure."""
    found = []
    for strike in Strike.objects.open().prefetch_related("waves"):
        waves = list(strike.waves.all())
        for wave in waves:
            wave.strike = strike
        flights = flights_by_wave(strike, waves)
        coming = [wave for wave in waves if wave.arrival_at > now]
        mine = [s for w in coming for s in wave_states(w, flights[w.pk]) if s.pledge.user_id == user.pk]
        waiting = [s.departure for s in mine if s.departure and not s.flight and not s.at_target]
        found.append(
            {
                "strike": strike,
                "arrival": min((wave.arrival_at for wave in coming), default=None),
                "pledged": bool(mine),
                "departure": min(waiting) if waiting else None,
            }
        )
    return found
