"""Which solar systems the members see in the game ("Sichtweite").

A planet sees ``BASE_REACH`` systems in both directions of its own galaxy, plus the reach of each
active observatory, telescope and control center on it; the range ends at the edge of the galaxy.
Checked on 2026-12-29 against the galaxy maps (``is_visible``) of five members, all exact. The
galaxy scanner ("orbitaler Galaxienscanner") also looks into neighbouring galaxies; its rule is
taken from the building's description, as no member had one yet.
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field

from django.db.models import Q
from django.db.models.functions import Lower

from accounts.models import User
from techtree.models import MemberPlanet, TechItem

from .models import Occupation

BASE_REACH = 5

# The effect as the building JSON and as the text page give it.
_REACH = re.compile(r"^(?:sol sichtweite: \+?(\d+)$|Sichtweite: \+?(\d+) System)", re.IGNORECASE)
_GALAXIES_PER_LEVEL = re.compile(r"^gal sichtweite pro stufe: \+?(\d+)$", re.IGNORECASE)
_SYSTEMS_PER_LEVEL = re.compile(r"^sol sichtweite pro ausbau pro galaxie: \+?(\d+)$", re.IGNORECASE)

Range = tuple[int, int, int]  # galaxy, first system, last system


@dataclass
class Sight:
    """What one planet of a member sees."""

    user: User
    galaxy: int
    system: int
    position: int
    ranges: list[Range] = field(default_factory=list)
    buildings_known: bool = False  # False: only the base reach, the planet may see further
    telescopes: dict[int, int] = field(default_factory=dict)  # tech item -> how many extend the view, idle or not

    def sees(self, galaxy: int, system: int) -> bool:
        return any(g == galaxy and first <= system <= last for g, first, last in self.ranges)


def _effect(item, pattern) -> int:
    for effect in item.effects if item else []:
        match = pattern.match(str(effect))
        if match:
            return int(next(group for group in match.groups() if group))
    return 0


def _ranges(galaxy: int, system: int, buildings) -> list[Range]:
    reach = BASE_REACH + sum(_effect(b.item, _REACH) * b.active for b in buildings)
    reaches = {galaxy: reach}
    for building in buildings:
        steps = _effect(building.item, _GALAXIES_PER_LEVEL) * (building.level or 1) if building.active else 0
        # level 2: twice the systems in the next galaxy, once in the one after it
        for distance in range(1, steps + 1):
            width = _effect(building.item, _SYSTEMS_PER_LEVEL) * (steps - distance + 1)
            for other in (galaxy - distance, galaxy + distance):
                if other >= 1:
                    reaches[other] = max(reaches.get(other, 0), width)
    return [(g, max(1, system - width), system + width) for g, width in sorted(reaches.items())]


def _for_colonies(building: TechItem) -> bool:
    return "Kolonie" in (building.attributes.get("colony_types") or "Kolonie")


def telescopes() -> list[tuple[int, TechItem]]:
    """(reach, building) of everything that lets a colony see further, the smallest first."""
    buildings = TechItem.objects.filter(kind=TechItem.Kind.BUILDING, is_placeholder=False)
    found = [(_effect(building, _REACH), building) for building in buildings if _for_colonies(building)]
    return sorted((entry for entry in found if entry[0]), key=lambda entry: (entry[0], entry[1].name))


def sights(user: User | None = None) -> list[Sight]:
    """The known planets of the active members (or of one) with what they see.

    Planets come from the build queue of the game API, which has the buildings too, and from the
    system views by the name of the owner."""
    members = User.objects.filter(is_active=True)
    if user is not None:
        members = members.filter(pk=user.pk)
    by_name = {member.username.lower(): member for member in members}
    occupations = {
        (o.planet.galaxy, o.planet.system, o.planet.position): o
        for o in Occupation.objects.filter(owner__isnull=False)
        .annotate(owner_lower=Lower("owner__name"))
        .filter(owner_lower__in=list(by_name))
        .select_related("planet", "owner")
    }
    found: dict[tuple, Sight] = {}
    planets = (
        MemberPlanet.objects.filter(user__in=by_name.values(), galaxy__isnull=False, system__isnull=False)
        .select_related("user")
        .prefetch_related("buildings__item")
    )
    for planet in planets:
        coords = (planet.galaxy, planet.system, planet.position)
        found[coords] = Sight(
            planet.user,
            *coords,
            ranges=_ranges(planet.galaxy, planet.system, list(planet.buildings.all())),
            buildings_known=planet.buildings_seen_at is not None,
            telescopes={b.item_id: b.count for b in planet.buildings.all() if _effect(b.item, _REACH)},
        )
    for coords, occupation in occupations.items():
        if coords not in found:
            member = by_name[occupation.owner.name.lower()]
            found[coords] = Sight(member, *coords, ranges=_ranges(coords[0], coords[1], []))
    return sorted(found.values(), key=lambda s: (s.galaxy, s.system, s.position or 0))


def merged(found: Iterable[Sight]) -> list[Range]:
    """The ranges of several planets without overlaps."""
    result: list[Range] = []
    for galaxy, first, last in sorted(r for sight in found for r in sight.ranges):
        if result and result[-1][0] == galaxy and first <= result[-1][2] + 1:
            result[-1] = (galaxy, result[-1][1], max(last, result[-1][2]))
        else:
            result.append((galaxy, first, last))
    return result


def visible(whom: str, user, prefix: str = "") -> Q:
    """Condition for planets (or, with ``prefix``, what belongs to them) that the member
    (``me``) or any member (``alliance``) sees."""
    condition = Q(pk__in=[])
    if whom == "me" and (user is None or not user.is_authenticated):
        return condition
    for galaxy, first, last in merged(sights(user if whom == "me" else None)):
        condition |= Q(**{f"{prefix}galaxy": galaxy, f"{prefix}system__gte": first, f"{prefix}system__lte": last})
    return condition


def watchers(found: Iterable[Sight], galaxy: int, system: int) -> list[User]:
    """The members who see a system, by name."""
    users = {sight.user.pk: sight.user for sight in found if sight.sees(galaxy, system)}
    return sorted(users.values(), key=lambda user: user.username.lower())


def by_system(found: Iterable[Sight], sizes: dict[int, int]) -> dict[tuple[int, int], set[str]]:
    """(galaxy, system) -> names of the members who see it; ``sizes``: systems per galaxy."""
    result = defaultdict(set)
    for sight in found:
        for galaxy, first, last in sight.ranges:
            for system in range(first, min(last, sizes.get(galaxy, 0)) + 1):
                result[(galaxy, system)].add(sight.user.username)
    return result
