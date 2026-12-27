"""Estimated activity from the score history: classification, player ids, queue signals, MCP."""

import json
from datetime import UTC, datetime, timedelta

import pytest
from django.urls import reverse
from django.utils import timezone

from accounts.models import Absence
from core.models import SiteSettings
from ingest.models import Paste
from ingest.services import process, submit
from mcp.tools import TOOLS, Context, ToolError
from scans.models import Planet
from techtree.models import Construction, MemberPlanet
from universe.activity import newest_ranking, player_activity
from universe.models import Alliance, Occupation, Player, PlayerScore

from .helpers import fixture_text

pytestmark = pytest.mark.django_db

NEWEST = datetime(2026, 12, 26, 17, 0, tzinfo=UTC)


def scores(player, *entries, category="total", partial=False):
    """``entries``: (hours before the newest ranking, points)."""
    PlayerScore.objects.bulk_create(
        PlayerScore(
            player=player,
            category=category,
            recorded_at=NEWEST - timedelta(hours=hours),
            points=points,
            partial=partial,
        )
        for hours, points in entries
    )


def make_player(name, *entries, **fields):
    player = Player.objects.create(name=name, **fields)
    scores(player, *entries)
    return player


def state(player, **kwargs):
    return player_activity([player.pk], **kwargs)[player.pk]


def run(member, tool, /, **args):
    ctx = Context(user=member, site=SiteSettings.load(), base_url=lambda path: "http://testserver" + path)
    return TOOLS[tool].run(ctx, args)


def ranking(at, *players, **extra):
    """A response of /ranking/overview; ``players``: (id, name, points) or (id, name, points, tag)."""
    entries = [
        {
            "playerId": game_id,
            "username": name,
            "alliance": {"tag": tag[0], "role": "member"} if tag else None,
            "totalPoints": points,
            "buildingPoints": points - 10,
            "researchPoints": 10,
            "rank": rank,
            "rankChange": 0,
        }
        for rank, (game_id, name, points, *tag) in enumerate(players, start=1)
    ]
    rankings = {"total": entries, "buildings": entries, "research": entries}
    return json.dumps({"snapshotAt": at.isoformat(), "playerRankings": rankings, "allianceRankings": {}, **extra})


# --- classification ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("hours", "expected"),
    [(0, "active"), (23, "active"), (24, "active"), (25, "quiet"), (72, "quiet"), (73, "probably_inactive")],
)
def test_thresholds(hours, expected):
    entries = [(200, 100), (hours, 110)] + ([(0, 110)] if hours else [])
    found = state(make_player("SpielerA", *entries))
    assert found.activity == expected
    assert found.last_points_change_at == NEWEST - timedelta(hours=hours)
    assert found.without_gain == timedelta(hours=hours)


def test_thresholds_are_settings(settings):
    settings.IUDB_ACTIVITY_ACTIVE_HOURS, settings.IUDB_ACTIVITY_INACTIVE_HOURS = 5, 10
    player = make_player("SpielerA", (30, 100), (8, 110), (0, 110))
    assert state(player).activity == "quiet"
    settings.IUDB_ACTIVITY_INACTIVE_HOURS = 7
    assert state(player).activity == "probably_inactive"


@pytest.mark.parametrize(
    ("hours", "expected"), [(0, "unknown"), (48, "unknown"), (72, "quiet"), (84, "probably_inactive")]
)
def test_without_any_gain_the_time_counts_from_the_first_entry(hours, expected):
    found = state(make_player("SpielerA", *{(hours, 100), (0, 100)}))
    assert found.activity == expected and found.last_points_change_at is None


def test_falling_points_are_no_activity():
    found = state(make_player("SpielerA", (100, 100), (96, 120), (12, 90), (0, 80)))
    assert found.activity == "probably_inactive"
    assert found.last_points_change_at == NEWEST - timedelta(hours=96)
    assert found.points_24h is None  # no ranking from about 24 h ago
    assert found.points_72h is None


