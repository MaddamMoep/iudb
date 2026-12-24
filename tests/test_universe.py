"""Universe: galaxy map, solar systems, rankings, diplomacy, player list and planet reservations."""

from datetime import timedelta

import pytest
from django.urls import reverse
from django.utils import timezone

from core.models import SiteSettings
from ingest.models import Paste
from ingest.parsers.base import detect
from ingest.parsers.highscore import HighscoreParser
from ingest.services import process, submit
from scans.models import Planet
from universe.models import (
    Alliance,
    AllianceScore,
    Galaxy,
    Occupation,
    PlanetEvent,
    Player,
    PlayerScore,
    Reservation,
    SolarSystem,
    nebula_of,
)
from universe.views import scan_progress, scan_state

from .helpers import fixture_text

pytestmark = pytest.mark.django_db

MAP = "galaxy_map_2026-12-09.txt"
SYSTEM = "galaxy_system_2026-12-09.txt"
TYPES = "galaxy_system_types_2026-12-09.txt"
OWN = "galaxy_system_own_2026-12-10.txt"
COMPACT = "galaxy_system_compact_2026-12-11.txt"
NO_HEADING = "galaxy_system_no_heading_2026-12-12.txt"
NO_HEADING_COMPACT = "galaxy_system_no_heading_compact_2026-12-22.txt"
GATE = "galaxy_stargate_2026-12-09.txt"
NEBULA = "galaxy_system_nebula_2026-12-15.txt"
PLAYERS = "highscore_players_2026-12-09.txt"
ALLIANCES = "highscore_alliances_2026-12-09.txt"
DIPLOMACY = "diplomacy_2026-12-09.txt"
DETAIL = "planet_detail_2026-12-16.txt"


def parse(name):
    text = fixture_text(name)
    parser = detect(text)
    return parser.key, parser.parse(text)


def backdate(result, days):
    """Make a paste look older, then process it again (as ``reparse`` would)."""
    paste = result.paste
    Paste.objects.filter(pk=paste.pk).update(submitted_at=timezone.now() - timedelta(days=days))
    paste.refresh_from_db()
    return process(paste)


def system_text(owner_line="SpielerM\n[TAG]\nHomeworld\n1.066"):
    text = fixture_text(SYSTEM)
    return text.replace("SpielerM\n[TAG]\nHomeworld\n1.066", owner_line)


# --- parsers ------------------------------------------------------------------------------------


def test_galaxy_map_parser():
    key, result = parse(MAP)
    assert key == "galaxy_map"
    (record,) = result.records
    data = record.data
    assert data["galaxy"] == 3 and len(data["systems"]) == 120
    by_number = {s["system"]: s for s in data["systems"]}
    assert by_number[1]["status"] == "unknown"
    assert by_number[102]["status"] == "stargate"
    assert by_number[84]["features"] == ["Gelber Nebel"]
    assert by_number[114]["features"] == ["Grüner Nebel"]
    assert by_number[42]["own_planets"] == 1 and by_number[42]["features"] == []
    assert sum(s["status"] == "discovered" for s in data["systems"]) == 38
    assert not record.warnings


def test_solar_system_parser():
    key, result = parse(SYSTEM)
    assert key == "galaxy_system"
    (record,) = result.records
    data = record.data
    assert (data["galaxy"], data["system"], data["position_count"]) == (3, 42, 10)
    assert len(data["planets"]) == 10
    home = data["planets"][2]
    assert home == {
        "position": 3,
        "planet_type": "Gesteinsplanet",
        "object_type": "Heimatplanet",
        "owner": "SpielerM",
        "alliance_tag": "TAG",
        "alliance_rank": None,
        "planet_name": "Homeworld",
        "points": 1066,
    }
    assert all(not p["owner"] for p in data["planets"] if p["position"] != 3)
    assert not record.warnings


def test_solar_system_parser_nebula():
    """A system in a nebula names it after the positions line; the effects text is not a planet."""
    key, result = parse(NEBULA)
    assert key == "galaxy_system"
    (record,) = result.records
    data = record.data
    assert (data["galaxy"], data["system"], data["position_count"]) == (2, 114, 10)
    assert data["center"] == "STELLARES SYSTEM"
    assert data["features"] == ["Grüner Nebel"]
    assert [p["planet_type"] for p in data["planets"]][:4] == ["Gesteinsplanet", "Raumverzerrung", "Nichts", "Nichts"]
    assert not any(p["owner"] for p in data["planets"])
    assert not record.warnings


