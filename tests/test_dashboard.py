"""Start page, navigation marks and display helpers of the layout."""

from datetime import timedelta

import pytest
from django.urls import reverse
from django.utils import timezone

from core.context_processors import nav_section
from core.templatetags.iudb import parser_label, specials_text
from ingest.services import submit
from scans.models import Planet
from scans.queries import best_free_planets
from tests.helpers import fixture_text
from universe.models import Reservation

pytestmark = pytest.mark.django_db


@pytest.fixture
def scans(member):
    submit(fixture_text("synthetic_geo_report_new.txt"), member)
    submit(fixture_text("synthetic_geo_two_reports.txt"), member)
    submit(fixture_text("synthetic_geo_report_inline.txt"), member)


def test_best_free_planets_by_score_without_reserved(scans, member):
    # scores: 2:100:3 262.5, 2:99:7 258.5, 2:99:1 210.5, ice planet 2:101:4 105
    rows = best_free_planets(member)
    assert [planet.coords for planet, _, _ in rows] == ["2:100:3", "2:99:7", "2:99:1", "2:101:4"]
    assert rows[0][1] == ("very-good", "sehr gut")
    assert rows[0][2].value == pytest.approx(262.5)
    fits = {planet.coords: planet.fits_user for planet, _, _ in rows}
    assert fits == {"2:100:3": True, "2:99:7": True, "2:99:1": True, "2:101:4": False}  # 0,40 g < 0,5 g

    planet = Planet.objects.get(galaxy=2, system=100, position=3)
    Reservation.objects.create(planet=planet, user=member, expires_at=timezone.now() + timedelta(days=1))
    assert [p.coords for p, _, _ in best_free_planets(member, limit=2)] == ["2:99:7", "2:99:1"]


def test_home_shows_dashboard(member_client, scans):
    html = member_client.get(reverse("home")).content.decode()
    assert "Hallo mitglied" in html
    assert "Beste freie Planeten" in html
    assert ">2:100:3<" in html
    assert "Geologischer Sondierungsbericht" in html  # parser label instead of the key
    assert "Deine Reservierungen" not in html


def test_home_without_data(member_client):
    html = member_client.get(reverse("home")).content.decode()
    assert "Noch keine freien Planeten mit Geoscan" in html
    assert "Noch nichts eingefügt." in html


def test_planet_page_shows_resource_meters(member_client, scans):
    html = member_client.get(reverse("planet_detail", args=[2, 99, 7])).content.decode()
    assert 'class="meter iron"' in html
    assert "--v: 94" in html  # iron density 94 %
    assert 'class="orb big t-steinplanet"' in html


def test_nav_section_marks_the_main_entry():
    assert nav_section("/sondierungen/planet/2/99/7/") == "scans"
    assert nav_section("/techtree/planer/") == "planner"
    assert nav_section("/techtree/mitglieder/") == "members"
    assert nav_section("/techtree/biosphaeren/") == "tech"
    assert nav_section("/universum/spieler/3/") == "players"
    assert nav_section("/universum/system/3/42/") == "universe"
    assert nav_section("/bestellungen/transfers/") == "economy"
    assert nav_section("/") == ""


def test_main_navigation_marks_current_section(member_client):
    html = member_client.get(reverse("scan_list")).content.decode()
    assert f'<a href="{reverse("scan_list")}" aria-current="page">Sondierungen</a>' in html


def test_display_filters():
    assert parser_label("geo_report") == "Geologischer Sondierungsbericht"
    assert parser_label("api_research") == "Forschung · API"
    assert parser_label("") == "nicht erkannt"
    assert parser_label("gibt_es_nicht") == "gibt_es_nicht"
    assert specials_text("Keine weiteren besonderen Eigenschaften.") == ""
    assert specials_text("Gold") == "Gold"
    assert specials_text(None) == ""
