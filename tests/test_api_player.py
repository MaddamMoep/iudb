"""Game API responses about the member's planet, fleet and fleet reports (2026-12-21)."""

import json
from datetime import datetime, timedelta

import pytest
from django.urls import reverse
from django.utils import timezone

from economy.models import PlanetStatus
from fleet.models import FleetSnapshot, Flight, ShipStock
from ingest.parsers.api_player import (
    ApiFleetParser,
    ApiFleetReportsParser,
    ApiFlightsParser,
    ApiPlanetParser,
)
from ingest.parsers.base import detect
from ingest.services import process, submit
from logistics.models import Transfer
from scans.models import GeoScan, Planet
from techtree.models import TechItem
from tests.helpers import fixture_text

PLANET = "api_planet_2026-12-21.json"
PLANET_GEOLOGY = "api_planet_2026-12-22.json"  # a colony, after the game update of 2026-12-22
FLEET = "api_fleet_2026-12-21.json"
FLIGHTS = "api_flights_2026-12-21.json"
REPORTS = "api_fleet_reports_2026-12-21.json"
# after the game update of 2026-12-22: scan capability, recall and scan duration
FLEET_NEW = "api_fleet_2026-12-23.json"
FLIGHTS_OUTBOUND = "api_flights_outbound_2026-12-23.json"  # 16:08 UTC
FLIGHTS_SCANNING = "api_flights_scanning_2026-12-23.json"  # the same flights at 16:50 UTC
SHIP_TRANSFER_TEXT = "ship_transfer_report_2026-12-20.txt"


def _ship(name, game_id):
    return TechItem.objects.create(name=name, slug=TechItem.free_slug(name, "ship"), kind="ship", game_id=game_id)


@pytest.fixture
def ships(db):
    return {
        "lurch": _ship("Lurch (Systemtransporter Klasse 2)", "lurch_systemtransporter_klasse_2"),
        "scout": _ship("Scout", "scout"),
        "kis": _ship("KIS-01 (Systemkolonieschiff)", "kis_01_systemkolonieschiff"),
    }


@pytest.mark.parametrize(
    ("name", "key"),
    [
        (PLANET, "api_planet"),
        (PLANET_GEOLOGY, "api_planet"),
        (FLEET, "api_fleet"),
        (FLIGHTS, "api_flights"),
        (REPORTS, "api_fleet_reports"),
    ],
)
def test_detects_player_api_json(name, key):
    assert detect(fixture_text(name)).key == key


@pytest.mark.parametrize("parser", [ApiPlanetParser, ApiFleetParser, ApiFlightsParser, ApiFleetReportsParser])
@pytest.mark.parametrize("name", ["api_research_2026-12-10.json", "api_shipyard_2026-12-16.json", "{}"])
def test_player_parsers_ignore_other_json(parser, name):
    text = name if name == "{}" else fixture_text(name)
    assert parser().recognize(text) == 0


def test_planet_status():
    (record,) = ApiPlanetParser().parse(fixture_text(PLANET)).records
    data = record.data
    assert record.kind == "planet_status"
    assert (data["galaxy"], data["system"], data["position"], data["planet_name"]) == (3, 40, 3, "Homeworld")
    assert data["resources"]["Eisen"] == {"amount": 18309, "per_hour": 450}
    assert data["resources"]["Stahl"] == {"amount": 5976, "per_hour": 320}
    assert data["resources"]["Eis"] == {"amount": 2070, "per_hour": -3.35, "percent": 98.32}
    assert data["storage"] == {"Chemie": 45000, "Energie": 45000, "Eis/Wasser": 5000}
    assert data["bunker"]["Stahl"] == 250
    assert data["population"] == {"free": 157, "total": 3972, "max": 4250}
    # the rate of this planet; the player's rate is the sum over the planets
    assert (data["satisfaction"], data["fp_planet_per_hour"]) == (97.92, 803.13)
    assert "fp_per_hour" not in data
    # before the game update of 2026-12-22 only ice density and life conditions were in /planet
    assert data["geology"] == {
        "ice_density": {"initial": 100, "current": 98.32},
        "life_conditions": {"initial": 100, "current": 100},
    }


