"""Works out a build plan: which steps are still open, what they cost and what is missing.

The goals are taken in their order. A prerequisite is added in front of the first goal that needs
it and counts as there for the later ones; a building only on the same planet (``Requirements``).
Buildings under construction are paid for, so they cost nothing any more. Not included, because the
game's rules are not known well enough: costs that rise with the number of a building, planet
features, and production added by the plan itself.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from economy.models import PlanetStatus
from techtree.costs import apply_factor, duration_hours, factors_for
from techtree.graph import topological
from techtree.models import Cost, Resource, TechItem

from .holdings import POPULATION, Holdings, Stock, holdings, place_key, stock
from .models import BuildPlan, PlanGoal
from .requirements import Requirements, TechRules


def has_levels(item: TechItem) -> bool:
    return bool((item.attributes or {}).get("levels")) or ((item.attributes or {}).get("max_level") or 0) > 1


@dataclass
class Step:
    item: TechItem
    count: int = 1
    costs: list[tuple[str, int]] = field(default_factory=list)  # (resource name, amount)
    fp: int = 0
    hours: float = 0  # build time, one after the other
    unknown: bool = False  # neither costs nor FP known
    ready: bool = False  # all requirements are there now
    is_goal: bool = False
    level_from: int | None = None  # buildings with levels: first and last level to build
    level_to: int | None = None


@dataclass
class GoalState:
    goal: PlanGoal
    levels: bool = False
    have: int = 0
    running: int = 0
    covered: int = 0  # from earlier goals of the plan
    missing: int = 0
    place: str = ""  # where the prerequisites are counted
    steps: list[Step] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    @property
    def done(self) -> bool:
        return self.goal.done_at is not None or self.have >= self.goal.amount

    @property
    def prerequisites(self) -> list[Step]:
        return [step for step in self.steps if not step.is_goal]


@dataclass
class ResourceRow:
    key: str
    name: str
    need: int
    have: float | None
    per_hour: float | None

    @property
    def missing(self) -> int | None:
        return None if self.have is None else max(round(self.need - self.have), 0)

    @property
    def hours(self) -> float | None:
        """Until the production has made up for what is missing."""
        if not self.missing or not self.per_hour or self.per_hour <= 0:
            return None
        return self.missing / self.per_hour


@dataclass
class Evaluation:
    goals: list[GoalState] = field(default_factory=list)
    resources: list[ResourceRow] = field(default_factory=list)
    stock: Stock = field(default_factory=Stock)
    fp: int = 0
    rate: float | None = None
    build_hours: float = 0
    unknown: list[TechItem] = field(default_factory=list)
    cycle: bool = False

    @property
    def done_count(self) -> int:
        return sum(state.done for state in self.goals)

    @property
    def percent(self) -> int:
        return round(100 * self.done_count / len(self.goals)) if self.goals else 0

    @property
    def step_count(self) -> int:
        return sum(len(state.steps) for state in self.goals)

    @property
    def research_hours(self) -> float | None:
        return self.fp / self.rate if self.fp and self.rate else None

    def research_finish(self, now: datetime) -> datetime | None:
        """None as well when it lies beyond what a date can hold."""
        try:
            return now + timedelta(hours=self.research_hours) if self.research_hours else None
        except OverflowError:
            return None


class _Prices:
    """Costs and build time with the member's factors; for each level its own costs."""

    def __init__(self, item_ids: set[int], factors: dict):
        self.factors = factors
        self.base: dict[int, dict[str, int]] = defaultdict(dict)
        for cost in Cost.objects.filter(item_id__in=item_ids).select_related("resource"):
            self.base[cost.item_id][cost.resource.key] = cost.amount

    def _level(self, item: TechItem, level: int) -> dict[str, int] | None:
        """The costs in the level table, None without a usable row."""
        for row in (item.attributes or {}).get("levels") or []:
            if row.get("Stufe") == level:
                costs = {
                    Resource.key_for(column): amount
                    for column, amount in row.items()
                    if column.strip().lower() in Resource.ALIASES and isinstance(amount, int) and amount > 0
                }
                return costs or None
        return None

    def add(self, step: Step, first: int | None, totals: Counter, names: dict[str, str]) -> None:
        """Fill in the costs of ``step``. ``first``: the first level to build, None without levels."""
        item, factor = step.item, self.factors.get(step.item.pk)
        costs: Counter = Counter()
        base = self.base.get(item.pk, {})
        workers = (item.attributes or {}).get("workers")
        if first is None:
            units = [(base, step.count)]
        else:
            step.level_from, step.level_to = first, first + step.count - 1
            rows = [(level, self._level(item, level)) for level in range(first, first + step.count)]
            # the plain costs are those of level 1; for a higher level without a row they are unknown
            units = [(row if row is not None else base if level == 1 else {}, 1) for level, row in rows]
            step.unknown = any(row is None and level > 1 for level, row in rows)
        for unit, count in units:
            for key, amount in unit.items():
                if key != POPULATION:
                    costs[key] += (apply_factor(amount, factor.cost) if factor else amount) * count
        if isinstance(workers, int) and workers > 0:
            costs[POPULATION] += workers * step.count
        if item.kind == TechItem.Kind.RESEARCH:
            step.fp = item.fp or 0
        else:
            hours = duration_hours(item.duration) or 0
            step.hours = hours * (factor.time if factor else 1) * step.count
        free = (item.attributes or {}).get("free")
        if item.is_placeholder or (item.fp is None and not costs and not free):
            step.unknown = True
        totals.update(costs)
        order = {key: index for index, key in enumerate(names)}
        step.costs = [(names.get(k, k), costs[k]) for k in sorted(costs, key=lambda k: order.get(k, 999)) if costs[k]]


