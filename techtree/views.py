from datetime import timedelta
from itertools import groupby
from operator import attrgetter

from django.contrib.auth import get_user_model
from django.core.paginator import Paginator
from django.db.models import Max, Prefetch, Q
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from accounts.permissions import economy_required, submit_required

from .costs import apply_factor, duration_hours, government_factors, government_known, member_government
from .graph import ancestors, buildable_ids, graph_json, plan_for
from .models import (
    Cost,
    CostFactor,
    Government,
    MemberGovernment,
    MemberPlanet,
    OwnedTech,
    Requirement,
    TechItem,
    TechItemRevision,
)
from .ship_queue import ship_queue

KIND_ORDER = {value: index for index, value in enumerate(TechItem.Kind.values)}


NO_EVO = "ohne"


def evo_of(item):
    """The item's EVO from ``attributes``, or None (buildings usually have none)."""
    return (item.attributes or {}).get("evo")


def evo_choices() -> list:
    """All EVO values present in the tech tree, sorted.

    Filtered in Python instead of a JSONField lookup so all three databases behave alike.
    """
    values = {(attributes or {}).get("evo") for attributes in TechItem.objects.values_list("attributes", flat=True)}
    return sorted(v for v in values if isinstance(v, (int, float)))


def filter_evo(items, evo: str):
    """Keep items of one EVO (``evo`` as in the GET parameter); ``NO_EVO`` keeps those without one."""
    if not evo:
        return items
    if evo == NO_EVO:
        return [item for item in items if evo_of(item) is None]
    return [item for item in items if str(evo_of(item)) == evo]


def owned_ids(user) -> set[int]:
    return set(OwnedTech.objects.filter(user=user).values_list("item_id", flat=True))


def group_items(items, owned: set[int]) -> list[dict]:
    """Group items by kind, then category, with owned counts for the progress bars."""
    labels = dict(TechItem.Kind.choices)
    groups = []
    for kind, kind_items in groupby(items, key=attrgetter("kind")):
        categories = []
        for category, category_items in groupby(kind_items, key=attrgetter("category")):
            category_items = list(category_items)
            owned_count = sum(item.pk in owned for item in category_items)
            categories.append(
                {
                    "name": category or "Ohne Kategorie",
                    "items": category_items,
                    "owned": owned_count,
                    "percent": round(100 * owned_count / len(category_items)),
                }
            )
        groups.append(
            {
                "kind": kind,
                "label": labels.get(kind, kind),
                "categories": categories,
                "count": sum(len(c["items"]) for c in categories),
                "owned": sum(c["owned"] for c in categories),
            }
        )
    groups.sort(key=lambda group: KIND_ORDER.get(group["kind"], 99))
    return groups


def tech_list(request):
    items = TechItem.objects.all()
    kind = request.GET.get("kind")
    if kind in TechItem.Kind.values:
        items = items.filter(kind=kind)
    category = request.GET.get("category")
    if category:
        items = items.filter(category=category)
    query = request.GET.get("q", "").strip()
    if query:
        items = items.filter(Q(name__icontains=query) | Q(description__icontains=query))
    owned = owned_ids(request.user)
    status = request.GET.get("status")
    if status == "vorhanden":
        items = items.filter(pk__in=owned)
    elif status == "fehlt":
        items = items.exclude(pk__in=owned)
    buildable = buildable_ids(owned)
    if status == "baubar":
        items = items.filter(pk__in=buildable)
    items = items.order_by("kind", "category", "name").prefetch_related(
        Prefetch("costs", queryset=Cost.objects.select_related("resource"))
    )
    items = filter_evo(items, request.GET.get("evo", ""))
    categories = (
        TechItem.objects.exclude(category="").order_by("category").values_list("category", flat=True).distinct()
    )
    known = TechItem.objects.filter(is_placeholder=False).count()
    return render(
        request,
        "techtree/tech_list.html",
        {
            "groups": group_items(items, owned),
            "kinds": TechItem.Kind.choices,
            "categories": categories,
            "evos": evo_choices(),
            "no_evo": NO_EVO,
            "owned": owned,
            "buildable": buildable,
            "known_count": known,
            "owned_count": len(owned),
            "owned_percent": round(100 * len(owned) / known) if known else 0,
            "placeholder_count": TechItem.objects.filter(is_placeholder=True).count(),
        },
    )


