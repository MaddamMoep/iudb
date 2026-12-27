"""JSON responses of the game API (unofficial), copied from the browser on 2026-12-10."""

import json
from datetime import datetime

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse

from accounts.models import AuditEvent
from ingest.models import Paste
from ingest.parsers.api_json import (
    ApiBuildingsParser,
    ApiGalaxiesParser,
    ApiRankingParser,
    ApiResearchParser,
    ApiShipyardParser,
    ApiSystemParser,
    ApiSystemsParser,
)
from ingest.parsers.base import detect
from ingest.parsers.geo_report import GeoReportParser
from ingest.services import process, submit
from scans.models import GeoScan, Planet
from techtree.models import CostFactor, OwnedTech, Requirement, TechItem
from tests.helpers import fixture_text
from universe.models import Alliance, Galaxy, Occupation, Player, PlayerScore, SolarSystem

RESEARCH = "api_research_2026-12-10.json"
BUILDINGS = "api_buildings_2026-12-10.json"
RANKING = "api_ranking_2026-12-10.json"
GALAXIES = "api_galaxies_2026-12-10.json"
SYSTEMS = "api_systems_2026-12-10.json"
SYSTEM = "api_system_2026-12-10.json"
STARGATE = "api_system_stargate_2026-12-21.json"
SYSTEM_TYPES = "api_system_types_2026-12-14.json"
SYSTEM_ION_STORM = "api_system_ion_storm_2026-12-16.json"
SYSTEM_ANOMALY = "api_system_anomaly_2026-12-16.json"
SHIPYARD = "api_shipyard_2026-12-16.json"
SHIPYARD_YARD = "api_shipyard_2026-12-18.json"


@pytest.mark.parametrize(
    ("name", "key"),
    [
        (RESEARCH, "api_research"),
        (BUILDINGS, "api_buildings"),
        (RANKING, "api_ranking"),
        (GALAXIES, "api_galaxies"),
        (SYSTEMS, "api_systems"),
        (SYSTEM, "api_system"),
        (STARGATE, "api_system"),
        (SHIPYARD, "api_shipyard"),
        (SHIPYARD_YARD, "api_shipyard"),
    ],
)
def test_detects_api_json(name, key):
    assert detect(fixture_text(name)).key == key


@pytest.mark.parametrize("text", ["{kein json", '{"foo": 1}', "[1, 2]", "Rangliste\nRang\tSpieler"])
def test_api_parsers_ignore_other_texts(text):
    parsers = (ApiResearchParser(), ApiBuildingsParser(), ApiRankingParser())
    parsers += (ApiGalaxiesParser(), ApiSystemsParser(), ApiSystemParser(), ApiShipyardParser())
    for parser in parsers:
        assert parser.recognize(text) == 0.0


def test_research_json_parse():
    result = ApiResearchParser().parse(fixture_text(RESEARCH))
    assert len(result.records) == 259
    assert "Inoffizieller API-Import" in result.warnings[0]
    by_name = {r.data["name"]: r.data for r in result.records}
    kis = by_name["KIS-01 (Systemkolonieschiff)"]
    assert kis["game_id"] == "kis_01_systemkolonieschiff"
    assert kis["category"] == "Prototypen"
    assert kis["fp"] == 40000
    assert kis["costs"]["chemische elemente"] == 22500
    assert kis["requires"] == [
        {"name": "Eistransport", "level": None, "kind": "research", "game_id": "eistransport"},
        {
            "name": "Kolonie auf felsigen Planeten",
            "level": None,
            "kind": "research",
            "game_id": "kolonie_felsige_planeten",
        },
    ]
    assert {"name": "kis 01 systemkolonieschiff", "level": None, "kind": "ship", "game_id": kis["game_id"]} in kis[
        "enables"
    ]
    porn = by_name["Wo finde ich die besten Pornoseiten?"]
    assert porn["effects"] == ["bevoelkerungswachstum prozent: -5"]
    assert {"name": "universitaet", "level": None, "kind": "building", "game_id": "universitaet"} in porn["requires"]
    astro = by_name["Astronomie"]
    assert {"name": "Sternwarte", "level": None, "kind": "building", "game_id": "sternwarte"} in astro["enables"]
    # player status only as the submitter's mark; other players' data is dropped
    assert sum(r.data["owned"] for r in result.records) == 24
    assert all("first_researched" not in r.data["attributes"] for r in result.records)


