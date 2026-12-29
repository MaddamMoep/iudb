"""Passive capture: access tokens in the profile, the capture endpoint and the userscript."""

import json
from datetime import timedelta

import pytest
from django.core.cache import cache
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from accounts.models import ApiToken, AuditEvent
from core.models import SiteSettings
from ingest.capture import (
    CAPTURE_PATHS,
    PLAYER_PATHS,
    SCRIPT_INSTANT_PATHS,
    SCRIPT_MIN_INTERVAL,
    SCRIPT_VERSION,
    SHARED_PATHS,
    game_hosts,
)
from ingest.models import Paste
from ingest.services import process, submit
from scans.models import GeoScan
from universe.models import Occupation, PlanetEvent, Player, SolarSystem

from .helpers import fixture_text

pytestmark = pytest.mark.django_db

CAPTURE = reverse("capture")
SYSTEM = "api_system_2026-12-10.json"
SYSTEM_URL = "https://api.iceuniverse.de/galaxy/system?galaxy=1&system=2"


@pytest.fixture(autouse=True)
def _clear_rate_limit():
    cache.clear()
    yield
    cache.clear()


def send(token, text, url=SYSTEM_URL, client=None, **extra):
    client = client or Client(enforce_csrf_checks=True)
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    body = json.dumps({"url": url, "text": text, **extra})
    return client.post(CAPTURE, body, content_type="application/json", headers=headers)


# --- tokens in the profile ---------------------------------------------------------------------


def test_token_is_shown_once_and_stored_hashed(member_client, member):
    response = member_client.post(reverse("token_create"), {"name": "Userscript PC"})
    content = response.content.decode()
    token = ApiToken.objects.get()
    plain = content.split('id="new-token"')[1].split('value="')[1].split('"')[0]
    assert plain.startswith("iudb_") and plain not in token.token_hash
    assert ApiToken.find_valid(plain) == token and token.user == member
    assert AuditEvent.objects.filter(action="token.created").exists()

    again = member_client.get(reverse("profile")).content.decode()
    assert "Userscript PC" in again and plain not in again


def test_token_limit(member_client, member):
    for number in range(ApiToken.MAX_PER_USER):
        ApiToken.create(user=member, name=f"T{number}")
    response = member_client.post(reverse("token_create"), {"name": "zu viel"})
    assert "Höchstens" in response.content.decode()
    assert ApiToken.objects.count() == ApiToken.MAX_PER_USER


def test_revoke_only_own_tokens(member_client, member, make_user):
    other, _ = ApiToken.create(user=make_user("andere"), name="fremd")
    assert member_client.post(reverse("token_revoke", args=[other.pk])).status_code == 404
    own, plain = ApiToken.create(user=member, name="meiner")
    member_client.post(reverse("token_revoke", args=[own.pk]))
    assert ApiToken.find_valid(plain) is None
    assert AuditEvent.objects.filter(action="token.revoked").exists()


def test_guests_get_no_tokens(client, guest):
    client.force_login(guest)
    assert "Zugangsschlüssel erstellen" not in client.get(reverse("profile")).content.decode()
    assert client.post(reverse("token_create"), {"name": "x"}).status_code == 403
    assert not ApiToken.objects.exists()


# --- capture endpoint --------------------------------------------------------------------------


def test_capture_stores_the_response(member):
    token, plain = ApiToken.create(user=member, name="t")
    response = send(plain, fixture_text(SYSTEM))
    answer = response.json()
    paste = Paste.objects.get()
    assert response.status_code == 200 and answer["ok"] and not answer["already_known"]
    assert (paste.submitted_by, paste.parser_key, answer["parser"]) == (member, "api_system", "api_system")
    event = AuditEvent.objects.get(action="paste.submitted")
    assert event.user == member and event.message == f"Text #{paste.pk} per Userscript (/galaxy/system): api_system"
    token.refresh_from_db()
    assert token.last_used_at is not None

    again = send(plain, fixture_text(SYSTEM)).json()
    assert again["already_known"] and Paste.objects.count() == 1
    assert AuditEvent.objects.filter(action="paste.submitted").count() == 1


