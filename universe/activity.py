"""Estimates from the score history whether a player still plays.

Points only show what the rankings show: long orders keep an active player silent, and points go
on rising after the last login until the queues are empty. Everything is measured up to the newest
ranking, not up to now, so nobody turns inactive because no ranking was pasted.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from itertools import groupby

from django.conf import settings
from django.contrib.auth import get_user_model
from django.utils import timezone

from accounts.models import Absence
from techtree.models import Construction

from .models import PlayerScore

ACTIVE, QUIET, INACTIVE, UNKNOWN = "active", "quiet", "probably_inactive", "unknown"

LABELS = {ACTIVE: "aktiv", QUIET: "ruhig", INACTIVE: "vermutlich inaktiv", UNKNOWN: "unbekannt"}

# A gain "in the last 24 h" needs a ranking from about 24 h ago: up to one ranking interval earlier.
BASELINE_TOLERANCE = timedelta(hours=12)


@dataclass(frozen=True)
class Activity:
    activity: str = UNKNOWN
    last_points_change_at: datetime | None = None
    without_gain: timedelta | None = None  # since the last gain, or since the first entry if there was none
    idle: timedelta | None = None  # the same, but a member's newly queued building ends it too
    points_24h: int | None = None
    points_72h: int | None = None
    absent: bool = False

    @property
    def label(self) -> str:
        return LABELS[self.activity]


def newest_ranking() -> datetime | None:
    """Time of the newest total ranking. An incomplete copy counts only if there is no complete one:
    a player missing from it may simply not have been copied."""
    totals = PlayerScore.objects.filter(category="total").order_by("-recorded_at")
    newest = totals.filter(partial=False).first() or totals.first()
    return newest.recorded_at if newest else None


def activity_of(players) -> dict[int, Activity]:
    """Activity by player pk; for members of this iudb with their absences and newly queued buildings."""
    now, today = timezone.now(), timezone.localdate()
    by_name = {p.name.lower(): p.pk for p in players}
    members = {
        pk: by_name[name.lower()]
        for pk, name in get_user_model().objects.filter(is_active=True).values_list("pk", "username")
        if name.lower() in by_name
    }
    absent = {
        members[pk]
        for pk in Absence.objects.filter(user__in=members, start__lte=today, end__gte=today).values_list(
            "user_id", flat=True
        )
    }
    # A waiting order starts by itself: only one that a report newly had shows a login, at the
    # latest at that report.
    signals: dict[int, object] = {}
    orders = Construction.objects.filter(
        planet__user__in=members, first_seen_at__isnull=False, started_at__lte=now
    ).values_list("planet__user_id", "started_at", "first_seen_at")
    for user_id, started_at, first_seen_at in orders:
        player, at = members[user_id], min(started_at, first_seen_at)
        signals[player] = max(signals.get(player, at), at)
    return player_activity(by_name.values(), signals=signals, absent=absent)


def player_activity(player_ids, signals=None, absent=()) -> dict[int, Activity]:
    """Activity by player pk. For members, ``signals`` maps the pk to the time of another sign of
    activity and ``absent`` holds the pks of those who are away."""
    player_ids = list(player_ids)
    signals = signals or {}
    newest = newest_ranking()
    scores = (
        PlayerScore.objects.filter(category="total", player__in=player_ids, points__isnull=False)
        .order_by("player_id", "recorded_at")
        .values_list("player_id", "recorded_at", "points")
    )
    history = {pk: [row[1:] for row in rows] for pk, rows in groupby(scores, key=lambda row: row[0])}
    return {pk: _classify(history.get(pk, []), newest, signals.get(pk), pk in absent) for pk in player_ids}


def _classify(entries: list[tuple[datetime, int]], newest, signal, absent: bool) -> Activity:
    """``entries``: (time, points) of one player, oldest first."""
    changed_at = None
    for (_, before), (time, points) in zip(entries, entries[1:], strict=False):
        if points > before:
            changed_at = time
    current = dict(entries).get(newest)
    if current is None:  # no ranking at all, or the player is missing from the newest one
        return Activity(last_points_change_at=changed_at, absent=absent)

    zero = timedelta(0)
    without_gain = max(newest - (changed_at or entries[0][0]), zero)
    signs = [time for time in (changed_at, signal) if time is not None]
    idle = max(newest - max(signs), zero) if signs else without_gain
    inactive_after = timedelta(hours=settings.IUDB_ACTIVITY_INACTIVE_HOURS)
    if not signs and idle < inactive_after:
        activity = UNKNOWN
    elif idle <= timedelta(hours=settings.IUDB_ACTIVITY_ACTIVE_HOURS):
        activity = ACTIVE
    elif idle <= inactive_after or absent:
        activity = QUIET
    else:
        activity = INACTIVE
    return Activity(
        activity=activity,
        last_points_change_at=changed_at,
        without_gain=without_gain,
        idle=idle,
        points_24h=_gain(entries, newest, current, 24),
        points_72h=_gain(entries, newest, current, 72),
        absent=absent,
    )


def _gain(entries, newest, current: int, hours: int) -> int | None:
    """Points gained in the last ``hours`` before the newest ranking (negative: lost), None without
    a ranking from about that time."""
    start = newest - timedelta(hours=hours)
    baseline = next(((time, points) for time, points in reversed(entries) if time <= start), None)
    if baseline is None or start - baseline[0] > BASELINE_TOLERANCE:
        return None
    return current - baseline[1]
