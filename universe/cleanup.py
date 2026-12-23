"""Retention of the player and alliance score history (see core/cleanup.py)."""

from datetime import timedelta

from django.conf import settings
from django.utils import timezone

from core.cleanup import cleanup_task, delete_pks


@cleanup_task("scores", "Ältere Punktestände (auf einen pro Tag ausgedünnt)")
def thin_scores(now, dry_run):
    """Keep every score of the last ``IUDB_SCORE_FULL_DAYS`` days; before that only the last
    one per player and category, or per alliance, and (local) day.

    Re-parsing an old ranking paste adds its scores again; the next run thins them again.
    """
    from .models import AllianceScore, PlayerScore

    days = settings.IUDB_SCORE_FULL_DAYS
    if days <= 0:
        return 0
    before = now - timedelta(days=days)
    players = PlayerScore.objects.filter(recorded_at__lt=before).order_by("-recorded_at", "-pk")
    alliances = AllianceScore.objects.filter(recorded_at__lt=before).order_by("-recorded_at", "-pk")
    dropped = delete_pks(
        PlayerScore, _older_of_day(players.values_list("pk", "player_id", "category", "recorded_at")), dry_run
    )
    dropped += delete_pks(
        AllianceScore, _older_of_day(alliances.values_list("pk", "alliance_id", "recorded_at")), dry_run
    )
    return dropped


def _older_of_day(rows) -> list[int]:
    """Primary keys of all but the first row per key and local day; rows are (pk, *key, time),
    newest first."""
    seen, drop = set(), []
    for pk, *key, recorded_at in rows:
        day_key = (*key, timezone.localdate(recorded_at))
        if day_key in seen:
            drop.append(pk)
        else:
            seen.add(day_key)
    return drop
