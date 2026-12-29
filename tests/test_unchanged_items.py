"""The shortcut for unchanged tech items gives the same result as processing every item."""

import json
from datetime import timedelta

import pytest
from django.db import connection, transaction
from django.test.utils import CaptureQueriesContext

from ingest import services
from ingest.models import Paste
from ingest.services import process, submit
from techtree import unchanged
from techtree.models import Cost, CostFactor, OwnedTech, Requirement, TechItem, TechItemRevision
from tests.helpers import fixture_text

RESEARCH = "api_research_2026-12-10.json"
BUILDINGS = "api_buildings_2026-12-10.json"
ALTERNATIVES = "api_buildings_alternatives_2026-12-22.json"
HOUR = timedelta(hours=1)


def _state() -> dict:
    """Everything a tech item text can change, without ids and the time of processing."""
    names = {item.pk: item.slug for item in TechItem.objects.all()}
    return {
        "items": {
            item.slug: [getattr(item, f) for f in unchanged.FIELDS] + [item.is_placeholder, item.source_paste_id]
            for item in TechItem.objects.all()
        },
        "costs": sorted((names[c.item_id], c.resource.key, c.amount) for c in Cost.objects.select_related("resource")),
        "statements": sorted(
            (
                names[r.origin_id],
                names[r.item_id],
                names[r.requires_id],
                r.min_level or 0,
                sorted(a.slug for a in r.alternatives.all()),
            )
            for r in Requirement.objects.prefetch_related("alternatives")
        ),
        "owned": sorted((names[m.item_id], m.user_id, m.count, str(m.counted_at)) for m in OwnedTech.objects.all()),
        "factors": sorted(
            (names[f.item_id], f.user_id, f.government, f.cost, f.time, f.observed_at, f.paste_id)
            for f in CostFactor.objects.all()
        ),
        "revisions": sorted((names[r.item_id], r.paste_id, str(r.changes)) for r in TechItemRevision.objects.all()),
    }


def _outcome(paste, with_check: bool, monkeypatch) -> tuple:
    """State and result after processing the paste; the database is reset afterwards."""
    with monkeypatch.context() as patch, transaction.atomic():
        if not with_check:
            patch.setattr(services, "get_unchanged_check", lambda kind: None)
        done = process(Paste.objects.get(pk=paste.pk))
        result = (done.status, done.message, done.result, _state())
        transaction.set_rollback(True)
    return result


def _building(slug="universitaet"):
    return TechItem.objects.get(slug=slug)


def _requirement():
    """A requirement a building page states about itself."""
    return Requirement.objects.filter(origin__kind="building", item__kind="building").order_by("pk").first()


def _foreign_stand_in():
    """Another page says that an item stands in for a requirement of something it unlocks."""
    unlock = Requirement.objects.filter(origin__kind="building", requires__kind="building").exclude(
        item__in=TechItem.objects.filter(is_placeholder=True)
    )[0]
    other = Requirement.objects.create(item=unlock.item, requires=TechItem.objects.first(), origin=unlock.item)
    other.alternatives.add(unlock.requires)


