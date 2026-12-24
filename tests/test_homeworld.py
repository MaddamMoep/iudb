"""Homeworlds: the game replaces a planet's values, so an older geo scan no longer counts."""

from datetime import timedelta

import pytest
from django.urls import reverse
from django.utils import timezone

from ingest.models import Paste
from ingest.services import process, submit
from scans.homeworld import HOMEWORLD_VALUES
from scans.models import GeoScan, Planet
from universe.models import PlanetEvent

from .helpers import fixture_text

pytestmark = pytest.mark.django_db

SYSTEM = "galaxy_system_2026-12-09.txt"  # 3:42:3 is the only homeworld


def add_scan(member, days, **values):
    """A geo scan of 3:42:3 made ``days`` ago."""
    planet, _ = Planet.objects.get_or_create(galaxy=3, system=42, position=3)
    values = {"life_conditions": 163, "iron_density": 78, "gravity": 1.77, "has_moon": False} | values
    scan = GeoScan.objects.create(
        planet=planet,
        reported_at=timezone.now() - timedelta(days=days),
        submitted_by=member,
        paste=Paste.objects.create(raw_text=f"Scan vor {days} Tagen", submitted_by=member),
        planet_type="Gesteinsplanet",
        specials="Toxisch",
        **values,
    )
    planet.refresh_latest()
    return scan


def home():
    return Planet.objects.get(galaxy=3, system=42, position=3)


def test_homeworld_replaces_outdated_scan(member, member_client):
    old = add_scan(member, days=3)
    paste = submit(fixture_text(SYSTEM), member).paste
    assert "Werte auf Heimatplanet gesetzt: 3:42:3" in paste.result[0]["message"]
    scan = home().latest_geoscan
    assert scan.homeworld_default and scan.submitted_by is None and scan.specials == ""
    assert (scan.life_conditions, scan.iron_density, scan.chem_density, scan.ice_density) == (100, 100, 100, 100)
    assert (scan.gravity, scan.has_moon, scan.planet_type) == (1, True, "Gesteinsplanet")
    assert GeoScan.objects.surveyed().get() == old

    process(paste)  # reparse adds nothing
    assert GeoScan.objects.count() == 2
    content = member_client.get(home().get_absolute_url()).content.decode()
    assert "Werte eines Heimatplaneten" in content and "Heimatplanet-Werte" in content
    assert "kein Scan" in member_client.get(reverse("scan_list")).content.decode()
    assert "Heimatplanet-Werte" in member_client.get(reverse("scan_csv")).content.decode()
    assert member_client.get(reverse("home")).context["geoscan_count"] == 1


def test_unscanned_and_matching_homeworlds_get_no_entry(member):
    paste = submit(fixture_text(SYSTEM), member).paste
    assert not GeoScan.objects.exists()
    add_scan(member, days=1, **HOMEWORLD_VALUES)
    process(paste)
    assert GeoScan.objects.count() == 1


def test_later_scan_takes_over_and_stays(member):
    add_scan(member, days=3)
    paste = submit(fixture_text(SYSTEM), member).paste
    later = add_scan(member, days=0)
    Paste.objects.filter(pk=paste.pk).update(submitted_at=timezone.now() + timedelta(minutes=5))
    paste.refresh_from_db()
    process(paste)  # like a newer system view
    assert home().latest_geoscan == later


def test_new_settlement_applies_again(member):
    add_scan(member, days=9)
    paste = submit(fixture_text(SYSTEM), member).paste
    GeoScan.objects.filter(homeworld_default=True).update(reported_at=timezone.now() - timedelta(days=8))
    add_scan(member, days=2)  # free again and scanned, then the next player joined
    PlanetEvent.objects.create(planet=home(), kind="colonized", seen_at=paste.submitted_at, new_owner="SpielerM")
    process(paste)
    assert home().latest_geoscan.homeworld_default
    assert GeoScan.objects.filter(homeworld_default=True).count() == 2


def test_old_report_pasted_after_the_system_view(member):
    submit(fixture_text(SYSTEM), member)
    text = fixture_text("synthetic_geo_report_new.txt").replace("2:99:7", "3:42:3").replace("2-99-7", "3-42-3")
    submit(text, member)
    planet = home()
    assert planet.geoscans.surveyed().count() == 1
    assert planet.latest_geoscan.homeworld_default
