"""Fleet overview (2026-12-14): ships per planet, flights and "scan on its way" marks."""

from datetime import datetime, timedelta

import pytest
from django.urls import reverse
from django.utils import timezone

from fleet.handlers import reference_time
from fleet.models import FleetSnapshot, Flight, ShipStock
from ingest.parsers.base import detect
from ingest.parsers.fleet_overview import FleetOverviewParser
from ingest.services import process, submit
from scans.models import Planet

from .helpers import fixture_text

FLEET = "fleet_overview_2026-12-14.txt"


def _text_now():
    """The fixture with "Stand" set to the current local time, so flights are still under way."""
    stand = timezone.localtime().strftime("%H:%M:%S")
    return fixture_text(FLEET).replace("Stand: 09:03:59", f"Stand: {stand}")


def test_fleet_overview_parse():
    text = fixture_text(FLEET)
    assert detect(text).key == "fleet_overview"
    (record,) = FleetOverviewParser().parse(text).records
    assert record.warnings == []
    data = record.data
    assert data["planet_name"] == "Homeworld" and data["coords"] == [3, 42, 3]
    assert data["totals"] == {"ships": 3, "on_planet": 3, "crew": 45}
    assert data["stand"] == "09:03:59"
    (planet,) = data["planets"]
    assert planet["kind"] == "Eigener Planet"
    assert planet["ships"] == [
        {"name": "Lurch (Systemtransporter Klasse 2)", "status": "Auf dem Planeten", "crew": 30, "count": 2},
        {"name": "Systrans (Systemtransporter Klasse 1)", "status": "Auf dem Planeten", "crew": 15, "count": 1},
    ]
    first, second = data["missions"]
    assert first == {
        "mission": "Geosondierung",
        "direction": "Hinflug",
        "origin": [3, 42, 3],
        "target": [3, 17, 2],
        "remaining_seconds": 3 * 3600 + 42 * 60 + 52,
        "ships": [{"name": "Scout", "count": 1}],
        "crew": 5,
        "fuel": "60 Chemie",
    }
    assert second["target"] == [3, 17, 1]


def test_fleet_parser_ignores_other_pages():
    assert FleetOverviewParser().recognize(fixture_text("government_2026-12-14.txt")) == 0


def test_reference_time_uses_stand_and_handles_midnight():
    tz = timezone.get_current_timezone()
    pasted = datetime(2026, 12, 14, 9, 10, tzinfo=tz)
    assert reference_time("09:03:59", pasted) == datetime(2026, 12, 14, 9, 3, 59, tzinfo=tz)
    after_midnight = datetime(2026, 12, 15, 0, 2, tzinfo=tz)
    assert reference_time("23:58:00", after_midnight) == datetime(2026, 12, 14, 23, 58, tzinfo=tz)
    assert reference_time("", pasted) == pasted


@pytest.mark.django_db
def test_fleet_paste_stores_ships_and_flights(member):
    paste = submit(_text_now(), member).paste
    assert paste.status == "ok"
    snapshot = FleetSnapshot.objects.get(user=member)
    assert (snapshot.coords, snapshot.planet_name) == ("3:42:3", "Homeworld")
    assert {s.name: s.count for s in snapshot.ships.all()} == {
        "Lurch (Systemtransporter Klasse 2)": 2,
        "Systrans (Systemtransporter Klasse 1)": 1,
    }
    flights = list(Flight.objects.filter(user=member))
    assert [f.target for f in flights] == ["3:17:2", "3:17:1"]
    assert flights[0].arrival_at - snapshot.observed_at == timedelta(hours=3, minutes=42, seconds=52)
    assert Flight.objects.active().surveys().count() == 2

    # processing again replaces instead of adding
    process(paste)
    assert ShipStock.objects.count() == 2 and Flight.objects.count() == 2

    # an older page does not replace newer ships
    FleetSnapshot.objects.filter(pk=snapshot.pk).update(observed_at=snapshot.observed_at + timedelta(hours=1))
    ShipStock.objects.filter(name__startswith="Lurch").update(count=5)
    process(paste)
    assert ShipStock.objects.get(name__startswith="Lurch").count == 5


@pytest.mark.django_db
def test_planet_without_ships_is_emptied(member):
    submit(_text_now(), member)
    text = _text_now()
    start = text.index("Homeworld (3-42-3)")
    end = text.index("Flotte zusammenstellen")
    submit(text[:start] + text[end:], member)  # all ships left the planet
    assert FleetSnapshot.objects.get(user=member).ships.count() == 0


@pytest.mark.django_db
def test_survey_marks_on_system_and_planet(member, member_client):
    planet = Planet.objects.create(galaxy=3, system=17, position=2)
    submit(_text_now(), member)
    body = member_client.get(reverse("system_detail", args=[3, 17])).content.decode()
    assert "survey-badge" in body and "🔭 mitglied" in body
    body = member_client.get(planet.get_absolute_url()).content.decode()
    assert "Scan unterwegs" in body

    Flight.objects.update(arrival_at=timezone.now() - timedelta(minutes=1))  # arrived
    assert "survey-badge" not in member_client.get(reverse("system_detail", args=[3, 17])).content.decode()


@pytest.mark.django_db
def test_member_ships_page(member, member_client, guest, client):
    submit(_text_now(), member)
    body = member_client.get(reverse("member_ships")).content.decode()
    assert "Lurch (Systemtransporter Klasse 2)" in body and member.username in body
    assert "Geosondierung" in body and "3:17:2" in body
    client.force_login(guest)
    assert client.get(reverse("member_ships")).status_code == 403
