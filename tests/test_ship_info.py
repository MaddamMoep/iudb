"""Ship details from the shipyard ("Werft", one ship opened), the text twin of ``api_shipyard``."""

import pytest
from django.urls import reverse

from ingest.parsers.api_json import ApiShipyardParser
from ingest.parsers.base import detect
from ingest.parsers.ship_info import ShipInfoParser, game_key, split_value
from ingest.services import process, submit
from techtree.models import Requirement, TechItem, TechItemRevision
from tests.helpers import fixture_text

pytestmark = pytest.mark.django_db

SCOUT = "shipyard_ship_2026-12-13.txt"
SHIPYARD_JSON = "api_shipyard_2026-12-16.json"


def _json_scout():
    records = ApiShipyardParser().parse(fixture_text(SHIPYARD_JSON)).records
    return next(r for r in records if r.data["name"] == "Scout").data


@pytest.mark.parametrize(
    "line, expected",
    [
        ("Geschwindigkeit gal1.800", ("Geschwindigkeit gal", 1800)),
        ("Verbrauch chemische elemente15", ("Verbrauch chemische elemente", 15)),
        ("Geologisches Scannen1,5", ("Geologisches Scannen", 1.5)),
        ("Waffenklassekinetisch", ("Waffenklasse", "kinetisch")),
        ("Unterhaltn / a", ("Unterhalt", "n / a")),
        ("Stationierbar", ("Stationierbar", None)),
    ],
)
def test_split_value(line, expected):
    assert split_value(line) == expected


def test_game_key():
    assert game_key("Kleine orbitale Werft") == "kleine_orbitale_werft"
    assert game_key("Effektivität") == "effektivitaet"
    assert game_key("Lurch (Systemtransporter Klasse 2)") == "lurch_systemtransporter_klasse_2"


def test_ship_page_is_recognized_instead_of_planet_status():
    """The page frame contains "PLANETENSTATUS"; the ship parser must win."""
    assert detect(fixture_text(SCOUT)).key == "ship_info"


def test_ship_page_gives_the_same_ship_as_the_json():
    """Text copy and shipyard JSON of the Scout fill the same attributes with the same values."""
    (record,) = ShipInfoParser().parse(fixture_text(SCOUT)).records
    text, json = record.data, _json_scout()
    assert record.warnings == []
    assert (text["kind"], text["name"]) == ("ship", "Scout")
    assert text["description"].startswith("Schon die alten Hasen wussten")
    assert text["duration"] == json["duration"]
    assert text["attributes"] == {key: json["attributes"][key] for key in text["attributes"]}
    assert set(json["attributes"]) - set(text["attributes"]) <= {"temporarily_disabled"}
    tables = text["attributes"]["ship_tables"]
    assert list(tables) == ["Flugdaten", "Kampfdaten", "Effektivität gegen (%)", "Spionage"]
    assert dict(tables["Flugdaten"])["Verbrauch Chemie"] == 15
    assert dict(tables["Spionage"])["Gebäudespionage"] == "0,5"
    assert text["attributes"]["shipyards"] == ["kleine_orbitale_werft", "kleine_planetare_werft"]
    assert text["requires"] == [{"name": "Scout", "level": None, "kind": "research"}]
    assert text["costs"] == {"Eisen": 100, "Stahl": 250, "Chemie": 250, "Energie": 500}


def test_ship_page_stores_ship_next_to_research_of_same_name(member, member_client):
    research = TechItem.objects.create(name="Scout", slug="scout", kind=TechItem.Kind.RESEARCH)
    submit(fixture_text(SCOUT), member)
    ship = TechItem.objects.get(kind=TechItem.Kind.SHIP, name="Scout")
    assert ship.pk != research.pk and not ship.is_placeholder
    assert {cost.resource.key: cost.amount for cost in ship.costs.all()} == {
        "eisen": 100,
        "stahl": 250,
        "chemie": 250,
        "energie": 500,
    }
    assert list(Requirement.objects.filter(item=ship).values_list("requires__name", "requires__kind")) == [
        ("Scout", "research")
    ]
    research.refresh_from_db()
    assert research.kind == TechItem.Kind.RESEARCH and not research.costs.exists()

    body = member_client.get(reverse("tech_detail", args=[ship.slug])).content.decode()
    assert "Besatzung" in body and "Gebaut in" in body and "kleine orbitale werft" in body
    assert "Kampfdaten" in body and "kinetisch" in body and "1,5" in body


def test_text_after_json_changes_nothing(member):
    """A text copy after the JSON import finds the same ship and changes none of its values."""
    submit(fixture_text(SHIPYARD_JSON), member)
    ship = TechItem.objects.get(kind=TechItem.Kind.SHIP, name="Scout")
    before = TechItemRevision.objects.filter(item=ship).count()
    submit(fixture_text(SCOUT), member)
    ship.refresh_from_db()
    assert TechItem.objects.filter(kind=TechItem.Kind.SHIP, name="Scout").count() == 1
    assert ship.game_id == "scout" and ship.description.startswith("Schon die alten Hasen")
    changes = [r.changes for r in TechItemRevision.objects.filter(item=ship).order_by("pk")[before:]]
    assert changes == [] or all(set(c) <= {"beschreibung", "description"} for c in changes), changes


def test_ship_page_again_is_unchanged(member):
    """Re-processing the page (as ``reparse`` does) keeps one item and adds no revision."""
    paste = submit(fixture_text(SCOUT), member).paste
    process(paste)
    ship = TechItem.objects.get(kind=TechItem.Kind.SHIP, name="Scout")
    assert TechItem.objects.filter(kind=TechItem.Kind.SHIP, name="Scout").count() == 1
    assert ship.revisions.count() == 1