def test_gain_needs_a_ranking_from_about_that_time():
    found = state(make_player("SpielerA", (72, 100), (30, 140), (12, 145), (0, 150)))
    assert (found.points_24h, found.points_72h) == (10, 50)  # 30 h ago is within one ranking interval
    assert state(make_player("SpielerB", (20, 100), (0, 150))).points_24h is None


def test_player_missing_from_the_newest_ranking_is_unknown():
    make_player("SpielerA", (100, 100), (0, 100))
    assert state(make_player("SpielerB", (100, 100), (12, 110))).activity == "unknown"
    assert state(Player.objects.create(name="SpielerC")).activity == "unknown"


def test_incomplete_copy_is_not_the_newest_ranking():
    full = make_player("SpielerA", (100, 100), (12, 100))
    copied = make_player("SpielerB", (100, 100), (12, 100))
    scores(copied, (0, 130), partial=True)
    assert newest_ranking() == NEWEST - timedelta(hours=12)
    assert state(full).activity == "probably_inactive"  # not "unknown" for want of a row
    assert state(copied).activity == "active" and state(copied).without_gain == timedelta(0)


def test_nobody_turns_inactive_without_new_rankings():
    """The newest ranking is days old: what counts is the time up to it, not up to now."""
    now = timezone.now()
    player = Player.objects.create(name="SpielerA")
    for days, points in ((8, 100), (4.5, 110), (4, 110)):
        PlayerScore.objects.create(
            player=player, category="total", recorded_at=now - timedelta(days=days), points=points
        )
    found = state(player)
    assert found.activity == "active" and found.without_gain == timedelta(hours=12)


# --- rankings and player ids -------------------------------------------------------------------


def test_unchanged_values_are_stored_and_a_ranking_only_once(member):
    first, second = NEWEST - timedelta(hours=12), NEWEST
    submit(ranking(first, (5, "SpielerA", 100)), member)
    submit(ranking(second, (5, "SpielerA", 100)), member)
    again = submit(ranking(second, (5, "SpielerA", 100), nextSnapshotAt="x"), member)  # sent by another member
    assert not again.already_known
    process(again.paste)
    history = PlayerScore.objects.filter(player__game_id=5)
    assert history.filter(category="total").count() == 2 and history.count() == 6


def test_missing_values_stay_empty(member):
    data = json.loads(ranking(NEWEST, (5, "SpielerA", 100)))
    del data["playerRankings"]["research"]
    submit(json.dumps(data), member)
    (entry,) = run(member, "find_player", name="SpielerA")["players"][0]["score_history"]
    assert (entry["points"], entry["points_building"], entry["points_research"]) == (100, 90, None)


def test_rename_and_change_of_alliance_keep_the_history(member):
    submit(ranking(NEWEST - timedelta(hours=96), (5, "SpielerA", 100, "AllyA"), (6, "SpielerB", 50)), member)
    player = Player.objects.get(game_id=5)
    # a galaxy view already created the new name with a planet
    new_row = Player.objects.create(name="Umbenannt", last_seen_at=NEWEST - timedelta(hours=1))
    planet = Planet.objects.create(galaxy=1, system=2, position=3)
    Occupation.objects.create(planet=planet, owner=new_row, seen_at=NEWEST - timedelta(hours=1))
    submit(ranking(NEWEST, (5, "Umbenannt", 100, "AllyB"), (6, "SpielerB", 60)), member)

    player.refresh_from_db()
    assert (player.name, player.alliance.tag) == ("Umbenannt", "AllyB")
    assert player.scores.filter(category="total").count() == 2
    assert player.planets.get().planet == planet and Player.objects.count() == 2
    assert player.last_seen_at == NEWEST - timedelta(hours=1)
    assert state(player).activity == "probably_inactive"


def test_name_taken_over_by_another_player(member):
    submit(ranking(NEWEST - timedelta(hours=12), (5, "SpielerA", 100), (6, "SpielerB", 50)), member)
    submit(ranking(NEWEST, (5, "SpielerB", 101), (6, "SpielerA", 51)), member)  # swapped
    names = dict(Player.objects.values_list("game_id", "name"))
    assert names == {5: "SpielerB", 6: "SpielerA"}
    points = PlayerScore.objects.filter(player__game_id=6, category="total").order_by("recorded_at")
    assert list(points.values_list("points", flat=True)) == [50, 51]


