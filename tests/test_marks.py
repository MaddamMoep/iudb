"""Single players marked as enemy or friend, and the player list by diplomacy."""

import re
from datetime import timedelta

import pytest
from django.urls import reverse
from django.utils import timezone

from accounts.models import AuditEvent, User
from core.models import SiteSettings
from mcp.tools import TOOLS, Context
from scans.models import Planet
from universe.handlers import _merge_player
from universe.models import Alliance, Occupation, Player

pytestmark = pytest.mark.django_db


@pytest.fixture
def raider():
    player = Player.objects.create(name="SpielerA")
    planet = Planet.objects.create(galaxy=3, system=42, position=2)
    Occupation.objects.create(planet=planet, owner=player, seen_at=timezone.now())
    return player


def mark(client, player, value="enemy", note="raubt Transporte"):
    return client.post(reverse("player_mark", args=[player.pk]), {"mark": value, "mark_note": note}, follow=True)


def test_mark_shows_everywhere(admin_client, admin_user, raider):
    ally = Alliance.objects.create(tag="AllyB")
    Player.objects.filter(pk=raider.pk).update(alliance=ally)
    body = mark(admin_client, raider).content.decode()
    assert "Markiert als <strong>Feind</strong>: raubt Transporte" in body and "von chef am" in body
    for url in (
        reverse("player_list"),
        reverse("system_detail", args=[3, 42]),
        ally.get_absolute_url(),
    ):
        assert (
            '<span class="badge mark-enemy" title="raubt Transporte">Feind</span>'
            in admin_client.get(url).content.decode()
        )
    event = AuditEvent.objects.get(action="player.marked")
    assert event.message == "Markierung SpielerA → Feind" and event.data == {"note": "raubt Transporte"}
    ctx = Context(user=admin_user, site=SiteSettings.load(), base_url=lambda path: path)
    assert TOOLS["find_player"].run(ctx, {"name": "SpielerA"})["players"][0]["mark"] == "Feind"
    positions = TOOLS["solar_system"].run(ctx, {"galaxy": 3, "system": 42})["positions"]
    assert positions[1]["mark"] == "Feind"


def test_removing_a_mark_drops_the_note(admin_client, raider):
    mark(admin_client, raider)
    mark(admin_client, raider)  # unchanged: not logged again
    assert AuditEvent.objects.filter(action="player.marked").count() == 1
    body = mark(admin_client, raider, "").content.decode()
    raider.refresh_from_db()
    assert (raider.mark, raider.mark_note) == ("", "") and "Markiert als" not in body


def test_only_leaders_mark(client, make_user, member, raider):
    client.force_login(member)
    assert mark(client, raider).status_code == 403
    assert "Als Feind oder Freund" not in client.get(raider.get_absolute_url()).content.decode()
    leader = make_user("hc")
    User.objects.filter(pk=leader.pk).update(game_rank="hc")
    client.force_login(leader)
    assert mark(client, raider, "friend", "").status_code == 200
    assert mark(client, raider, "unsinn").status_code == 200  # refused with a message
    raider.refresh_from_db()
    assert raider.mark == "friend" and raider.marked_by == leader


def test_groups_match_the_filtered_list(member_client):
    SiteSettings.objects.update_or_create(pk=1, defaults={"alliance_tag": "Wir"})
    # the own alliance counts as own, whatever its stored status
    for tag, status in (("WIR", "ally"), ("AllyB", "ally"), ("AllyC", "war"), ("AllyD", "nap"), ("AllyE", "")):
        ally = Alliance.objects.create(tag=tag, status=status)
        Player.objects.create(name=f"von {tag}", alliance=ally)
    Player.objects.create(name="allein", mark="enemy")
    Player.objects.create(name="befreundet", mark="friend")
    body = member_client.get(reverse("player_list")).content.decode()
    groups = re.findall(r'class="chip" href="\?(\w+=\w+)".*?<small class="muted">(\d+)</small>', body)
    assert dict(groups) == {
        "mark=enemy": "1",
        "mark=friend": "1",
        "status=war": "1",
        "status=nap": "1",
        "status=ally": "1",
        "status=own": "1",
        "status=neutral": "1",
        "status=none": "2",
    }
    for query, count in groups:
        assert f"{count} Spieler ·" in member_client.get(f"{reverse('player_list')}?{query}").content.decode()
    assert "2 Spieler ·" in member_client.get(reverse("player_list") + "?mark=any").content.decode()


def test_mark_survives_a_rename(raider, member):
    """The newer mark wins when two rows turn out to be the same player."""
    now = timezone.now()
    known = Player.objects.create(name="SpielerB", game_id=7, mark="friend", marked_at=now - timedelta(days=2))
    Player.objects.filter(pk=raider.pk).update(mark="enemy", mark_note="neu", marked_by=member, marked_at=now)
    _merge_player(known, Player.objects.get(pk=raider.pk))
    assert (known.mark, known.mark_note, known.marked_by) == ("enemy", "neu", member)