def _count_goal(state: GoalState, have: Holdings, planned: dict[str, Counter]) -> None:
    """Fill in what is there, under construction and planned before, and what is still missing."""
    goal, item = state.goal, state.goal.item
    pk, place = item.pk, place_key(goal.planet)
    state.place = place
    owned = int(pk in have.owned)
    if item.kind == TechItem.Kind.RESEARCH:
        state.have, state.covered = owned, int(any(c[pk] for c in planned.values()))
    elif item.kind == TechItem.Kind.SHIP:
        spots = [place] if place else list(have.ships_at)
        state.have = sum(have.ships_at.get(spot, {}).get(pk, 0) for spot in spots)
        state.covered = planned[place][pk] if place else sum(c[pk] for c in planned.values())
    elif place:
        state.have = have.at.get(place, Counter())[pk]
        state.running = have.running.get(place, Counter())[pk]
        state.covered = planned[place][pk]
    elif state.levels and have.at:
        # "Stufe 5" without a planet: the planet that is furthest
        places = set(have.at) | set(have.running) | set(planned)
        best = max(
            sorted(places),
            key=lambda p: (
                have.at.get(p, Counter())[pk] + have.running.get(p, Counter())[pk] + planned.get(p, Counter())[pk]
            ),
        )
        state.place = best
        state.have = have.at.get(best, Counter())[pk]
        state.running = have.running.get(best, Counter())[pk]
        state.covered = planned.get(best, Counter())[pk]
    else:
        state.have = have.counts[pk] or owned
        state.running = have.running_total()[pk]
        state.covered = sum(c[pk] for c in planned.values())
    state.missing = max(goal.amount - state.have - state.running - state.covered, 0)


def _notes(state: GoalState, have: Holdings, from_scratch: bool) -> None:
    goal, item = state.goal, state.goal.item
    attributes = item.attributes or {}
    limit = attributes.get("limit")
    if (
        limit
        and goal.amount > limit
        and not state.levels
        and (goal.planet or attributes.get("limit_scope") == "Spieler")
    ):
        state.notes.append(f"Das Spiel erlaubt höchstens {limit} pro {attributes.get('limit_scope') or 'Planet'}.")
    if from_scratch or state.done or item.kind not in (TechItem.Kind.BUILDING, TechItem.Kind.DEFENSE):
        return
    place = place_key(goal.planet)
    if place and place not in have.at and (have.at or item.pk in have.owned):
        state.notes.append("Bestand auf diesem Planeten unbekannt, mit 0 gerechnet.")
    elif not place and goal.amount > 1 and item.pk in have.owned and not have.counts[item.pk]:
        state.notes.append("Vorhanden, aber die Anzahl ist unbekannt; mit 1 gerechnet.")


