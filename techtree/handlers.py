from django.db.models import Q
from django.urls import reverse
from django.utils import timezone

from ingest.handlers import Outcome, handles

from .models import (
    Construction,
    Cost,
    CostFactor,
    Government,
    MemberGovernment,
    MemberPlanet,
    OwnedTech,
    PlanetBuilding,
    Requirement,
    Resource,
    TechItem,
    TechItemRevision,
)


def _sync_owned(user, item, owned: bool | None, paste, count: int | None = None) -> None:
    """Sync the "owned" mark (and building count) of the submitting member.

    A mark is only removed if the text is newer than the mark, and a count only replaced by a
    newer one, so ``reparse`` of an old text does not undo newer progress.
    """
    if user is None or owned is None:
        return
    mark = OwnedTech.objects.filter(user=user, item=item).first()
    if owned and mark is None:
        mark = OwnedTech.objects.create(user=user, item=item)
    elif not owned and mark is not None and mark.updated_at < paste.submitted_at:
        mark.delete()
        return
    if mark is None or count is None:
        return
    if mark.counted_at is None or mark.counted_at <= paste.submitted_at:
        if (mark.count, mark.counted_at) != (count, paste.submitted_at):
            mark.count, mark.counted_at = count, paste.submitted_at
            mark.save(update_fields=["count", "counted_at", "updated_at"])


def _sync_cost_factor(user, item, factor: dict | None, paste) -> None:
    """Store the submitting member's personal cost factor; an older paste does not replace a newer one."""
    if user is None or not factor:
        return
    row = CostFactor.objects.filter(user=user, item=item).first()
    if row is not None and row.observed_at > paste.submitted_at:
        return
    values = {
        "government": (factor.get("government") or "")[:50],
        "cost": float(factor.get("cost") or 1),
        "time": float(factor.get("time") or 1),
        "observed_at": paste.submitted_at,
        "paste": paste,
    }
    if row is None:
        CostFactor.objects.create(user=user, item=item, **values)
    elif any(getattr(row, key) != value for key, value in values.items()):
        for key, value in values.items():
            setattr(row, key, value)
        row.save()


def _delete_orphan_placeholders(ids: set[int]) -> None:
    """Delete placeholders nothing refers to any more.

    Placeholders only exist because a page named them; when a corrected parse no longer
    names them (e.g. "Forschung abgeschlossen" misread as an unlock), they would linger.
    """
    for candidate in TechItem.objects.filter(pk__in=ids, is_placeholder=True):
        if (
            Requirement.objects.filter(item=candidate).exists()
            or Requirement.objects.filter(requires=candidate).exists()
            or Requirement.objects.filter(alternatives=candidate).exists()
            or OwnedTech.objects.filter(item=candidate).exists()
            or candidate.costs.exists()
        ):
            continue
        candidate.delete()


def _replace_statements(item: TechItem, data: dict) -> None:
    """Replace this page's statements (requirements and unlocks).

    The building list contains no requirements: then the known ones are kept. Only the game API
    names alternatives (an entry with an "alternatives" list); a page without them keeps those
    known for the same requirement, so text and API do not undo each other.
    """
    dropped: set[int] = set()
    known_alternatives: dict[int, list[int]] = {}  # requires_id -> alternative ids
    if data.get("requires_known", True):
        statements = Requirement.objects.filter(origin=item).prefetch_related("alternatives")
        for statement in statements:
            dropped.update((statement.item_id, statement.requires_id))
            alternatives = [alternative.pk for alternative in statement.alternatives.all()]
            dropped.update(alternatives)
            if statement.item_id == item.pk:
                known_alternatives[statement.requires_id] = alternatives
        statements.delete()
    for entry in data.get("requires", []):
        required = TechItem.get_or_placeholder(entry["name"], entry.get("kind"), entry.get("game_id", ""))
        if required.pk == item.pk:
            continue
        statement, _ = Requirement.objects.get_or_create(
            item=item, requires=required, origin=item, defaults={"min_level": entry.get("level")}
        )
        if "alternatives" in entry:
            alternatives = [
                TechItem.get_or_placeholder(alt["name"], alt.get("kind"), alt.get("game_id", "")).pk
                for alt in entry["alternatives"]
            ]
        else:
            alternatives = known_alternatives.get(required.pk, [])
        statement.alternatives.set([pk for pk in alternatives if pk not in (item.pk, required.pk)])
    for entry in data.get("enables", []):
        enabled = TechItem.get_or_placeholder(entry["name"], entry.get("kind"), entry.get("game_id", ""))
        if enabled.pk == item.pk:
            continue
        # a page lists what this item only stands in for as an unlock too: not a requirement
        if Requirement.objects.filter(item=enabled, alternatives=item).exists():
            continue
        Requirement.objects.get_or_create(item=enabled, requires=item, origin=item)
    _delete_orphan_placeholders(dropped - {item.pk})