def test_buildings_json_parse():
    result = ApiBuildingsParser().parse(fixture_text(BUILDINGS))
    assert len(result.records) == 144
    by_name = {r.data["name"]: r.data for r in result.records}
    mine = by_name["kleine Eisenmine"]
    assert mine["costs"] == {"Eisen": 100, "Stahl": 50, "Energie": 50}
    assert mine["effects"] == ["+20 Eisen", "Betriebskosten: −1 Energie/h"]
    assert mine["duration"] == "3 Std."
    assert mine["attributes"]["workers"] == 10
    assert mine["owned"] is True and mine["owned_count"] == 25
    assert by_name["Universität"]["owned_count"] == 1
    uni = by_name["Universität"]
    assert uni["attributes"]["limit"] == 1
    assert uni["effects"] == ["forschung prozent: 8", "Betriebskosten: −100 Energie/h"]
    assert uni["requires"] == [{"name": "computer", "level": None, "kind": "research", "game_id": "computer"}]
    bunker = by_name["Bevölkerungsbunker"]
    assert bunker["attributes"]["max_level"] == 6
    assert bunker["attributes"]["levels"][1] == {
        "Stufe": 2,
        "eisen": 5744,
        "stahl": 2298,
        "chemische elemente": 2298,
        "+ bevoelkerungs bunkerkapazitaet": 1000,
    }
    assert mine["cost_factor"] == {"government": "demokratie", "cost": 1, "time": 1}
    # neutral base values, not the submitter's (government bonus, number built)
    lab = by_name["grosses Forschungslabor"]
    assert lab["costs"]["Eisen"] == 3000 and lab["costs"]["Stahl"] == 1250  # effective: 2.550 / 1.063
    assert lab["duration"] == "6 Std."  # effective: 5.4
    assert lab["costs_tentative"] is False
    assert lab["cost_factor"] == {"government": "demokratie", "cost": 0.85, "time": 0.9}
    assert by_name["Solarplatten"]["costs"]["Eisen"] == 100  # 200 after 10 built
    assert by_name["Hilfskiste Eisen"]["duration"] == "5 Minuten"
    assert by_name["Hilfskiste Eisen"]["attributes"]["free"] is True
    assert by_name["Abbaugerät Eisen"]["attributes"]["notes"][0].startswith("+1659.37 Eisenförd")
    # building requirements are resolved by name within the same response
    complex_ = by_name["Asteroidenminen"]
    assert {"name": "Kontrollzentrum mit Startrampe", "level": None, "kind": "building"}.items() <= next(
        r for r in complex_["requires"] if r["kind"] == "building"
    ).items()


def test_ranking_json_parse():
    result = ApiRankingParser().parse(fixture_text(RANKING))
    players = [r for r in result.records if r.kind == "player_ranking"]
    assert [r.data["category"] for r in players] == ["total", "building", "research"]
    total = players[0].data["players"]
    assert len(total) == 118
    assert total[0] == {
        "rank": 1,
        "rank_change": None,  # responses before 2026-12-22 have no "rankChange"
        "name": "Spieler001",
        "tag": "ALD",
        "alliance_rank": "hp",
        "points": 4644,
        "game_id": 1,
    }
    assert [p["name"] for p in total if p.get("is_self")] == ["Spieler021"]
    alliances = [r for r in result.records if r.kind == "alliance_ranking"]
    assert len(alliances) == 1
    assert alliances[0].data["alliances"][0] == {
        "rank": 1,
        "rank_change": None,
        "tag": "ALA",
        "name": "Allianz A",
        "members": 45,
        "points": 47429,
        "avg_points": 1054,
    }


