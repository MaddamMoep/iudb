"""Graph functions for the tech tree: requirements, unlocks, path planner."""

from __future__ import annotations

from collections import defaultdict, deque
from dataclasses import dataclass, field

from .costs import apply_factor
from .models import Cost, CostFactor, Requirement, Resource, TechItem


def _edges():
    """(item_id -> {requires_id: min_level}) for the whole tech tree, merged across origins."""
    requires: dict[int, dict[int, int | None]] = defaultdict(dict)
    for item_id, required_id, level in Requirement.objects.values_list("item_id", "requires_id", "min_level"):
        current = requires[item_id].get(required_id)
        requires[item_id][required_id] = max(filter(None, (current, level)), default=None)
    return requires


def _alternatives() -> dict[tuple[int, int], set[int]]:
    """(item_id, requires_id) -> items that fulfil that requirement instead, merged across origins."""
    alternatives: dict[tuple[int, int], set[int]] = defaultdict(set)
    rows = Requirement.alternatives.through.objects.values_list(
        "requirement__item_id", "requirement__requires_id", "techitem_id"
    )
    for item_id, required_id, alternative_id in rows:
        alternatives[(item_id, required_id)].add(alternative_id)
    return alternatives


def _fulfilled(item_id: int, required_id: int, owned_ids: set[int], alternatives) -> bool:
    return required_id in owned_ids or bool(alternatives.get((item_id, required_id), set()) & owned_ids)


def buildable_ids(owned_ids: set[int]) -> set[int]:
    """Buildings, ships and defenses whose known requirements are all owned, but which are not owned.

    Computed on the fly, never stored, so toggling marks and ``reparse`` need no follow-up.
    Research is left out ("baubar" is about building). Items without any known requirement
    and placeholders are left out because their requirements are unknown. ``min_level`` is
    ignored: owned marks carry no level. Not cascading: a buildable item does not count as owned.
    A requirement counts as owned when one of its alternatives is.
    """
    requires = _edges()
    alternatives = _alternatives()
    candidates = (
        TechItem.objects.filter(pk__in=list(requires), is_placeholder=False)
        .exclude(kind=TechItem.Kind.RESEARCH)
        .exclude(pk__in=owned_ids)
        .values_list("pk", flat=True)
    )
    return {pk for pk in candidates if all(_fulfilled(pk, r, owned_ids, alternatives) for r in requires[pk] if r != pk)}


def requirement_maps() -> tuple[dict, dict]:
    """The tech tree's requirements and their alternatives (``_edges``, ``_alternatives``), for
    callers that walk the tree with rules of their own (``planning.requirements``)."""
    return _edges(), _alternatives()


def ancestors(item: TechItem, skip: set[int] | None = None) -> set[int]:
    """All (also indirect) requirements. ``skip``: items already owned; do not search past them,
    nor past a requirement one of whose alternatives is owned."""
    requires = _edges()
    alternatives = _alternatives() if skip else {}
    skip = skip or set()
    seen: set[int] = set()
    queue = deque([item.pk])
    while queue:
        current = queue.popleft()
        for required_id in requires.get(current, {}):
            if required_id in seen or _fulfilled(current, required_id, skip, alternatives):
                continue
            seen.add(required_id)
            queue.append(required_id)
    return seen


def descendants(item: TechItem) -> set[int]:
    unlocks: dict[int, set[int]] = defaultdict(set)
    for item_id, required_id in Requirement.objects.values_list("item_id", "requires_id"):
        unlocks[required_id].add(item_id)
    seen: set[int] = set()
    queue = deque([item.pk])
    while queue:
        current = queue.popleft()
        for next_id in unlocks.get(current, ()):
            if next_id not in seen:
                seen.add(next_id)
                queue.append(next_id)
    return seen