def test_planet_geology():
    (record,) = ApiPlanetParser().parse(fixture_text(PLANET_GEOLOGY)).records
    data = record.data
    assert (data["galaxy"], data["system"], data["position"], data["planet_name"]) == (3, 41, 8, "Colony")
    # the start values are those of the planet's geo scan; mining lowers the ice density first
    assert data["geology"] == {
        "iron_density": {"initial": 174, "current": 174},
        "chem_density": {"initial": 128, "current": 128},
        "ice_density": {"initial": 128, "current": 127.97},
        "life_conditions": {"initial": 164, "current": 164},
        "gravity": 0.75,
        "has_moon": False,
    }


@pytest.mark.django_db
def test_planet_geology_on_planet_page(member, member_client):
    submit(fixture_text(PLANET_GEOLOGY), member)
    status = PlanetStatus.objects.get(user=member)
    assert status.geology["iron_density"] == {"initial": 174, "current": 174}
    assert status.geology_rows[2] == ("Eisdichte", 128, 127.97)

    Planet.objects.create(galaxy=3, system=41, position=8)
    body = member_client.get(reverse("planet_detail", args=[3, 41, 8])).content.decode()
    assert "Laut Planetenstatus" in body
    assert "127,97 %" in body and "0,75 g" in body and "Lebensbedingungen" in body


@pytest.mark.django_db
def test_planet_status_is_stored(member):
    paste = submit(fixture_text(PLANET), member).paste
    assert paste.status == "ok"
    status = PlanetStatus.objects.get(user=member)
    assert (status.galaxy, status.system, status.position, status.planet_name) == (3, 40, 3, "Homeworld")
    assert status.resources["eisen"]["amount"] == 18309
    assert status.resources["eis"]["storage"] == 5000 and status.resources["wasser"]["storage"] == 5000
    assert status.population_free == 157


def test_fleet_groups_ships_per_planet():
    (record,) = ApiFleetParser().parse(fixture_text(FLEET)).records
    data = record.data
    assert data["complete"] and "missions" not in data
    assert data["totals"] == {"ships": 8, "on_planet": 5, "crew": 70}
    (planet,) = data["planets"]
    assert planet["coords"] == [3, 40, 3] and planet["kind"] == "Eigener Planet"
    scouts = next(s for s in planet["ships"] if s["game_id"] == "scout")
    assert scouts == {"name": "scout", "game_id": "scout", "status": "Auf dem Planeten", "crew": 10, "count": 2}


@pytest.mark.django_db
def test_fleet_is_stored_with_german_names(member, ships):
    Flight.objects.create(
        user=member,
        mission="Transport",
        origin="3:40:3",
        galaxy=3,
        system=44,
        position=8,
        arrival_at=timezone.now() + timedelta(hours=1),
        observed_at=timezone.now() - timedelta(hours=1),
    )
    old = FleetSnapshot.objects.create(
        user=member, galaxy=3, system=44, position=8, observed_at=timezone.now() - timedelta(hours=1)
    )
    ShipStock.objects.create(snapshot=old, name="Scout", count=3)

    paste = submit(fixture_text(FLEET), member).paste
    assert paste.status == "ok"
    snapshot = FleetSnapshot.objects.get(user=member, system=40)
    names = {s.name: (s.count, s.item_id) for s in snapshot.ships.all()}
    assert names["Lurch (Systemtransporter Klasse 2)"] == (1, ships["lurch"].pk)
    assert names["Scout"] == (2, ships["scout"].pk)
    eisbaer = TechItem.objects.get(game_id="eisbaer")  # unknown to the tech tree: a placeholder with its hold
    assert eisbaer.is_placeholder and names["Eisbaer"] == (1, eisbaer.pk)
    # the list is complete: the other planet has no ships left, the flights stay untouched
    assert not FleetSnapshot.objects.get(pk=old.pk).ships.exists()
    assert Flight.objects.filter(user=member).count() == 1