def test_reparse_of_an_older_ranking_joins_the_old_name(member):
    """Rankings stored before the id was read: the old name is a row of its own until reparse."""
    old_time = NEWEST - timedelta(hours=96)
    older = Paste.objects.create(raw_text=ranking(old_time, (5, "AlterName", 90)), submitted_by=member)
    old_row = Player.objects.create(name="AlterName", points=90, ranking_updated_at=old_time)
    PlayerScore.objects.create(player=old_row, category="total", recorded_at=old_time, points=90)
    submit(ranking(NEWEST, (5, "NeuerName", 100)), member)
    assert Player.objects.count() == 2

    process(older)
    player = Player.objects.get()
    assert (player.name, player.points, player.game_id) == ("NeuerName", 100, 5)
    assert player.scores.filter(category="total").count() == 2


def test_text_copy_of_a_stored_ranking_adds_no_entry(member):
    text = "Rangliste\n2 Spieler\nRang\tSpieler\tAllianz\tGesamtpunkte\n1\tSpielerA\t–\t{a}\n2\tSpielerB\t–\t50\n"
    ranked_at = (timezone.now() - timedelta(hours=3)).replace(microsecond=0)
    submit(ranking(ranked_at, (5, "SpielerA", 100), (6, "SpielerB", 50)), member)
    assert submit(text.format(a=101), member).paste.status == "ok"  # the same ranking, rounded differently
    assert set(PlayerScore.objects.filter(category="total").values_list("recorded_at", flat=True)) == {ranked_at}
    submit(text.format(a=140), member)  # a new ranking
    assert PlayerScore.objects.filter(category="total").count() == 4


# --- members: absences and build queues --------------------------------------------------------


@pytest.fixture
def silent_member(member):
    SiteSettings.load()
    return make_player(member.username, (200, 100), (100, 110), (0, 110))


def test_absent_member_is_not_inactive(member, silent_member):
    assert run(member, "find_player", name=member.username)["players"][0]["activity"] == "probably_inactive"
    today = timezone.localdate()
    Absence.objects.create(user=member, start=today, end=today)
    found = run(member, "find_player", name=member.username)["players"][0]
    assert found["activity"] == "quiet" and found["absent"] is True
    listed = run(member, "inactive_players")
    assert listed["players"] == [] and listed["absent"] == 1


def queue(member, at, *buildings):
    """A construction status reported at ``at``; ``buildings``: (order id, start, end)."""
    entries = [
        {
            "id": order,
            "buildingId": "mine",
            "name": "Mine",
            "level": 1,
            "startedAt": start.isoformat(),
            "completesAt": end.isoformat(),
        }
        for order, start, end in buildings
    ]
    planet = {"planetId": 27, "name": "H", "coordinates": "3-42-3", "maxConstructionSlots": 2, "buildings": entries}
    data = {"planets": [{**planet, "ships": []}], "totals": {"shipsBuilding": 0}, "at": at.isoformat()}
    paste = Paste.objects.create(raw_text=json.dumps(data), submitted_by=member)
    Paste.objects.filter(pk=paste.pk).update(submitted_at=at)
    paste.refresh_from_db()
    process(paste)
    assert paste.parser_key == "api_construction_status"
    return paste


def test_waiting_order_that_starts_by_itself_is_no_activity(member, silent_member):
    def hours(n):
        return NEWEST - timedelta(hours=n)

    queue(member, hours(90), (1, hours(91), hours(20)), (2, hours(20), hours(-5)))
    # the waiting order has started, a little later than announced
    queue(member, hours(10), (2, hours(19), hours(-6)))
    assert Construction.objects.get().first_seen_at is None
    assert run(member, "find_player", name=member.username)["players"][0]["activity"] == "probably_inactive"

    latest = queue(member, hours(5), (2, hours(19), hours(-6)), (3, hours(6), hours(-9)))
    process(latest)  # reparse keeps what is known about the orders
    assert dict(Construction.objects.values_list("order_id", "first_seen_at")) == {2: None, 3: hours(5)}
    found = run(member, "find_player", name=member.username)["players"][0]
    assert found["activity"] == "active"
    assert found["last_points_change_at"] == timezone.localtime(hours(100)).strftime("%Y-%m-%d %H:%M")
    assert run(member, "inactive_players")["total"] == 0