def age_everything(hours):
    """Pretend that everything stored so far happened ``hours`` ago."""
    when = timezone.now() - timedelta(hours=hours)
    Paste.objects.update(submitted_at=when)
    SolarSystem.objects.update(scanned_at=when)
    Occupation.objects.update(seen_at=when)
    return when


def test_unchanged_system_counts_as_seen_again_after_six_hours(member, make_user):
    _, plain = ApiToken.create(user=member, name="t")
    other = make_user("zweiter")
    _, other_plain = ApiToken.create(user=other, name="t")
    send(plain, fixture_text(SYSTEM))
    scans = GeoScan.objects.count()

    when = age_everything(hours=5)
    assert send(other_plain, fixture_text(SYSTEM)).json()["already_known"]
    assert SolarSystem.objects.get().scanned_at == when and Paste.objects.count() == 1

    age_everything(hours=7)
    before = timezone.now()
    assert not send(other_plain, fixture_text(SYSTEM)).json()["already_known"]
    solar = SolarSystem.objects.get()
    assert solar.scanned_at >= before and solar.scanned_by == other
    assert not Occupation.objects.filter(seen_at__lt=before).exists()
    assert Paste.objects.count() == 2
    assert GeoScan.objects.count() == scans and not PlanetEvent.objects.exists()

    # the next visit is recent again, and re-processing the old text does not turn the time back
    assert send(plain, fixture_text(SYSTEM)).json()["already_known"]
    process(Paste.objects.order_by("pk").first())
    assert SolarSystem.objects.get().scanned_at == solar.scanned_at


def test_old_system_pasted_by_hand_is_not_a_new_observation(member):
    submit(fixture_text(SYSTEM), member)
    when = age_everything(hours=7)
    assert submit(fixture_text(SYSTEM), member).already_known
    assert SolarSystem.objects.get().scanned_at == when and Paste.objects.count() == 1


def test_other_known_responses_are_not_stored_again(member):
    _, plain = ApiToken.create(user=member, name="t")
    text = fixture_text("api_research_2026-12-10.json")
    send(plain, text, url="https://api.iceuniverse.de/research")
    age_everything(hours=48)
    assert send(plain, text, url="https://api.iceuniverse.de/research").json()["already_known"]
    assert Paste.objects.count() == 1


def test_capture_notes_the_time_for_the_monitoring(member, client, settings):
    """Every delivered page counts, also a known one; a rejected path or an MCP call does not."""
    settings.IUDB_METRICS_TOKEN = "geheim"
    token, plain = ApiToken.create(user=member, name="t")
    send(plain, fixture_text(SYSTEM), url="https://api.iceuniverse.de/messages/inbox")
    token.refresh_from_db()
    assert token.last_used_at is not None and token.last_capture_at is None
    body = client.get(reverse("metrics"), HTTP_AUTHORIZATION="Bearer geheim").content.decode()
    assert "iudb_last_capture_timestamp_seconds" not in body and "iudb_userscripts_active 0" in body

    send(plain, fixture_text(SYSTEM))
    send(plain, fixture_text(SYSTEM))  # already known: the hook still works
    token.refresh_from_db()
    assert token.last_capture_at is not None
    body = client.get(reverse("metrics"), HTTP_AUTHORIZATION="Bearer geheim").content.decode()
    assert f"iudb_last_capture_timestamp_seconds {int(token.last_capture_at.timestamp())}" in body
    assert "iudb_userscripts_active 1" in body


def test_member_list_shows_the_script_version(member_client, member, make_user, guest):
    def listing(client=member_client):
        return client.get(reverse("member_list")).content.decode()

    token, plain = ApiToken.create(user=member, name="t")
    assert '<th title="Userscript' in listing() and "Zuletzt gesendet" not in listing()  # never delivered

    send(plain, fixture_text(SYSTEM))  # scripts before 1.7.0 report no version
    assert "≤ 1.6.1" in listing() and f"aktuell ist {SCRIPT_VERSION}" in listing()

    send(plain, fixture_text(SYSTEM), version=SCRIPT_VERSION)  # noted at once after an update
    assert f">{SCRIPT_VERSION}</span>" in listing() and "aktuell ist" not in listing()

    guest_client = Client()
    guest_client.force_login(guest)
    assert "Zuletzt gesendet" not in listing(guest_client)

    token.refresh_from_db()
    token.revoked = True
    token.save()
    assert "Zuletzt gesendet" not in listing()


