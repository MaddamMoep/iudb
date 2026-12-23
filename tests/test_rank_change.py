"""Places gained or lost since the previous ranking (game update of 2026-12-22)."""

from datetime import UTC, datetime

import pytest
from django.urls import reverse

from ingest.parsers.api_json import ApiRankingParser
from ingest.parsers.highscore import HighscoreParser
from ingest.services import submit
from tests.helpers import fixture_text
from universe.models import Alliance, Player, PlayerScore

PLAYERS_TEXT = "highscore_players_rank_change_2026-12-23.txt"
ALLIANCES_TEXT = "highscore_alliances_rank_change_2026-12-23.txt"
RANKING_API = "api_ranking_2026-12-22.json"


def test_text_rank_cell_with_change():
    (record,) = HighscoreParser().parse(fixture_text(PLAYERS_TEXT)).records
    players = record.data["players"]
    # "🥇–", "🥉↑ +1", "4↓ −1" (real minus sign), "6↑ +3"
    assert [(p["rank"], p["rank_change"]) for p in players[:6]] == [(1, 0), (2, 0), (3, 1), (4, -1), (5, 0), (6, 3)]
    assert players[1]["name"] == "Cryon" and players[1]["tag"] == "IU"
    own = next(p for p in players if p.get("is_self"))
    assert (own["rank"], own["rank_change"], own["name"]) == (24, 0, "SpielerM")
    assert next(p for p in players if p["rank"] == 44)["rank_change"] == 10
    # the copy holds 51 of 154 players; nothing else is reported
    assert record.warnings == ["51 von 154 Spielern gefunden; die Kopie ist wohl unvollständig."]


def test_text_alliance_rank_cell_with_change():
    (record,) = HighscoreParser().parse(fixture_text(ALLIANCES_TEXT)).records
    alliances = record.data["alliances"]
    assert [(a["rank"], a["rank_change"], a["tag"]) for a in alliances[:3]] == [
        (1, 0, "AllyA"),
        (2, 0, "TAG"),
        (3, 0, "AllyC"),
    ]
    assert alliances[1]["members"] == 15 and alliances[1]["points"] == 71352


def test_text_unknown_change_mark_warns():
    text = fixture_text(PLAYERS_TEXT).replace("4↓ −1\t", "4★ neu\t")
    (record,) = HighscoreParser().parse(text).records
    player = next(p for p in record.data["players"] if p["rank"] == 4)
    assert player["rank_change"] is None
    assert "Rang „4★ neu“ bei Spieler004 nicht ganz verstanden." in record.warnings


def test_api_rank_change_and_time():
    records = ApiRankingParser().parse(fixture_text(RANKING_API)).records
    total = next(r for r in records if r.kind == "player_ranking" and r.data["category"] == "total")
    players = {p["rank"]: p for p in total.data["players"]}
    assert (players[4]["rank_change"], players[5]["rank_change"]) == (1, -1)
    # new players have no previous rank
    assert players[140]["rank_change"] is None
    alliance = next(r for r in records if r.kind == "alliance_ranking")
    assert alliance.data["alliances"][0]["rank_change"] == 0
    assert {r.data["ranked_at"] for r in records} == {"2026-12-22T17:00:00+00:00"}


@pytest.mark.django_db
def test_rank_change_is_stored_with_ranking_time(member, member_client):
    assert submit(fixture_text(RANKING_API), member).paste.status == "ok"
    ranked_at = datetime(2026, 12, 22, 17, 0, tzinfo=UTC)
    climber = Player.objects.get(name="Spieler005")
    assert (climber.rank, climber.rank_change, climber.ranking_updated_at) == (6, 2, ranked_at)
    score = PlayerScore.objects.get(player=climber, category="total")
    assert (score.recorded_at, score.rank, score.rank_change) == (ranked_at, 6, 2)
    assert Player.objects.get(name="Spieler010").rank_change is None
    assert Alliance.objects.get(tag="AllyA").rank_change == 0

    body = member_client.get(reverse("player_list")).content.decode()
    assert "▲2" in body and "▼1" in body
    body = member_client.get(reverse("player_detail", args=[climber.pk])).content.decode()
    assert 'class="rank-up"' in body