def test_flights():
    (record,) = ApiFlightsParser().parse(fixture_text(FLIGHTS)).records
    data = record.data
    assert data["flights_complete"] and data["planets"] == []
    outbound, survey, returning = data["missions"]
    assert outbound["mission"] == "Transport" and outbound["direction"] == "Hinflug"
    assert (outbound["origin"], outbound["target"]) == ([3, 40, 3], [3, 44, 8])
    assert outbound["arrival_at"] == "2026-12-21T15:03:32+01:00"
    assert outbound["fuel"] == "40 Chemie" and outbound["crew"] == 15
    assert outbound["cargo"] == [{"resource": "Energie", "amount": 1000}] and returning["cargo"] == []
    assert survey["mission"] == "Geosondierung" and survey["target"] == [3, 48, 2]
    # flying back: from the target of the transport to its origin
    assert returning["direction"] == "Rückflug"
    assert (returning["origin"], returning["target"]) == ([3, 40, 3], [3, 44, 8])
    assert returning["arrival_at"] == "2026-12-21T13:42:30+01:00"


@pytest.mark.django_db
def test_flights_replace_all_flights(member, ships):
    Flight.objects.create(
        user=member,
        mission="Geosondierung",
        origin="3:44:8",  # another origin: replaced anyway, the list is complete
        galaxy=3,
        system=1,
        position=1,
        arrival_at=timezone.now() + timedelta(hours=1),
        observed_at=timezone.now() - timedelta(hours=1),
    )
    paste = submit(fixture_text(FLIGHTS), member).paste
    assert paste.status == "ok"
    flights = list(Flight.objects.filter(user=member).order_by("arrival_at"))
    assert [f.target for f in flights] == ["3:48:2", "3:44:8", "3:44:8"]
    survey = flights[0]
    assert survey.arrival_at == datetime.fromisoformat("2026-12-21T12:23:50+00:00")
    assert survey.ships == [{"name": "Scout", "game_id": "scout", "count": 1}]
    process(paste)  # again: replaced, not added
    assert Flight.objects.filter(user=member).count() == 3


def test_fleet_report_with_failure_reason_warns():
    # "failureReason" was null in every real report so far (transfers, colonization)
    data = json.loads(fixture_text(REPORTS))
    assert all(e["report"].get("failureReason") is None for e in data["reports"])
    transfer = next(e for e in data["reports"] if e["id"] == "mission:2516")
    transfer["report"]["failureReason"] = {"code": "target_not_owned"}
    colony = next(e for e in data["reports"] if e["mission"] == "colonize")
    colony["report"]["failureReason"] = "planet_occupied"
    result = ApiFleetReportsParser().parse(json.dumps(data))
    assert result.warnings[1:] == [
        'Bericht mission:2516 (Schiffsübergabe) meldet einen Fehler: {"code": "target_not_owned"}',
        "Bericht mission:2093 (Kolonisierung) meldet einen Fehler: planet_occupied",
    ]
    # the records stay as they were
    assert len(result.records) == len(ApiFleetReportsParser().parse(fixture_text(REPORTS)).records)


def test_fleet_reports():
    result = ApiFleetReportsParser().parse(fixture_text(REPORTS))
    assert result.warnings[1:] == []
    records = result.records
    # transports, ship transfers and geo surveys; returns and colonization are skipped
    assert [r.label for r in records] == [
        "Transport SpielerB → SpielerA (21.12. 12:54)",
        "Transport SpielerB → SpielerA (21.12. 12:29)",
        "Transport SpielerA → SpielerA (21.12. 10:01)",
        "Geoscan 3:52:9",
        "Schiffsübergabe SpielerA → SpielerC (20.12. 17:07)",
        "Schiffsübergabe SpielerA → SpielerA (20.12. 16:43)",
    ]
    transport = records[0].data
    assert transport["status"] == "Fracht vollständig übergeben" and transport["mission"] == "Eingehend"
    assert (transport["start"], transport["target"]) == ([3, 44, 9], [3, 40, 3])
    assert transport["cargo"] == [
        {"resource": "Eisen", "delivered": 5000, "expired": 0, "returned": 0},
        {"resource": "Stahl", "delivered": 5000, "expired": 0, "returned": 0},
        {"resource": "Energie", "delivered": 10000, "expired": 0, "returned": 0},
    ]
    assert records[3].data == {
        "galaxy": 3,
        "system": 52,
        "position": 9,
        "reported_at": "2026-12-21T05:24:38+00:00",
        "extra": {},
        "planet_type": "Gesteinsplanet",
        "life_conditions": 146.0,
        "ice_amount": None,
        "iron_density": 82.0,
        "chem_density": 92.0,
        "ice_density": 107.0,
        "gravity": 1.14,
        "has_moon": False,
        "specials": "",
    }
    transfer = records[4].data
    assert transfer["status"] == "Schiffe erfolgreich übergeben"
    assert transfer["cargo"] == [{"resource": "Bevölkerung", "delivered": 85, "expired": 0, "returned": 0}]
    assert transfer["ships"] == [
        {"name": "kis 01 systemkolonieschiff", "game_id": "kis_01_systemkolonieschiff", "count": 1, "crew": 50}
    ]