@pytest.mark.django_db
@pytest.mark.parametrize("order", [(RESEARCH, BUILDINGS), (BUILDINGS, RESEARCH)])
def test_api_import_builds_tech_tree(member, order):
    for name in order:
        assert submit(fixture_text(name), member).paste.status == "ok"

    # every research once, whatever came first; game ids are resolved to display names
    assert TechItem.objects.filter(kind="research").count() == 259
    assert TechItem.objects.filter(kind="building", is_placeholder=False).count() == 144
    colony = TechItem.objects.get(game_id="kolonie_felsige_planeten")
    assert colony.name == "Kolonie auf felsigen Planeten"
    assert colony.slug == "kolonie-auf-felsigen-planeten"
    assert not colony.is_placeholder
    uni = TechItem.objects.get(game_id="universitaet", kind="building")
    assert [r.requires.name for r in uni.requirements.filter(origin=uni)] == ["Computer"]
    assert uni.attributes["notes"] == ["Gebäudegruppe als Voraussetzung: kleines Forschungslabor"]
    # same name as research and as building: two items
    assert set(TechItem.objects.filter(name="Biosphären").values_list("kind", flat=True)) == {"research", "building"}
    assert uni.attributes["api_import"] is True
    owned = OwnedTech.objects.filter(user=member)
    assert owned.filter(item__kind="research").count() == 24
    assert owned.filter(item__name="kleine Eisenmine").exists()


@pytest.mark.django_db
def test_api_import_is_idempotent(member):
    research = submit(fixture_text(RESEARCH), member).paste
    buildings = submit(fixture_text(BUILDINGS), member).paste
    counts = (TechItem.objects.count(), Requirement.objects.count(), OwnedTech.objects.count())
    process(research)
    process(buildings)
    assert (TechItem.objects.count(), Requirement.objects.count(), OwnedTech.objects.count()) == counts
    assert {entry["status"] for entry in research.result} == {"unchanged"}


@pytest.mark.django_db
def test_building_counts_and_member_overview(member, member_client):
    from datetime import timedelta

    paste = submit(fixture_text(BUILDINGS), member).paste
    mark = OwnedTech.objects.get(user=member, item__name="kleine Eisenmine")
    assert (mark.count, mark.counted_at) == (25, paste.submitted_at)
    # an older paste processed again must not replace a newer count
    OwnedTech.objects.filter(pk=mark.pk).update(count=30, counted_at=paste.submitted_at + timedelta(hours=1))
    process(paste)
    mark.refresh_from_db()
    assert mark.count == 30
    body = member_client.get(reverse("member_buildings")).content.decode()
    assert "kleine Eisenmine" in body and ">30<" in body and member.username in body
    # a manual mark without count shows a tick
    unbuilt = TechItem.objects.filter(kind="building").exclude(pk__in=OwnedTech.objects.values("item_id")).first()
    OwnedTech.objects.create(user=member, item=unbuilt)
    body = member_client.get(reverse("member_buildings")).content.decode()
    assert unbuilt.name in body and "✓" in body


@pytest.mark.django_db
def test_api_import_merges_id_placeholder_into_named_item(member):
    named = TechItem.objects.create(name="Kolonie auf felsigen Planeten", slug="kolonie-auf-felsigen-planeten")
    placeholder = TechItem.get_or_placeholder("kolonie felsige planeten", "research", "kolonie_felsige_planeten")
    other = TechItem.objects.create(name="Andere Seite", slug="andere-seite")
    Requirement.objects.create(item=other, requires=placeholder, origin=other)

    submit(fixture_text(RESEARCH), member)

    assert not TechItem.objects.filter(pk=placeholder.pk).exists()
    named.refresh_from_db()
    assert named.game_id == "kolonie_felsige_planeten"
    assert Requirement.objects.filter(item=other, requires=named).exists()


