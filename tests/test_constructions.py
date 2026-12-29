"""Build queues and buildings per planet from the game API (sent by the userscript)."""

import json
from datetime import timedelta

import pytest
from django.core.cache import cache
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from accounts.models import ApiToken
from core.models import SiteSettings
from ingest.models import Paste
from ingest.parsers.api_player import (
    CAPTURE_KEY,
    ApiConstructionStatusParser,
    ApiPlanetBuildingsParser,
    ApiPlanetMovementsParser,
)
from ingest.parsers.base import detect
from ingest.services import process, submit
from mcp.tools import TOOLS, Context, ToolError
from scans.models import Planet
from techtree.models import Construction, MemberPlanet, PlanetBuilding

from .helpers import fixture_text

pytestmark = pytest.mark.django_db

QUEUE = "api_construction_status_2026-12-23.json"
BUILDINGS = "api_planet_buildings_2026-12-23.json"
MOVEMENTS = "api_planet_movements_2026-12-23.json"
API = "https://api.iceuniverse.de"


@pytest.fixture(autouse=True)
def _clear_rate_limit():
    cache.clear()
    yield
    cache.clear()


def send(plain, name, path):
    body = json.dumps({"url": API + path, "text": fixture_text(name)})
    headers = {"Authorization": f"Bearer {plain}"}
    return Client().post(reverse("capture"), body, content_type="application/json", headers=headers)


def wrapped(name, url):
    return json.dumps({CAPTURE_KEY: {"url": url}, "response": fixture_text(name)})


# --- parsers -----------------------------------------------------------------------------------


def test_construction_status_parser():
    text = fixture_text(QUEUE)
    assert detect(text).key == "api_construction_status"
    (record,) = ApiConstructionStatusParser().parse(text).records
    colony, home = record.data["planets"]
    assert (colony["game_id"], colony["name"], colony["coords"], colony["slots"]) == (136, "Colony", [3, 41, 8], 2)
    assert (home["game_id"], home["name"], home["coords"]) == (27, "Homeworld", [3, 42, 3])
    first = colony["buildings"][0]
    assert (first["game_id"], first["name"], first["level"], first["cancellable"]) == (
        "kleines_stahlwerk",
        "kleines Stahlwerk",
        1,
        True,
    )
    assert first["refund"] == {"Eisen": 150, "Stahl": 50, "Energie": 50}
    assert first["completes_at"] - first["started_at"] == timedelta(hours=3)
    assert [b["name"] for b in home["buildings"]] == ["Tauchsieder MK4", "Mondbergwerk"]
    assert home["ships"] == []


def test_planet_buildings_need_the_url():
    plain = fixture_text(BUILDINGS)
    assert detect(plain).key == "api_planet_buildings"
    result = ApiPlanetBuildingsParser().parse(plain)
    assert result.records == [] and "nennt ihren Planeten nicht" in result.warnings[-1]

    text = wrapped(BUILDINGS, "/planet-buildings?planetId=27")
    assert detect(text).key == "api_planet_buildings"
    (record,) = ApiPlanetBuildingsParser().parse(text).records
    data = record.data
    assert (data["planet_game_id"], data["slots"]) == (27, 2)
    rows = {row["game_id"]: row for row in data["buildings"]}
    assert len(rows) == 36 and sum(row["count"] + row["in_progress"] for row in rows.values()) == 200
    assert {k: rows["tauchsieder_mk4"][k] for k in ("count", "active", "in_progress")} == {
        "count": 11,
        "active": 11,
        "in_progress": 1,
    }
    assert (rows["mondbergwerk"]["count"], rows["mondbergwerk"]["in_progress"]) == (2, 1)
    assert rows["energielager"]["level"] == 3


def test_own_planet_movements_are_only_counted():
    text = wrapped(MOVEMENTS, "/fleet/planet-movements?planetId=27")
    assert detect(text).key == "api_planet_movements"
    result = ApiPlanetMovementsParser().parse(text)
    assert result.records[0].data == {
        "coords": [3, 42, 3],
        "own": 6,
        "foreign": [],
        "warning_minutes": 60,
        "scanners": 0,
    }
    assert len(result.warnings) == 1  # only the note on the unofficial API

    data = json.loads(fixture_text(MOVEMENTS))
    data["movements"].append({"own": False, "mission": "attack", "departure": "3-50-1", "shipCount": 7})
    result = ApiPlanetMovementsParser().parse(json.dumps(data))
    (foreign,) = result.records[0].data["foreign"]
    assert (foreign["mission"], foreign["origin"], foreign["arrival_at"]) == ("attack", [3, 50, 1], None)
    assert "neuen Feldern" in result.warnings[-1] and "shipCount" in result.warnings[-1]


# --- userscript and handlers -------------------------------------------------------------------


