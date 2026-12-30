"""Which requirements of an item are met, planet by planet.

A building has to stand on the planet where something is built with it (maintainer, 2026-12-30).
Research counts for all planets. A building needed by a research may stand anywhere, and so may one
the game allows only once per player.
"""

from __future__ import annotations

from collections import defaultdict, deque

from techtree.graph import requirement_maps
from techtree.models import TechItem


class TechRules:
    """The requirements of the tech tree, to be loaded once for several members."""

    def __init__(self):
        self.requires, self.alternatives = requirement_maps()
        self.research: set[int] = set()
        self.everywhere: set[int] = set()  # items that count for all planets
        for pk, kind, attributes in TechItem.objects.values_list("pk", "kind", "attributes"):
            if kind == TechItem.Kind.RESEARCH:
                self.research.add(pk)
            if kind == TechItem.Kind.RESEARCH or (attributes or {}).get("limit_scope") == "Spieler":
                self.everywhere.add(pk)


class Requirements:
    """``there``: item ids by place, "" for "somewhere, no matter where", which counts for every
    place. ``unplaced``: the member has them, but nobody knows on which planet. Without
    ``by_planet`` (no planet's buildings are known) every building counts wherever it is."""

    def __init__(self, rules: TechRules, there: dict[str, set[int]], unplaced: set[int], by_planet: bool):
        self.rules = rules
        self.by_planet = by_planet
        self.there: dict[str, set[int]] = defaultdict(set)
        for place, ids in there.items():
            self.there[place] |= ids
        self.anywhere = set(unplaced).union(*there.values())

    def add(self, place: str, ids: set[int]) -> None:
        self.there[place] |= ids
        self.anywhere |= ids

    def has(self, item_id: int, place: str) -> bool:
        if item_id in self.there.get(place, ()) or item_id in self.there.get("", ()):
            return True
        return item_id in self.anywhere and (item_id in self.rules.everywhere or not self.by_planet)

    def _met(self, item_id: int, required_id: int, place: str) -> bool:
        options = {required_id} | self.rules.alternatives.get((item_id, required_id), set())
        if item_id in self.rules.research:
            return bool(options & self.anywhere)
        return any(self.has(option, place) for option in options)

    def met(self, item_id: int, place: str) -> bool:
        return all(self._met(item_id, r, place) for r in self.rules.requires.get(item_id, {}) if r != item_id)

    def missing(self, item_id: int, place: str) -> set[int]:
        """All (also indirect) requirements still to be done to build the item at ``place``."""
        if self.has(item_id, place):
            return set()
        seen: set[int] = set()
        queue = deque([item_id])
        while queue:
            current = queue.popleft()
            for required_id in self.rules.requires.get(current, {}):
                if required_id not in seen and required_id != item_id and not self._met(current, required_id, place):
                    seen.add(required_id)
                    queue.append(required_id)
        return seen
