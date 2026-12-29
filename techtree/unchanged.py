"""Find the tech items of a text that already match the database, without a query per item.

The game's research and building lists name hundreds of items, and almost none of them change
between two texts. Processing an item replaces its costs and statements one by one (about 30
queries and a write transaction of its own). This module loads the catalogue with a handful of
queries, compares it in memory and only updates the "last seen" times, in bulk.

``unchanged_items`` is strict: whatever it does not recognise as equal goes through
``save_tech_item`` as before, which stays the only place that changes items.
"""

import copy
from collections import defaultdict

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from ingest.handlers import Outcome, unchanged_check

from .models import CostFactor, OwnedTech, Requirement, Resource, TechItem

MIN_RECORDS = 10  # below that (e.g. the page of one item) loading the catalogue costs more than it saves
FIELDS = ("name", "game_id", "kind", "category", "description", "fp", "duration", "effects", "attributes")


def is_outdated(item: TechItem, when) -> bool:
    """Whether a newer text than one from ``when`` has already described the item."""
    return not item.is_placeholder and item.last_confirmed is not None and item.last_confirmed > when


def details_outdated(item: TechItem, when) -> bool:
    """The same for costs, duration and requirements, which not every text states."""
    return not item.is_placeholder and item.details_at is not None and item.details_at > when


def has_details(data: dict) -> bool:
    """Whether a parsed page states neutral costs or requirements."""
    neutral_costs = bool(data.get("costs")) and not data.get("costs_tentative")
    return neutral_costs or data.get("requires_known", True)


def _fill_gaps(item: TechItem, data: dict) -> None:
    """Take from an older page only what no newer one has stated."""
    item.game_id = item.game_id or data.get("game_id") or ""
    item.category = item.category or data.get("category") or ""
    item.description = item.description or data.get("description") or ""
    item.fp = item.fp if item.fp is not None else data.get("fp")
    item.effects = item.effects or data.get("effects") or []
    # "free" says that there are no costs, which a newer page may have stated since
    attributes = {key: value for key, value in (data.get("attributes") or {}).items() if key != "free"}
    item.attributes = {**attributes, **item.attributes}


def apply_values(item: TechItem, data: dict, has_costs: bool, when) -> bool:
    """Set the item's own fields from a parsed page of the time ``when``, without saving.
    ``has_costs``: costs are already stored. Returns whether the page's costs are to be ignored.

    A page older than the newest known one (``reparse``) only fills gaps."""
    if is_outdated(item, when):
        _fill_gaps(item, data)
        skip_costs = details_outdated(item, when) or (bool(data.get("costs_tentative")) and has_costs)
        if not skip_costs:
            item.duration = data.get("duration") or item.duration
            _mark_observed(item, data)
        return skip_costs
    if data.get("game_id"):
        item.game_id = data["game_id"]
    item.name = data["name"].strip()[:150]  # replaces e.g. the internal placeholder name "universitaet"
    item.kind = data.get("kind") or item.kind
    item.category = data.get("category") or item.category
    item.description = data.get("description") or item.description
    item.fp = data.get("fp") if data.get("fp") is not None else item.fp
    # Observed costs (building list) never overwrite costs that are already known.
    tentative = bool(data.get("costs_tentative"))
    skip_costs = tentative and has_costs
    if not skip_costs:
        item.duration = data.get("duration") or item.duration
    item.effects = data.get("effects") or item.effects
    attributes = dict(data.get("attributes") or {})
    if attributes.get("limit_scope") == "Planet" and str(item.attributes.get("limit_scope", "")).startswith("Planet "):
        # the page says "pro Planet"; only the game API knows "Planet mit Mond"
        del attributes["limit_scope"]
    item.attributes = {**item.attributes, **attributes}
    if data.get("source") == "api":
        item.attributes["api_import"] = True  # unofficial interface, shown on the detail page
    else:
        item.attributes.pop("api_import", None)
    if not skip_costs:
        _mark_observed(item, data)
    return skip_costs


def _mark_observed(item: TechItem, data: dict) -> None:
    if not data.get("costs"):
        return
    if data.get("costs_tentative"):
        item.attributes["costs_observed"] = True
    else:
        item.attributes.pop("costs_observed", None)


def factor_values(factor: dict) -> dict:
    """Fields of a ``CostFactor`` from a parsed factor."""
    return {
        "government": (factor.get("government") or "")[:50],
        "cost": float(factor.get("cost") or 1),
        "time": float(factor.get("time") or 1),
    }


class Catalogue:
    """The stored tech tree and one member's marks, loaded at once."""

    def __init__(self, user):
        self.by_game_id = defaultdict(list)
        self.by_slug = {}
        for item in TechItem.objects.order_by("pk").prefetch_related("costs__resource"):
            self.by_slug[item.slug] = item
            if item.game_id:
                self.by_game_id[item.game_id].append(item)
        # origin -> {(item, requires): (min_level, alternatives)}
        self.statements = defaultdict(dict)
        self.stands_in = set()  # (item, alternative) of every statement
        for row in Requirement.objects.prefetch_related("alternatives"):
            alternatives = frozenset(a.pk for a in row.alternatives.all())
            self.statements[row.origin_id][(row.item_id, row.requires_id)] = (row.min_level, alternatives)
            self.stands_in.update((row.item_id, pk) for pk in alternatives)
        self.owned = {m.item_id: m for m in OwnedTech.objects.filter(user=user)} if user else {}
        self.factors = {f.item_id: f for f in CostFactor.objects.filter(user=user)} if user else {}

    def find(self, name, kind=None, game_id="") -> TechItem | None:
        """Same rules as ``TechItem.find``."""
        for item in self.by_game_id.get(game_id, ()) if game_id else ():
            if not kind or item.kind == kind:
                return item
        for slug in TechItem.slug_candidates(name, kind):
            item = self.by_slug.get(slug)
            if item is None or (kind and item.kind != kind and (not item.is_placeholder or item.game_id)):
                continue
            return item
        return None

    def reference(self, entry: dict) -> TechItem | None:
        """The item ``get_or_placeholder`` returns for an entry; None if it would write something."""
        kind, game_id = entry.get("kind"), entry.get("game_id", "")
        item = self.find(entry["name"], kind, game_id)
        if item is None or (item.is_placeholder and kind and item.kind != kind) or (game_id and not item.game_id):
            return None
        return item


