"""Admins act for another member."""

from datetime import timedelta

import pytest
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from accounts.acting import SESSION_KEY
from accounts.models import ApiToken, AuditEvent, User
from fleet.models import FleetSnapshot
from ingest.models import Paste
from logistics.models import Order

from .helpers import fixture_text

pytestmark = pytest.mark.django_db
FLEET = "api_fleet_2026-12-21.json"


@pytest.fixture
def acting(admin_client, member):
    admin_client.post(reverse("acting_start", args=[member.pk]))
    return admin_client


def expire(client):
    session = client.session
    session[SESSION_KEY] = {**session[SESSION_KEY], "until": int((timezone.now() - timedelta(minutes=1)).timestamp())}
    session.save()


def test_paste_and_order_belong_to_the_member(acting, member, admin_user):
    body = acting.get(reverse("home")).content.decode()
    assert "Du handelst als" in body and "zurück zu chef" in body and "Hallo mitglied" in body
    acting.post(reverse("paste_new"), {"text": fixture_text(FLEET)})
    paste = Paste.objects.get()
    assert (paste.submitted_by, paste.entered_by) == (member, admin_user)
    assert FleetSnapshot.objects.exists() and not FleetSnapshot.objects.exclude(user=member).exists()
    event = AuditEvent.objects.get(action="paste.submitted")
    assert (event.user, event.acting_admin) == (member, admin_user)
    assert "eingetragen durch chef" in acting.get(reverse("paste_detail", args=[paste.pk])).content.decode()
    order = Order.objects.create(requester=member, galaxy=1, system=1, position=1)
    acting.post(reverse("order_close", args=[order.pk]))
    order.refresh_from_db()
    assert order.status == "done" and order.closed_by == member


def test_back_to_the_admin(acting, admin_user, member):
    # the member's rights apply, not the admin's
    assert acting.get(reverse("audit_log")).status_code == 403
    assert acting.get(reverse("site_settings")).status_code == 403
    acting.post(reverse("acting_stop"))
    response = acting.get(reverse("audit_log"))
    assert response.status_code == 200 and "durch chef" in response.content.decode()
    assert response.wsgi_request.user == admin_user and "Du handelst als" not in response.content.decode()
    assert [e.action for e in AuditEvent.objects.filter(acting_admin=admin_user).order_by("pk")] == [
        "acting.started",
        "acting.ended",
    ]


def test_logout_ends_it(acting, admin_user, member):
    acting.post(reverse("logout"))
    assert SESSION_KEY not in acting.session and "_auth_user_id" not in acting.session
    event = AuditEvent.objects.get(action="acting.ended")
    assert (event.user, event.acting_admin) == (member, admin_user) and "abgemeldet" in event.message


def test_only_admins_and_only_for_members(client, make_user, member, admin_user, guest):
    leader = make_user("hc")
    User.objects.filter(pk=leader.pk).update(game_rank="hc")
    client.force_login(leader)
    assert client.post(reverse("acting_start", args=[member.pk])).status_code == 403
    assert "handeln</button>" not in client.get(reverse("member_list")).content.decode()
    client.force_login(admin_user)
    assert client.get(reverse("member_list")).content.decode().count("handeln</button>") == 2  # hc and mitglied
    for target in (make_user("chef2", "admin"), guest, admin_user):
        assert client.post(reverse("acting_start", args=[target.pk])).status_code == 403
    assert client.get(reverse("acting_start", args=[member.pk])).status_code == 405
    assert SESSION_KEY not in client.session


@pytest.mark.parametrize("name", ["password_change", "token_create", "oauth_authorize", "admin:index"])
def test_secrets_of_the_member_stay_closed(acting, name):
    for response in (acting.get(reverse(name)), acting.post(reverse(name), {"name": "x"})):
        assert response.status_code == 302 and response.url == reverse("home")
    assert not ApiToken.objects.exists()
    assert "Zugangsschlüssel erstellen" not in acting.get(reverse("profile")).content.decode()


def test_nothing_is_stored_after_the_time_is_up(acting, admin_user):
    expire(acting)
    response = acting.post(reverse("paste_new"), {"text": fixture_text(FLEET)}, follow=True)
    assert "wurde nicht gespeichert" in response.content.decode() and response.wsgi_request.user == admin_user
    assert not Paste.objects.exists() and SESSION_KEY not in acting.session
    assert "Zeit abgelaufen" in AuditEvent.objects.get(action="acting.ended").message


def test_expired_htmx_request_reloads_the_page(acting):
    expire(acting)
    response = acting.post(reverse("paste_new"), {"text": "x"}, HTTP_HX_REQUEST="true")
    assert response["HX-Redirect"] == reverse("home")


@pytest.mark.parametrize("change", [{"is_active": False}, {"role": "admin"}])
def test_ends_when_no_longer_allowed(acting, member, admin_user, change):
    User.objects.filter(pk=member.pk).update(**change)
    assert acting.get(reverse("home")).wsgi_request.user == admin_user
    assert SESSION_KEY not in acting.session


def test_ends_when_the_admin_loses_the_role(acting, member, admin_user):
    User.objects.filter(pk=admin_user.pk).update(role="member")
    assert acting.get(reverse("home")).wsgi_request.user == admin_user


def test_forms_opened_before_the_switch_are_refused(admin_user, member):
    client = Client(enforce_csrf_checks=True)
    client.force_login(admin_user)
    client.get(reverse("paste_new"))
    old = client.cookies["csrftoken"].value
    client.post(reverse("acting_start", args=[member.pk]), {"csrfmiddlewaretoken": old})
    assert SESSION_KEY in client.session
    response = client.post(reverse("paste_new"), {"text": fixture_text(FLEET), "csrfmiddlewaretoken": old})
    assert response.status_code == 403 and "veraltet" in response.content.decode()
    assert not Paste.objects.exists()


def test_bookmarklet_stays_with_the_admin(acting, admin_user):
    """It sends the admin's own game tab."""
    acting.post(reverse("bookmarklet"), {"text": fixture_text(FLEET), "url": "https://iceuniverse.de/game"})
    paste = Paste.objects.get()
    assert (paste.submitted_by, paste.entered_by) == (admin_user, None)
    assert AuditEvent.objects.get(action="paste.submitted").acting_admin is None


def test_member_is_told(acting, client, member):
    own = Client()
    own.force_login(member)
    assert "chef hat am" in own.get(reverse("home")).content.decode()
    assert "chef hat am" not in acting.get(reverse("home")).content.decode()
    AuditEvent.objects.update(created_at=timezone.now() - timedelta(days=8))
    assert "chef hat am" not in own.get(reverse("home")).content.decode()


def test_log_line_names_both(admin_client, member, caplog):
    with caplog.at_level("INFO", logger="iudb.audit"):
        admin_client.post(reverse("acting_start", args=[member.pk]))
    assert "action=acting.started user=mitglied by=chef" in caplog.text
