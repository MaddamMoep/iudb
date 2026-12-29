"""Systems in sight with an old or missing system view."""

import re
from datetime import timedelta

import pytest
from django.urls import reverse
from django.utils import timezone

from scans.models import Planet
from techtree.models import MemberPlanet
from universe.models import Galaxy, Occupation, Player, SolarSystem

pytestmark = pytest.mark.django_db


@pytest.fixture
def galaxy(member, make_user):
    """The member at 3:2 sees 1 to 7, "anderer" at 3:12 sees 7 to 14 (the galaxy ends there)."""
    Galaxy.objects.create(number=3, unlocked=True, system_count=14)
    for number, (user, system) in enumerate([(member, 2), (make_user("anderer"), 12)]):
        MemberPlanet.objects.create(user=user, game_id=number, galaxy=3, system=system, position=1)
    ages = {1: 0, 2: 1, 3: 5, 4: 20, 5: 2, 6: None, 12: 9}  # days; 7 to 11, 13 and 14 are not known at all
    for system, days in ages.items():
        scanned_at = None if days is None else timezone.now() - timedelta(days=days)
        SolarSystem.objects.create(galaxy=3, system=system, scanned_at=scanned_at, discovered=True)
    planet = Planet.objects.create(galaxy=3, system=4, position=2)
    Occupation.objects.create(planet=planet, owner=Player.objects.create(name="Ziel"), seen_at=timezone.now())


def listed(client, **params):
    body = client.get(reverse("system_refresh"), params).content.decode()
    return [int(system) for system in re.findall(r'<td><a href="/universum/system/3/(\d+)/">', body)], body


def test_own_systems_oldest_first(member_client, galaxy):
    systems, body = listed(member_client)
    assert systems == [6, 7, 4, 3]  # missing ones first; up to 3 days (site setting) is fresh
    assert "<strong>4</strong> von 7 Systemen" in body and body.count("nur du") == 3
    assert "<small>anderer</small>" in body  # system 7
    assert listed(member_client, sort="system")[0] == [3, 4, 6, 7]
    assert listed(member_client, days="10")[0] == [6, 7, 4]
    assert listed(member_client, days="unsinn")[0] == systems


def test_whole_alliance(member_client, galaxy):
    systems, body = listed(member_client, whom="alliance", sort="system")
    assert systems == [3, 4, 6, 7, 8, 9, 10, 11, 12, 13, 14]
    assert "<small>anderer, mitglied</small>" in body and "nur du" not in body


def test_a_new_view_takes_the_system_off(member_client, galaxy):
    SolarSystem.objects.update_or_create(galaxy=3, system=7, defaults={"scanned_at": timezone.now()})
    SolarSystem.objects.update(scanned_at=timezone.now())
    systems, body = listed(member_client)
    assert systems == [] and "Alle 7 Systeme in Sichtweite" in body


def test_start_page_counts_them(member_client, galaxy):
    assert "4 Systeme in deiner Sichtweite auffrischen" in member_client.get(reverse("home")).content.decode()


def test_without_planets(client, guest, member):
    for user in (guest, member):
        client.force_login(user)
        assert "noch keinen Planeten von dir" in listed(client)[1]
        assert "auffrischen</a>" not in client.get(reverse("home")).content.decode()