def _same_values(item: TechItem, data: dict, when) -> bool:
    costs = {cost.resource.key: cost.amount for cost in item.costs.all()}
    new = copy.copy(item)
    skip_costs = apply_values(new, data, has_costs=bool(costs), when=when)
    if any(getattr(new, field) != getattr(item, field) for field in FIELDS):
        return False
    if not data.get("costs") or skip_costs:
        return True
    return costs == {Resource.key_for(name): amount for name, amount in data["costs"].items()}


def _same_statements(catalogue: Catalogue, item: TechItem, data: dict, when) -> bool:
    """Whether ``_replace_statements`` would write back what is stored."""
    if details_outdated(item, when):
        return True  # not called
    current = catalogue.statements.get(item.pk, {})
    replaced = data.get("requires_known", True)
    if not replaced and data.get("requires"):
        return False
    expected = {}
    for entry in data.get("requires", []):
        required = catalogue.reference(entry)
        if required is None:
            return False
        if required.pk == item.pk:
            continue
        key = (item.pk, required.pk)
        if "alternatives" in entry:
            found = [catalogue.reference(alternative) for alternative in entry["alternatives"]]
            if None in found:
                return False
            alternatives = {a.pk for a in found}
        else:
            alternatives = current[key][1] if key in current else ()
        level = expected[key][0] if key in expected else entry.get("level")
        expected[key] = (level, frozenset(alternatives) - {item.pk, required.pk})
    for entry in data.get("enables", []):
        enabled = catalogue.reference(entry)
        if enabled is None:
            return False
        if enabled.pk == item.pk or (enabled.pk, item.pk) in catalogue.stands_in:
            continue
        expected.setdefault((enabled.pk, item.pk), (None, frozenset()))
    return expected == current if replaced else expected.keys() <= current.keys()


def _same_mark(mark: OwnedTech | None, data: dict, when) -> bool:
    owned, count = data.get("owned"), data.get("owned_count")
    if owned is None:
        return True
    if mark is None:
        return not owned
    if not owned and mark.updated_at < when:
        return False
    return count is None or mark.count == count or (mark.counted_at is not None and mark.counted_at > when)


def _same_factor(row: CostFactor | None, data: dict, when) -> bool:
    if not data.get("cost_factor"):
        return True
    if row is None:
        return False
    return row.observed_at > when or all(getattr(row, k) == v for k, v in factor_values(data["cost_factor"]).items())


@unchanged_check("tech_item")
def unchanged_items(records, paste, confirm: bool) -> list[Outcome | None]:
    """One outcome per record, None where the record has to be processed. ``confirm`` also
    stores that the unchanged items, building counts and cost factors were seen again."""
    if len(records) < MIN_RECORDS:
        return [None] * len(records)
    user, when = paste.submitted_by, paste.submitted_at
    catalogue = Catalogue(user)
    outcomes, seen = [], []
    for record in records:
        data = record.data
        item = catalogue.find(data["name"].strip(), data.get("kind") or None, data.get("game_id", ""))
        same = (
            item is not None
            and not item.is_placeholder
            and _same_values(item, data, when)
            and _same_statements(catalogue, item, data, when)
            and (user is None or _same_mark(catalogue.owned.get(item.pk), data, when))
            and (user is None or _same_factor(catalogue.factors.get(item.pk), data, when))
        )
        outcomes.append(Outcome("unchanged", "", item.get_absolute_url()) if same else None)
        if same:
            seen.append((item, data))
    if confirm and seen:
        _confirm(catalogue, seen, user, paste)
    return outcomes


def _confirm(catalogue: Catalogue, seen: list, user, paste) -> None:
    now, when = timezone.now(), paste.submitted_at
    counted = [
        catalogue.owned[item.pk].pk
        for item, data in seen
        if data.get("owned") is not None and data.get("owned_count") is not None and item.pk in catalogue.owned
    ]
    factors = [
        catalogue.factors[item.pk].pk for item, data in seen if data.get("cost_factor") and item.pk in catalogue.factors
    ]
    with transaction.atomic():
        items = TechItem.objects.filter(pk__in=[item.pk for item, _ in seen])
        # Lock in a fixed order: two members' texts updating the same rows must not deadlock.
        list(items.select_for_update().order_by("pk").values_list("pk"))
        items.filter(Q(last_confirmed__isnull=True) | Q(last_confirmed__lte=when)).update(
            source_paste=paste, last_confirmed=when
        )
        TechItem.objects.filter(
            Q(details_at__isnull=True) | Q(details_at__lt=when),
            pk__in=[item.pk for item, data in seen if has_details(data)],
        ).update(details_at=when)
        # never back to an older text; updated_at only moves with a newer count, as in _sync_owned
        OwnedTech.objects.filter(Q(counted_at__isnull=True) | Q(counted_at__lt=when), pk__in=counted).update(
            counted_at=when, updated_at=now
        )
        CostFactor.objects.filter(pk__in=factors, observed_at__lte=when).update(observed_at=when, paste=paste)