def test_new_order_counts_only_once_it_has_started(member, silent_member):
    now = timezone.now()
    planet = MemberPlanet.objects.create(user=member, game_id=27, queue_seen_at=now)
    order = Construction.objects.create(
        planet=planet, game_id="mine", name="Mine", started_at=now + timedelta(days=1), first_seen_at=now
    )
    activity = lambda: run(member, "find_player", name=member.username)["players"][0]["activity"]  # noqa: E731
    assert activity() == "probably_inactive"
    Construction.objects.filter(pk=order.pk).update(started_at=now - timedelta(hours=1))
    assert activity() == "active"


def test_old_queue_data_say_nothing(member):
    player = make_player(member.username, (100, 100), (12, 110), (0, 110))
    queue(member, NEWEST - timedelta(days=30))
    assert run(member, "find_player", name=player.name)["players"][0]["activity"] == "active"


# --- MCP ---------------------------------------------------------------------------------------


def test_find_player_history_only_for_a_single_match(member):
    make_player("SpielerA", *((h, 500 - h) for h in range(0, 300, 12)))
    make_player("SpielerB", (0, 10))
    (single,) = run(member, "find_player", name="SpielerA")["players"]
    assert single["activity"] == "active" and (single["points_24h"], single["points_72h"]) == (24, 72)
    history = single["score_history"]
    assert len(history) == 20 and [e["points"] for e in history[:2]] == [500, 488]
    assert set(history[0]) == {
        "recorded_at",
        "points",
        "points_building",
        "points_research",
        "rank",
        "rank_change",
    }
    several = run(member, "find_player", name="Spieler")["players"]
    assert len(several) == 2 and all("score_history" not in p and "activity" in p for p in several)


def test_get_alliance_members_have_their_activity(member):
    ally = Alliance.objects.create(tag="AllyA")
    make_player("SpielerA", (96, 100), (0, 100), alliance=ally)
    (row,) = run(member, "get_alliance", tag="AllyA")["members"]
    assert (row["activity"], row["last_points_change_at"]) == ("probably_inactive", None)
    assert (row["points_24h"], row["points_72h"]) == (None, None) and row["name"] == "SpielerA"


@pytest.fixture
def silent_players(member):
    site = SiteSettings.load()
    site.alliance_tag = "TAG"
    site.save()
    tags = {tag: Alliance.objects.create(tag=tag, status=s) for tag, s in (("TAG", ""), ("WAR", "war"), ("NEU", ""))}
    silent = {
        "Eigen": ("TAG", 90, (1, 10)),
        "Feind": ("WAR", 120, (1, 20)),
        "Fremd": ("NEU", 100, (2, 10)),
        "Allein": (None, 80, None),
    }
    for position, (name, (tag, hours, coords)) in enumerate(silent.items(), start=1):
        player = make_player(name, (200, 50), (hours, 60), (0, 60), alliance=tags.get(tag), points=60, rank=position)
        if coords:
            planet = Planet.objects.create(galaxy=coords[0], system=coords[1], position=position)
            Occupation.objects.create(planet=planet, owner=player, seen_at=NEWEST)
    make_player("Ruhig", (200, 50), (30, 60), (0, 60))
    make_player("Neu", (0, 5))


