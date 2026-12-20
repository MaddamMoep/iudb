import pytest
from django.core.management import call_command
from django.urls import reverse

from ingest.models import Paste
from ingest.services import process, submit
from scans.models import GeoScan, Planet
from tests.helpers import fixture_text

pytestmark = pytest.mark.django_db


def test_submit_geo_report_creates_planet_and_scan(member):
    result = submit(fixture_text("synthetic_geo_report_new.txt"), member)
    assert result.paste.status == Paste.Status.OK
    assert result.paste.parser_key == "geo_report"
    planet = Planet.objects.get(galaxy=2, system=99, position=7)
    assert planet.latest_geoscan.life_conditions == 130
    assert planet.planet_type == "Steinplanet"
    assert planet.latest_geoscan.submitted_by == member
    assert result.counts == {"neu": 1}


def test_same_text_twice_is_not_stored_again(member, admin_user):
    text = fixture_text("synthetic_geo_report_new.txt")
    submit(text, member)
    second = submit(text + "\r\n", admin_user)  # different line endings do not count
    assert second.already_known and not second.changed
    assert Paste.objects.count() == 1
    assert GeoScan.objects.count() == 1


def test_known_text_restores_deleted_scans(member, admin_user, member_client):
    """Pasting a known text again processes it again: deleted scans come back, nothing doubles."""
    text = fixture_text("synthetic_geo_report_new.txt")
    first = submit(text, member)
    GeoScan.objects.all().delete()
    again = submit(text, admin_user)
    assert again.already_known and again.changed and again.paste.pk == first.paste.pk
    assert Paste.objects.count() == 1
    scan = GeoScan.objects.get()
    assert scan.submitted_by == member  # still the first submitter's scan
    assert Planet.objects.get(galaxy=2, system=99, position=7).latest_geoscan == scan
    response = member_client.post(reverse("paste_new"), {"text": text})
    assert "Erneut ausgewertet, nichts geändert." in response.content.decode()
    assert GeoScan.objects.count() == 1


def test_same_report_in_different_text_is_duplicate(member, admin_user):
    submit(fixture_text("synthetic_geo_report_new.txt"), member)
    other = submit("Kopie aus dem Forum:\n" + fixture_text("synthetic_geo_report_new.txt"), admin_user)
    assert other.paste.result[0]["status"] == "duplicate"
    assert GeoScan.objects.count() == 1


def test_newer_scan_becomes_latest_older_does_not(member):
    newer = fixture_text("synthetic_geo_report_new.txt")
    older = newer.replace("08.12.2026 14:32", "01.12.2026 10:00").replace("130%", "157%")
    submit(newer, member)
    result = submit(older, member)
    assert result.paste.result[0]["message"] == "älter als der aktuelle Scan"
    planet = Planet.objects.get(galaxy=2, system=99, position=7)
    assert planet.geoscans.count() == 2
    assert planet.latest_geoscan.life_conditions == 130


def test_unrecognized_text_is_kept_and_reparse_works(member, monkeypatch):
    result = submit(fixture_text("unrecognized.txt"), member)
    assert result.paste.status == Paste.Status.UNRECOGNIZED
    assert Paste.objects.filter(status="unrecognized").count() == 1
    # a later parser recognizes the text: reparse processes it again
    process(result.paste, parser_key="geo_report")
    result.paste.refresh_from_db()
    assert result.paste.parser_key == "geo_report"


def test_reparse_updates_existing_scan(member):
    result = submit(fixture_text("synthetic_geo_report_new.txt"), member)
    scan = GeoScan.objects.get()
    scan.life_conditions = 1
    scan.save()
    call_command("reparse", "--all")
    scan.refresh_from_db()
    assert scan.life_conditions == 130
    result.paste.refresh_from_db()
    assert result.paste.result[0]["status"] == "updated"


def test_deleting_paste_removes_scans(admin_client, member):
    result = submit(fixture_text("synthetic_geo_two_reports.txt"), member)
    assert GeoScan.objects.count() == 2
    response = admin_client.post(reverse("paste_delete", args=[result.paste.pk]))
    assert response.status_code == 302
    assert GeoScan.objects.count() == 0
    assert Planet.objects.get(galaxy=2, system=99, position=1).latest_geoscan is None


def test_paste_view_end_to_end(member_client):
    response = member_client.post(reverse("paste_new"), {"text": fixture_text("synthetic_geo_two_reports.txt")})
    assert response.status_code == 200
    html = response.content.decode()
    assert "Geoscan 2:99:1" in html
    assert GeoScan.objects.count() == 2
    # the empty form is shown again right away, with a submit button above and below the text
    assert response.context["form"]["text"].value() in (None, "")
    assert html.count('<button type="submit">Auswerten</button>') == 2


def test_guest_cannot_paste(client, guest):
    client.force_login(guest)
    assert client.get(reverse("paste_new")).status_code == 403
    assert client.post(reverse("paste_new"), {"text": "x"}).status_code == 403


def test_member_sees_only_own_pastes(client, member, admin_user):
    own = submit(fixture_text("synthetic_geo_report_new.txt"), member).paste
    foreign = submit(fixture_text("synthetic_geo_report_inline.txt"), admin_user).paste
    client.force_login(member)
    assert client.get(reverse("paste_detail", args=[own.pk])).status_code == 200
    assert client.get(reverse("paste_detail", args=[foreign.pk])).status_code == 403