def test_solar_system_without_nebula_keeps_map_feature(member):
    """Only the nebula of a system view is a feature; a plain system view keeps what the map said."""
    key, result = parse(SYSTEM)
    assert result.records[0].data["features"] == []
    SolarSystem.objects.create(galaxy=3, system=42, feature="Gelber Nebel")
    submit(fixture_text(SYSTEM), member)
    system = SolarSystem.objects.get(galaxy=3, system=42)
    assert system.feature == "Gelber Nebel" and system.center == "STELLARES SYSTEM"


def test_older_system_view_fills_missing_center(member):
    """A newer API view names no central object; an older pasted page still fills it in."""
    submit(fixture_text(SYSTEM), member)
    system = SolarSystem.objects.get(galaxy=3, system=42)
    system.center = ""
    system.scanned_at = timezone.now() + timedelta(days=1)  # as if a newer API view came in
    system.save()
    paste = Paste.objects.get(parser_key="galaxy_system")
    process(paste)
    system.refresh_from_db()
    assert system.center == "STELLARES SYSTEM"
    assert paste.result[0]["status"] == "updated"
    process(paste)  # with a center stored, the older view is skipped as before
    assert paste.result[0]["status"] == "skipped"


def test_nebula_of():
    assert nebula_of("Grüner Nebel") == ("Grüner Nebel", "green")
    assert nebula_of("Sternentor, Violetter Nebel") == ("Violetter Nebel", "violet")
    assert nebula_of("Oranger Nebel") == ("Oranger Nebel", "orange")
    assert nebula_of("Rosa Nebel") == ("Rosa Nebel", "other")
    assert nebula_of("Sternentor") is None and nebula_of("") is None


def test_solar_system_parser_ship_count_and_rank():
    """Own planet with stationed ships ("8", "1") and the alliance rank "(HC)" after the tag."""
    key, result = parse(OWN)
    assert key == "galaxy_system"
    (record,) = result.records
    data = record.data
    assert (data["galaxy"], data["system"]) == (3, 42)
    assert len(data["planets"]) == 10
    assert data["planets"][7] == {
        "position": 8,
        "planet_type": "Gesteinsplanet",
        "object_type": "Heimatplanet",
        "owner": "SpielerM",
        "alliance_tag": "TAG",
        "alliance_rank": "hc",
        "planet_name": "Homeworld",
        "points": 1066,
    }
    assert [p["planet_type"] for p in data["planets"]][8:] == ["Gesteinsplanet", "Eisplanet"]
    assert all(not p["owner"] for p in data["planets"] if p["position"] != 8)
    assert not record.warnings


def test_solar_system_parser_compact_cells():
    """Table copied without line breaks: cells run together, as in some browsers."""
    key, result = parse(COMPACT)
    assert key == "galaxy_system"
    (record,) = result.records
    data = record.data
    assert (data["galaxy"], data["system"], data["position_count"]) == (2, 17, 10)
    assert data["center"] == "STELLARES SYSTEM"  # "Zentralstern" is only the caption
    assert len(data["planets"]) == 10
    assert data["planets"][6] == {
        "position": 7,
        "planet_type": "Gesteinsplanet",
        "object_type": "Heimatplanet",
        "owner": "SpielerM",
        "alliance_tag": "TAG",
        "alliance_rank": "hc",
        "planet_name": "Homeworld wohnt hier",
        "points": 1756,
    }
    assert [p["planet_type"] for p in data["planets"]][:3] == ["Gesteinsplanet", "Asteroidenfeld", "Eisplanet"]
    assert data["planets"][9]["planet_type"] == "Gravitative Anomalie"
    assert all(not p["owner"] for p in data["planets"] if p["position"] != 7)
    assert not record.warnings


def test_solar_system_copied_without_heading():
    """Copies that start below "Sonnensystem 3-86": at "Zentralstern" or only at "System 3-41"."""
    key, result = parse(NO_HEADING)
    assert key == "galaxy_system"
    (record,) = result.records
    data = record.data
    assert (data["galaxy"], data["system"], data["center"], data["position_count"]) == (3, 86, "STELLARES SYSTEM", 10)
    assert [(p["position"], p["owner"], p["alliance_rank"], p["points"]) for p in data["planets"] if p["owner"]] == [
        (8, "SpielerD", "hc", 1389)
    ]
    assert not record.warnings

    key, result = parse(NO_HEADING_COMPACT)
    assert key == "galaxy_system"
    (record,) = result.records
    data = record.data
    assert (data["galaxy"], data["system"], data["center"]) == (3, 41, "")  # no central object in the copy
    assert len(data["planets"]) == 10 and data["planets"][9]["planet_type"] == "Gasriese"
    assert [(p["position"], p["owner"], p["alliance_tag"], p["points"]) for p in data["planets"] if p["owner"]] == [
        (9, "SpielerC", "AllyC", 3007)
    ]
    assert not record.warnings


