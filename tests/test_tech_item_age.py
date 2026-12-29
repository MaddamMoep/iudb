"""Older texts do not undo newer tech tree values; buildings with levels keep the costs of level 1."""

import json
from datetime import timedelta
from importlib import import_module

import pytest
from django.apps import apps
from django.core.management import call_command
from django.utils import timezone

from ingest.management.commands import reparse
from ingest.models import Paste
from ingest.parsers.api_json import ApiBuildingsParser
from ingest.parsers.building_info import BuildingInfoParser
from ingest.services import process
from techtree import unchanged
from techtree.models import Requirement, TechItem
from tests.helpers import fixture_text

BUILDINGS = "api_buildings_2026-12-10.json"


def _list(change=None, only=("universitaet",)) -> str:
    data = json.loads(fixture_text(BUILDINGS))
    data["buildings"] = [entry for entry in data["buildings"] if entry["id"] in only]
    for entry in data["buildings"]:
        if change:
            change(entry)
    return json.dumps(data)


def _patched(entry):
    """The university after a game patch."""
    entry["costDetails"]["baseCosts"]["iron"] = 77777
    entry["costDetails"]["baseBuildTimeHours"] = 99
    entry["points"] = 4321
    entry["researchRequirements"] = []
    entry["voraussetzungen"] = {}


def _submit(text, user, age_hours):
    paste = Paste.objects.create(raw_text=text, submitted_by=user)
    Paste.objects.filter(pk=paste.pk).update(submitted_at=timezone.now() - timedelta(hours=age_hours))
    return process(Paste.objects.get(pk=paste.pk))


def _values():
    item = TechItem.objects.get(slug="universitaet")
    return (
        {cost.resource.key: cost.amount for cost in item.costs.all()},
        item.duration,
        item.attributes,
        item.source_paste_id,
        item.last_confirmed,
        item.details_at,
        sorted(Requirement.objects.filter(item=item, origin=item).values_list("requires__name", flat=True)),
        item.revisions.count(),
    )


@pytest.mark.django_db
@pytest.mark.parametrize("min_records", [0, 10])  # with and without the shortcut for unchanged items
def test_reparse_of_an_older_text_changes_nothing(member, monkeypatch, min_records):
    monkeypatch.setattr(unchanged, "MIN_RECORDS", min_records)
    old = _submit(_list(), member, 48)
    before = _values()
    new = _submit(_list(_patched), member, 24)
    after = _values()
    assert after[0]["eisen"] == 77777 and after[0] != before[0]
    assert after[1] != before[1] and after[2]["points"] == 4321
    assert before[6] == ["computer"] and after[6] == []
    assert after[4] == after[5] == new.submitted_at

    process(Paste.objects.get(pk=old.pk))
    assert _values() == after
    process(Paste.objects.get(pk=new.pk))  # the newest text itself still counts, e.g. after a parser fix
    assert _values() == after


@pytest.mark.django_db
def test_an_older_text_fills_gaps(member):
    old = _submit(_list(), member, 48)
    _submit(_list(_patched), member, 24)
    item = TechItem.objects.get(slug="universitaet")
    del item.attributes["limit"]
    item.description = ""
    item.save()
    process(Paste.objects.get(pk=old.pk))
    item.refresh_from_db()
    assert item.attributes["limit"] == 1 and item.attributes["points"] == 4321
    assert item.description


@pytest.mark.django_db
def test_an_older_full_text_brings_costs_a_newer_list_did_not_state(member):
    item = TechItem.objects.create(
        name="Universität",
        slug="universitaet",
        kind="building",
        category="Forschung",
        attributes={"workers": 5},
        last_confirmed=timezone.now(),  # from a building list copied as text: no details
    )
    old = _submit(_list(), member, 48)
    item.refresh_from_db()
    assert item.costs.exists() and item.requirements.exists()
    assert item.details_at == old.submitted_at < item.last_confirmed
    assert item.attributes["workers"] == 5 and item.source_paste is None


def _next_level(entry):
    """What the game sends once level 1 is built: the base costs of level 2."""
    entry["costDetails"]["baseCosts"] = {"iron": 1600, "steel": 400}


@pytest.mark.django_db
def test_costs_of_a_storage_do_not_depend_on_the_planet(member):
    for number, change in enumerate((None, _next_level, None)):
        text = _list(change, only=("chemielager",))
        _submit(text + " " * number, member, 10 - number)
    item = TechItem.objects.get(name="Chemielager")
    assert {cost.resource.key: cost.amount for cost in item.costs.all()} == {"eisen": 800, "stahl": 200}
    assert item.duration == "3 Std."
    assert item.revisions.count() == 1  # only "neu"


def test_level_1_gives_duration_workers_and_points():
    data = json.loads(_list(_next_level, only=("chemielager",)))
    entry = data["buildings"][0]
    entry["levels"][0].update({"dauer": "18:00:00", "punkte": 866})
    entry["levels"][0]["kosten"]["bevoelkerung"] = 200
    record = ApiBuildingsParser().parse(json.dumps(data)).records[0].data
    assert record["costs"] == {"eisen": 800, "stahl": 200}
    assert record["duration"] == "18 Std."
    assert (record["attributes"]["workers"], record["attributes"]["points"]) == (200, 866)


def test_expanded_text_of_a_built_level_gives_level_1():
    text = fixture_text("building_section_2026-12-09.txt").replace("Eisen: 2.000", "Eisen: 4.000")
    text = text.replace("Stahl: 600", "Stahl: 1.200")
    assert "4.000" in text
    assert BuildingInfoParser().parse(text).records[0].data["costs"] == {"Eisen": 2000, "Stahl": 600}


@pytest.mark.django_db
def test_migration_takes_the_time_of_the_source_text(member):
    paste = _submit(_list(), member, 48)
    TechItem.objects.update(last_confirmed=timezone.now(), details_at=None)
    import_module("techtree.migrations.0011_item_dates_from_source").take_dates_from_source(apps, None)
    item = TechItem.objects.get(slug="universitaet")
    assert item.last_confirmed == item.details_at == paste.submitted_at

    Paste.objects.filter(pk=paste.pk).update(parser_key="building_info")
    TechItem.objects.update(details_at=None)
    import_module("techtree.migrations.0011_item_dates_from_source").take_dates_from_source(apps, None)
    item.refresh_from_db()
    assert item.last_confirmed == paste.submitted_at and item.details_at is None


@pytest.mark.django_db
def test_reparse_reads_all_batches_in_order(monkeypatch):
    texts = [Paste.objects.create(raw_text=f"Text {number}").pk for number in range(5)]
    seen = []
    monkeypatch.setattr(reparse, "BATCH", 2)
    monkeypatch.setattr(reparse, "process", lambda paste: seen.append(paste.pk))
    call_command("reparse", "--all")
    assert seen == texts
