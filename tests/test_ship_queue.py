"""Ships in the build queue of the members' planets (game API)."""

from datetime import datetime, timedelta

import pytest
from django.urls import reverse
from django.utils import timezone

from core.models import SiteSettings
from ingest.parsers.api_player import ApiConstructionStatusParser
from ingest.services import submit
from mcp.tools import TOOLS, Context
from scans.models import Planet
from techtree.models import MemberPlanet
from techtree.ship_queue import ship_queue

from .helpers import fixture_text

SHIPS = "api_construction_status_ships_2026-12-29.json"
BUILD_TIME = timedelta(minutes=84)


def test_parser_groups_the_ships_of_an_order():
    result = ApiConstructionStatusParser().parse(fixture_text(SHIPS))
    assert len(result.warnings) == 1  # only the note on the unofficial API
    colony, home = result.records[0].data["planets"]
    (scouts,) = colony["ships"]
    assert (scouts["game_id"], scouts["order_id"], scouts["yard"]) == ("scout", 128, "kleine_planetare_werft")
    # the first of nine is done and no longer listed
    assert (scouts["ordered"], scouts["done"], len(scouts["running"]), scouts["waiting"]) == (9, 1, 1, 7)
    assert scouts["unit_seconds"] == BUILD_TIME.total_seconds()
    (transporters,) = home["ships"]
    assert (transporters["ordered"], transporters["done"], len(transporters["running"])) == (3, 0, 3)
    assert "0 Gebäude und 11 Schiffe" in result.records[0].label


def _order(**values):
    order = {"name": "Scout", "yard_name": "kleine planetare Werft", "ordered": 9, "done": 1, "waiting": 7}
    return {**order, "running": ["2026-12-29T06:17:32+01:00"], "unit_seconds": 5040, **values}


def test_waiting_ships_follow_one_after_another():
    """The real order ended its ninth ship at 16:05:32."""
    first = datetime.fromisoformat("2026-12-29T06:17:32+01:00")
    (state,) = ship_queue([_order()], first - timedelta(minutes=1))
    assert (state.done, state.running, state.waiting, state.next_at) == (1, 1, 7, first)
    assert state.ends_at == datetime.fromisoformat("2026-12-29T16:05:32+01:00") and state.estimated
    (later,) = ship_queue([_order()], first + 2 * BUILD_TIME)
    assert (later.done, later.running, later.waiting) == (4, 1, 4)
    assert ship_queue([_order()], state.ends_at) == []


def test_order_without_a_running_ship_and_old_entries():
    now = timezone.now()
    (state,) = ship_queue([_order(running=[], unit_seconds=None, waiting=8)], now)
    assert (state.waiting, state.running, state.next_at, state.ends_at) == (8, 0, None, None)
    assert ship_queue([{"id": "284", "shipId": "scout"}], now) == []  # stored raw before 2026-12-29


@pytest.mark.django_db
def test_pages_and_mcp(member, member_client, monkeypatch):
    submit(fixture_text(SHIPS), member)
    now = datetime.fromisoformat("2026-12-29T05:00:00+01:00")
    monkeypatch.setattr(timezone, "now", lambda: now)
    page = member_client.get(reverse("member_constructions")).content.decode()
    assert "8 × Scout" in page and "ca. 29.12. 16:05" in page and "3 × Systrans" in page
    Planet.objects.create(galaxy=3, system=42, position=3)
    detail = member_client.get(reverse("planet_detail", args=[3, 42, 3])).content.decode()
    assert "Schiffe im Bau" in detail and "3 × Systrans" in detail
    ctx = Context(user=member, site=SiteSettings.load(), base_url=str)
    planets = {p["coords"]: p for p in TOOLS["member_constructions"].run(ctx, {})["planets"]}
    (ship,) = planets["3:42:3"]["ships"]
    assert (ship["in_progress"], ship["waiting"], ship["last_finish_estimated"]) == (3, 0, False)
    assert MemberPlanet.objects.get(game_id=136).queue_ships[0]["yard_name"]
