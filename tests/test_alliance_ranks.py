"""In-game ranks (HP/HC/Mitglied): member page parser, rank sync and HP/HC permissions."""

from datetime import timedelta

import pytest
from django.urls import reverse
from django.utils import timezone

from accounts.models import Invite, User
from core.models import SiteSettings
from ingest.parsers.base import detect
from ingest.services import submit

from .helpers import fixture_text

pytestmark = pytest.mark.django_db
PAGE = "alliance_members_2026-12-09.txt"
PAGE_HC = "alliance_members_hc_2026-12-14.txt"  # leadership view with internal remarks


def test_parser_reads_all_members_and_ranks():
    text = fixture_text(PAGE)
    parser = detect(text)
    assert parser.key == "alliance_members"
    (record,) = parser.parse(text).records
    data = record.data
    assert (data["tag"], data["name"]) == ("TAG", "Testallianz")
    assert len(data["members"]) == 14 and data["complete"]
    ranks = {m["name"]: m["rank"] for m in data["members"]}
    assert ranks["SpielerA"] == "hp"
    assert {name for name, rank in ranks.items() if rank == "hc"} == {"SpielerB", "SpielerC", "SpielerG"}
    assert not record.warnings


def test_parser_warns_on_truncated_copy():
    text = fixture_text(PAGE)
    text = text[: text.index("SpielerN")]
    (record,) = detect(text).parse(text).records
    assert len(record.data["members"]) == 13 and not record.data["complete"]
    assert any("unvollständig" in w for w in record.warnings)


def test_parser_skips_remarks_in_leadership_view():
    """HP/HC see an "Interne Bemerkung" block per member; it must not shift the list."""
    text = fixture_text(PAGE_HC)
    parser = detect(text)
    assert parser.key == "alliance_members"
    (record,) = parser.parse(text).records
    data = record.data
    assert (data["tag"], data["name"]) == ("TAG", "Testallianz")
    assert [m["name"] for m in data["members"]] == [f"Spieler{c}" for c in "ABCDEFGHIJKLMN"]
    assert data["complete"] and not record.warnings
    ranks = {m["name"]: m["rank"] for m in data["members"]}
    assert ranks["SpielerA"] == "hp"
    assert {n for n, r in ranks.items() if r == "hc"} == {f"Spieler{c}" for c in "BCDGHKM"}
    assert all("remark" not in m for m in data["members"])


def test_parser_skips_multiline_remark():
    text = fixture_text(PAGE_HC).replace(
        "SpielerB\nHC\nInterne Bemerkung\nKeine Bemerkung",
        "SpielerB\nHC\nInterne Bemerkung\nZeile eins\nZeile zwei",
    )
    assert "Zeile zwei" in text
    (record,) = detect(text).parse(text).records
    assert [m["name"] for m in record.data["members"]][:3] == ["SpielerA", "SpielerB", "SpielerC"]
    assert "Zeile eins" not in str(record.data)


def test_unknown_ranks_never_strip_ranks(admin_user, make_user):
    """A misread list (unknown rank labels) must not remove ranks of members missing in it."""
    hc = make_user("SpielerB")
    hc.game_rank = "hc"
    hc.save()
    text = fixture_text(PAGE).replace("SpielerB\nHC", "SpielerX\nGeneral")
    (record,) = detect(text).parse(text).records
    assert not record.data["complete"]
    submit(text, admin_user)
    hc.refresh_from_db()
    assert hc.game_rank == "hc"


def test_hc_paste_keeps_ranks(make_user):
    hc = make_user("SpielerM")
    hc.game_rank = "hc"
    hc.save()
    hp, other_hc, member = make_user("SpielerA"), make_user("SpielerB"), make_user("SpielerE")
    for user, rank in ((hp, "hp"), (other_hc, "hc"), (member, "member")):
        user.game_rank = rank
        user.save()
    result = submit(fixture_text(PAGE_HC), hc)
    assert result.paste.result[0]["status"] == "unchanged"
    for user, rank in ((hc, "hc"), (hp, "hp"), (other_hc, "hc"), (member, "member")):
        user.refresh_from_db()
        assert user.game_rank == rank


