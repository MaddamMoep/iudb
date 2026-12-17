"""List of known planets that can be geo-scanned but have no geo scan yet."""

from datetime import timedelta

import pytest
from django.urls import reverse
from django.utils import timezone

from ingest.services import submit
from scans.models import Planet
from universe.models import Reservation
from universe.views import scan_progress

from .helpers import fixture_text

pytestmark = pytest.mark.django_db

API_SYSTEM = "api_system_types_2026-12-14.json"  # 2:97, scans for the rocky planets in it
TEXT_SYSTEM = "galaxy_system_2026-12-09.txt"  # 3:42, SpielerM on position 3


@pytest.fixture
def systems(member):
    submit(fixture_text(API_SYSTEM), member)
    submit(fixture_text(TEXT_SYSTEM), member)


def coords(response):
    return [planet.coords for planet in response.context["page"]]


def test_lists_scannable_planets_without_scan(member_client, systems):
    shown = coords(member_client.get(reverse("scan_unscanned")))
    assert "2:97:3" in shown and "2:97:8" in shown  # Asteroidenfeld, Eisplanet
    assert "2:97:6" not in shown and "2:97:7" not in shown  # Nichts, Elektrosturm: no geo survey
    assert "2:97:1" not in shown  # has a geo scan
    assert shown == sorted(shown, key=lambda c: tuple(int(part) for part in c.split(":")))
    scanned = Planet.objects.filter(latest_geoscan__isnull=False).count()
    assert scanned and not set(shown) & {p.coords for p in Planet.objects.filter(latest_geoscan__isnull=False)}


def test_filters_by_galaxy_system_and_type(member_client, systems):
    url = reverse("scan_unscanned")
    assert {c.split(":")[0] for c in coords(member_client.get(url, {"galaxy": 2}))} == {"2"}
    assert coords(member_client.get(url, {"galaxy": 3, "system_from": 43})) == []
    assert coords(member_client.get(url, {"planet_type": "Eisplanet", "galaxy": 2})) == ["2:97:8"]
    form = member_client.get(url).context["form"]
    assert ("Nichts", "Nichts") not in form.fields["planet_type"].choices


def test_filters_by_occupancy(member_client, systems, member):
    url = reverse("scan_unscanned")
    assert coords(member_client.get(url, {"occupancy": "taken"})) == ["3:42:3"]
    free = coords(member_client.get(url, {"occupancy": "free"}))
    assert "3:42:3" not in free and "3:42:1" in free
    planet = Planet.objects.get(galaxy=3, system=42, position=1)
    Reservation.objects.create(planet=planet, user=member, expires_at=timezone.now() + timedelta(days=1))
    assert "3:42:1" not in coords(member_client.get(url, {"occupancy": "unreserved"}))
    body = member_client.get(url, {"galaxy": 3, "system_from": 42, "system_to": 42}).content.decode()
    assert "SpielerM" in body and "★ mitglied" in body.lower()


def test_htmx_returns_the_table_only(member_client, systems):
    response = member_client.get(reverse("scan_unscanned"), {"galaxy": 2}, HTTP_HX_REQUEST="true")
    body = response.content.decode()
    assert "Planeten ohne Geoscan" in body and "<html" not in body


def test_scan_list_links_to_it_and_progress_is_unchanged(member_client, systems):
    assert reverse("scan_unscanned") in member_client.get(reverse("scan_list"), {"alle": ""}).content.decode()
    done, total = scan_progress()[(2, 97)]
    listed = coords(member_client.get(reverse("scan_unscanned"), {"galaxy": 2}))
    open_here = [c for c in listed if c.startswith("2:97:")]
    assert total - done == len(open_here)
