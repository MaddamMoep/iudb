"""What a member has and builds, as far as pasted pages show it."""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime

from economy.models import PLAYER_WIDE, PlanetStatus, player_amounts
from fleet.models import ShipStock
from techtree.models import MemberPlanet, OwnedTech

POPULATION = "bevoelkerung"


def place_key(planet: str) -> str:
    return planet.strip().casefold()


@dataclass
class Holdings:
    """Counts by item id, for all planets together and by place (coordinates, see ``place_key``)."""

    owned: set[int] = field(default_factory=set)
    counts: Counter = field(default_factory=Counter)
    counted: set[int] = field(default_factory=set)  # owned items whose total is known
    at: dict[str, Counter] = field(default_factory=dict)  # only places whose buildings are known
    running: dict[str, Counter] = field(default_factory=dict)
    ships_at: dict[str, Counter] = field(default_factory=dict)

    def running_total(self) -> Counter:
        return sum(self.running.values(), Counter())


def _planet_counts(planet: MemberPlanet, now: datetime) -> tuple[Counter, Counter]:
    """(finished, under construction). The queue tells when a building is done, so one that
    finished after the building list was sent counts as finished."""
    done, running = Counter(), Counter()
    listed = Counter()
    for building in planet.buildings.all():
        if building.item_id:
            done[building.item_id] += building.count
            listed[building.item_id] += building.in_progress
    seen = planet.buildings_seen_at
    finished = Counter()
    for entry in planet.constructions.all():
        if not entry.item_id or entry.completes_at is None:
            continue
        if entry.completes_at > now:
            running[entry.item_id] += 1
        elif seen is not None and entry.completes_at > seen:
            finished[entry.item_id] += 1
    if seen and (planet.queue_seen_at is None or seen > planet.queue_seen_at):
        # the building list is newer: it may show orders the stored queue does not have yet
        for item_id, count in listed.items():
            running[item_id] = max(running[item_id], count - finished[item_id])
    return done + finished, +running


def holdings(user, now: datetime) -> Holdings:
    return holdings_of([user], now)[user.pk]


def holdings_of(users, now: datetime) -> dict[int, Holdings]:
    """Holdings by user id, loaded with the same few queries for any number of members."""
    marks, planets, ships = defaultdict(list), defaultdict(list), defaultdict(list)
    for mark in OwnedTech.objects.filter(user__in=users):
        marks[mark.user_id].append(mark)
    for planet in MemberPlanet.objects.filter(user__in=users).prefetch_related("buildings", "constructions"):
        planets[planet.user_id].append(planet)
    stocks = ShipStock.objects.filter(snapshot__user__in=users, item__isnull=False).select_related("snapshot")
    for ship in stocks:
        ships[ship.snapshot.user_id].append(ship)
    return {user.pk: _holdings(marks[user.pk], planets[user.pk], ships[user.pk], now) for user in users}


def _holdings(marks: list, planets: list, ships: list, now: datetime) -> Holdings:
    result = Holdings(owned={mark.item_id for mark in marks})
    summed = Counter()
    for planet in planets:
        done, running = _planet_counts(planet, now)
        key = planet.coords or f"#{planet.game_id}"
        result.running[key] = running
        if planet.buildings_seen_at:
            result.at[key] = done
            summed += done
            result.owned |= set(done)
    seen = [planet.buildings_seen_at for planet in planets]
    complete_since = min(seen) if seen and all(seen) else None
    for mark in marks:
        if mark.count is None:
            if summed[mark.item_id]:
                result.counts[mark.item_id] = summed[mark.item_id]
            continue
        # the total from the building JSON, unless every planet's own list is newer
        newer = complete_since is not None and (mark.counted_at is None or complete_since > mark.counted_at)
        result.counts[mark.item_id] = summed[mark.item_id] if newer else max(mark.count, summed[mark.item_id])
        result.counted.add(mark.item_id)
    for item_id, count in summed.items():
        result.counts.setdefault(item_id, count)
    if complete_since is not None:
        result.counted |= set(summed)

    for ship in ships:
        result.ships_at.setdefault(ship.snapshot.coords, Counter())[ship.item_id] += ship.count
    return result


@dataclass
class Stock:
    amounts: dict[str, float] = field(default_factory=dict)
    per_hour: dict[str, float] = field(default_factory=dict)
    oldest: datetime | None = None
    planets: int = 0


def stock(user) -> Stock:
    """Resources and production of all planets together, from the newest snapshot of each."""
    statuses = list(PlanetStatus.objects.filter(user=user, is_latest=True))
    result = Stock(planets=len(statuses), oldest=min((s.seen_at for s in statuses), default=None))
    for status in statuses:
        for key, values in status.resources.items():
            if key == POPULATION:
                continue  # only the free population counts, see below
            if values.get("amount") is not None and key not in PLAYER_WIDE:
                result.amounts[key] = result.amounts.get(key, 0) + values["amount"]
            if values.get("per_hour") is not None:
                result.per_hour[key] = result.per_hour.get(key, 0) + values["per_hour"]
        if status.population_free is not None:
            result.amounts[POPULATION] = result.amounts.get(POPULATION, 0) + status.population_free
    for key in PLAYER_WIDE:
        amounts = player_amounts(statuses, key)
        if amounts:
            result.amounts[key] = sum(amounts)
    return result