@pytest.mark.django_db
def test_text_paste_after_api_import_keeps_items_and_clears_flag(member):
    submit(fixture_text(RESEARCH), member)
    submit(fixture_text("research_dialog_2026-12-09.txt"), member)
    item = TechItem.objects.get(name="Wo finde ich die besten Pornoseiten?")
    assert item.game_id == "beste_pornoseiten"
    assert "api_import" not in item.attributes
    assert TechItem.objects.filter(kind="research").count() == 259


@pytest.mark.django_db
def test_api_ranking_updates_players_and_alliances(member):
    paste = submit(fixture_text(RANKING), member).paste
    assert paste.status == "ok"
    assert Player.objects.count() == 118
    player = Player.objects.get(name="Spieler001")
    assert (player.points, player.points_building, player.points_research, player.rank) == (4644, 2400, 2244, 1)
    assert player.alliance.tag == "ALD"
    assert PlayerScore.objects.filter(player=player).count() == 3
    assert Alliance.objects.get(tag="ALA").member_count == 45


def test_galaxies_json_parse():
    galaxies = ApiGalaxiesParser().parse(fixture_text(GALAXIES)).records[0].data["galaxies"]
    assert len(galaxies) == 10
    assert galaxies[3] == {"number": 4, "kind": "chaos", "unlocked": False, "system_count": 120, "stargate_count": 0}


def test_systems_json_parse():
    data = ApiSystemsParser().parse(fixture_text(SYSTEMS)).records[0].data
    assert data["galaxy"] == 3
    by_number = {s["system"]: s for s in data["systems"]}
    assert len(by_number) == 120
    assert by_number[42]["status"] == "discovered"
    assert by_number[42]["own_planets"] == 1
    assert by_number[84]["features"] == ["Gelber Nebel"]
    assert by_number[102]["status"] == "stargate"
    assert by_number[1]["status"] == "unknown"
    assert sum(s["status"] != "unknown" for s in data["systems"]) == 39


def test_system_json_names_all_body_types():
    """Asteroids, empty positions and storms get the names of the solar system page, without warnings."""
    system = ApiSystemParser().parse(fixture_text(SYSTEM_TYPES)).records[0]
    assert (system.data["galaxy"], system.data["system"]) == (2, 97)
    assert [p["planet_type"] for p in system.data["planets"]] == [
        "Gesteinsplanet",
        "Gesteinsplanet",
        "Asteroidenfeld",
        "Gesteinsplanet",
        "Gesteinsplanet",
        "Nichts",
        "Elektrosturm",
        "Eisplanet",
        "Gesteinsplanet",
        "Gesteinsplanet",
    ]
    assert system.warnings == []


def test_system_json_names_ion_storms_and_anomalies():
    storm = ApiSystemParser().parse(fixture_text(SYSTEM_ION_STORM)).records[0]
    assert [p["planet_type"] for p in storm.data["planets"]][:2] == ["Ionensturm", "Nichts"]
    assert {p["planet_type"] for p in storm.data["planets"]} >= {"Elektrosturm", "Gasriese", "Eisplanet"}
    anomaly = ApiSystemParser().parse(fixture_text(SYSTEM_ANOMALY)).records[0]
    types = [p["planet_type"] for p in anomaly.data["planets"]]
    assert [types[3], types[4], types[9]] == ["Gravitative Anomalie"] * 3
    assert storm.warnings == anomaly.warnings == []


def test_system_json_prefers_system_page_names_over_scan_names():
    """A scan in the response names a gas planet "Gasplanet"; the system page says "Gasriese"."""
    data = json.loads(fixture_text(SYSTEM_TYPES))
    position = data["positions"][2]
    position["body_type"] = "gas"
    position["geology_scan_findings"] = {"bodyType": "gas", "bodyName": "Gasplanet"}
    data["positions"][5]["body_type"] = "black_hole"  # unknown: warn, leave the type empty
    data["positions"][5]["geology_scan_findings"] = None
    system = ApiSystemParser().parse(json.dumps(data)).records[0]
    assert system.data["planets"][2]["planet_type"] == "Gasriese"
    assert system.data["planets"][5]["planet_type"] == ""
    assert system.warnings == ["Unbekannter Himmelskörpertyp „black_hole“ auf Position 6."]