def tech_detail(request, slug):
    item = get_object_or_404(TechItem, slug=slug)
    requirements = (
        Requirement.objects.filter(item=item)
        .select_related("requires")
        .prefetch_related("alternatives")
        .order_by("requires__name")
    )
    unlocks = Requirement.objects.filter(requires=item).select_related("item").order_by("item__name")
    # the same edge may be reported by two pages -> show it once
    alternatives = {}  # requires_id -> alternatives named by any page
    for r in requirements:
        alternatives.setdefault(r.requires_id, {}).update((a.pk, a) for a in r.alternatives.all())
    requirements = list({r.requires_id: r for r in requirements}.values())
    for r in requirements:
        r.alternative_list = sorted(alternatives[r.requires_id].values(), key=lambda a: a.name)
    unlocks = list({r.item_id: r for r in unlocks}.values())
    owned = owned_ids(request.user)
    buildable = buildable_ids(owned)
    costs = list(item.costs.select_related("resource"))
    return render(
        request,
        "techtree/tech_detail.html",
        {
            "item": item,
            "costs": costs,
            "personal": personal_costs(item, costs, request.user),
            "requirements": requirements,
            "unlocks": unlocks,
            "ancestor_count": len(ancestors(item)),
            "revisions": item.revisions.select_related("paste__submitted_by")[:20],
            "is_owned": item.pk in owned,
            "is_buildable": item.pk in buildable,
            "owned": owned,
            "buildable": buildable,
            "missing_count": sum(
                r.requires_id not in owned and not any(a.pk in owned for a in r.alternative_list) for r in requirements
            ),
            "shipyards": shipyard_items(item),
        },
    )


def shipyard_items(item) -> list:
    """Shipyards that can build the ship: stored items by game id, else a name from the id."""
    game_ids = [gid for gid in item.attributes.get("shipyards") or [] if isinstance(gid, str)]
    known = {i.game_id: i for i in TechItem.objects.filter(game_id__in=game_ids, kind=TechItem.Kind.BUILDING)}
    return [known.get(gid) or {"name": gid.replace("_", " ")} for gid in game_ids]


def personal_costs(item, costs, user) -> dict | None:
    """The member's own costs and build time for ``item``, if their government changes them."""
    government = member_government(user)
    if government is None:
        return None
    factor = government_factors(government.key, [item.pk]).get(item.pk)
    if factor is None:
        return None
    hours = duration_hours(item.duration)
    return {
        "government": government,
        "costs": [(cost.resource.name, apply_factor(cost.amount, factor.cost)) for cost in costs],
        "hours": hours * factor.time if hours else None,
        "cost_percent": round((factor.cost - 1) * 100),
        "time_percent": round((factor.time - 1) * 100),
    }


@submit_required
@require_POST
def toggle_owned(request, slug):
    item = get_object_or_404(TechItem, slug=slug)
    owned, created = OwnedTech.objects.get_or_create(user=request.user, item=item)
    if not created:
        owned.delete()
    return render(request, "techtree/_owned_button.html", {"item": item, "is_owned": created})


def tech_graph(request):
    focus = None
    if request.GET.get("focus"):
        focus = get_object_or_404(TechItem, slug=request.GET["focus"])
    return render(
        request,
        "techtree/tech_graph.html",
        {"focus": focus, "evos": evo_choices(), "no_evo": NO_EVO, "evo": request.GET.get("evo", "")},
    )


def tech_graph_json(request):
    focus = None
    if request.GET.get("focus"):
        focus = get_object_or_404(TechItem, slug=request.GET["focus"])
    return JsonResponse(graph_json(focus, owned_ids(request.user)))


def _rate_param(value: str) -> float | None:
    """FP per hour from the planner form; accepts "1.234,5" and "1234.5"."""
    text = (value or "").strip().replace(" ", "")
    if "," in text:
        text = text.replace(".", "").replace(",", ".")
    try:
        rate = float(text)
    except ValueError:
        return None
    return rate if rate > 0 else None


def research_duration(total_fp, rate):
    """(hours, finish time) for ``total_fp`` research points at ``rate`` FP per hour."""
    if not total_fp or not rate:
        return None
    hours = total_fp / rate
    return {"hours": hours, "finish": timezone.now() + timedelta(hours=hours)}