def topological(ids: set[int]) -> tuple[list[int], bool]:
    """Sort so requirements come first. Returns (order, cycle found)."""
    requires = _edges()
    indegree = {node: 0 for node in ids}
    unlocks: dict[int, list[int]] = defaultdict(list)
    for node in ids:
        for required_id in requires.get(node, {}):
            if required_id in ids:
                indegree[node] += 1
                unlocks[required_id].append(node)
    names = dict(TechItem.objects.filter(pk__in=ids).values_list("pk", "name"))
    ready = sorted((n for n, d in indegree.items() if d == 0), key=lambda n: names.get(n, ""))
    order = []
    while ready:
        node = ready.pop(0)
        order.append(node)
        for next_id in sorted(unlocks[node], key=lambda n: names.get(n, "")):
            indegree[next_id] -= 1
            if indegree[next_id] == 0:
                ready.append(next_id)
    cycle = len(order) != len(ids)
    if cycle:  # data error in the game or while parsing: still show the rest
        order += sorted((n for n in ids if n not in order), key=lambda n: names.get(n, ""))
    return order, cycle


@dataclass
class PlanCost:
    resource: Resource
    amount: int  # with the member's factor
    base: int  # neutral


@dataclass
class Plan:
    target: TechItem
    steps: list[TechItem] = field(default_factory=list)
    total_fp: int = 0
    totals: dict[str, int] = field(default_factory=dict)  # resource name -> total with factors
    base_totals: dict[str, int] = field(default_factory=dict)  # resource name -> neutral total
    personal: bool = False  # a factor of the member changed at least one step
    unknown_cost: list[TechItem] = field(default_factory=list)
    cycle: bool = False


def plan_for(target: TechItem, owned_ids: set[int], factors: dict[int, CostFactor] | None = None) -> Plan:
    """Steps to ``target``. ``factors`` (item id -> factor) turn neutral costs into the member's own."""
    factors = factors or {}
    needed = ancestors(target, skip=owned_ids) - owned_ids
    if target.pk not in owned_ids:
        needed.add(target.pk)
    order, cycle = topological(needed)
    items = {item.pk: item for item in TechItem.objects.filter(pk__in=needed)}
    plan = Plan(target=target, cycle=cycle)
    plan.steps = [items[pk] for pk in order if pk in items]

    costs = defaultdict(list)
    for cost in Cost.objects.filter(item_id__in=needed).select_related("resource").order_by("resource__order"):
        costs[cost.item_id].append(cost)
    for step in plan.steps:
        factor = factors.get(step.pk)
        step.plan_factor = factor
        step.plan_costs = [
            PlanCost(c.resource, apply_factor(c.amount, factor.cost) if factor else c.amount, c.amount)
            for c in costs.get(step.pk, [])
        ]
        plan.total_fp += step.fp or 0
        for cost in step.plan_costs:
            name = cost.resource.name
            plan.totals[name] = plan.totals.get(name, 0) + cost.amount
            plan.base_totals[name] = plan.base_totals.get(name, 0) + cost.base
            plan.personal = plan.personal or cost.amount != cost.base
        if step.is_placeholder or (step.fp is None and not step.plan_costs):
            plan.unknown_cost.append(step)
    return plan


def graph_json(focus: TechItem | None = None, owned_ids: set[int] | None = None, limit: int = 2000) -> dict:
    """Nodes and edges for the tech tree map (techmap.js). With ``focus`` only its neighbourhood.

    ``owned_ids`` marks the items the current member already has. An edge points from the
    requirement (``source``) to the item that needs it (``target``).
    """
    owned_ids = owned_ids or set()
    buildable = buildable_ids(owned_ids)
    if focus is not None:
        ids = ancestors(focus) | descendants(focus) | {focus.pk}
        items = TechItem.objects.filter(pk__in=ids)
    else:
        items = TechItem.objects.all()[:limit]
        ids = None
    nodes = [
        {
            "id": item.pk,
            "label": item.name,
            "slug": item.slug,
            "kind": item.kind,
            "category": item.category,
            "evo": (item.attributes or {}).get("evo"),
            "fp": item.fp,
            "owned": item.pk in owned_ids,
            "buildable": item.pk in buildable,
            "placeholder": item.is_placeholder,
            "focus": focus is not None and item.pk == focus.pk,
            "url": item.get_absolute_url(),
        }
        for item in items
    ]
    node_ids = {n["id"] for n in nodes}
    edges = sorted(
        {
            (required_id, item_id)
            for item_id, required_id in Requirement.objects.values_list("item_id", "requires_id")
            if item_id in node_ids and required_id in node_ids and item_id != required_id
        }
    )
    return {
        "nodes": nodes,
        "edges": [{"source": source, "target": target} for source, target in edges],
        "truncated": ids is None and len(nodes) >= limit,
    }