def test_solar_system_without_heading_keeps_known_center(member):
    SolarSystem.objects.create(galaxy=3, system=41, center="STELLARES SYSTEM")
    submit(fixture_text(NO_HEADING_COMPACT), member)
    solar = SolarSystem.objects.get(galaxy=3, system=41)
    assert solar.center == "STELLARES SYSTEM" and solar.scanned_at is not None
    home = Occupation.objects.get(planet__galaxy=3, planet__system=41, planet__position=9)
    assert (home.owner.name, home.points) == ("SpielerC", 3007)


def test_solar_system_compact_cells_stores_owner(member):
    submit(fixture_text(COMPACT), member)
    occupation = Occupation.objects.get(planet__galaxy=2, planet__system=17, planet__position=7)
    assert occupation.owner.name == "SpielerM"
    assert occupation.points == 1756
    assert Occupation.objects.filter(planet__galaxy=2, planet__system=17, owner__isnull=False).count() == 1


def test_solar_system_parser_planet_types_and_stargate():
    _, result = parse(TYPES)
    types = [p["planet_type"] for p in result.records[0].data["planets"]]
    assert types[:5] == ["Elektrosturm", "Asteroidenfeld", "Gesteinsplanet", "Gravitative Anomalie", "Eisplanet"]
    _, result = parse(GATE)
    data = result.records[0].data
    assert data["kind"] == "stargate" and data["planets"] == [] and data["system"] == 102


def test_highscore_parsers():
    key, result = parse(PLAYERS)
    assert key == "highscore"
    data = result.records[0].data
    assert data["category"] == "total" and data["complete"] and len(data["players"]) == 118
    first, second = data["players"][:2]
    assert first == {
        "rank": 1,
        "rank_change": None,
        "name": "Spieler001",
        "tag": "ALC",
        "alliance_rank": "hp",
        "points": 4456,
    }
    assert second["name"] == "SpielerA" and second["tag"] == "TAG"
    lone = next(p for p in data["players"] if p["name"] == "Spieler005")
    assert lone["tag"] == "" and lone["points"] == 2096
    member = next(p for p in data["players"] if p["name"] == "SpielerN")
    assert member["tag"] == "TAG" and member["alliance_rank"] == ""
    # the game marks the own row with "Du" glued to the name
    own = next(p for p in data["players"] if p.get("is_self"))
    assert (own["rank"], own["name"]) == (22, "SpielerM")
    assert not any(p["name"].endswith("Du") for p in data["players"])
    assert not result.warnings and not result.records[0].warnings


def test_highscore_from_bookmarklet_inner_text():
    """innerText (bookmarklet) has the headers in capitals by CSS: "RANG	SPIELER	ALLIANZ	GESAMTPUNKTE"."""
    key, result = parse("highscore_players_innertext_2026-12-22.txt")
    assert key == "highscore"
    data = result.records[0].data
    assert data["category"] == "total" and data["column"] == "Gesamtpunkte"
    assert data["complete"] and len(data["players"]) == 148
    assert data["players"][1] == {
        "rank": 2,
        "rank_change": None,  # copies before 2026-12-22 show no change
        "name": "Cryon",
        "tag": "IU",
        "alliance_rank": "hp",
        "points": 8431,
    }
    own = next(p for p in data["players"] if p.get("is_self"))
    assert (own["rank"], own["name"], own["tag"], own["alliance_rank"]) == (24, "SpielerM", "TAG", "hc")
    assert not result.warnings and not result.records[0].warnings


def test_highscore_ambiguous_self_marker_keeps_names():
    text = fixture_text(PLAYERS).replace("	Spieler005	", "	KuDu	")
    result = HighscoreParser().parse(text)
    record = result.records[0]
    names = [p["name"] for p in record.data["players"]]
    assert "SpielerMDu" in names and "KuDu" in names
    assert not any(p.get("is_self") for p in record.data["players"])
    assert "Mehrere Namen enden auf „Du“" in record.warnings[0]

    _, result = parse(ALLIANCES)
    alliances = result.records[0].data["alliances"]
    assert len(alliances) == 15
    assert alliances[1] == {
        "rank": 2,
        "rank_change": None,
        "tag": "TAG",
        "name": "Testallianz",
        "members": 14,
        "points": 20534,
        "avg_points": 1467,
    }


