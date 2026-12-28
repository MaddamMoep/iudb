"""Transport calculator: how many transporters an amount of resources needs.

The game has cargo classes: class 1 holds Eisen, Stahl, VV4A and Chemie, class 2 Eis, Wasser and
Energie (ship descriptions of Systrans and Lurch, 2026-12); population travels in a space of its
own. A ship has one capacity per class (``ship_tables["Ladekapazität"]`` of the tech item, from
the shipyard JSON or an opened ship page; otherwise ``fleet_cargo`` from the fleet API), and the
classes do not share space.

Within a class the resources share the hold, but take different space per unit (fleet dispatch,
2026-12-23: a hold of 5,000 takes 5,000 Eisen, 2,500 Stahl, 1,666 Chemie or 1,250 VV4A; 2,000
takes 2,000 Eis or Energie and 1,000 Wasser). Credits cannot be transported.
"""

from dataclasses import dataclass, field
from itertools import product
from math import ceil

from techtree.models import TechItem

# cargo class -> label in the ship's table, resource keys it holds
CARGO_CLASSES = {
    "Klasse 1": ("eisen", "stahl", "vv4a", "chemie"),
    "Klasse 2": ("eis", "wasser", "energie"),
    "Bevölkerung": ("bevoelkerung",),
}
# space one unit takes in its class's hold; population is assumed to take one
SPACE = {"eisen": 1, "stahl": 2, "vv4a": 4, "chemie": 3, "eis": 1, "wasser": 2, "energie": 1, "bevoelkerung": 1}
CARGO_TABLE = "Ladekapazität"
# resource keys the calculator asks for, in the order of the form
LOADABLE = tuple(key for keys in CARGO_CLASSES.values() for key in keys)


def cargo_class(resource_key: str) -> str | None:
    for name, keys in CARGO_CLASSES.items():
        if resource_key in keys:
            return name
    return None


def capacities(item: TechItem) -> dict[str, int]:
    """Cargo class -> capacity of one ship; classes the ship cannot load are left out."""
    rows = (item.attributes or {}).get("ship_tables", {}).get(CARGO_TABLE, [])
    result = {}
    for row in rows:
        if len(row) == 2 and row[0] in CARGO_CLASSES and isinstance(row[1], int) and row[1] > 0:
            result[row[0]] = row[1]
    if not result:  # no ship page yet, or none at all (gift ships): what the fleet API said
        known = ((item.attributes or {}).get("fleet_cargo") or {}).get("capacity") or {}
        result = {name: known[name] for name in CARGO_CLASSES if known.get(name)}
    return result


def is_gift(item: TechItem) -> bool:
    """Only seen in a fleet: no page and nothing that unlocks it, e.g. the Weihnachtsschlitten."""
    return item.is_placeholder and not item.requirements.exists()


@dataclass
class ShipNeed:
    """What one ship type needs to carry the amounts."""

    ship: TechItem
    capacity: dict[str, int]
    per_class: dict[str, int | None] = field(default_factory=dict)  # None: cannot load this class
    gift: bool = False  # cannot be built, see ``is_gift``

    @property
    def total(self) -> int | None:
        """Ships of this type for everything, or None if a class with cargo does not fit."""
        if any(count is None for count in self.per_class.values()):
            return None
        return max(self.per_class.values(), default=0)

    @property
    def missing(self) -> list[str]:
        return [name for name, count in self.per_class.items() if count is None]


def transporters() -> list[TechItem]:
    """Ship types of the tech tree with a known cargo capacity."""
    ships = TechItem.objects.filter(kind=TechItem.Kind.SHIP).order_by("name")
    return [ship for ship in ships if capacities(ship)]


def plan(amounts: dict[str, int], ships: list[TechItem]) -> tuple[dict[str, int], list[ShipNeed], list[tuple]]:
    """Cargo space per class (amounts times ``SPACE``), the need per ship type, and a mix of
    types with the fewest ships.

    The mix gives each class with cargo one ship type so that the ships add up to the fewest
    (then the fewest types). A type chosen for several classes loads them at once, so it needs the
    larger of its counts, not their sum. Gift ships cannot be built in the number needed, so the
    mix only takes them for a class nothing else loads. There are few ship types and three classes, so every
    choice is tried. Rows: (ship or None, count, [(class, cargo)]); the classes no known
    transporter loads share a row without ship."""
    cargo: dict[str, int] = {}
    for key, amount in amounts.items():
        name = cargo_class(key)
        if name and amount > 0:
            cargo[name] = cargo.get(name, 0) + amount * SPACE[key]
    needs = []
    for ship in ships:
        capacity = capacities(ship)
        per_class = {
            name: (ceil(amount / capacity[name]) if name in capacity else None) for name, amount in cargo.items()
        }
        needs.append(ShipNeed(ship, capacity, per_class, is_gift(ship)))
    needs.sort(key=lambda need: (need.total is None, need.total or 0, need.ship.name.lower()))
    classes = [name for name in CARGO_CLASSES if name in cargo]
    options = []
    for name in classes:
        able = [need for need in needs if need.per_class.get(name) is not None]
        options.append([need for need in able if not need.gift] or able or [None])
    best_key, best_rows = None, []
    for choice in product(*options):
        rows: dict[int | None, list] = {}  # ship id -> [ship, count, loads]
        for name, need in zip(classes, choice, strict=True):
            if need is None:
                rows.setdefault(None, [None, None, []])[2].append((name, cargo[name]))
                continue
            row = rows.setdefault(need.ship.pk, [need.ship, 0, []])
            row[1] = max(row[1], need.per_class[name])
            row[2].append((name, cargo[name]))
        ships_used = [row for key, row in rows.items() if key is not None]
        # fewest ships, then fewest types, then the names for a stable result
        key = (sum(row[1] for row in ships_used), len(ships_used), [row[0].name.lower() for row in ships_used])
        if best_key is None or key < best_key:
            best_key, best_rows = key, ships_used + ([rows[None]] if None in rows else [])
    mix = [tuple(row) for row in best_rows] if classes else []
    return cargo, needs, mix
