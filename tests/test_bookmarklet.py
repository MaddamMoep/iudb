"""Bookmarklet "An iudb senden": popup page, code on the paste page, site setting."""

import pytest
from django.test import Client
from django.urls import reverse

from accounts.models import AuditEvent
from core.models import SiteSettings
from ingest.models import Paste
from ingest.views import game_origins

from .helpers import fixture_text

pytestmark = pytest.mark.django_db

URL = reverse("bookmarklet")
TRANSPORT = "transport_report_2026-12-09.txt"


def test_waiting_page_accepts_only_the_game(member_client):
    response = member_client.get(URL)
    content = response.content.decode()
    assert response.status_code == 200
    assert 'id="bookmarklet-form"' in content and "csrfmiddlewaretoken" in content
    assert '["https://iceuniverse.de", "https://www.iceuniverse.de"]' in content
    assert "iudb/js/bookmarklet.js" in content
    # Django's default "same-origin" would cut the popup off from the game tab
    assert response["Cross-Origin-Opener-Policy"] == "unsafe-none"
    assert "no-cache" in response["Cache-Control"]


def test_game_origins():
    assert game_origins("https://www.iceuniverse.de/spiel") == ["https://iceuniverse.de", "https://www.iceuniverse.de"]
    assert game_origins("http://localhost:8080") == ["http://localhost:8080", "http://www.localhost:8080"]
    assert game_origins("") == []


def test_post_stores_and_shows_the_result(member_client, member):
    response = member_client.post(
        URL, {"text": fixture_text(TRANSPORT), "url": "https://iceuniverse.de/nachrichten?x=1"}
    )
    content = response.content.decode()
    paste = Paste.objects.get()
    assert (paste.submitted_by, paste.parser_key) == (member, "transport_report")
    assert "transport_report" in content and reverse("paste_detail", args=[paste.pk]) in content
    event = AuditEvent.objects.get(action="paste.submitted")
    assert event.message == f"Text #{paste.pk} per Bookmarklet (/nachrichten): transport_report"
    assert response["Cross-Origin-Opener-Policy"] == "unsafe-none"

    again = member_client.post(URL, {"text": fixture_text(TRANSPORT)}).content.decode()
    assert "schon am" in again and Paste.objects.count() == 1


def test_post_needs_the_csrf_token(member):
    client = Client(enforce_csrf_checks=True)
    client.force_login(member)
    response = client.post(URL, {"text": fixture_text(TRANSPORT)})
    assert response.status_code == 403 and not Paste.objects.exists()


def test_anonymous_gets_a_hint_instead_of_the_login_page(client):
    response = client.get(URL)
    assert response.status_code == 200 and "nicht angemeldet" in response.content.decode()
    assert 'id="bookmarklet-form"' not in response.content.decode()
    client.post(URL, {"text": fixture_text(TRANSPORT)})
    assert not Paste.objects.exists()


def test_guest_cannot_send(client, guest):
    client.force_login(guest)
    response = client.post(URL, {"text": fixture_text(TRANSPORT)})
    assert "Gäste können nur lesen" in response.content.decode() and not Paste.objects.exists()


def test_empty_and_too_long_texts(member_client, settings):
    assert "kein Text" in member_client.post(URL, {"text": "  "}).content.decode()
    settings.IUDB_MAX_PASTE_CHARS = 10
    assert "zu lang" in member_client.post(URL, {"text": "x" * 11}).content.decode()
    assert not Paste.objects.exists()


def test_setting_turns_the_bookmarklet_off(member_client):
    site = SiteSettings.load()
    assert 'id="bookmarklet"' in member_client.get(reverse("paste_new")).content.decode()
    site.allow_bookmarklet = False
    site.save()
    assert 'id="bookmarklet"' not in member_client.get(reverse("paste_new")).content.decode()
    response = member_client.post(URL, {"text": fixture_text(TRANSPORT)})
    assert "ausgeschaltet" in response.content.decode() and not Paste.objects.exists()


def test_paste_page_shows_the_bookmarklet_code(member_client):
    code = member_client.get(reverse("paste_new")).context["bookmarklet_code"]
    assert code.startswith("javascript:(function(){") and code.endswith("})();")
    assert '"http://testserver/einfuegen/senden/"' in code and 'o="http://testserver"' in code
    assert "%" not in code  # browsers URL-decode javascript: URLs
    assert "postMessage" in code and "iudb-ready" in code