def test_diplomacy_parser():
    key, result = parse(DIPLOMACY)
    assert key == "diplomacy"
    data = result.records[0].data
    assert data["complete"]
    assert [(r["tag"], r["status"]) for r in data["relations"]] == [("ALC", "nap"), ("ALA", "nap")]
    assert data["relations"][0]["since"].startswith("2026-11-18T05:49")


# --- handlers -----------------------------------------------------------------------------------


def test_system_paste_stores_owners(member):
    result = submit(fixture_text(SYSTEM), member)
    assert result.paste.result[0]["status"] == "created"
    system = SolarSystem.objects.get(galaxy=3, system=42)
    assert system.discovered and system.position_count == 10 and system.scanned_by == member
    assert Planet.objects.filter(galaxy=3, system=42).count() == 10
    home = Occupation.objects.get(planet__galaxy=3, planet__system=42, planet__position=3)
    assert home.owner.name == "SpielerM" and home.owner.alliance.tag == "TAG" and home.points == 1066
    assert Planet.objects.get(galaxy=3, system=42, position=3).object_type == "Heimatplanet"
    assert Occupation.objects.filter(owner__isnull=True).count() == 9


def test_system_paste_with_ship_count_stores_owner_and_rank(member):
    submit(fixture_text(OWN), member)
    home = Occupation.objects.get(planet__galaxy=3, planet__system=42, planet__position=8)
    assert (home.owner.name, home.planet_name, home.points) == ("SpielerM", "Homeworld", 1066)
    assert home.owner.alliance.tag == "TAG" and home.owner.alliance_rank == "hc"
    assert Planet.objects.get(galaxy=3, system=42, position=8).planet_type == "Gesteinsplanet"


def test_owner_change_creates_event_and_old_paste_does_not_override(member):
    first = submit(fixture_text(SYSTEM), member)
    backdate(first, 3)
    submit(system_text("Spieler007\n[ALA]\nKolonie\n50"), member)
    occupation = Occupation.objects.get(planet__galaxy=3, planet__system=42, planet__position=3)
    assert occupation.owner.name == "Spieler007"
    (event,) = PlanetEvent.objects.all()
    assert (event.kind, event.old_owner, event.new_owner) == ("changed", "SpielerM", "Spieler007")

    process(first.paste)  # reparse of the older view
    occupation.refresh_from_db()
    assert occupation.owner.name == "Spieler007"
    assert first.paste.result[0]["status"] == "skipped"
    assert PlanetEvent.objects.count() == 1


def test_galaxy_map_never_forgets_discoveries(member, make_user):
    submit(fixture_text(MAP), member)
    assert SolarSystem.objects.filter(galaxy=3).count() == 120
    assert SolarSystem.objects.filter(galaxy=3, discovered=True).count() == 39
    gate = SolarSystem.objects.get(galaxy=3, system=102)
    assert gate.kind == "stargate" and gate.discovered
    assert SolarSystem.objects.get(galaxy=3, system=84).feature == "Gelber Nebel"
    other = make_user("anderer")
    text = fixture_text(MAP).replace("3-84\n✧ Entdeckt", "3-84\n· Unbekannt")
    submit(text, other)
    assert SolarSystem.objects.get(galaxy=3, system=84).discovered


def test_rankings_update_players_and_alliances(member):
    submit(fixture_text(SYSTEM), member)
    submit(fixture_text(PLAYERS), member)
    submit(fixture_text(ALLIANCES), member)
    assert Player.objects.count() == 118  # SpielerM from the system view is the same player
    top = Player.objects.get(name="Spieler001")
    assert (top.rank, top.points, top.alliance.tag, top.alliance_rank) == (1, 4456, "ALC", "hp")
    assert PlayerScore.objects.filter(category="total").count() == 118
    assert Player.objects.get(name="Spieler005").alliance is None
    own = Alliance.objects.get(tag="TAG")
    assert (own.name, own.member_count, own.points, own.rank) == ("Testallianz", 14, 20534, 2)
    assert Alliance.objects.count() == 15