def _snapshot(item: TechItem) -> dict:
    return {
        "kind": item.kind,
        "category": item.category,
        "fp": item.fp,
        "duration": item.duration,
        "costs": {c.resource.name: c.amount for c in item.costs.select_related("resource")},
        "requires": sorted(
            f"{r.requires.name}{f' ({r.min_level})' if r.min_level else ''}"
            + "".join(f" oder {name}" for name in sorted(a.name for a in r.alternatives.all()))
            for r in item.requirements.filter(origin=item).select_related("requires").prefetch_related("alternatives")
        ),
        "enables": sorted(r.item.name for r in Requirement.objects.filter(origin=item, requires=item)),
        # scalar values only; the level table would clutter the history
        **{
            f"attr_{key}": value
            for key, value in sorted(item.attributes.items())
            if not isinstance(value, (list, dict)) and key != "api_import"
        },
    }


def _merge_placeholder(source: TechItem, target: TechItem) -> None:
    """Move everything that refers to the placeholder ``source`` to ``target`` and delete it."""
    for statement in Requirement.objects.filter(alternatives=source):
        statement.alternatives.remove(source)
        if target.pk not in (statement.item_id, statement.requires_id):
            statement.alternatives.add(target)
    for statement in Requirement.objects.filter(Q(item=source) | Q(requires=source) | Q(origin=source)):
        ends = {
            name: target if getattr(statement, f"{name}_id") == source.pk else getattr(statement, name)
            for name in ("item", "requires", "origin")
        }
        if ends["item"].pk != ends["requires"].pk:
            moved, _ = Requirement.objects.get_or_create(**ends, defaults={"min_level": statement.min_level})
            moved.alternatives.add(
                *[a for a in statement.alternatives.all() if a.pk not in (moved.item_id, moved.requires_id)]
            )
        statement.delete()
    for mark in OwnedTech.objects.filter(item=source):
        OwnedTech.objects.get_or_create(user=mark.user, item=target)
        mark.delete()
    for row in CostFactor.objects.filter(item=source):
        if not CostFactor.objects.filter(user=row.user, item=target).exists():
            row.item = target
            row.save(update_fields=["item"])
    source.delete()


def _locate(name: str, kind: str | None, game_id: str) -> TechItem | None:
    """Find the stored item for a page.

    An API import may first create a placeholder named after the game id (only the id was
    known) while a pasted page already created the item under its display name. Once the
    display name is known, the placeholder is merged into the named item.
    """
    item = TechItem.find(name, kind, game_id)
    if game_id and item is not None and item.game_id == game_id and item.is_placeholder:
        named = TechItem.find(name, kind)
        if named is not None and named.pk != item.pk and not named.game_id:
            _merge_placeholder(item, named)
            return named
    return item