def _best_place(item_id: int, there: Requirements, have: Holdings) -> str:
    """For a goal without a planet: the known planet where the fewest requirements are missing."""
    return min(sorted(have.at), key=lambda place: len(there.missing(item_id, place)), default="")


def progress(have: Holdings, goal: PlanGoal) -> GoalState:
    """How far a single goal is, without steps and costs."""
    state = GoalState(goal, levels=has_levels(goal.item))
    _count_goal(state, have, defaultdict(Counter))
    return state


def evaluate(plan: BuildPlan, now: datetime) -> Evaluation:
    goals = list(plan.goals.select_related("item"))
    if plan.from_scratch:
        return evaluate_goals(None, goals, Holdings())
    return evaluate_goals(plan.user, goals, holdings(plan.user, now))


def evaluate_goals(user, goals: list[PlanGoal], have: Holdings, rules: TechRules | None = None) -> Evaluation:
    """``user`` None: a new start, with neutral costs and without stock."""
    from_scratch = user is None
    rules = rules or TechRules()
    result = Evaluation()
    finished = {place: set(+counts) for place, counts in have.at.items()}
    for goal in goals:
        if goal.done_at:  # done by hand counts as there for the other goals as well
            finished.setdefault(place_key(goal.planet), set()).add(goal.item_id)
    by_planet = from_scratch or bool(have.at)
    now_there = Requirements(rules, finished, have.owned, by_planet)
    # what is being built needs no step any more, and later goals build on earlier ones
    then_there = Requirements(rules, finished, have.owned, by_planet)
    for place, counts in have.running.items():
        then_there.add(place, set(counts))

    planned: dict[str, Counter] = defaultdict(Counter)
    needed: list[tuple[GoalState, set[int]]] = []
    for goal in goals:
        state = GoalState(goal, levels=has_levels(goal.item))
        _count_goal(state, have, planned)
        _notes(state, have, from_scratch)
        result.goals.append(state)
        if state.done:
            state.missing = 0
        if not state.missing:
            continue
        if not state.place and goal.item.kind != TechItem.Kind.RESEARCH:
            state.place = _best_place(goal.item_id, then_there, have)
        ids = then_there.missing(goal.item_id, state.place)
        if ids and state.place and not goal.planet:
            state.notes.append(f"Voraussetzungen gerechnet für {state.place}, dort fehlt am wenigsten.")
        planned[state.place].update(ids)
        planned[state.place][goal.item_id] += state.missing
        then_there.add(state.place, ids | {goal.item_id})
        needed.append((state, ids))

    item_ids = {pk for state, ids in needed for pk in ids | {state.goal.item_id}}
    items = TechItem.objects.in_bulk(item_ids)
    order, result.cycle = topological(item_ids)
    prices = _Prices(item_ids, {} if from_scratch else factors_for(user, item_ids))
    names = dict(Resource.objects.values_list("key", "name"))
    names.setdefault(POPULATION, "Bevölkerung")
    totals: Counter = Counter()
    for state, ids in needed:
        for pk in order:
            if pk in ids:
                step = Step(items[pk])
                prices.add(step, 1 if has_levels(items[pk]) else None, totals, names)
                state.steps.append(step)
        step = Step(state.goal.item, count=state.missing, is_goal=True)
        first = state.goal.amount - state.missing + 1 if state.levels else None
        prices.add(step, first, totals, names)
        state.steps.append(step)
        for step in state.steps:
            step.ready = now_there.met(step.item.pk, state.place) and not step.item.is_placeholder
            result.fp += step.fp
            result.build_hours += step.hours
            if step.unknown and step.item not in result.unknown:
                result.unknown.append(step.item)

    if not from_scratch:
        result.stock = stock(user)
        result.rate = PlanetStatus.research_rate(user)
    known = result.stock.planets > 0
    for key, name in names.items():
        if totals[key]:
            have_now = result.stock.amounts.get(key, 0) if known else None
            result.resources.append(ResourceRow(key, name, totals[key], have_now, result.stock.per_hour.get(key)))
    return result
