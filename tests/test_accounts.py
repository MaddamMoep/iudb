import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse

from accounts.models import AuditEvent, Invite
from core.models import SiteSettings

pytestmark = pytest.mark.django_db
User = get_user_model()


def test_login_required_everywhere(client):
    for name in ["home", "scan_list", "tech_list", "member_list", "paste_new"]:
        response = client.get(reverse(name))
        assert response.status_code == 302
        assert reverse("login") in response["Location"]
    assert client.get(reverse("healthz")).status_code == 200
    assert client.get(reverse("login")).status_code == 200


def test_invite_flow(client, admin_client, admin_user):
    response = admin_client.post(reverse("invite_list"), {"note": "Neuling", "role": "member", "days": 3})
    link = response.context["new_link"]
    token = link.rstrip("/").split("/")[-1]
    invite = Invite.objects.get()
    assert invite.token_hash != token  # only the hash is stored in the DB
    client.logout()
    data = {
        "username": "Neuling",
        "home_planet": "2:98:1",
        "password1": "lang-genug-123",
        "password2": "lang-genug-123",
    }
    response = client.post(reverse("register", args=[token]), data)
    assert response.status_code == 302
    user = User.objects.get(username="Neuling")
    assert user.role == "member" and not user.is_staff
    # second use fails
    client.logout()
    data["username"] = "Zweiter"
    assert client.post(reverse("register", args=[token]), data).status_code == 410
    assert AuditEvent.objects.filter(action="account.registered").exists()


def test_revoked_or_expired_invite_invalid(client, admin_user):
    invite, token = Invite.create(created_by=admin_user, days=1)
    invite.revoked = True
    invite.save()
    assert client.get(reverse("register", args=[token])).status_code == 410
    assert client.get(reverse("register", args=["falsch"])).status_code == 410


def test_member_cannot_manage(member_client):
    assert member_client.get(reverse("invite_list")).status_code == 403
    assert member_client.get(reverse("site_settings")).status_code == 403
    assert member_client.get(reverse("audit_log")).status_code == 403


def test_admin_cannot_demote_self_or_last_admin(admin_client, admin_user, member):
    url = reverse("member_edit", args=[admin_user.pk])
    response = admin_client.post(url, {"role": "member", "is_active": "on"})
    assert response.status_code == 200
    admin_user.refresh_from_db()
    assert admin_user.role == "admin"
    response = admin_client.post(reverse("member_edit", args=[member.pk]), {"role": "guest", "is_active": ""})
    assert response.status_code == 302
    member.refresh_from_db()
    assert member.role == "guest" and not member.is_active


def test_lockout_after_failed_logins(client, member):
    for _ in range(5):
        client.post(reverse("login"), {"username": member.username, "password": "falsch"})
    response = client.post(reverse("login"), {"username": member.username, "password": member.raw_password})
    assert response.status_code == 429


def test_successful_login(client, member):
    response = client.post(reverse("login"), {"username": member.username, "password": member.raw_password})
    assert response.status_code == 302
    assert AuditEvent.objects.filter(action="account.login").exists()


SETTINGS_POST = {
    "alliance_name": "Eiskalt",
    "alliance_tag": "EK",
    "game_url": "https://iceuniverse.de",
    "rating_outstanding_points": 450,
    "rating_very_good_points": 300,
    "rating_medium_points": 200,
    "rating_moon_points": 20,
    "rating_special_points": "Gold = 40\n# Kommentar\nWenig Rohstoffe = -10",
    "rating_genetics_points": 10,
    "scan_fresh_days": 2,
    "scan_old_days": 10,
    "reservation_days": 14,
    "scan_claim_days": 3,
    "transfer_weights": "Stahl = 2\nEnergie = 0,5",
}


def test_settings_page(admin_client):
    response = admin_client.post(reverse("site_settings"), SETTINGS_POST)
    assert response.status_code == 302
    assert "EK" in admin_client.get(reverse("home")).content.decode()
    assert SiteSettings.load().special_points() == [("Gold", 40), ("Wenig Rohstoffe", -10)]
    assert SiteSettings.load().transfer_weight_list() == [("Stahl", 2.0), ("Energie", 0.5)]


def test_settings_reject_outstanding_not_above_very_good(admin_client):
    response = admin_client.post(reverse("site_settings"), {**SETTINGS_POST, "rating_outstanding_points": 300})
    assert response.status_code == 200
    assert "rating_very_good_points" in response.context["form"].errors


def test_settings_reject_invalid_special_points(admin_client):
    response = admin_client.post(reverse("site_settings"), {**SETTINGS_POST, "rating_special_points": "Gold viel"})
    assert response.status_code == 200
    assert "Zeile 1: erwartet" in response.content.decode()


def test_settings_reject_invalid_transfer_weights(admin_client):
    response = admin_client.post(reverse("site_settings"), {**SETTINGS_POST, "transfer_weights": "Stahl = -2"})
    assert response.status_code == 200
    assert "Ressource = Faktor" in response.content.decode()


def test_play_style_in_profile_and_member_list(member_client, member):
    response = member_client.post(reverse("profile"), {"home_planet": "", "play_style": "haendler"})
    assert response.status_code == 302
    member.refresh_from_db()
    assert member.get_play_style_display() == "Händler"
    body = member_client.get(reverse("member_list")).content.decode()
    assert "Spielstil" in body and 'class="badge style-haendler">Händler<' in body
    member_client.post(reverse("profile"), {"home_planet": "", "play_style": "eiswasserbuddler"})
    member.refresh_from_db()
    assert member.get_play_style_display() == "Eis-Wasser-Buddler"
    body = member_client.get(reverse("member_list")).content.decode()
    assert 'class="badge style-eiswasserbuddler">Eis-Wasser-Buddler<' in body
    member_client.post(reverse("profile"), {"home_planet": "", "play_style": ""})
    member.refresh_from_db()
    assert member.play_style == ""