def test_fleet_report_without_names_is_skipped_with_warning():
    data = json.loads(fixture_text(REPORTS))
    data["reports"][1]["sender_username"] = None
    result = ApiFleetReportsParser().parse(json.dumps(data))
    assert len(result.records) == 5
    assert any("unvollständig: Absender" in w for w in result.warnings)


@pytest.mark.django_db
def test_fleet_reports_are_stored_once(member, ships):
    paste = submit(fixture_text(REPORTS), member).paste
    assert paste.status == "ok"
    assert Transfer.objects.count() == 5 and GeoScan.objects.count() == 1
    process(paste)  # the next page load sends the same reports: no new transfers
    assert Transfer.objects.count() == 5 and GeoScan.objects.count() == 1


@pytest.mark.django_db
def test_text_and_json_report_are_the_same_transfer(member, ships):
    """The ship transfer of the text fixture, sent as JSON (names and coordinates as in the text)."""
    submit(fixture_text(SHIP_TRANSFER_TEXT), member)
    data = json.loads(fixture_text(REPORTS))
    entry = next(r for r in data["reports"] if r["id"] == "mission:2518")
    entry.update(sender_username="SpielerB", recipient_username="SpielerA", target_coordinate="3-94-3")
    entry["report"].update(originCoordinate="3-42-3", destinationCoordinate="3-94-3")
    submit(json.dumps({"reports": [entry], "page": 1, "totalCount": 1}), member)
    transfer = Transfer.objects.get()
    assert [(s.ship_name, s.count, s.crew) for s in transfer.ships.all()] == [("KIS-01 (Systemkolonieschiff)", 1, 50)]
    assert [(i.resource.name, i.delivered) for i in transfer.items.all()] == [("Bevölkerung", 85)]


def _survey_entry(**findings):
    """The geo survey report of the fixture, changed to the values of a text fixture."""
    data = json.loads(fixture_text(REPORTS))
    entry = next(r for r in data["reports"] if r["id"] == "scan:2667")
    entry["report"]["findings"].update(findings)
    return entry


def _page(*entries):
    return json.dumps({"reports": list(entries), "page": 1, "pageSize": 20, "totalCount": len(entries)})


@pytest.mark.django_db
@pytest.mark.parametrize("offset_ms", [0, 999, 1500])
def test_text_and_json_survey_are_the_same_scan(member, offset_ms):
    """geo_report_2026-12-09.txt (3:43:2, 09.12.2026 00:20:16) and the same survey as JSON, whose
    time has milliseconds and may be a second off."""
    submit(fixture_text("geo_report_2026-12-09.txt"), member)
    entry = _survey_entry(coordinate="3-43-2", habitability=173)
    moment = datetime.fromisoformat("2026-12-08T23:20:16+00:00") + timedelta(milliseconds=offset_ms)
    entry["created_at"] = moment.isoformat().replace("+00:00", "Z")
    paste = submit(_page(entry), member).paste
    assert GeoScan.objects.count() == 1
    assert [r["status"] for r in paste.result if r["label"].startswith("Geoscan")] == ["duplicate"]


@pytest.mark.django_db
def test_survey_from_json_is_stored(member):
    paste = submit(_page(_survey_entry()), member).paste
    scan = GeoScan.objects.get()
    assert (scan.planet.coords, scan.paste, scan.submitted_by) == ("3:52:9", paste, member)
    assert (scan.life_conditions, scan.gravity, scan.has_moon) == (146, 1.14, False)
    assert scan.reported_at == datetime.fromisoformat("2026-12-21T05:24:38+00:00")


def test_survey_without_findings_warns_with_its_fields():
    entry = _survey_entry()
    entry["report"] = {"mission": "geological_scan", "subject": "x", "outcome": "failed"}
    result = ApiFleetReportsParser().parse(_page(entry))
    assert result.records == []
    assert result.warnings[1:] == [
        "Sondierungsbericht scan:2667 für 3:52:9 ohne Messwerte (fehlgeschlagen?), Felder: mission, outcome, subject."
    ]


