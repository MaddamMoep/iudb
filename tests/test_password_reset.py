"""Links an admin creates for a member who forgot the password."""

from datetime import timedelta

import pytest
from django.urls import reverse
from django.utils import timezone

from accounts.models import AuditEvent, PasswordResetLink

pytestmark = pytest.mark.django_db

NEW = "ein-ganz-neues-passwort-42"


def _create_link(admin_client, member):
    response = admin_client.post(reverse("password_reset_create", args=[member.pk]))
    assert response.status_code == 200
    url = response.context["url"]
    return url, url.rstrip("/").split("/")[-1]


def _reset(client, token, password=NEW):
    return client.post(reverse("password_reset", args=[token]), {"new_password1": password, "new_password2": password})


def test_admin_creates_a_link_and_the_member_sets_a_new_password(admin_client, client, member):
    page = admin_client.get(reverse("member_edit", args=[member.pk])).content.decode()
    assert "Link zum Zurücksetzen des Passworts erstellen" in page
    url, token = _create_link(admin_client, member)
    assert url.startswith("http") and member.username in admin_client.get(reverse("audit_log")).content.decode()
    link = PasswordResetLink.objects.get()
    assert link.token_hash != token and link.user == member  # only the hash is stored
    assert timedelta(hours=23) < link.expires_at - timezone.now() <= timedelta(hours=24)

    assert member.username in client.get(reverse("password_reset", args=[token])).content.decode()
    response = _reset(client, token)
    assert response.status_code == 302 and response.url == reverse("login")
    member.refresh_from_db()
    assert member.check_password(NEW) and not member.check_password(member.raw_password)
    assert client.post(reverse("login"), {"username": member.username, "password": NEW}).status_code == 302
    actions = set(AuditEvent.objects.values_list("action", flat=True))
    assert {"password_reset.created", "password_reset.used"} <= actions


def test_link_works_once_and_expires(admin_client, client, member, admin_user):
    _, token = _create_link(admin_client, member)
    assert _reset(client, token).status_code == 302
    client.logout()
    assert _reset(client, token, "noch-ein-anderes-passwort-7").status_code == 410
    link, token = PasswordResetLink.create(user=member, created_by=admin_user)
    PasswordResetLink.objects.filter(pk=link.pk).update(expires_at=timezone.now() - timedelta(minutes=1))
    assert client.get(reverse("password_reset", args=[token])).status_code == 410
    assert client.get(reverse("password_reset", args=["falsch"])).status_code == 410


def test_a_new_link_replaces_the_old_one(admin_client, client, member):
    _, first = _create_link(admin_client, member)
    _, second = _create_link(admin_client, member)
    assert client.get(reverse("password_reset", args=[first])).status_code == 410
    assert client.get(reverse("password_reset", args=[second])).status_code == 200


def test_weak_password_is_refused(admin_client, client, member):
    _, token = _create_link(admin_client, member)
    response = _reset(client, token, "123")
    assert response.status_code == 200 and response.context["form"].errors
    member.refresh_from_db()
    assert member.check_password(member.raw_password) and PasswordResetLink.objects.get().used_at is None


def test_only_admins_create_links(client, make_user, member):
    leader = make_user("Anführer")
    leader.game_rank = leader.GameRank.HP
    leader.save()
    client.force_login(leader)
    assert client.post(reverse("password_reset_create", args=[member.pk])).status_code == 403
    page = client.get(reverse("member_edit", args=[member.pk])).content.decode()
    assert "Link zum Zurücksetzen" not in page  # HP/HC edit members, but cannot take over accounts
    client.force_login(member)
    assert client.post(reverse("password_reset_create", args=[leader.pk])).status_code == 403
    assert not PasswordResetLink.objects.exists()


def test_only_superusers_create_links_for_superusers(client, make_user):
    admin, owner = make_user("Verwalter", role="admin"), make_user("Betreiber", role="admin")
    owner.is_superuser = True
    owner.save()
    create, edit = reverse("password_reset_create", args=[owner.pk]), reverse("member_edit", args=[owner.pk])
    client.force_login(admin)
    assert client.post(create).status_code == 403
    assert "Link zum Zurücksetzen" not in client.get(edit).content.decode()
    assert not PasswordResetLink.objects.exists()
    client.force_login(owner)
    assert "Link zum Zurücksetzen" in client.get(edit).content.decode()
    assert client.post(create).status_code == 200


def test_reset_lifts_a_login_lockout(admin_client, client, member):
    for _ in range(5):
        client.post(reverse("login"), {"username": member.username, "password": "falsch"})
    assert client.post(reverse("login"), {"username": member.username, "password": "x"}).status_code == 429
    _, token = _create_link(admin_client, member)
    _reset(client, token)
    assert client.post(reverse("login"), {"username": member.username, "password": NEW}).status_code == 302


def test_blocked_while_acting_for_a_member(admin_client, member, make_user):
    other = make_user("Andere")
    admin_client.post(reverse("acting_start", args=[member.pk]))
    response = admin_client.post(reverse("password_reset_create", args=[other.pk]))
    assert response.status_code == 302 and response.url == reverse("home")
    assert not PasswordResetLink.objects.exists()