@pytest.mark.parametrize("version", [None, 17, "<b>1</b>", "1." + "0" * 30, ["1.7.0"]])
def test_odd_script_versions_are_ignored(member, version):
    token, plain = ApiToken.create(user=member, name="t")
    assert send(plain, fixture_text(SYSTEM), version=version).status_code == 200
    token.refresh_from_db()
    assert token.script_version == "" and token.last_capture_at is not None


def test_capture_needs_a_valid_token(member, guest):
    text = fixture_text(SYSTEM)
    assert send("", text).status_code == 401
    assert send("iudb_falsch", text).status_code == 401
    revoked, plain = ApiToken.create(user=member, name="alt")
    revoked.revoked = True
    revoked.save()
    assert send(plain, text).status_code == 401
    _, guest_token = ApiToken.create(user=guest, name="gast")
    assert send(guest_token, text).status_code == 401
    member.is_active = False
    member.save()
    _, inactive = ApiToken.create(user=member, name="weg")
    assert send(inactive, text).status_code == 401
    assert not Paste.objects.exists()


def test_capture_ignores_the_session(member_client):
    """A logged-in browser without a token gets nothing stored: the endpoint has no CSRF check."""
    assert send("", fixture_text(SYSTEM), client=member_client).status_code == 401
    assert not Paste.objects.exists()


def test_capture_can_be_switched_off(member):
    _, plain = ApiToken.create(user=member, name="t")
    site = SiteSettings.load()
    site.allow_userscript = False
    site.save()
    response = send(plain, fixture_text(SYSTEM))
    assert response.status_code == 403 and response.json()["disabled"]
    assert reverse("userscript") and Client().get(reverse("userscript")).status_code == 404


@pytest.mark.parametrize(
    "url",
    [
        "https://api.iceuniverse.de/messages",
        "https://api.iceuniverse.de/messages/inbox",
        "https://api.iceuniverse.de/notepad",
        "",
        None,
    ],
)
def test_capture_only_takes_listed_paths(member, url):
    _, plain = ApiToken.create(user=member, name="t")
    assert send(plain, fixture_text(SYSTEM), url=url).status_code == 400
    assert not Paste.objects.exists()


def test_capture_rejects_bad_bodies(member, settings):
    _, plain = ApiToken.create(user=member, name="t")
    headers = {"Authorization": f"Bearer {plain}"}
    client = Client()
    assert client.post(CAPTURE, "kein json", content_type="application/json", headers=headers).status_code == 400
    assert client.post(CAPTURE, "[1]", content_type="application/json", headers=headers).status_code == 400
    assert send(plain, "   ").status_code == 400
    settings.IUDB_MAX_PASTE_CHARS = 10
    assert send(plain, "x" * 11).status_code == 413
    assert not Paste.objects.exists()


def test_capture_rate_limit(member, settings):
    settings.IUDB_CAPTURE_PER_MINUTE = 2
    _, plain = ApiToken.create(user=member, name="t")
    text = fixture_text(SYSTEM)
    assert [send(plain, text).status_code for _ in range(3)] == [200, 200, 429]


# --- player check ------------------------------------------------------------------------------

API = "https://api.iceuniverse.de"
FLEET = "api_fleet_2026-12-21.json"  # "playerId": 1


