"""Flight times against flights of the real game (2026-12-21 to 2026-12-29)."""

from datetime import timedelta

import pytest
from django.urls import reverse
from django.utils import timezone

from fleet.flight_time import Speed, flight_seconds, slowest, speed_of
from fleet.models import FleetSnapshot, ShipStock
from techtree.models import TechItem

SCOUT, KIS, LURCH, SYSTRANS = Speed(450, 1800), Speed(450, 3000), Speed(400, 3900), Speed(370, 3900)
SLED = Speed(400, 3000)


# (speed, difference in systems, in positions, seconds in the game)
@pytest.mark.parametrize(
    ("speed", "systems", "positions", "seconds"),
    [
        (SCOUT, 0, 1, 6487),
        (SCOUT, 0, 5, 7993),
        (KIS, 0, 2, 6932),
        (LURCH, 0, 6, 9319),
        (slowest([LURCH, SYSTRANS]), 0, 2, 8431),
        (SCOUT, 1, 0, 16019),
        (SYSTRANS, 1, 1, 7526),
        (SCOUT, 2, 4, 18753),
        (SLED, 2, 0, 10785),
        (SCOUT, 3, 1, 19332),
        (KIS, 3, 5, 11981),
        (LURCH, 4, 5, 10210),
        (SCOUT, 8, 7, 28966),
        (SCOUT, 14, 4, 36235),
        (KIS, 11, 2, 19637),
        (SCOUT, 23, 5, 44685),
        (KIS, 47, 2, 36501),
        (KIS, 49, 4, 37180),
    ],
)
def test_like_the_game(speed, systems, positions, seconds):
    there = flight_seconds((3, 50, 2), (3, 50 + systems, 2 + positions), speed)
    assert abs(there - seconds) <= (0 if systems == 0 else 2)
    assert flight_seconds((3, 50 + systems, 2 + positions), (3, 50, 2), speed) == there


def test_speed_setting_and_limits():
    assert abs(flight_seconds((2, 99, 3), (2, 95, 8), SLED, percent=50) - 26545) <= 2
    assert abs(flight_seconds((2, 99, 3), (2, 95, 8), SLED, percent=60) - 22121) <= 2
    assert flight_seconds((2, 99, 3), (3, 99, 3), SLED) is None
    assert flight_seconds((2, 99, 3), (2, 99, 3), SLED) == 0
    times = [flight_seconds((1, 1, 1), (1, 1 + systems, 1), SLED) for systems in range(120)]
    assert times == sorted(times)


def test_speed_of_a_ship():
    table = {"ship_tables": {"Flugdaten": [["Geschwindigkeit Sol", 450], ["Geschwindigkeit Gal", 1800]]}}
    assert speed_of("Scout", TechItem(name="Scout", attributes=table)) == SCOUT
    assert speed_of("Eisbär (Hyperraumtransporter Klasse 2)") == SLED
    assert speed_of("Lionheart (Korvette)", TechItem(name="lionheart")) is None


@pytest.fixture
def ships(member, make_user):
    def stock(user, coords, *names):
        galaxy, system, position = coords
        snapshot = FleetSnapshot.objects.create(
            user=user, galaxy=galaxy, system=system, position=position, observed_at=timezone.now()
        )
        for name in names:
            ShipStock.objects.create(snapshot=snapshot, name=name, count=3)

    stock(member, (3, 50, 4), "Weihnachtsschlitten", "Lionheart (Korvette)")
    stock(make_user("nah"), (3, 42, 5), "Eisbär (Hyperraumtransporter Klasse 2)")
    stock(make_user("fern"), (1, 42, 3), "Weihnachtsschlitten")
    stock(make_user("ziel"), (3, 42, 3), "Weihnachtsschlitten")


@pytest.mark.django_db
def test_page(member_client, ships):
    url = reverse("who_can_reach")
    assert "Berechnen" in member_client.get(url).content.decode()
    arrive_by = timezone.localtime() + timedelta(hours=3)
    response = member_client.get(url, {"target": "3:42:3", "arrive_by": f"{arrive_by:%Y-%m-%dT%H:%M}"})
    rows = response.context["rows"]
    assert [row.snapshot.user.username for row in rows] == ["ziel", "nah", "mitglied", "fern", "mitglied"]
    near = rows[1]
    assert near.flight == timedelta(seconds=7798) and not near.too_late
    assert near.departure == response.context["arrive_by"] - near.flight
    assert rows[2].too_late  # eight systems away
    body = response.content.decode()
    for text in ("schon dort", "2 h 10 min", "zu spät", "Tempo unbekannt", "andere Galaxie"):
        assert text in body


@pytest.mark.django_db
def test_wrong_target_and_guests(member_client, guest, ships):
    url = reverse("who_can_reach")
    assert "Koordinaten wie 3:42:3" in member_client.get(url, {"target": "da"}).content.decode()
    member_client.force_login(guest)
    assert member_client.get(url).status_code == 403
