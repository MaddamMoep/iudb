"""Member absences: own entries, entries by managers, visibility."""

from datetime import timedelta

import pytest
from django.urls import reverse
from django.utils import timezone

from accounts.models import Absence, AuditEvent

pytestmark = pytest.mark.django_db

URL = reverse("absence_list")


def _dates(start=0, end=3):
    today = timezone.localdate()
    return {"start": today + timedelta(days=start), "end": today + timedelta(days=end)}


def test_member_enters_own_absence(member_client, member, make_user):
    other = make_user("andere")
    response = member_client.post(URL, {**_dates(), "note": "Urlaub", "user": other.pk})
    assert response.status_code == 302
    absence = Absence.objects.get()
    assert (absence.user, absence.created_by, absence.note) == (member, member, "Urlaub")  # "user" is ignored
    assert not AuditEvent.objects.filter(action__startswith="absence").exists()
    content = member_client.get(URL).content.decode()
    assert "Urlaub" in content and "jetzt" in content and 'name="user"' not in content


def test_dates_are_checked(member_client):
    content = member_client.post(URL, _dates(start=3, end=1)).content.decode()
    assert "am oder nach dem ersten Tag" in content
    content = member_client.post(URL, _dates(start=-5, end=-1)).content.decode()
    assert "Vergangenheit" in content
    assert not Absence.objects.exists()


def test_manager_enters_and_deletes_for_others(client, make_user):
    hc = make_user("hc")
    hc.game_rank = "hc"
    hc.save()
    member = make_user("mitglied")
    client.force_login(hc)
    assert 'name="user"' in client.get(URL).content.decode()
    client.post(URL, {**_dates(2, 4), "user": member.pk})
    absence = Absence.objects.get()
    assert (absence.user, absence.created_by) == (member, hc)
    assert AuditEvent.objects.filter(action="absence.created").exists()
    client.post(reverse("absence_delete", args=[absence.pk]))
    assert not Absence.objects.exists() and AuditEvent.objects.filter(action="absence.deleted").exists()


def test_others_cannot_delete(client, make_user):
    owner, stranger = make_user("owner"), make_user("stranger")
    absence = Absence.objects.create(user=owner, **_dates())
    client.force_login(stranger)
    assert client.post(reverse("absence_delete", args=[absence.pk])).status_code == 403
    assert reverse("absence_delete", args=[absence.pk]) not in client.get(URL).content.decode()
    client.force_login(owner)
    client.post(reverse("absence_delete", args=[absence.pk]))
    assert not Absence.objects.exists()


def test_past_absences_drop_out_and_member_list_shows_them(member_client, member, make_user):
    other = make_user("andere")
    Absence.objects.create(user=member, **_dates(-10, -2), note="vorbei")
    Absence.objects.create(user=member, **_dates(-1, 2))
    Absence.objects.create(user=other, **_dates(5, 9))
    assert "vorbei" not in member_client.get(URL).content.decode()
    response = member_client.get(reverse("member_list"))
    rows = {m.username: m for m in response.context["members"]}
    assert rows["mitglied"].absent_now and not rows["andere"].absent_now and rows["andere"].absence
    end = (timezone.localdate() + timedelta(days=2)).strftime("%d.%m.")
    assert f"bis {end}" in response.content.decode()


def test_guests_see_no_absences(client, guest, member):
    Absence.objects.create(user=member, **_dates(), note="geheim")
    client.force_login(guest)
    assert client.get(URL).status_code == 403
    content = client.get(reverse("member_list")).content.decode()
    assert "Abwesend" not in content and "geheim" not in content