@pytest.mark.parametrize(
    ("args", "expected"),
    [
        ({}, ["Feind", "Fremd", "Eigen", "Allein"]),
        ({"galaxy": 1}, ["Feind", "Eigen"]),
        ({"galaxy": 1, "system_from": 15}, ["Feind"]),
        ({"galaxy": 1, "system_to": 15}, ["Eigen"]),
        ({"alliance": "[neu]"}, ["Fremd"]),
        ({"diplomacy": "own"}, ["Eigen"]),
        ({"diplomacy": "war"}, ["Feind"]),
        ({"diplomacy": "neutral"}, ["Fremd", "Allein"]),
        ({"min_hours": 24}, ["Feind", "Fremd", "Eigen", "Allein", "Ruhig"]),
        ({"min_hours": 100}, ["Feind"]),
        ({"limit": 1}, ["Feind"]),
        ({"galaxy": 9}, []),
        ({"diplomacy": "nap"}, []),
    ],
)
def test_inactive_players_filters(member, silent_players, args, expected):
    found = run(member, "inactive_players", **args)
    assert [p["name"] for p in found["players"]] == expected
    assert found["shown"] == len(expected) and found["total"] == (4 if args.get("limit") else len(expected))
    assert found["ranking_at"] == timezone.localtime(NEWEST).strftime("%Y-%m-%d %H:%M")


def test_inactive_players_row_and_counts(member, silent_players):
    found = run(member, "inactive_players")
    assert (found["min_hours"], found["unknown"], found["absent"]) == (72, 1, 0)
    row = found["players"][0]
    assert row.pop("url").startswith("http://testserver/")
    assert row == {
        "name": "Feind",
        "alliance": "WAR",
        "diplomacy": "Krieg",
        "points": 60,
        "rank": 2,
        "activity": "probably_inactive",
        "last_points_change_at": timezone.localtime(NEWEST - timedelta(hours=120)).strftime("%Y-%m-%d %H:%M"),
        "hours_without_gain": 120.0,
        "planets": [{"coords": "1:20:2", "name": None}],
    }


def test_inactive_players_without_data_and_with_wrong_input(member):
    empty = run(member, "inactive_players")
    assert empty["players"] == [] and empty["ranking_at"] is None and empty["unknown"] == 0
    for args in ({"alliance": "XYZ"}, {"diplomacy": "böse"}, {"galaxy": "eins"}, {"min_hours": -1}, {"limit": 0}):
        with pytest.raises(ToolError):
            run(member, "inactive_players", **args)


def test_inactive_players_is_read_only_and_says_it_is_an_estimate():
    tool = TOOLS["inactive_players"]
    assert not tool.write and "Schätzung" in tool.description and "verzögert" in tool.description


def test_real_ranking_gives_player_ids(member):
    submit(fixture_text("api_ranking_2026-12-22.json"), member)
    assert Player.objects.get(name="Spieler001").game_id == 1001
    assert Player.objects.filter(game_id__isnull=True).count() == 0


# --- pages -------------------------------------------------------------------------------------


def listed(client, **params):
    response = client.get(reverse("player_list"), params)
    assert response.status_code == 200
    return [row[0].name for row in response.context["rows"]]


def test_player_list_filters_and_sorts_by_activity(member_client, silent_players):
    silent = ["Feind", "Fremd", "Eigen", "Allein"]
    assert listed(member_client, sort="silent") == [*silent, "Ruhig", "Neu"]
    assert listed(member_client, sort="silent", activity="probably_inactive") == silent
    assert listed(member_client, activity="quiet") == ["Ruhig"]
    assert listed(member_client, activity="unknown", galaxy="1") == []
    html = member_client.get(reverse("player_list")).content.decode()
    assert "vermutlich inaktiv" in html and "5 Tage" in html and "30 h" in html


def test_player_and_alliance_page_show_activity_and_gain(member_client):
    ally = Alliance.objects.create(tag="AllyA")
    player = make_player("SpielerA", (72, 1000), (24, 2500), (0, 2490), alliance=ally)
    for page in (player, ally):
        html = member_client.get(page.get_absolute_url()).content.decode()
        assert "+1.490" in html and "−10" in html and "activity-active" in html


def test_guests_do_not_see_absences(client, member, guest, silent_member):
    today = timezone.localdate()
    Absence.objects.create(user=member, start=today, end=today)
    for user, shown in ((member, True), (guest, False)):
        client.force_login(user)
        for url in (silent_member.get_absolute_url(), reverse("player_list")):
            html = client.get(url).content.decode()
            assert ('<span class="badge">abwesend</span>' in html) is shown
