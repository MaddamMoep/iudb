"""Values of ship types in the transfer ranking.

A ship counts with its build costs from the tech tree unless admins set something else on the
page "Schiffe im Ranking": own values per resource (an empty field keeps the tech tree's cost,
0 drops the resource) or "zählt nicht". The values change the ranking only, never the tech tree.
"""

from techtree.models import Cost

from .models import ShipValue, ShipValueCost

RESOURCE_FIELDS = ("resource", "resource__order", "resource__name", "resource__key")


def tech_costs(ship_ids) -> dict[int, dict[int, dict]]:
    """Ship id -> resource id -> cost (resource fields and amount) from the tech tree."""
    costs: dict[int, dict[int, dict]] = {}
    for cost in Cost.objects.filter(item__in=ship_ids, amount__gt=0).values("item", "amount", *RESOURCE_FIELDS):
        costs.setdefault(cost["item"], {})[cost["resource"]] = cost
    return costs


def apply_value(tech: dict[int, dict], value: ShipValue | None, overrides: list[dict]) -> dict[int, dict]:
    """The costs the ranking counts for one ship, from its tech tree costs and its setting."""
    if value is None or value.mode == ShipValue.Mode.STANDARD:
        return dict(tech)
    if value.mode == ShipValue.Mode.EXCLUDED:
        return {}
    costs = dict(tech)
    for override in overrides:
        if override["amount"]:
            costs[override["resource"]] = override
        else:
            costs.pop(override["resource"], None)
    return costs


def ranking_costs(ship_ids) -> dict[int, list[dict]]:
    """Ship id -> the costs (resource fields and amount) one ship counts with in the ranking."""
    ship_ids = set(ship_ids)
    tech = tech_costs(ship_ids)
    values = {value.ship_id: value for value in ShipValue.objects.filter(ship__in=ship_ids)}
    overrides: dict[int, list[dict]] = {}
    for override in (
        ShipValueCost.objects.filter(value__ship__in=ship_ids, value__mode=ShipValue.Mode.CUSTOM)
        .values("value__ship", "amount", *RESOURCE_FIELDS)
        .order_by()
    ):
        overrides.setdefault(override["value__ship"], []).append(override)
    result = {}
    for ship_id in ship_ids:
        costs = apply_value(tech.get(ship_id, {}), values.get(ship_id), overrides.get(ship_id, []))
        result[ship_id] = sorted(costs.values(), key=lambda cost: (cost["resource__order"], cost["resource__name"]))
    return result