def test_alliance_ranking_keeps_a_score_history(member, member_client):
    result = submit(fixture_text(ALLIANCES), member)
    assert AllianceScore.objects.count() == 15
    own = Alliance.objects.get(tag="TAG")
    score = own.scores.get()
    assert (score.points, score.avg_points, score.member_count, score.rank) == (20534, 1467, 14, 2)

    process(result.paste)  # reparse adds nothing
    assert AllianceScore.objects.count() == 15

    text = fixture_text(ALLIANCES).replace("20.534", "19.000").replace("20534", "19000")
    older = Paste.objects.create(raw_text=text, submitted_by=member)
    Paste.objects.filter(pk=older.pk).update(submitted_at=timezone.now() - timedelta(days=3))
    older.refresh_from_db()
    process(older)  # an older ranking, re-parsed, fills the history
    assert own.scores.count() == 2
    own.refresh_from_db()
    assert own.points == 20534  # the newer ranking stays current

    page = member_client.get(own.get_absolute_url()).content.decode()
    assert "Punkteverlauf" in page and "polyline" in page


def test_ranking_removes_player_created_from_self_marker(member):
    stale = Player.objects.create(name="SpielerMDu", rank=22)
    submit(fixture_text(PLAYERS), member)
    assert not Player.objects.filter(pk=stale.pk).exists()
    assert Player.objects.get(name="SpielerM").rank == 22


def test_diplomacy_needs_manager(member, admin_user):
    result = submit(fixture_text(DIPLOMACY), member)
    assert result.paste.result[0]["status"] == "skipped"
    assert not Alliance.objects.exclude(status="").exists()

    old_war = Alliance.objects.create(tag="ALZ", status="war", status_updated_at=timezone.now() - timedelta(days=5))
    Paste.objects.all().delete()
    result = submit(fixture_text(DIPLOMACY), admin_user)
    assert result.paste.result[0]["status"] == "updated"
    assert set(Alliance.objects.filter(status="nap").values_list("tag", flat=True)) == {"ALA", "ALC"}
    old_war.refresh_from_db()
    assert old_war.status == ""  # complete list: the war has ended


# --- reservations -------------------------------------------------------------------------------


@pytest.fixture
def free_planet(member):
    submit(fixture_text(SYSTEM), member)
    return Planet.objects.get(galaxy=3, system=42, position=5)


def test_member_reserves_free_planet(member_client, member, free_planet, make_user):
    url = reverse("reservation_create")
    response = member_client.post(url, {"planet": free_planet.pk, "note": "für Kolonie 2"})
    assert response.status_code == 302
    reservation = Reservation.objects.get()
    assert reservation.user == member and reservation.is_active
    expected = timezone.now() + timedelta(days=SiteSettings.load().reservation_days)
    assert abs((reservation.expires_at - expected).total_seconds()) < 60

    other = make_user("zweiter")
    member_client.force_login(other)
    member_client.post(url, {"planet": free_planet.pk})
    assert Reservation.objects.count() == 1  # already reserved
    member_client.post(reverse("reservation_release", args=[reservation.pk]))
    reservation.refresh_from_db()
    assert reservation.is_active  # not their reservation


def test_occupied_planet_cannot_be_reserved(member_client, free_planet):
    home = Planet.objects.get(galaxy=3, system=42, position=3)
    member_client.post(reverse("reservation_create"), {"planet": home.pk})
    assert not Reservation.objects.exists()


def test_guest_cannot_reserve(client, guest, free_planet):
    client.force_login(guest)
    response = client.post(reverse("reservation_create"), {"planet": free_planet.pk})
    assert response.status_code == 403


def test_colonising_ends_reservation(member, free_planet):
    reservation = Reservation.objects.create(
        planet=free_planet,
        user=member,
        created_by=member,
        expires_at=timezone.now() + timedelta(days=7),
    )
    Reservation.objects.filter(pk=reservation.pk).update(created_at=timezone.now() - timedelta(hours=1))
    text = fixture_text(SYSTEM)
    rows = text.split("\n5\n", 1)
    rows[1] = rows[1].replace("—\nUnbesetzt\n—\n—\n—", "Kolonie\nSpieler009\n[ALB]\nNeuland\n10", 1)
    result = submit("\n5\n".join(rows), member)
    assert "Reservierung" in result.paste.result[0]["message"]
    reservation.refresh_from_db()
    assert not reservation.is_active and reservation.release_reason == "besiedelt von Spieler009"
    assert PlanetEvent.objects.get().kind == "colonized"


def test_manager_reserves_for_others_and_releases(client, make_user, free_planet):
    hc = make_user("SpielerG")
    hc.game_rank = "hc"
    hc.save()
    target = make_user("SpielerD")
    client.force_login(hc)
    client.post(reverse("reservation_create"), {"planet": free_planet.pk, "user": target.pk})
    reservation = Reservation.objects.get()
    assert reservation.user == target and reservation.created_by == hc
    client.post(reverse("reservation_release", args=[reservation.pk]))
    reservation.refresh_from_db()
    assert not reservation.is_active