CHANGES = {
    "nothing": lambda: None,
    "fp": lambda: TechItem.objects.filter(kind="building").update(fp=7, duration="1 Tag", description="alt"),
    "attribute": lambda: TechItem.objects.filter(slug="universitaet").update(attributes={"points": 1}),
    "cost amount": lambda: Cost.objects.filter(pk=Cost.objects.first().pk).update(amount=1),
    "cost missing": lambda: Cost.objects.first().delete(),
    "level": lambda: Requirement.objects.filter(pk=_requirement().pk).update(min_level=9),
    "statement missing": lambda: _requirement().delete(),
    "statement added": lambda: Requirement.objects.create(
        item=_building(),
        requires=_building("hafen") if TechItem.objects.filter(slug="hafen") else _other(),
        origin=_building(),
    ),
    "alternative added": lambda: _requirement().alternatives.add(_other()),
    "stand-in from another page": _foreign_stand_in,
    "game id missing": lambda: TechItem.objects.filter(slug="universitaet").update(game_id=""),
    "placeholder": lambda: TechItem.objects.filter(slug="universitaet").update(is_placeholder=True),
    "item missing": lambda: _building().delete(),
    "renamed": lambda: TechItem.objects.filter(slug="universitaet").update(name="Uni"),
    "mark missing": lambda: OwnedTech.objects.first().delete(),
    "old mark on unbuilt items": lambda: _mark_unowned(-HOUR),
    "newer mark on unbuilt items": lambda: _mark_unowned(HOUR),
    "older count": lambda: OwnedTech.objects.update(count=1, counted_at=Paste.objects.first().submitted_at - HOUR),
    "newer count": lambda: OwnedTech.objects.update(count=99, counted_at=Paste.objects.last().submitted_at + HOUR),
    "no count": lambda: OwnedTech.objects.update(count=None, counted_at=None),
    "factor missing": lambda: CostFactor.objects.all().delete(),
    "older factor": lambda: CostFactor.objects.update(cost=3, observed_at=Paste.objects.first().submitted_at - HOUR),
    "newer factor": lambda: CostFactor.objects.update(cost=3, observed_at=Paste.objects.last().submitted_at + HOUR),
}


def _other():
    return TechItem.objects.filter(kind="building").exclude(slug="universitaet").order_by("-pk").first()


def _mark_unowned(offset):
    user = Paste.objects.first().submitted_by
    unowned = TechItem.objects.filter(is_placeholder=False).exclude(pk__in=OwnedTech.objects.values("item"))
    OwnedTech.objects.bulk_create(OwnedTech(user=user, item=item) for item in unowned[:20])
    OwnedTech.objects.update(updated_at=Paste.objects.last().submitted_at + offset)


@pytest.fixture
def imported(member):
    return [submit(fixture_text(name), member).paste for name in (RESEARCH, BUILDINGS, ALTERNATIVES)]


def _shortened(name: str) -> str:
    """The first items of a list and the university, which the changes below use."""
    data = json.loads(fixture_text(name))
    for key in ("research", "buildings"):
        if key in data:
            data[key] = [e for i, e in enumerate(data[key]) if i < 40 or e["id"] == "universitaet"]
    return json.dumps(data)


@pytest.mark.django_db
def test_same_result_as_processing_every_item(member, monkeypatch):
    """All changes on one import (importing is the slow part); each one is rolled back."""
    monkeypatch.setattr(unchanged, "MIN_RECORDS", 0)  # the third text has only six items
    texts = [submit(_shortened(name), member).paste for name in (RESEARCH, BUILDINGS, ALTERNATIVES)]
    before, different = _state(), []
    for change, apply in CHANGES.items():
        with transaction.atomic():
            apply()
            assert change == "nothing" or _state() != before  # the change hits these items
            for paste in texts:
                if _outcome(paste, True, monkeypatch) != _outcome(paste, False, monkeypatch):
                    different.append((change, paste.parser_key, paste.pk))
            transaction.set_rollback(True)
    assert different == []


@pytest.mark.django_db
def test_unchanged_text_needs_few_queries(imported):
    for paste in imported[:2]:
        process(paste)
        before = TechItem.objects.exclude(source_paste=None).order_by("-last_confirmed").first().last_confirmed
        with CaptureQueriesContext(
            connection,
        ) as queries:
            process(paste)
        assert {entry["status"] for entry in paste.result} == {"unchanged"}
        assert len(queries) < 60  # was about 30 per item
        item = TechItem.objects.filter(source_paste=paste).first()
        assert item.last_confirmed > before  # seen again


@pytest.mark.django_db
def test_a_failing_check_does_not_lose_the_text(imported, monkeypatch):
    def broken(*args):
        raise ValueError("kaputt")

    monkeypatch.setattr(services, "get_unchanged_check", lambda kind: broken)
    assert process(imported[0]).status == "ok"