@pytest.fixture
def prototypes(db):
    """As in production on 2026-12-21: the ship is known only as prototype research with its
    German name, and as a ship placeholder named after the game id (from an unlock list)."""
    research = TechItem.objects.create(
        name="KIS-01 (Systemkolonieschiff)",
        slug=TechItem.free_slug("KIS-01 (Systemkolonieschiff)", "research"),
        kind="research",
        category="Prototypen",
        game_id="kis_01_systemkolonieschiff",
    )
    placeholder = TechItem.objects.create(
        name="kis 01 systemkolonieschiff",
        slug=TechItem.free_slug("kis 01 systemkolonieschiff", "ship"),
        kind="ship",
        game_id="kis_01_systemkolonieschiff",
        is_placeholder=True,
    )
    return research, placeholder


def test_find_ship_takes_the_name_of_the_prototype(prototypes):
    from_api = TechItem.find_ship("kis 01 systemkolonieschiff", "kis_01_systemkolonieschiff")
    assert from_api[0] == "KIS-01 (Systemkolonieschiff)"
    assert from_api == TechItem.find_ship("KIS-01 (Systemkolonieschiff)")  # the same as for a text page
    # once the ship itself is known (shipyard page, like "Scout" in production), it wins
    prototypes[1].delete()
    ship = _ship("KIS-01 (Systemkolonieschiff)", "kis_01_systemkolonieschiff")
    assert TechItem.find_ship("kis 01 systemkolonieschiff", "kis_01_systemkolonieschiff") == (ship.name, ship)
    assert TechItem.find_ship("KIS-01 (Systemkolonieschiff)") == (ship.name, ship)


@pytest.mark.django_db
def test_text_and_json_transfer_stay_the_same_with_prototypes(member, prototypes):
    """The JSON report must not rename the ship of the text report on every load."""
    text = submit(fixture_text(SHIP_TRANSFER_TEXT), member).paste
    data = json.loads(fixture_text(REPORTS))
    entry = next(r for r in data["reports"] if r["id"] == "mission:2518")
    entry.update(sender_username="SpielerB", recipient_username="SpielerA", target_coordinate="3-94-3")
    entry["report"].update(originCoordinate="3-42-3", destinationCoordinate="3-94-3")
    json_paste = submit(_page(entry), member).paste
    assert [r["status"] for r in json_paste.result] == ["duplicate"]
    process(text)
    process(json_paste)
    assert [r["status"] for r in json_paste.result] == ["duplicate"]
    transfer = Transfer.objects.get()
    assert [s.ship_name for s in transfer.ships.all()] == ["KIS-01 (Systemkolonieschiff)"]


def _colony_json(rate=0):
    data = json.loads(fixture_text(PLANET))
    data["planet"].update(id=136, name="Kolonie", is_homeworld=False, planet_position=5)
    data["hourlyRates"]["research_points"] = rate
    return json.dumps(data)


@pytest.mark.django_db
def test_research_rate_sums_the_planets_from_the_api(member):
    """As in production on 2026-12-21: a colony without research must not set the rate to 0."""
    submit(fixture_text("research_overview_2026-12-09.txt"), member)  # sidebar: 487,31 FP/h of the player
    assert PlanetStatus.research_rate(member) == 487.31
    submit(fixture_text(PLANET), member)  # API: 803,13 FP/h on the home planet 3:40:3
    submit(_colony_json(), member)  # API: 0 FP/h on the colony 3:40:5, newest
    # the text snapshot of the old home planet 3:42:3 is still the newest of that planet
    assert PlanetStatus.research_rate(member) == 487.31
    PlanetStatus.objects.filter(galaxy=3, system=42, position=3).delete()
    assert PlanetStatus.research_rate(member) == 803.13
    # a newer sidebar wins again
    status = PlanetStatus.objects.get(position=5)
    status.fp_per_hour = 900
    status.seen_at = timezone.now() + timedelta(minutes=1)
    status.save()
    assert PlanetStatus.research_rate(member) == 900


# --- fields of the game update of 2026-12-22 ---------------------------------------------------