# --- views --------------------------------------------------------------------------------------


@pytest.fixture
def universe(member, admin_user):
    for name in (MAP, SYSTEM, TYPES, GATE, PLAYERS, ALLIANCES):
        submit(fixture_text(name), member)
    submit(fixture_text(DIPLOMACY), admin_user)
    site = SiteSettings.load()
    site.alliance_tag = "TAG"
    site.save()


def test_overview_and_system_pages(member_client, universe):
    body = member_client.get(reverse("universe_overview")).content.decode()
    assert "Galaxie 3" in body and "Sternentor" in body
    response = member_client.get(reverse("system_detail", args=[3, 42]))
    body = response.content.decode()
    assert "SpielerM" in body and "dip-own" in body and "reservieren" in body
    assert member_client.get(reverse("system_detail", args=[3, 102])).status_code == 200
    assert member_client.get(reverse("system_detail", args=[9, 9])).status_code == 200


def test_system_page_without_data(member_client):
    """Stepping to a neighbouring system without data shows an empty page, not a 404."""
    body = member_client.get(reverse("system_detail", args=[3, 43])).content.decode()
    assert "noch keine Daten" in body
    assert reverse("system_detail", args=[3, 42]) in body and reverse("system_detail", args=[3, 44]) in body
    Galaxy.objects.create(number=3, system_count=43)
    body = member_client.get(reverse("system_detail", args=[3, 43])).content.decode()
    assert reverse("system_detail", args=[3, 44]) not in body  # last system: no "next" link
    assert member_client.get(reverse("system_detail", args=[3, 44])).status_code == 404
    assert member_client.get(reverse("system_detail", args=[3, 0])).status_code == 404


def test_stargate_page_without_hint(member, member_client):
    """A pasted stargate system has no planet rows, but it is not a system without data."""
    submit(fixture_text(GATE), member)
    gate = SolarSystem.objects.get(kind="stargate")
    body = member_client.get(reverse("system_detail", args=[gate.galaxy, gate.system])).content.decode()
    assert "Sternentor" in body
    assert "noch keine Daten" not in body


def test_nebula_system_page(member, member_client):
    submit(fixture_text(NEBULA), member)
    system = SolarSystem.objects.get(galaxy=2, system=114)
    assert system.feature == "Grüner Nebel" and system.nebula == ("Grüner Nebel", "green")
    body = member_client.get(reverse("system_detail", args=[2, 114])).content.decode()
    assert '<span class="badge nebula-green" title="Grüner Nebel. Entstehung: Eisdichte 0 bis +50 %' in body
    assert "nebula-green" not in body.split("Nichts")[0].rsplit("<tr", 1)[-1]  # nothing is no planet


def test_scan_progress_map(member, member_client):
    """Free planets that can be geo-scanned count; occupied ones and anomalies do not."""
    submit(fixture_text(NEBULA), member)  # 2:114: six free planets that can be scanned
    submit(fixture_text(SYSTEM), member)  # 3:42: home planet on 3, nine free planets
    progress = scan_progress()
    assert progress[(2, 114)] == [0, 6]
    assert progress[(3, 42)] == [0, 9]  # the home planet does not count
    body = member_client.get(reverse("universe_overview"), {"ansicht": "scans"}).content.decode()
    grid = body.split('<div class="tm-legend')[0]
    assert 'class="sys age-old' in grid and "0/6 freie Planeten gescannt" in grid
    assert "noch kein Geoscan" in body
    assert "freie Planeten gescannt" not in member_client.get(reverse("universe_overview")).content.decode()


def test_scan_state():
    seen = SolarSystem(galaxy=1, system=1, discovered=True, scanned_at=timezone.now())
    assert scan_state(seen, [3, 3]) == "age-fresh"
    assert scan_state(seen, None) == "age-fresh"  # nothing to scan
    assert scan_state(seen, [1, 3]) == "age-medium"
    assert scan_state(seen, [0, 3]) == "age-old"
    assert scan_state(None, [1, 1]) == "age-medium"  # geo scans, but no system view
    assert scan_state(SolarSystem(discovered=True), None) == "known"
    assert scan_state(None, None) == "unknown"


def test_political_map(member_client, universe):
    body = member_client.get(reverse("universe_overview"), {"ansicht": "politik"}).content.decode()
    assert 'class="sys pol-own' in body and "andere besiedelt" in body
    assert "age-fresh" not in body.split('<div class="tm-legend')[0]
    body = member_client.get(reverse("universe_overview"), {"ansicht": "quatsch"}).content.decode()
    assert "pol-own" not in body.split('<div class="tm-legend')[0]