def test_system_json_parse_matches_text_pages():
    records = ApiSystemParser().parse(fixture_text(SYSTEM)).records
    system = records[0].data
    assert (system["galaxy"], system["system"], system["position_count"]) == (3, 42, 10)
    home = system["planets"][2]
    assert home == {
        "position": 3,
        "planet_type": "Gesteinsplanet",
        "object_type": "Heimatplanet",
        "owner": "SpielerM",
        "alliance_tag": "TAG",
        "alliance_rank": "",
        "planet_name": "Homeworld",
        "points": 1130,
    }
    assert system["planets"][1]["planet_type"] == "Eisplanet"
    assert system["planets"][0]["owner"] == ""
    scans = {r.data["position"]: r.data for r in records if r.kind == "geo_scan"}
    assert sorted(scans) == [1, 2, 4, 5, 6, 7, 8, 9, 10]
    # the same scans as the text reports
    gold = GeoReportParser().parse(fixture_text("geo_report_gold_2026-12-08.txt")).records[0].data
    spring = GeoReportParser().parse(fixture_text("geo_report_spring_2026-12-08.txt")).records[0].data
    for text_scan in (gold, spring):
        api_scan = scans[text_scan["position"]]
        for name in ("planet_type", "life_conditions", "ice_amount", "iron_density", "chem_density", "ice_density"):
            assert api_scan[name] == text_scan[name], name
        assert (api_scan["gravity"], api_scan["has_moon"], api_scan["specials"]) == (
            text_scan["gravity"],
            text_scan["has_moon"],
            text_scan["specials"],
        )
        assert datetime.fromisoformat(api_scan["reported_at"]) == datetime.fromisoformat(text_scan["reported_at"])
    assert scans[2]["life_conditions"] is None  # ice planet: no properties


@pytest.mark.django_db
def test_api_galaxy_import(member):
    for name in (GALAXIES, SYSTEMS, SYSTEM):
        assert submit(fixture_text(name), member).paste.status == "ok"
    assert Galaxy.objects.get(number=8).kind == "chaos"
    assert SolarSystem.objects.filter(galaxy=3, discovered=True).count() == 39
    assert SolarSystem.objects.get(galaxy=3, system=84).feature == "Gelber Nebel"
    solar = SolarSystem.objects.get(galaxy=3, system=42)
    assert solar.scanned_at is not None and solar.position_count == 10
    occupation = Occupation.objects.get(planet__galaxy=3, planet__system=42, planet__position=3)
    assert occupation.owner.name == "SpielerM"
    assert occupation.owner.alliance.tag == "TAG"
    assert GeoScan.objects.count() == 9
    assert Planet.objects.get(galaxy=3, system=42, position=5).latest_geoscan.specials == "Gold"


@pytest.mark.django_db
def test_api_geo_scan_is_duplicate_of_text_report(member, admin_user):
    submit(fixture_text("geo_report_gold_2026-12-08.txt"), admin_user)
    paste = submit(fixture_text(SYSTEM), member).paste
    entry = next(e for e in paste.result if e["label"] == "Geoscan 3:42:5")
    assert entry["status"] == "duplicate"
    assert GeoScan.objects.filter(planet__position=5).count() == 1


@pytest.mark.django_db
def test_universe_overview_uses_galaxy_list(member_client, member):
    submit(fixture_text(GALAXIES), member)
    response = member_client.get(reverse("universe_overview"))
    html = response.content.decode()
    assert "Galaxie 1" in html and "120 Systeme" in html
    assert "Noch gesperrt: Galaxie 4 (Chaos)" in html