def test_fleet_lists_which_ship_types_can_scan():
    (record,) = ApiFleetParser().parse(fixture_text(FLEET_NEW)).records
    can_scan = {ship["game_id"]: ship["can_scan"] for ship in record.data["scan_capable"]}
    assert can_scan["scout"] is True  # all scouts were in flight: they count anyway
    assert can_scan["systrans"] is False and can_scan["lurch_systemtransporter_klasse_2"] is False
    # an older response without the field says nothing
    (old,) = ApiFleetParser().parse(fixture_text(FLEET)).records
    assert "scan_capable" not in old.data


@pytest.mark.django_db
def test_scan_capability_is_stored_on_the_ship_type(member, member_client, ships, django_user_model):
    # another member's scouts come from a text page, which does not tell whether ships can scan
    other = django_user_model.objects.create_user("andere", password="x")
    snapshot = FleetSnapshot.objects.create(
        user=other, galaxy=3, system=44, position=8, observed_at=timezone.now() - timedelta(hours=1)
    )
    ShipStock.objects.create(snapshot=snapshot, name="Scout", item=ships["scout"], count=4)
    ShipStock.objects.create(snapshot=snapshot, name=ships["lurch"].name, item=ships["lurch"], count=1)

    paste = submit(fixture_text(FLEET_NEW), member).paste
    ships["scout"].refresh_from_db()
    ships["lurch"].refresh_from_db()
    assert ships["scout"].can_scan is True and ships["scout"].can_scan_seen_at == paste.submitted_at
    assert ships["lurch"].can_scan is False
    body = member_client.get(reverse("member_ships")).content.decode()
    assert "🔭" in body.split(">Scout</a>")[1].split("</td>")[0]
    assert "🔭" not in body.split("Lurch (Systemtransporter Klasse 2)</a>")[1].split("</td>")[0]
    body = member_client.get(ships["scout"].get_absolute_url()).content.decode()
    assert "kann sondieren" in body

    # an older page does not undo a newer one
    ships["scout"].can_scan_seen_at = paste.submitted_at + timedelta(days=1)
    ships["scout"].can_scan = False
    ships["scout"].save()
    process(paste)
    ships["scout"].refresh_from_db()
    assert ships["scout"].can_scan is False


def test_flights_recall_and_scan_duration():
    (record,) = ApiFlightsParser().parse(fixture_text(FLIGHTS_OUTBOUND)).records
    transport, returning, *surveys = record.data["missions"]
    reason = "nicht möglich: Auf dem Startplaneten fehlt die große Kommunikationsanlage."
    assert transport["recall"] == reason and transport["scan_seconds"] is None
    assert returning["recall"] == ""  # flying back: the game gives no recall info
    assert [s["recall"] for s in surveys] == [reason] * 3
    assert [s["scan_seconds"] for s in surveys] == [900] * 3


def test_flights_scanning_and_unloading_end_at_the_end_of_the_status():
    (record,) = ApiFlightsParser().parse(fixture_text(FLIGHTS_SCANNING)).records
    unloading, scanning, _, returning = record.data["missions"]
    assert unloading["direction"] == "Entlädt"
    assert unloading["arrival_at"] == "2026-12-23T17:54:33+01:00"  # unloadingEndsAt
    assert scanning["direction"] == "Sondiert" and scanning["target"] == [3, 51, 5]
    assert scanning["arrival_at"] == "2026-12-23T18:03:56+01:00"  # scanEndsAt, not the arrival
    assert returning["direction"] == "Rückflug" and returning["target"] == [3, 42, 3]


@pytest.mark.django_db
def test_survey_result_time(member, ships):
    submit(fixture_text(FLIGHTS_OUTBOUND), member)
    survey = Flight.objects.get(user=member, system=51, position=5)
    assert survey.direction == "Hinflug" and survey.scan_seconds == 900
    assert survey.result_at == survey.arrival_at + timedelta(seconds=900)
    assert survey.recall.startswith("nicht möglich")
    submit(fixture_text(FLIGHTS_SCANNING), member)
    survey = Flight.objects.get(user=member, system=51, position=5)
    assert survey.direction == "Sondiert" and survey.result_at == survey.arrival_at
    assert Flight.objects.surveys().filter(user=member).count() == 2  # scanning still counts
    assert Flight.objects.get(user=member, mission="Transport").result_at is None
