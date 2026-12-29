"""Fleets of other players at the members' planets (``/fleet/planet-movements``)."""

import json
from datetime import datetime, timedelta

import pytest
from django.urls import reverse
from django.utils import timezone

from core.models import SiteSettings
from fleet.incoming import incoming
from fleet.models import ForeignFleet, PlanetWatch
from ingest.models import Paste
from ingest.parsers.api_player import ApiPlanetMovementsParser
from ingest.services import process, submit
from mcp.tools import TOOLS, Context
from scans.models import Planet
from universe.models import Occupation, Player

from .helpers import fixture_text

pytestmark = pytest.mark.django_db

FOREIGN = "api_planet_movements_foreign_2026-12-25.json"
NOW = datetime.fromisoformat("2026-12-25T17:01:00+01:00")


def response(**changes):
    data = json.loads(fixture_text(FOREIGN))
    data["movements"][0].update(changes)
    return json.dumps(data)


@pytest.fixture
def clock(monkeypatch):
    monkeypatch.setattr(timezone, "now", lambda: NOW)


def test_parser():
    result = ApiPlanetMovementsParser().parse(fixture_text(FOREIGN))
    assert len(result.warnings) == 1  # only the note on the unofficial API
    data = result.records[0].data
    assert (data["coords"], data["own"], data["warning_minutes"], data["scanners"]) == ([3, 42, 3], 0, 120, 1)
    first, transfer, unloading = data["foreign"]
    assert (first["origin"], first["origin_name"], first["mission"]) == ([3, 44, 2], "PlanetB", "Transport")
    assert first["arrival_at"] == datetime.fromisoformat("2026-12-25T17:58:28+01:00")
    assert transfer["mission"] == "Schiffsübergabe" and unloading["unloading"]


def test_page_shows_the_owner_and_no_alarm_for_the_own_alliance(member, member_client, clock):
    submit(fixture_text(FOREIGN), member)
    planet = Planet.objects.create(galaxy=3, system=44, position=2)
    owner = Player.by_name("SpielerB")
    Occupation.objects.create(planet=planet, owner=owner, seen_at=NOW)
    unloading, first, _ = incoming(NOW)
    assert unloading.unloading and first.owner == owner and not first.suspicious
    page = member_client.get(reverse("incoming_fleets")).content.decode()
    assert "SpielerB" in page and "eigene Allianz" in page and "120 min" in page and "Wer kann helfen?" not in page
    assert "Fremde Flotte im Anflug" not in member_client.get(reverse("home")).content.decode()
    assert len(incoming(NOW + timedelta(hours=1))) == 1  # the others have arrived


def test_a_hostile_fleet_raises_the_alarm(member, member_client, guest, clock):
    submit(response(diplomacy="war", mission="attack"), member)
    page = member_client.get(reverse("incoming_fleets")).content.decode()
    assert "Krieg" in page and "attack" in page
    assert "?target=3:42:3&amp;arrive_by=2026-12-25T17:58" in page
    assert member_client.get(reverse("who_can_reach"), {"target": "3:42:3", "arrive_by": "2026-12-25T17:58"}).context[
        "arrive_by"
    ]
    assert "Fremde Flotte im Anflug" in member_client.get(reverse("home")).content.decode()
    ctx = Context(user=member, site=SiteSettings.load(), base_url=str)
    found = TOOLS["incoming_fleets"].run(ctx, {})
    assert [f["suspicious"] for f in found["fleets"]] == [False, True, False]
    assert found["warning_times"][0]["minutes"] == 120

    member_client.force_login(guest)
    assert member_client.get(reverse("incoming_fleets")).status_code == 403
    assert "Fremde Flotte im Anflug" not in member_client.get(reverse("home")).content.decode()


def test_recalled_and_returning_fleets_are_not_incoming(member, clock):
    submit(response(recalled=True), member)
    assert len(incoming(NOW)) == 2
    submit(response(direction="outgoing"), member)
    assert len(incoming(NOW)) == 2 and ForeignFleet.objects.count() == 3


def test_an_older_response_does_not_bring_fleets_back(member):
    older = submit(fixture_text(FOREIGN), member).paste
    data = json.loads(fixture_text(FOREIGN))
    data["movements"] = []
    newer = submit(json.dumps(data), member).paste
    assert PlanetWatch.objects.get().planet_name == "Homeworld" and not ForeignFleet.objects.exists()
    Paste.objects.filter(pk=older.pk).update(submitted_at=newer.submitted_at - timedelta(hours=1))
    older.refresh_from_db()
    process(older)
    assert not ForeignFleet.objects.exists()
