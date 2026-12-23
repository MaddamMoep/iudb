"""Required buildings another building can stand in for (game API "gebaeude_alternativen", 2026-12-22).

The fixture holds the six buildings concerned, cut from a real ``/buildings`` response.
"""

import json

import pytest
from django.urls import reverse

from ingest.parsers.api_json import ApiBuildingsParser
from ingest.services import submit
from techtree.graph import buildable_ids, plan_for
from techtree.handlers import _replace_statements, _snapshot
from techtree.models import Requirement, TechItem
from tests.helpers import fixture_text

BUILDINGS = "api_buildings_alternatives_2026-12-22.json"


def _record(game_id):
    records = ApiBuildingsParser().parse(fixture_text(BUILDINGS)).records
    return next(r for r in records if r.kind == "tech_item" and r.data["game_id"] == game_id)


def test_parser_names_alternatives():
    (steel,) = [r for r in _record("kleines_forschungslabor").data["requires"] if r["kind"] == "building"]
    assert steel["game_id"] == "kleines_stahlwerk"
    assert [a["game_id"] for a in steel["alternatives"]] == ["grosses_stahlwerk"]
    (mine,) = _record("kleines_stahlwerk").data["requires"]
    assert [a["game_id"] for a in mine["alternatives"]] == ["grosse_eisenmine"]


@pytest.fixture
def stored(member):
    assert submit(fixture_text(BUILDINGS), member).paste.status == "ok"
    return {item.game_id: item for item in TechItem.objects.filter(kind="building")}


@pytest.mark.django_db
def test_alternatives_are_stored(stored):
    lab = stored["kleines_forschungslabor"]
    requirement = Requirement.objects.get(item=lab, requires=stored["kleines_stahlwerk"], origin=lab)
    assert list(requirement.alternatives.all()) == [stored["grosses_stahlwerk"]]
    assert "kleines Stahlwerk oder grosses Stahlwerk" in _snapshot(stored["kleines_forschungslabor"])["requires"]


def test_stand_in_is_no_unlock():
    # the game lists the big steel works under "ermoeglicht" of the lab it only stands in for
    assert _record("grosses_stahlwerk").data["enables"] == []
    assert [e["game_id"] for e in _record("kleines_stahlwerk").data["enables"]] == ["kleines_forschungslabor"]
    # the big iron mine only stands in for the small one, for both steel works
    assert _record("grosse_eisenmine").data["enables"] == []


@pytest.mark.django_db
def test_page_listing_stand_in_as_unlock_adds_no_requirement(stored):
    lab, big_steel = stored["kleines_forschungslabor"], stored["grosses_stahlwerk"]
    assert not Requirement.objects.filter(item=lab, requires=big_steel).exists()
    # e.g. a text page of the big steel works that lists the lab under "Ermöglicht"
    _replace_statements(big_steel, {"requires_known": False, "enables": [{"name": lab.name, "kind": "building"}]})
    assert not Requirement.objects.filter(item=lab, requires=big_steel).exists()


@pytest.mark.django_db
def test_alternative_counts_as_owned(stored):
    lab, small_steel = stored["kleines_forschungslabor"], stored["kleines_stahlwerk"]
    big_steel, big_mine = stored["grosses_stahlwerk"], stored["grosse_eisenmine"]
    # only the big steel works: the small one is not needed for the lab
    assert lab.pk in buildable_ids({big_steel.pk})
    assert [step.game_id for step in plan_for(lab, {big_steel.pk}).steps] == ["kleines_forschungslabor"]
    # without it the small steel works is planned, and the big iron mine stands in for the small one
    steps = [step.game_id for step in plan_for(lab, {big_mine.pk}).steps]
    assert steps == ["kleines_stahlwerk", "kleines_forschungslabor"]
    assert lab.pk not in buildable_ids({big_mine.pk})
    assert small_steel.pk in buildable_ids({big_mine.pk})


@pytest.mark.django_db
def test_page_without_alternatives_keeps_them(stored):
    lab, small_steel = stored["kleines_forschungslabor"], stored["kleines_stahlwerk"]
    # a text page names the requirement without alternatives
    _replace_statements(
        lab, {"requires": [{"name": small_steel.name, "kind": "building", "game_id": "kleines_stahlwerk"}]}
    )
    requirement = Requirement.objects.get(item=lab, requires=small_steel, origin=lab)
    assert list(requirement.alternatives.all()) == [stored["grosses_stahlwerk"]]


@pytest.mark.django_db
def test_api_without_alternatives_removes_them(member, stored):
    data = json.loads(fixture_text(BUILDINGS))
    for entry in data["buildings"]:
        entry["voraussetzungen"].pop("gebaeude_alternativen", None)
    submit(json.dumps(data), member)
    assert not Requirement.alternatives.through.objects.exists()


@pytest.mark.django_db
def test_detail_page_shows_alternative(stored, member_client):
    body = member_client.get(reverse("tech_detail", args=[stored["kleines_forschungslabor"].slug])).content.decode()
    assert "kleines Stahlwerk" in body and "oder</small>" in body and "grosses Stahlwerk" in body