def test_statistics(member_client, universe):
    response = member_client.get(reverse("universe_statistics"))
    assert response.status_code == 200
    galaxies = {g["number"]: g for g in response.context["galaxies"]}
    colonies = Occupation.objects.filter(owner__isnull=False)
    g3 = galaxies[3]
    assert g3["colonies"] == colonies.filter(planet__galaxy=3).count() > 0
    assert g3["known"] >= g3["viewed"] >= 1 and g3["size"] >= g3["known"]
    assert g3["known_pct"] == round(100 * g3["known"] / g3["size"], 1)
    alliances = response.context["alliances"]
    assert sum(row["colonies"] for row in alliances) == colonies.count()
    assert round(sum(row["colony_pct"] for row in alliances)) == 100
    own = next(row for row in alliances if row["dip"] == "own")
    assert own["alliance"].tag == "TAG" and own["per_galaxy"]
    assert "Statistik" in response.content.decode()


def test_member_planets(member_client, make_user, universe):
    owner = Occupation.objects.filter(owner__isnull=False).select_related("owner", "planet").first()
    user = make_user(owner.owner.name.upper())  # matched case-insensitively
    make_user("ohneplanet")
    response = member_client.get(reverse("member_planets"))
    rows = dict((member.username, planets) for member, planets in response.context["rows"])
    assert owner.planet.coords in [o.planet.coords for o in rows[user.username]]
    assert rows["ohneplanet"] == []
    assert "kein Planet bekannt" in response.content.decode()


def test_statistics_empty(member_client):
    body = member_client.get(reverse("universe_statistics")).content.decode()
    assert "Noch keine Galaxiedaten" in body and "Noch keine Kolonien" in body


def test_political_state_priority():
    from universe.views import political_state

    assert political_state({"nap", "war", "own"}, 3) == "war"
    assert political_state({"ally", "nap"}, 2) == "ally"
    assert political_state(set(), 1) == "neutral"
    assert political_state(set(), 0) == ""


def test_player_list_filters(member_client, universe):
    url = reverse("player_list")
    body = member_client.get(url).content.decode()
    assert body.index("Spieler001") < body.index("Spieler003")
    body = member_client.get(url, {"status": "own"}).content.decode()
    assert "SpielerA" in body and "Spieler001" not in body
    body = member_client.get(url, {"status": "nap"}).content.decode()
    assert "Spieler001" in body and "SpielerA" not in body
    body = member_client.get(url, {"galaxy": 3, "sort": "planets"}).content.decode()
    assert "SpielerM" in body and "3:42:3" in body
    response = member_client.get(url, {"q": "spielerm"}, HTTP_HX_REQUEST="true")
    assert "<html" not in response.content.decode() and "SpielerM" in response.content.decode()
    player = Player.objects.get(name="SpielerM")
    assert "Homeworld" in member_client.get(reverse("player_detail", args=[player.pk])).content.decode()


def test_player_list_sorts_ties_by_rank_and_names_without_case(member_client):
    for name, points, rank in [("javes", 0, 135), ("Xer0o", 0, 141), ("hypa", 0, 134), ("Patsch", 0, 136)]:
        Player.objects.create(name=name, points=points, rank=rank)
    Player.objects.create(name="anna")  # no ranking data: last
    url = reverse("player_list")
    names = [p.name for p in member_client.get(url).context["page"]]
    assert names == ["hypa", "javes", "Patsch", "Xer0o", "anna"]
    names = [p.name for p in member_client.get(url, {"sort": "name"}).context["page"]]
    assert names == ["anna", "hypa", "javes", "Patsch", "Xer0o"]


def test_alliance_pages_and_status_permissions(member_client, member, universe, make_user, client):
    body = member_client.get(reverse("alliance_list")).content.decode()
    assert "Testallianz" in body and "NAP" in body
    target = Alliance.objects.get(tag="ALB")
    assert member_client.get(reverse("alliance_detail", args=[target.pk])).status_code == 200
    url = reverse("alliance_status", args=[target.pk])
    assert member_client.post(url, {"status": "war"}).status_code == 403
    hp = make_user("SpielerA")
    hp.game_rank = "hp"
    hp.save()
    client.force_login(hp)
    client.post(url, {"status": "war", "status_note": "seit Überfall"})
    target.refresh_from_db()
    assert target.status == "war" and target.status_note == "seit Überfall"