def test_admin_paste_syncs_ranks(admin_user, make_user):
    hp = make_user("SpielerA")
    hc = make_user("spielerb")  # case-insensitive match
    gone = make_user("Ehemaliger")
    gone.game_rank = "hc"
    gone.save()
    result = submit(fixture_text(PAGE), admin_user)
    entry, sidebar = result.paste.result
    assert entry["status"] == "updated"
    assert sidebar["label"].startswith("Planetenstatus")
    hp.refresh_from_db(), hc.refresh_from_db(), gone.refresh_from_db()
    assert (hp.game_rank, hc.game_rank, gone.game_rank) == ("hp", "hc", "")
    assert hp.can_manage_members and hc.can_manage_members
    assert "ohne iudb-Zugang" in entry["message"]
    site = SiteSettings.load()
    assert site.alliance_tag == "TAG" and site.alliance_name == "Testallianz"


def test_member_paste_changes_nothing(member, make_user):
    hp = make_user("SpielerA")
    result = submit(fixture_text(PAGE), member)
    assert result.paste.result[0]["status"] == "skipped"
    hp.refresh_from_db()
    assert hp.game_rank == ""


def test_hc_cannot_promote_via_paste(make_user):
    hc = make_user("SpielerG")
    hc.game_rank = "hc"
    hc.save()
    other = make_user("SpielerB")  # HC in the list
    member_in_list = make_user("SpielerD")
    text = fixture_text(PAGE).replace("SpielerG\nHC", "SpielerG\nHP")  # forged self-promotion
    submit(text, hc)
    hc.refresh_from_db(), other.refresh_from_db(), member_in_list.refresh_from_db()
    assert hc.game_rank == "hc"
    assert other.game_rank == ""  # HC may not appoint HC
    assert member_in_list.game_rank == "member"


def test_older_paste_does_not_override_newer_rank(admin_user, make_user):
    user = make_user("SpielerD")
    user.set_game_rank("hc", timezone.now() + timedelta(days=1))
    user.save()
    submit(fixture_text(PAGE), admin_user)
    user.refresh_from_db()
    assert user.game_rank == "hc"


def _login(client, user):
    client.force_login(user)
    return client


def test_hc_invites_members_but_not_admins(client, make_user):
    hc = make_user("hc")
    hc.game_rank = "hc"
    hc.save()
    _login(client, hc)
    assert client.get(reverse("invite_list")).status_code == 200
    client.post(reverse("invite_list"), {"note": "x", "role": "admin", "days": 3})
    assert not Invite.objects.exists()
    client.post(reverse("invite_list"), {"note": "x", "role": "member", "days": 3})
    assert Invite.objects.get().role == "member"
    assert client.get(reverse("site_settings")).status_code == 403
    assert client.get(reverse("audit_log")).status_code == 403
    assert client.get("/django-admin/").status_code == 302  # not staff -> admin login


def test_edit_rules_between_ranks(client, admin_user, make_user):
    hp, hc, member = make_user("hp"), make_user("hc"), make_user("einfach")
    for user, rank in ((hp, "hp"), (hc, "hc")):
        user.game_rank = rank
        user.save()
    assert hp.can_edit_member(hc) and hp.can_edit_member(member)
    assert hc.can_edit_member(member)
    assert not hc.can_edit_member(hp) and not hc.can_edit_member(hc) and not hp.can_edit_member(admin_user)
    assert not member.can_manage_members

    _login(client, hc)
    assert client.get(reverse("member_edit", args=[hp.pk])).status_code == 403
    response = client.post(
        reverse("member_edit", args=[member.pk]), {"role": "member", "game_rank": "hc", "is_active": "on"}
    )
    assert response.status_code == 200  # HC may not appoint HC: form error
    member.refresh_from_db()
    assert member.game_rank == ""
    client.post(reverse("member_edit", args=[member.pk]), {"role": "guest", "game_rank": "member"})
    member.refresh_from_db()
    assert (member.role, member.game_rank, member.is_active) == ("guest", "member", False)
    assert member.game_rank_updated_at is not None


def test_guest_with_rank_cannot_manage(make_user):
    guest = make_user("partner", role="guest")
    guest.game_rank = "hp"
    guest.save()
    assert not guest.can_manage_members
    assert User.objects.get(pk=guest.pk).rank_level == 2
