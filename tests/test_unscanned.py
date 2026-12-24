"""List of known planets that can be geo-scanned but have no geo scan yet."""

from datetime import timedelta

import pytest
from django.urls import reverse
from django.utils import timezone

from accounts.models import AuditEvent
from core.models import SiteSettings
from ingest.models import Paste
from ingest.services import submit
from scans.models import GeoScan, Planet, ScanClaim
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


# --- claiming planets for a survey --------------------------------------------------------------


def _planet(text):
    galaxy, system, position = (int(part) for part in text.split(":"))
    return Planet.objects.get(galaxy=galaxy, system=system, position=position)


def test_claim_release_and_extend(member_client, systems, member):
    site = SiteSettings.load()
    site.scan_claim_days = 2
    site.save()
    planet = _planet("3:42:3")  # occupied: can be claimed all the same
    back = "galaxy=3"
    response = member_client.post(reverse("scan_claim", args=[planet.pk]), {"back": back})
    assert response.status_code == 302 and response.url == reverse("scan_unscanned") + "?galaxy=3"
    claim = ScanClaim.objects.active().get()
    assert (claim.planet, claim.user) == (planet, member)
    assert timedelta(days=1, hours=23) < claim.expires_at - timezone.now() <= timedelta(days=2)
    assert AuditEvent.objects.filter(action="scan_claim.created").count() == 1

    # the list shows it, the filters "nur freie" and "nur meine" use it
    url = reverse("scan_unscanned")
    body = member_client.get(url, {"galaxy": 3}).content.decode()
    assert "🔭 mitglied" in body and "freigeben" in body
    assert "3:42:3" not in coords(member_client.get(url, {"galaxy": 3, "claim": "free"}))
    assert coords(member_client.get(url, {"claim": "mine"})) == ["3:42:3"]

    # a second claim of the same planet is refused
    member_client.post(reverse("scan_claim", args=[planet.pk]))
    assert ScanClaim.objects.count() == 1

    claim.expires_at = timezone.now() + timedelta(hours=1)
    claim.save()
    member_client.post(reverse("scan_claim_extend", args=[claim.pk]))
    claim.refresh_from_db()
    assert claim.expires_at - timezone.now() > timedelta(days=1)
    member_client.post(reverse("scan_claim_release", args=[claim.pk]))
    assert not ScanClaim.objects.active().exists()
    assert AuditEvent.objects.filter(action__startswith="scan_claim.").count() == 3


def test_claim_of_another_member(client, systems, member, make_user):
    other = make_user("andere")
    claim = ScanClaim.objects.create(
        planet=_planet("3:42:1"), user=other, expires_at=timezone.now() + timedelta(days=1)
    )
    client.force_login(member)
    response = client.post(reverse("scan_claim", args=[claim.planet.pk]), HTTP_HX_REQUEST="true")
    assert "schon von andere übernommen" in response.content.decode() and "<html" not in response.content.decode()
    client.post(reverse("scan_claim_release", args=[claim.pk]))
    assert ScanClaim.objects.active().count() == 1  # not hers
    hc = make_user("leitung")
    hc.game_rank = "hc"
    hc.save()
    client.force_login(hc)
    client.post(reverse("scan_claim_release", args=[claim.pk]))
    assert not ScanClaim.objects.active().exists()


def test_claim_a_whole_system_with_the_filters_of_the_list(member_client, systems, member, make_user):
    shown = coords(member_client.get(reverse("scan_unscanned"), {"galaxy": 2, "system_from": 97, "system_to": 97}))
    other = make_user("andere")
    ScanClaim.objects.create(planet=_planet(shown[0]), user=other, expires_at=timezone.now() + timedelta(days=1))
    response = member_client.post(
        reverse("scan_claim_system", args=[2, 97]), {"back": "planet_type=Eisplanet"}, HTTP_HX_REQUEST="true"
    )
    assert response.status_code == 200
    mine = set(ScanClaim.objects.active().filter(user=member).values_list("planet__planet_type", flat=True))
    assert mine == {"Eisplanet"}  # only what the list shows with its filter
    member_client.post(reverse("scan_claim_system", args=[2, 97]), {"back": ""})
    claimed = ScanClaim.objects.active().filter(planet__galaxy=2, planet__system=97)
    assert {c.planet.coords for c in claimed} == set(shown)
    assert claimed.get(planet=_planet(shown[0])).user == other  # taken ones stay


def test_claim_ends_with_a_geo_scan_and_after_the_days(systems, member):
    planet = _planet("2:97:3")
    claim = ScanClaim.objects.create(
        planet=planet, user=member, expires_at=timezone.now() + timedelta(days=1), created_at=timezone.now()
    )
    assert ScanClaim.objects.active().exists()
    paste = Paste.objects.create(raw_text="Geoscan")
    scan = GeoScan.objects.create(planet=planet, paste=paste, reported_at=timezone.now() + timedelta(minutes=1))
    planet.refresh_latest()
    assert not ScanClaim.objects.active().exists()
    # an older scan reparsed later does not end a newer claim
    scan.reported_at = claim.created_at - timedelta(days=3)
    scan.save()
    planet.refresh_latest()
    assert ScanClaim.objects.active().exists()
    claim.expires_at = timezone.now() - timedelta(minutes=1)
    claim.save()
    assert not ScanClaim.objects.active().exists()


def test_guests_see_claims_but_cannot_claim(client, systems, member, guest):
    planet = _planet("3:42:1")
    ScanClaim.objects.create(planet=planet, user=member, expires_at=timezone.now() + timedelta(days=1))
    client.force_login(guest)
    body = client.get(reverse("scan_unscanned"), {"galaxy": 3}).content.decode()
    assert "🔭 mitglied" in body and "übernehmen</button>" not in body
    assert client.post(reverse("scan_claim", args=[planet.pk])).status_code == 403