def _upload(name):
    return SimpleUploadedFile(name, fixture_text(name).encode("utf-8"), content_type="application/json")


@pytest.mark.django_db
def test_upload_several_json_files(member_client, member):
    response = member_client.post(reverse("paste_new"), {"text": "", "files": [_upload(GALAXIES), _upload(SYSTEM)]})
    assert response.status_code == 200
    html = response.content.decode()
    assert GALAXIES in html and SYSTEM in html
    assert sorted(Paste.objects.values_list("parser_key", flat=True)) == ["api_galaxies", "api_system"]
    assert Paste.objects.get(parser_key="api_system").raw_text == fixture_text(SYSTEM).strip("\n")
    assert AuditEvent.objects.filter(action="paste.submitted").count() == 2


@pytest.mark.django_db
def test_upload_rejects_non_json(member_client):
    bad = SimpleUploadedFile("kaputt.json", b"kein json", content_type="application/json")
    response = member_client.post(reverse("paste_new"), {"text": "", "files": [bad]})
    assert "kein gültiges JSON" in response.content.decode()
    assert not Paste.objects.exists()


@pytest.mark.django_db
def test_paste_needs_text_or_file(member_client):
    response = member_client.post(reverse("paste_new"), {"text": "  "})
    assert "Bitte Text einfügen oder eine JSON-Datei auswählen." in response.content.decode()


@pytest.mark.django_db
def test_personal_cost_factors(member, member_client, admin_user):
    from datetime import timedelta

    paste = submit(fixture_text(BUILDINGS), member).paste
    lab = TechItem.objects.get(name="grosses Forschungslabor")
    assert {c.resource.key: c.amount for c in lab.costs.all()}["eisen"] == 3000
    assert lab.duration == "6 Std."
    factor = CostFactor.objects.get(user=member, item=lab)
    assert (factor.government, factor.cost, factor.time) == ("demokratie", 0.85, 0.9)
    assert CostFactor.objects.filter(user=member).count() == 144

    # detail page: neutral values for everyone, the member's own values in addition
    body = member_client.get(lab.get_absolute_url()).content.decode()
    assert "Für dich" in body and "2.550" in body and "1.063" in body and "5 Std. 24 Min." in body
    assert "Demokratie" in body and "-15 %" in body
    mine = TechItem.objects.get(name="kleine Eisenmine")
    assert "Für dich" not in member_client.get(mine.get_absolute_url()).content.decode()

    # planner: totals with the factor, neutral totals as note; "neutral" switches it off
    url = reverse("planner") + f"?ziel={lab.slug}&alles=1"
    body = member_client.get(url).content.decode()
    assert "2.550" in body and "Neutral:" in body
    body = member_client.get(url + "&neutral=1").content.decode()
    assert "Neutrale Kosten ohne Boni/Mali" in body and ">2.550<" not in body

    # another member without factors sees neutral values only
    admin_body = _client_for(admin_user).get(lab.get_absolute_url()).content.decode()
    assert "Für dich" not in admin_body

    # an older paste processed again does not replace newer factors
    CostFactor.objects.filter(pk=factor.pk).update(cost=1, time=1, observed_at=paste.submitted_at + timedelta(hours=1))
    process(paste)
    factor.refresh_from_db()
    assert factor.cost == 1


def _client_for(user):
    from django.test import Client

    client = Client()
    client.force_login(user)
    return client