def test_userscript_stores_queue_and_buildings(member):
    _, plain = ApiToken.create(user=member, name="t")
    answer = send(plain, BUILDINGS, "/planet-buildings?planetId=27").json()
    assert answer["ok"] and answer["parser"] == "api_planet_buildings"
    paste = Paste.objects.get(pk=answer["paste"])
    assert json.loads(paste.raw_text)[CAPTURE_KEY] == {"url": "/planet-buildings?planetId=27"}
    assert json.loads(paste.raw_text)["response"] == fixture_text(BUILDINGS).strip()  # kept as received
    planet = MemberPlanet.objects.get(user=member, game_id=27)
    assert planet.name == "" and planet.coords == ""  # known by id only until the construction status
    assert PlanetBuilding.objects.filter(planet=planet).count() == 36

    assert send(plain, QUEUE, "/planet/construction-status").json()["parser"] == "api_construction_status"
    planet.refresh_from_db()
    assert (planet.name, planet.coords, planet.slots) == ("Homeworld", "3:42:3", 2)
    assert list(planet.constructions.values_list("name", flat=True)) == ["Tauchsieder MK4", "Mondbergwerk"]
    assert MemberPlanet.objects.get(game_id=136).constructions.count() == 2

    moved = send(plain, MOVEMENTS, "/fleet/planet-movements?planetId=27").json()
    assert moved["parser"] == "api_planet_movements" and moved["status"] == "ok"


def test_an_older_response_does_not_replace_a_newer_one(member):
    older = submit(fixture_text(QUEUE), member).paste
    data = json.loads(fixture_text(QUEUE))
    data["planets"][1]["buildings"] = []
    newer = submit(json.dumps(data), member).paste
    Paste.objects.filter(pk=older.pk).update(submitted_at=newer.submitted_at - timedelta(hours=1))
    older.refresh_from_db()
    process(older)  # reparse of the older queue
    assert MemberPlanet.objects.get(game_id=27).constructions.count() == 0
    assert MemberPlanet.objects.get(game_id=136).constructions.count() == 2  # as in the newer one

    submit(wrapped(BUILDINGS, "/planet-buildings?planetId=27"), member)
    planet = MemberPlanet.objects.get(game_id=27)
    PlanetBuilding.objects.filter(planet=planet).delete()
    MemberPlanet.objects.filter(pk=planet.pk).update(buildings_seen_at=timezone.now() + timedelta(hours=1))
    process(Paste.objects.get(parser_key="api_planet_buildings"))
    assert PlanetBuilding.objects.filter(planet=planet).count() == 0


# --- pages and MCP -----------------------------------------------------------------------------


@pytest.fixture
def member_data(member):
    submit(fixture_text(QUEUE), member)
    submit(wrapped(BUILDINGS, "/planet-buildings?planetId=27"), member)


def test_queue_state_counts_running_waiting_and_free_slots(member_data):
    from techtree.views import queue_state

    colony = MemberPlanet.objects.get(game_id=136)
    first, second = colony.constructions.all()
    state = queue_state(colony, first.started_at + timedelta(minutes=1))
    assert (state["running"], state["waiting"], state["free"]) == ([first], [second], 0)
    assert state["queue_ends_at"] == second.completes_at
    later = queue_state(colony, second.completes_at + timedelta(minutes=1))
    assert (later["running"], later["finished"], later["free"], later["queue_ends_at"]) == (
        [],
        [first, second],
        2,
        None,
    )


def test_pages(member_data, member_client, client, guest):
    page = member_client.get(reverse("member_constructions")).content.decode()
    assert "Bauschleifen der Mitglieder" in page and "Tauchsieder MK4" in page and "3:41:8" in page

    buildings = member_client.get(reverse("member_buildings")).content.decode()
    assert "Pro Planet" in buildings and "Homeworld (3:42:3)" in buildings

    Planet.objects.create(galaxy=3, system=42, position=3)
    detail = member_client.get(reverse("planet_detail", args=[3, 42, 3])).content.decode()
    assert "Gebäude von mitglied" in detail and "36 Gebäudearten" in detail and "Bauschleife" in detail

    client.force_login(guest)
    assert client.get(reverse("member_constructions")).status_code == 403
    assert "Bauschleife (" not in client.get(reverse("planet_detail", args=[3, 42, 3])).content.decode()


def test_mcp_tools(member_data, member, guest):
    ctx = Context(user=member, site=SiteSettings.load(), base_url=str)
    found = TOOLS["member_constructions"].run(ctx, {})
    planets = {p["coords"]: p for p in found["planets"]}
    assert set(planets) == {"3:41:8", "3:42:3"} and planets["3:42:3"]["slots"] == 2
    entries = planets["3:42:3"]["building"] + planets["3:42:3"]["waiting"]
    assert {e["building"] for e in entries} <= {"Tauchsieder MK4", "Mondbergwerk"}

    mine = TOOLS["member_buildings"].run(ctx, {"building": "Mondbergwerk"})
    (entry,) = [b for b in mine["buildings"] if b["building"] == "Mondbergwerk"]
    assert entry["planets"] == [
        {
            "member": member.username,
            "planet": "Homeworld",
            "coords": "3:42:3",
            "count": 2,
            "active": 2,
            "in_progress": 1,
            "seen_at": entry["planets"][0]["seen_at"],
        }
    ]
    with pytest.raises(ToolError):
        TOOLS["member_constructions"].run(Context(user=guest, site=SiteSettings.load(), base_url=str), {})
    assert Construction.objects.count() == 4
