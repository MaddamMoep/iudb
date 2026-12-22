"""Ship details from the shipyard ("Werft", one ship opened), the text twin of ``api_shipyard``."""

import pytest
from django.urls import reverse

from ingest.parsers.api_json import ApiShipyardParser
from ingest.parsers.base import detect
from ingest.parsers.ship_info import ShipInfoParser, entries, game_key, split_value
from ingest.services import process, submit
from techtree.models import Requirement, TechItem, TechItemRevision
from tests.helpers import fixture_text

pytestmark = pytest.mark.django_db

SCOUT = "shipyard_ship_2026-12-13.txt"
KIS = "shipyard_ship_2026-12-18.txt"  # label and value on separate lines
PANEL = "shipyard_ship_panel_2026-12-22.txt"  # only the opened panel of the Lurch
SHIPYARD_JSON = "api_shipyard_2026-12-16.json"
SHIPYARD_JSON_YARD = "api_shipyard_2026-12-18.json"  # KIS-01 researched, one shipyard busy


def _json_ship(name, fixture=SHIPYARD_JSON):
    records = ApiShipyardParser().parse(fixture_text(fixture)).records
    return next(r for r in records if r.data["name"] == name).data


def _json_scout():
    return _json_ship("Scout")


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


def test_entries_on_one_or_two_lines():
    lines = ["Eisen", "30.000", "Stahl250", "Ladekapazitaet klasse 1", "10.000", "Waffenklasse", "keine", "Transport"]
    assert entries(lines) == [
        ("Eisen", 30000),
        ("Stahl", 250),
        ("Ladekapazitaet klasse 1", 10000),
        ("Waffenklasse", "keine"),
        ("Transport", None),
    ]


def test_game_key():
    assert game_key("Kleine orbitale Werft") == "kleine_orbitale_werft"
    assert game_key("Effektivität") == "effektivitaet"
    assert game_key("Lurch (Systemtransporter Klasse 2)") == "lurch_systemtransporter_klasse_2"


def test_ship_page_is_recognized_instead_of_planet_status():
    """The page frame contains "PLANETENSTATUS"; the ship parser must win."""
    assert detect(fixture_text(SCOUT)).key == "ship_info"


def test_ship_page_gives_the_same_ship_as_the_json():
    """Text copy and shipyard JSON of the Scout fill the same attributes with the same values."""
    record, _orders = ShipInfoParser().parse(fixture_text(SCOUT)).records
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


def test_ship_page_with_values_on_separate_lines():
    """The shipyard copy of 2026-12-18 (build queue above, KIS-01 opened) gives the JSON's values."""
    assert detect(fixture_text(KIS)).key == "ship_info"
    record, _orders = ShipInfoParser().parse(fixture_text(KIS)).records
    text, json = record.data, _json_ship("KIS-01 (Systemkolonieschiff)", SHIPYARD_JSON_YARD)
    assert record.warnings == []
    assert text["name"] == "KIS-01 (Systemkolonieschiff)"
    assert text["description"].startswith("Bereits die alten Hasen")
    assert text["duration"] == json["duration"] == "48 Std."
    assert text["costs"] == {
        "Eisen": 30000,
        "Stahl": 15000,
        "Chemie": 15000,
        "Eis": 1000,
        "Wasser": 1000,
        "Energie": 25000,
        "Credits": 5000,
    }
    assert text["attributes"]["crew"] == json["attributes"]["crew"] == 50
    assert text["attributes"]["ship_tables"] == json["attributes"]["ship_tables"]
    assert text["attributes"]["actions"] == json["attributes"]["actions"]


def test_ship_panel_copied_alone():
    """Only the opened panel copied: no back link, the text starts with the ship name."""
    assert detect(fixture_text(PANEL)).key == "ship_info"
    record = ShipInfoParser().parse(fixture_text(PANEL)).records[0]
    text, json = record.data, _json_ship("Lurch (Systemtransporter Klasse 2)", SHIPYARD_JSON_YARD)
    assert record.warnings == []
    assert text["name"] == "Lurch (Systemtransporter Klasse 2)"
    assert text["description"].startswith("Da sich Eis, Wasser und Energie")
    assert text["costs"] == {"Stahl": 1250, "Chemie": 300, "Eis": 50, "Wasser": 50, "Energie": 800, "Credits": 75}
    assert text["duration"] == json["duration"]
    assert text["attributes"]["crew"] == 15
    assert text["attributes"]["ship_tables"] == json["attributes"]["ship_tables"]
    assert text["requires"] == [{"name": "Lurch systemtransporter klasse 2", "level": None, "kind": "research"}]


def test_text_ending_with_catalogue_note_but_without_ship_data_is_not_a_ship():
    assert ShipInfoParser().recognize("Katalogwerte ohne individuelle Baukosten- und Bauzeitboni.\n") == 0.0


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


def test_text_requirement_finds_research_of_the_json(member):
    """The text names the research "Kis 01 systemkolonieschiff"; it is the JSON's research item."""
    submit(fixture_text(SHIPYARD_JSON_YARD), member)
    research = TechItem.objects.get(kind=TechItem.Kind.RESEARCH, game_id="kis_01_systemkolonieschiff")
    submit(fixture_text(KIS), member)
    ship = TechItem.objects.get(kind=TechItem.Kind.SHIP, name="KIS-01 (Systemkolonieschiff)")
    assert list(Requirement.objects.filter(item=ship).values_list("requires", flat=True)) == [research.pk]
    assert TechItem.objects.filter(kind=TechItem.Kind.RESEARCH).count() == 5