def test_shipyard_json_parse():
    result = ApiShipyardParser().parse(fixture_text(SHIPYARD))
    assert "Inoffizieller API-Import" in result.warnings[0]
    assert [r.kind for r in result.records][-1] == "shipyard_slots"  # no shipyard in this sample
    by_id = {r.data["game_id"]: r.data for r in result.records if r.kind == "tech_item"}
    assert set(by_id) == {"crux", "kis_01_systemkolonieschiff", "lurch_systemtransporter_klasse_2", "scout", "systrans"}
    kis = by_id["kis_01_systemkolonieschiff"]
    assert kis["kind"] == "ship"
    assert kis["name"] == "KIS-01 (Systemkolonieschiff)"
    assert kis["costs"]["eisen"] == 30000 and kis["costs"]["chemische elemente"] == 15000
    assert "bevoelkerung" not in kis["costs"]
    assert kis["duration"] == "48 Std."
    assert kis["owned"] is None
    assert kis["requires"] == [
        {
            "name": "kis 01 systemkolonieschiff",
            "level": None,
            "kind": "research",
            "game_id": "kis_01_systemkolonieschiff",
        }
    ]
    attributes = kis["attributes"]
    assert attributes["crew"] == 50
    assert attributes["shipyards"] == ["kleine_orbitale_werft", "kleine_planetare_werft"]
    assert attributes["actions"] == ["Kolonisieren", "Transport", "Übergebbar", "Stationierbar"]
    assert attributes["ship_tables"]["Flugdaten"][0] == ["Geschwindigkeit Sol", 450]
    assert ["Unterhalt", "n / a"] in attributes["ship_tables"]["Flugdaten"]
    assert ["Klasse 1", 10000] in attributes["ship_tables"]["Ladekapazität"]
    assert ["Waffenklasse", "keine"] in attributes["ship_tables"]["Kampfdaten"]
    assert ["Jäger", 100] in attributes["ship_tables"]["Effektivität gegen (%)"]
    scout = by_id["scout"]
    assert scout["duration"] == "1 Std. 24 Min."
    assert ["Geologisches scannen", "1,5"] in scout["attributes"]["ship_tables"]["Spionage"]
    assert by_id["systrans"]["requires"][0]["game_id"] == "systrans1"


@pytest.mark.django_db
def test_shipyard_import_links_research_and_fleet_names(member, member_client):
    submit(fixture_text(RESEARCH), member)
    submit(fixture_text(BUILDINGS), member)
    paste = submit(fixture_text(SHIPYARD), member).paste
    assert paste.status == "ok"
    # the research JSON created the ship as placeholder by game id; the shipyard JSON fills it
    ship = TechItem.objects.get(game_id="systrans", kind="ship")
    assert ship.name == "Systrans (Systemtransporter Klasse 1)"
    assert not ship.is_placeholder
    assert ship.attributes["api_import"] is True
    required = [r.requires for r in ship.requirements.filter(origin=ship)]
    assert [(r.kind, r.game_id, r.is_placeholder) for r in required] == [("research", "systrans1", False)]
    assert TechItem.objects.filter(game_id="kis_01_systemkolonieschiff", kind="ship").count() == 1
    # the fleet page names ships by display name
    assert TechItem.find("Lurch (Systemtransporter Klasse 2)", TechItem.Kind.SHIP).game_id == (
        "lurch_systemtransporter_klasse_2"
    )
    body = member_client.get(ship.get_absolute_url()).content.decode()
    assert "Besatzung" in body and "Kampfdaten" in body and "kleine orbitale Werft" in body
    process(paste)
    assert {entry["status"] for entry in paste.result} == {"unchanged"}


@pytest.mark.django_db
def test_stargate_system_without_positions(member):
    """A stargate has no positions; the userscript sends it on every visit (2026-12-21)."""
    paste = submit(fixture_text(STARGATE), member).paste
    assert paste.status == "ok"
    assert [(r["label"], r["status"], r["message"]) for r in paste.result] == [
        ("System 2:102", "created", "Sternentor")
    ]
    system = SolarSystem.objects.get(galaxy=2, system=102)
    assert (system.kind, system.discovered, system.scanned_by) == ("stargate", True, member)
    assert not Planet.objects.exists()
    # an empty list of an ordinary system is not a stargate
    assert ApiSystemParser().recognize(fixture_text(STARGATE).replace('"stargate"', '"normal"')) == 0.0