def test_pages_of_another_player_are_refused(member, make_user):
    Player.objects.create(name="Mitglied", game_id=40)
    Player.objects.create(name="Zweiter", game_id=1)
    _, plain = ApiToken.create(user=member, name="t")
    for _ in range(2):
        response = send(plain, fixture_text(FLEET), url=f"{API}/fleet", player=40)  # the page itself counts
        answer = response.json()
        assert response.status_code == 200 and answer["wrong_player"] and "Zweiter" in answer["message"]
    research = fixture_text("api_research_2026-12-10.json")
    assert send(plain, research, url=f"{API}/research", player=1).json()["wrong_player"]
    assert send(plain, research, url=f"{API}/research", player=77).json()["wrong_player"]
    assert not Paste.objects.exists()
    assert AuditEvent.objects.filter(action="capture.other_player", message__contains="Zweiter").count() == 1

    # the same page is stored for the player it belongs to
    _, other = ApiToken.create(user=make_user("zweiter"), name="t")
    answer = send(other, fixture_text(FLEET), url=f"{API}/fleet").json()
    assert "wrong_player" not in answer and Paste.objects.get().submitted_by.username == "zweiter"


def test_own_and_shared_pages_are_taken(member):
    Player.objects.create(name="Mitglied", game_id=1)
    _, plain = ApiToken.create(user=member, name="t")
    assert "wrong_player" not in send(plain, fixture_text(FLEET), url=f"{API}/fleet").json()
    research = fixture_text("api_research_2026-12-10.json")
    assert "wrong_player" not in send(plain, research, url=f"{API}/research", player=1).json()
    assert "wrong_player" not in send(plain, fixture_text(SYSTEM), player=40).json()
    assert Paste.objects.count() == 3


@pytest.mark.parametrize("game_id", [None, "missing"])
def test_unknown_own_id_refuses_nothing(member, game_id):
    if game_id is None:
        Player.objects.create(name="Mitglied")
    Player.objects.create(name="Zweiter", game_id=1)
    _, plain = ApiToken.create(user=member, name="t")
    assert "wrong_player" not in send(plain, fixture_text(FLEET), url=f"{API}/fleet").json()
    assert Paste.objects.count() == 1


def test_player_and_shared_paths_are_captured():
    assert set(PLAYER_PATHS) | set(SHARED_PATHS) <= set(CAPTURE_PATHS)
    assert not set(PLAYER_PATHS) & set(SHARED_PATHS)


# --- the userscript ----------------------------------------------------------------------------


def test_game_hosts():
    assert game_hosts("https://www.iceuniverse.de/spiel") == [
        "iceuniverse.de",
        "www.iceuniverse.de",
        "api.iceuniverse.de",
    ]
    assert game_hosts("") == []


def test_userscript_is_served_without_login():
    response = Client().get(reverse("userscript"))
    script = response.content.decode()
    assert response.status_code == 200 and response["Content-Type"].startswith("text/javascript")
    assert "// ==UserScript==" in script and "@run-at       document-start" in script
    assert "// @match        https://iceuniverse.de/*" in script
    assert "// @match        https://www.iceuniverse.de/*" in script
    assert "// @connect      testserver" in script
    assert '"captureUrl": "http://testserver/einfuegen/erfassen/"' in script
    assert '"api.iceuniverse.de"' in script
    assert f"// @version      {SCRIPT_VERSION}" in script and f'"version": "{SCRIPT_VERSION}"' in script
    assert f'"minInterval": {SCRIPT_MIN_INTERVAL}' in script
    assert '"instantPaths": ["/messages/fleet-reports", "/galaxy/system"]' in script
    assert '"repeatPaths": ["/galaxy/system"]' in script
    # only paths the script captures, and never one the game reloads in the background
    assert set(SCRIPT_INSTANT_PATHS) <= set(CAPTURE_PATHS)
    assert "/research" not in SCRIPT_INSTANT_PATHS
    for path in CAPTURE_PATHS:
        assert f'"{path}"' in script
    # of the messages only the fleet reports: private messages stay in the game
    assert [p for p in CAPTURE_PATHS if p.startswith("/messages")] == ["/messages/fleet-reports"]
    assert '"/messages"' not in script and "&quot;" not in script


def test_profile_explains_the_userscript(member_client):
    content = member_client.get(reverse("profile")).content.decode()
    assert reverse("userscript") in content and "Zugangsschlüssel erstellen" in content