@handles("tech_item")
def save_tech_item(record, paste):
    data = record.data
    name = data["name"].strip()
    kind = data.get("kind") or None
    game_id = data.get("game_id", "")
    item = _locate(name, kind, game_id)
    created = item is None
    if created:
        item = TechItem(name=name[:150], slug=TechItem.free_slug(name, kind))
    before = {} if created or item.is_placeholder else _snapshot(item)

    if item.is_placeholder and not created and item.slug not in TechItem.slug_candidates(name, kind):
        # placeholder named after the game id or an internal name ("universitaet")
        item.slug = TechItem.free_slug(name, kind)
    if game_id:
        item.game_id = game_id
    item.name = name[:150]  # display name replaces e.g. the internal placeholder name "universitaet"
    item.kind = data.get("kind") or item.kind
    item.category = data.get("category") or item.category
    item.description = data.get("description") or item.description
    item.fp = data.get("fp") if data.get("fp") is not None else item.fp
    # Observed costs (building list) never overwrite costs that are already known.
    tentative = bool(data.get("costs_tentative"))
    skip_costs = tentative and not created and item.costs.exists()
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
    if data.get("costs") and not skip_costs:
        if tentative:
            item.attributes["costs_observed"] = True
        else:
            item.attributes.pop("costs_observed", None)
    item.is_placeholder = False
    item.source_paste = paste
    item.last_confirmed = timezone.now()
    item.save()

    if data.get("costs") and not skip_costs:
        item.costs.all().delete()
        for raw_name, amount in data["costs"].items():
            resource = Resource.for_name(raw_name)
            Cost.objects.update_or_create(item=item, resource=resource, defaults={"amount": amount})

    _sync_owned(paste.submitted_by, item, data.get("owned"), paste, data.get("owned_count"))
    _sync_cost_factor(paste.submitted_by, item, data.get("cost_factor"), paste)

    _replace_statements(item, data)

    after = _snapshot(item)
    changes = {
        key: {"vorher": before.get(key), "nachher": value}
        for key, value in after.items()
        if before and before.get(key) != value
    }
    if created or not before:
        TechItemRevision.objects.create(item=item, paste=paste, changes={"neu": True})
        return Outcome("created", "", item.get_absolute_url())
    if changes:
        TechItemRevision.objects.create(item=item, paste=paste, changes=changes)
        return Outcome("updated", "geändert: " + ", ".join(changes), item.get_absolute_url())
    return Outcome("unchanged", "", item.get_absolute_url())


@handles("research_overview")
def save_research_overview(record, paste):
    created = categorized = done = 0
    for entry in record.data["items"]:
        item = TechItem.find(entry["name"], TechItem.Kind.RESEARCH)
        if item is None:
            item = TechItem.get_or_placeholder(entry["name"], TechItem.Kind.RESEARCH)
            created += 1
        changed = []
        if entry.get("category") and not item.category:
            item.category = entry["category"][:100]
            changed.append("category")
        if entry.get("evo") is not None and "evo" not in item.attributes:
            item.attributes = {**item.attributes, "evo": entry["evo"]}
            changed.append("attributes")
        if changed:
            item.save(update_fields=changed)
            categorized += 1
        if entry.get("status") is not None:
            is_done = entry["status"] == "done"
            done += is_done
            _sync_owned(paste.submitted_by, item, is_done, paste)
    message = f"{done} als erforscht markiert"
    if created:
        message += f", {created} neu im Techtree (ohne Details)"
    if categorized:
        message += f", {categorized} ergänzt"
    return Outcome("updated" if created or categorized or done else "unchanged", message, "/techtree/")


@handles("government")
def save_government(record, paste):
    """Government catalogue (same for everyone) and the submitter's own choice."""
    data = record.data
    url = reverse("governments")
    for entry in data.get("governments") or []:
        government = Government.objects.filter(key=entry["key"]).first()
        if government is not None and government.updated_at and government.updated_at > paste.submitted_at:
            continue  # an older page must not undo newer effects (game patch)
        values = {
            "name": entry["name"][:100],
            "summary": (entry.get("summary") or "")[:200],
            "effects": entry.get("effects") or [],
            "updated_at": paste.submitted_at,
        }
        if government is None:
            Government.objects.create(key=entry["key"][:50], **values)
        elif any(getattr(government, key) != value for key, value in values.items()):
            Government.objects.filter(pk=government.pk).update(**values)

    user = paste.submitted_by
    chosen = Government.objects.filter(key=data.get("chosen")).first()
    if user is None or chosen is None:
        return Outcome("skipped", "Gewählte Staatsform nicht zuzuordnen.", url)
    mark = MemberGovernment.objects.filter(user=user).first()
    if mark is not None and mark.observed_at > paste.submitted_at:
        return Outcome("unchanged", "Neuere Angabe zur Staatsform vorhanden.", url)
    if mark is None:
        MemberGovernment.objects.create(user=user, government=chosen, observed_at=paste.submitted_at, paste=paste)
        return Outcome("created", f"Staatsform {chosen.name}", url)
    changed = mark.government_id != chosen.pk
    mark.government, mark.observed_at, mark.paste = chosen, paste.submitted_at, paste
    mark.save()
    return Outcome("updated" if changed else "unchanged", f"Staatsform {chosen.name}", url)