def planner(request):
    targets = TechItem.objects.filter(is_placeholder=False).order_by("kind", "category", "name")
    target = None
    plan = None
    slug = request.GET.get("ziel")
    if slug:
        target = get_object_or_404(TechItem, slug=slug)
        owned = owned_ids(request.user)
        if request.GET.get("alles"):
            owned = set()
        government = member_government(request.user)
        factors = government_factors(government.key) if government and not request.GET.get("neutral") else {}
        plan = plan_for(target, owned, factors)
    rate_known = None
    if request.user.is_authenticated:
        from economy.models import PlanetStatus  # optional source; only read here

        rate_known = PlanetStatus.research_rate(request.user)
    rate = _rate_param(request.GET.get("fph", "")) or rate_known
    government = member_government(request.user)
    context = {
        "target_groups": group_items(targets, set()),
        "target": target,
        "plan": plan,
        "rate": rate,
        "rate_known": rate_known,
        "government": government,
        "government_known": government_known(government.key) if government else False,
        "duration": research_duration(plan.total_fp, rate) if plan else None,
    }
    return render(request, "techtree/planner.html", context)


def governments(request):
    """Governments of the game with their effects, and which members have chosen which."""
    members: dict[str, list] = {}
    marks = MemberGovernment.objects.filter(user__is_active=True).select_related("user", "government")
    seen = set()
    for mark in marks:
        members.setdefault(mark.government.key, []).append((mark.user, mark.observed_at, "Herrscherinfo"))
        seen.add(mark.user_id)
    # members known only from their building JSON (newest row per member)
    newest = {}
    for row in CostFactor.objects.filter(user__is_active=True).exclude(government="").select_related("user"):
        if row.user_id not in seen and (row.user_id not in newest or row.observed_at > newest[row.user_id].observed_at):
            newest[row.user_id] = row
    for row in newest.values():
        members.setdefault(row.government, []).append((row.user, row.observed_at, "Gebäude-JSON"))
    catalogue = list(Government.objects.all())
    known = {g.key for g in catalogue}
    rows = [
        {"government": g, "members": sorted(members.get(g.key, []), key=lambda m: m[0].username.lower())}
        for g in catalogue
    ]
    rows += [
        {"government": None, "key": key, "members": sorted(entries, key=lambda m: m[0].username.lower())}
        for key, entries in sorted(members.items())
        if key not in known
    ]
    learned = {
        key: sorted(government_factors(key).values(), key=lambda f: f.item.name.lower())
        for key in {r["government"].key if r["government"] else r["key"] for r in rows}
    }
    for row in rows:
        row["factors"] = learned[row["government"].key if row["government"] else row["key"]]
    return render(request, "techtree/governments.html", {"rows": rows, "mine": member_government(request.user)})


def member_buildings(request):
    """Buildings of the active members: count on all planets (from the building JSON) or a tick
    when only "owned" is known (text copies, manual marks)."""
    marks = (
        OwnedTech.objects.filter(item__kind=TechItem.Kind.BUILDING, user__is_active=True)
        .select_related("item")
        .order_by()
    )
    members = list(
        get_user_model()
        .objects.filter(pk__in=marks.values("user_id"))
        .annotate(counted=Max("owned_tech__counted_at"))
        .order_by("username")
    )
    cells: dict[int, dict[int, OwnedTech]] = {}
    items: dict[int, TechItem] = {}
    for mark in marks:
        cells.setdefault(mark.item_id, {})[mark.user_id] = mark
        items[mark.item_id] = mark.item
    ordered = sorted(items.values(), key=lambda item: (item.category or "~", item.name.lower()))
    rows = [(item, [cells[item.pk].get(member.pk) for member in members]) for item in ordered]
    planets = (
        MemberPlanet.objects.filter(user__is_active=True, buildings_seen_at__isnull=False)
        .select_related("user")
        .prefetch_related("buildings__item")
    )
    context = {"members": members, "rows": rows, "planets": planets}
    return render(request, "techtree/member_buildings.html", context)


