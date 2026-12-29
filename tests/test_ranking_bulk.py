"""Storing a ranking at once gives the same result as storing it player by player."""

import json
from datetime import timedelta

import pytest
from django.db import connection, transaction
from django.test.utils import CaptureQueriesContext

from ingest.models import Paste
from ingest.services import process, submit
from scans.models import Planet
from tests.helpers import fixture_text
from universe import handlers
from universe.models import Alliance, AllianceScore, Occupation, Player, PlayerScore

RANKING = "api_ranking_2026-12-22.json"
HOUR = timedelta(hours=1)


def _state() -> dict:
    players = {p.pk: p.name for p in Player.objects.all()}
    tags = {a.pk: a.tag for a in Alliance.objects.all()}
    player_fields = [f.attname for f in Player._meta.concrete_fields if f.name not in ("id", "alliance", "first_seen")]
    alliance_fields = [f.attname for f in Alliance._meta.concrete_fields if f.name not in ("id", "first_seen")]
    score = ("recorded_at", "points", "rank", "rank_change")
    return {
        "players": {
            p.name: [getattr(p, f) for f in player_fields] + [tags.get(p.alliance_id)] for p in Player.objects.all()
        },
        "alliances": {a.tag: [getattr(a, f) for f in alliance_fields] for a in Alliance.objects.all()},
        "scores": {
            (players[s.player_id], s.category, s.recorded_at): [getattr(s, f) for f in (*score, "partial")]
            for s in PlayerScore.objects.all()
        },
        "alliance scores": {
            (tags[s.alliance_id], s.recorded_at): [getattr(s, f) for f in (*score, "avg_points", "member_count")]
            for s in AllianceScore.objects.all()
        },
        "owners": sorted((o.planet_id, players.get(o.owner_id, "")) for o in Occupation.objects.all()),
    }


def _one_by_one(patch):
    """No known names: every player and alliance is looked up in the database."""
    patch.setattr(handlers, "_by_exact", lambda rows, attribute: {})


def _outcome(paste, monkeypatch, single: bool) -> tuple:
    with monkeypatch.context() as patch, transaction.atomic():
        if single:
            _one_by_one(patch)
        done = process(Paste.objects.get(pk=paste.pk))
        result = (done.status, done.result, _state())
        transaction.set_rollback(True)
    return result


def _player(position=2) -> Player:
    return Player.objects.exclude(game_id=None).exclude(rank=None).order_by("rank", "pk")[position]


def _swap_names():
    a, b = _player(2), _player(3)
    names = a.name, b.name
    Player.objects.filter(pk=a.pk).update(name="tausch")
    Player.objects.filter(pk=b.pk).update(name=names[0])
    Player.objects.filter(pk=a.pk).update(name=names[1])


def _second_row():
    """A galaxy view knew the player under the new name before the ranking renamed it."""
    player = _player()
    Player.objects.filter(pk=player.pk).update(name="Früher")
    other = Player.objects.create(name=player.name, last_seen_at=player.ranking_updated_at + HOUR)
    planet = Planet.objects.create(galaxy=1, system=1, position=1)
    Occupation.objects.create(planet=planet, owner=other, seen_at=player.ranking_updated_at)


def _shift(model, offset, **values):
    for row in model.objects.exclude(ranking_updated_at=None):
        model.objects.filter(pk=row.pk).update(ranking_updated_at=row.ranking_updated_at + offset, **values)


CHANGES = {
    "nothing": lambda: None,
    "older values": lambda: _shift(Player, -HOUR, points=1, points_building=1, points_research=1, rank=99),
    "newer values": lambda: _shift(Player, HOUR, points=1, points_building=1, points_research=1, rank=99),
    "older alliance values": lambda: _shift(Alliance, -HOUR, points=1, member_count=1),
    "newer alliance values": lambda: _shift(Alliance, HOUR, points=1, member_count=1),
    "newer membership": lambda: Player.objects.update(
        alliance=None, alliance_rank="", alliance_updated_at=_player().ranking_updated_at + HOUR
    ),
    "left the alliance": lambda: Player.objects.update(alliance=None, alliance_rank="hc", alliance_updated_at=None),
    "renamed": lambda: Player.objects.filter(pk=_player().pk).update(name="Früher"),
    "other case": lambda: Player.objects.filter(pk=_player().pk).update(name=_player().name.upper()),
    "names swapped": _swap_names,
    "second row under the new name": _second_row,
    "id missing": lambda: Player.objects.filter(pk=_player().pk).update(game_id=None),
    "other id": lambda: Player.objects.filter(pk=_player().pk).update(game_id=999_999),
    "player missing": lambda: _player().delete(),
    "all players missing": lambda: Player.objects.all().delete(),
    "self marker": lambda: [Player.objects.create(name=p.name + "Du") for p in list(Player.objects.all())],
    "alliance missing": lambda: Alliance.objects.filter(pk=Alliance.objects.first().pk).delete(),
    "alliance renamed": lambda: Alliance.objects.update(name="Alt"),
    "alliance in other case": lambda: [
        Alliance.objects.filter(pk=a.pk).update(tag=a.tag.swapcase()) for a in Alliance.objects.all()
    ],
    "scores missing": lambda: PlayerScore.objects.filter(player=_player()).delete(),
    "all scores missing": lambda: (PlayerScore.objects.all().delete(), AllianceScore.objects.all().delete()),
    "other scores": lambda: PlayerScore.objects.update(points=5, partial=True),
}


@pytest.fixture
def pastes(member):
    """A real ranking, the next one with other values, and one in the older format."""
    first = json.loads(fixture_text(RANKING))
    first["playerRankings"]["total"][4]["isCurrentPlayer"] = True
    later = json.loads(json.dumps(first))
    later["snapshotAt"] = "2026-12-23T05:00:00.012Z"
    for entries in later["playerRankings"].values():
        for entry in entries:
            entry["totalPoints"] += 10
            entry["buildingPoints"] += 7
    text_copy = json.loads(fixture_text("api_ranking_2026-12-10.json"))  # no ids, no time of the ranking
    for rankings in (text_copy["playerRankings"], text_copy["allianceRankings"]):
        for category in rankings:
            rankings[category] = rankings[category][:20]
    texts = [json.dumps(first), json.dumps(later), json.dumps(text_copy)]
    return [submit(text, member).paste for text in texts]


@pytest.mark.django_db
def test_same_result_as_player_by_player(pastes, monkeypatch):
    before, different = _state(), []
    for change, apply in CHANGES.items():
        with transaction.atomic():
            apply()
            assert change == "nothing" or _state() != before
            for index, paste in enumerate(pastes):
                if _outcome(paste, monkeypatch, single=False) != _outcome(paste, monkeypatch, single=True):
                    different.append((change, index))
            transaction.set_rollback(True)
    assert different == []


@pytest.mark.django_db
def test_known_players_need_few_queries(member):
    data = json.loads(fixture_text("api_ranking_2026-12-10.json"))
    submit(json.dumps(data), member)
    for entries in data["playerRankings"].values():
        for entry in entries:
            for points in ("totalPoints", "buildingPoints", "researchPoints"):
                entry[points] += 10
            entry["isCurrentPlayer"] = False
    with CaptureQueriesContext(connection) as queries:
        paste = submit(json.dumps(data), member).paste
    assert paste.status == "ok"
    assert Player.objects.count() == 118
    assert PlayerScore.objects.count() == 2 * 3 * 118
    assert len(queries) < 70  # was about 13 per player and category