# --- build queues and buildings per planet (game API) ------------------------------------------


def _building(game_id: str, name: str):
    return TechItem.find(name, TechItem.Kind.BUILDING, game_id)


def _first_seen(planet, buildings, when) -> list:
    """For each queue entry the time of the report that first had it, None if unknown.

    Orders are compared with the planet's previous report by the game's order id, so a waiting
    order that has started since is not new. Without a previous report, or without ids in it,
    nothing can be said. Call it before the planet's queue is replaced."""
    previous = {c.order_id: c.first_seen_at for c in planet.constructions.all()}
    if planet.queue_seen_at is None or None in previous:
        return [None] * len(buildings)
    return [previous.get(b["order_id"], when) if b["order_id"] else None for b in buildings]


@handles("construction_status")
def save_construction_status(record, paste):
    """Name, coordinates, slots and build queue of each own planet of the member. A planet's
    queue is replaced only by a newer response, so ``reparse`` of an old one changes nothing."""
    user = paste.submitted_by
    if user is None:
        return Outcome("skipped", "Ohne Mitglied nicht zuzuordnen.")
    when = paste.submitted_at
    updated = building = 0
    for entry in record.data["planets"]:
        planet, _ = MemberPlanet.objects.get_or_create(user=user, game_id=entry["game_id"])
        if planet.queue_seen_at and planet.queue_seen_at > when:
            continue
        planet.name = entry["name"] or planet.name
        if entry["coords"]:
            planet.galaxy, planet.system, planet.position = entry["coords"]
        if entry["slots"] is not None:
            planet.slots = entry["slots"]
        first_seen = _first_seen(planet, entry["buildings"], when)
        planet.queue_seen_at, planet.queue_ships = when, entry["ships"]
        planet.save()
        planet.constructions.all().delete()
        Construction.objects.bulk_create(
            Construction(
                planet=planet,
                order_id=b["order_id"],
                item=_building(b["game_id"], b["name"]),
                game_id=b["game_id"][:100],
                name=b["name"],
                level=b["level"],
                started_at=b["started_at"],
                completes_at=b["completes_at"],
                cancellable=b["cancellable"],
                refund=b["refund"],
                first_seen_at=seen,
            )
            for b, seen in zip(entry["buildings"], first_seen, strict=True)
        )
        updated += 1
        building += len(entry["buildings"])
    if not updated:
        return Outcome("unchanged", "Neuere Bauschleifen vorhanden.", reverse("member_constructions"))
    return Outcome("updated", f"{updated} Planeten, {building} Gebäude im Bau", reverse("member_constructions"))


@handles("planet_buildings")
def save_planet_buildings(record, paste):
    """The buildings of one own planet, replaced only by a newer response. The planet is known by
    its game id; name and coordinates come with the construction status."""
    user = paste.submitted_by
    if user is None:
        return Outcome("skipped", "Ohne Mitglied nicht zuzuordnen.")
    data = record.data
    when = paste.submitted_at
    planet, _ = MemberPlanet.objects.get_or_create(user=user, game_id=data["planet_game_id"])
    if planet.buildings_seen_at and planet.buildings_seen_at > when:
        return Outcome("unchanged", "Neuere Gebäudeliste dieses Planeten vorhanden.", reverse("member_buildings"))
    planet.buildings_seen_at = when
    if data["slots"] is not None:
        planet.slots = data["slots"]
    planet.save()
    planet.buildings.all().delete()
    PlanetBuilding.objects.bulk_create(
        PlanetBuilding(
            planet=planet,
            item=_building(b["game_id"], b["name"]),
            game_id=b["game_id"][:100],
            name=b["name"],
            count=b["count"],
            active=b["active"],
            in_progress=b["in_progress"],
            level=b["level"],
        )
        for b in data["buildings"]
    )
    where = planet.name or f"Planet {planet.game_id}"
    total = sum(b["count"] for b in data["buildings"])
    return Outcome("updated", f"{where}: {total} Gebäude", reverse("member_buildings"))