def test_scan_list_occupancy_filter(member_client, member, universe):
    submit(fixture_text("synthetic_geo_report_new.txt"), member)
    planet = Planet.objects.filter(latest_geoscan__isnull=False).first()
    url = reverse("scan_list")
    assert planet.coords in member_client.get(url, {"occupancy": "free"}).content.decode()
    assert planet.coords not in member_client.get(url, {"occupancy": "taken"}).content.decode()
    Reservation.objects.create(planet=planet, user=member, created_by=member, expires_at=timezone.now() + timedelta(1))
    body = member_client.get(url).content.decode()
    assert "★ mitglied" in body
    assert planet.coords not in member_client.get(url, {"occupancy": "unreserved"}).content.decode()
    assert "reserviert" in member_client.get(planet.get_absolute_url()).content.decode()


# --- planet detail view -------------------------------------------------------------------------


def detail_text(**replace):
    text = fixture_text(DETAIL)
    for old, new in replace.items():
        text = text.replace(old.replace("_", " "), new)
    return text


def test_planet_detail_parser():
    key, result = parse(DETAIL)
    assert key == "planet_detail"
    (record,) = result.records
    data = record.data
    assert (data["galaxy"], data["system"], data["position"]) == (3, 42, 3)
    assert (data["planet_name"], data["planet_type"], data["occupied"], data["own"]) == (
        "Homeworld",
        "Gesteinsplanet",
        True,
        True,
    )
    assert (data["owner"], data["alliance_tag"], data["alliance_rank"]) == ("SpielerM", "TAG", "hc")
    assert data["geo"] == {
        "status": "Erkundet",
        "life_conditions": 100.0,
        "chemische_elemente": "Kein begrenztes Vorkommen",
    }
    assert not record.warnings and not data["extra"]


def test_planet_detail_stores_owner_and_keeps_points(member):
    submit(fixture_text(SYSTEM), member)  # SpielerM [TAG] owns 3:42:3 with 1.066 points
    result = submit(fixture_text(DETAIL), member)
    assert result.paste.result[0]["status"] == "updated"
    home = Occupation.objects.get(planet__galaxy=3, planet__system=42, planet__position=3)
    assert (home.owner.name, home.planet_name, home.points) == ("SpielerM", "Homeworld", 1066)
    assert home.owner.alliance_rank == "hc" and home.paste == result.paste
    assert not PlanetEvent.objects.exists()


def test_planet_detail_of_unknown_planet(member):
    result = submit(fixture_text(DETAIL), member)
    assert result.paste.result[0]["status"] == "created"
    planet = Planet.objects.get(galaxy=3, system=42, position=3)
    assert planet.planet_type == "Gesteinsplanet" and planet.occupation.owner.alliance.tag == "TAG"
    assert planet.occupation.points is None


def test_planet_detail_owner_change_and_free_planet(member):
    submit(fixture_text(SYSTEM), member)
    other = detail_text(SpielerM="Spieler007", **{"[TAG]\nHC": "[ALA]"})
    submit(other.replace("🏠 Dein Planet\n", ""), member)
    occupation = Occupation.objects.get(planet__galaxy=3, planet__system=42, planet__position=3)
    assert occupation.owner.name == "Spieler007" and occupation.points is None
    assert PlanetEvent.objects.get().kind == "changed"

    free = fixture_text(DETAIL).replace("Besetzungsstatus: Besetzt", "Besetzungsstatus: Unbesetzt")
    free = free.split("🏠")[0] + "Detailansicht schließen\n"
    submit(free, member)
    occupation.refresh_from_db()
    assert occupation.owner is None and occupation.planet_name == ""
    assert PlanetEvent.objects.filter(kind="abandoned").exists()


def test_planet_detail_unclear_status_keeps_owner(member):
    submit(fixture_text(SYSTEM), member)
    text = fixture_text(DETAIL).replace("Besetzungsstatus: Besetzt", "Besetzungsstatus: Umkämpft")
    result = submit(text, member)
    assert "Unbekannter Besetzungsstatus" in str(result.paste.result)
    home = Occupation.objects.get(planet__galaxy=3, planet__system=42, planet__position=3)
    assert home.owner.name == "SpielerM"


def test_older_planet_detail_does_not_override(member):
    detail = submit(fixture_text(DETAIL), member)
    backdate(detail, 2)
    submit(system_text("Spieler007\n[ALA]\nKolonie\n50"), member)
    process(detail.paste)
    occupation = Occupation.objects.get(planet__galaxy=3, planet__system=42, planet__position=3)
    assert occupation.owner.name == "Spieler007"
    assert detail.paste.result[0]["status"] == "skipped"