def queue_state(planet: MemberPlanet, now) -> dict:
    """The build queue of a planet at ``now``: running, waiting and finished entries, free slots,
    when the queue ends, and the open ship orders (they take no building slots)."""
    entries = list(planet.constructions.all())
    running = [c for c in entries if (c.started_at is None or c.started_at <= now) and (c.completes_at or now) > now]
    waiting = [c for c in entries if c.started_at is not None and c.started_at > now]
    finished = [c for c in entries if c.completes_at is not None and c.completes_at <= now]
    free = None if planet.slots is None else max(planet.slots - len(running) - len(waiting), 0)
    ends = [c.completes_at for c in running + waiting if c.completes_at]
    return {
        "planet": planet,
        "running": running,
        "waiting": waiting,
        "finished": finished,
        "free": free,
        "queue_ends_at": max(ends) if ends else None,
        "ships": ship_queue(planet.queue_ships, now),
    }


@economy_required
def member_constructions(request):
    """ "Bauschleifen": what the members build on their planets and when slots free up, from the
    construction status of the game API (sent by the userscript with the home world overview)."""
    now = timezone.now()
    planets = (
        MemberPlanet.objects.filter(user__is_active=True, queue_seen_at__isnull=False)
        .select_related("user")
        .prefetch_related("constructions__item")
    )
    rows = [queue_state(planet, now) for planet in planets]
    return render(request, "techtree/member_constructions.html", {"rows": rows, "now": now})


CHANGE_LABELS = {
    "kind": "Art",
    "category": "Kategorie",
    "fp": "FP",
    "duration": "Dauer",
    "costs": "Kosten",
    "requires": "Voraussetzungen",
    "enables": "ermöglicht",
}


def _value_text(value) -> str:
    if value is None or value == "" or value == [] or value == {}:
        return "–"
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    if isinstance(value, int) and not isinstance(value, bool):
        return f"{value:,}".replace(",", ".")
    return str(value)


def describe_changes(changes: dict) -> list[str]:
    """Readable German lines for a revision's ``changes`` ({key: {vorher, nachher}})."""
    lines = []
    for key, change in changes.items():
        if not isinstance(change, dict):
            continue
        label = CHANGE_LABELS.get(key) or key.removeprefix("attr_").replace("_", " ")
        before, after = change.get("vorher"), change.get("nachher")
        if isinstance(before, dict) or isinstance(after, dict):
            before, after = before or {}, after or {}
            for name in sorted(set(before) | set(after)):
                if before.get(name) != after.get(name):
                    lines.append(f"{label} {name}: {_value_text(before.get(name))} → {_value_text(after.get(name))}")
        elif isinstance(before, list) or isinstance(after, list):
            added = sorted(set(after or []) - set(before or []))
            removed = sorted(set(before or []) - set(after or []))
            if added:
                lines.append(f"{label} neu: {', '.join(added)}")
            if removed:
                lines.append(f"{label} entfallen: {', '.join(removed)}")
        else:
            lines.append(f"{label}: {_value_text(before)} → {_value_text(after)}")
    return lines


def tech_changes(request):
    """Tech tree changes grouped by the pasted text that caused them, newest first.

    Pastes that only created items are hidden unless ``neu=1``. Decided in Python, not with a
    JSONField lookup, so all three databases behave alike.
    """
    show_new = request.GET.get("neu") == "1"
    latest: dict[int, object] = {}
    with_changes: set[int] = set()
    for paste_id, created_at, changes in TechItemRevision.objects.values_list("paste_id", "created_at", "changes"):
        if latest.get(paste_id) is None or created_at > latest[paste_id]:
            latest[paste_id] = created_at
        if not (changes or {}).get("neu"):
            with_changes.add(paste_id)
    paste_ids = [pk for pk in latest if show_new or pk in with_changes]
    paste_ids.sort(key=lambda pk: (latest[pk], pk), reverse=True)
    page = Paginator(paste_ids, 20).get_page(request.GET.get("page"))

    by_paste: dict[int, list] = {}
    revisions = (
        TechItemRevision.objects.filter(paste_id__in=list(page))
        .select_related("item", "paste__submitted_by")
        .order_by("item__kind", "item__name")
    )
    for revision in revisions:
        by_paste.setdefault(revision.paste_id, []).append(revision)
    groups = []
    for paste_id in page:
        entries = by_paste[paste_id]
        groups.append(
            {
                "paste": entries[0].paste,
                "when": latest[paste_id],
                "new": [r.item for r in entries if r.changes.get("neu")],
                "changed": [(r.item, describe_changes(r.changes)) for r in entries if not r.changes.get("neu")],
            }
        )
    return render(request, "techtree/tech_changes.html", {"groups": groups, "page": page, "show_new": show_new})
