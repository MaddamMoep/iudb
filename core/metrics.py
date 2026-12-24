"""Prometheus metrics in the text exposition format, computed from the database on each scrape.

All values come from the database, not from in-process counters. That way they are correct with
several gunicorn workers and survive restarts. A scrape runs a handful of ``COUNT`` queries, which
is cheap at alliance scale.

Label values are bounded by code: roles, paste statuses, parser keys and audit actions are
constants in the source, never user input.
"""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path

from django.conf import settings
from django.db import connection
from django.db.models import Count, Max
from django.utils import timezone

from .version import iudb_commit, iudb_version


def _escape(value) -> str:
    return str(value).replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")


class _Writer:
    def __init__(self):
        self.lines: list[str] = []

    def family(self, name: str, kind: str, help_text: str, samples):
        """``samples``: iterable of (labels dict, value)."""
        self.lines.append(f"# HELP {name} {help_text}")
        self.lines.append(f"# TYPE {name} {kind}")
        for labels, value in samples:
            if labels:
                rendered = ",".join(f'{key}="{_escape(val)}"' for key, val in labels.items())
                self.lines.append(f"{name}{{{rendered}}} {value}")
            else:
                self.lines.append(f"{name} {value}")

    def text(self) -> str:
        return "\n".join(self.lines) + "\n"


def render_metrics() -> str:
    from accounts.models import ApiToken, AuditEvent, Invite, User
    from ingest.models import Paste
    from ingest.parsers.base import all_parsers
    from scans.models import GeoScan, Planet
    from techtree.models import TechItem
    from universe.models import Alliance, Player, Reservation, SolarSystem

    now = timezone.now()
    out = _Writer()

    out.family(
        "iudb_info",
        "gauge",
        "Version and git commit of the running iudb (commit 'unknown' if the image was built without it).",
        [({"version": iudb_version(), "commit": iudb_commit() or "unknown"}, 1)],
    )

    users = User.objects.values("role", "is_active").annotate(n=Count("id")).order_by("role", "is_active")
    out.family(
        "iudb_users",
        "gauge",
        "Accounts by role and whether they are active.",
        [({"role": u["role"], "active": str(u["is_active"]).lower()}, u["n"]) for u in users],
    )

    pastes = Paste.objects.values("parser_key", "status").annotate(n=Count("id")).order_by("parser_key", "status")
    out.family(
        "iudb_pastes",
        "gauge",
        "Stored pasted texts by parser and parse status (parser 'none' = not recognized).",
        [({"parser": p["parser_key"] or "none", "status": p["status"]}, p["n"]) for p in pastes],
    )

    outdated = sum(
        Paste.objects.filter(parser_key=parser.key, parser_version__lt=parser.version).count()
        for parser in all_parsers()
    )
    out.family(
        "iudb_pastes_outdated",
        "gauge",
        "Pasted texts parsed with an older parser version (see manage.py reparse --outdated).",
        [({}, outdated)],
    )

    last = Paste.objects.aggregate(last=Max("submitted_at"))["last"]
    if last is not None:
        out.family(
            "iudb_last_paste_timestamp_seconds",
            "gauge",
            "Time of the most recent paste.",
            [({}, int(last.timestamp()))],
        )

    objects = {
        "planet": Planet.objects.count(),
        "geo_scan": GeoScan.objects.surveyed().count(),
        "tech_item": TechItem.objects.filter(is_placeholder=False).count(),
        "solar_system": SolarSystem.objects.count(),
        "player": Player.objects.count(),
        "alliance": Alliance.objects.count(),
    }
    out.family(
        "iudb_objects",
        "gauge",
        "Records in the database by type.",
        [({"type": key}, value) for key, value in objects.items()],
    )

    out.family(
        "iudb_reservations_active",
        "gauge",
        "Planet reservations that are neither released nor expired.",
        [({}, Reservation.objects.active().count())],
    )
    out.family(
        "iudb_invites_open",
        "gauge",
        "Invite links that are not used, revoked or expired.",
        [({}, Invite.objects.filter(revoked=False, used_by__isnull=True, expires_at__gt=now).count())],
    )

    actions = AuditEvent.objects.values("action").annotate(n=Count("id")).order_by("action")
    # A gauge, not a counter: manage.py cleanup deletes entries past IUDB_KEEP_AUDIT_DAYS, so the
    # count can drop. A falling "_total" counter would look like a restart to Prometheus.
    out.family(
        "iudb_audit_events",
        "gauge",
        "Audit log entries by action (logins, invites, pastes, ...) within the retention period.",
        [({"action": a["action"]}, a["n"]) for a in actions],
    )

    captures = ApiToken.objects.filter(last_capture_at__isnull=False)
    last_capture = captures.aggregate(last=Max("last_capture_at"))["last"]
    if last_capture is not None:
        out.family(
            "iudb_last_capture_timestamp_seconds",
            "gauge",
            "Time the userscript last delivered a game page (any member; also pages iudb already knew).",
            [({}, int(last_capture.timestamp()))],
        )
    out.family(
        "iudb_userscripts_active",
        "gauge",
        "Access tokens (not revoked) whose userscript delivered a game page within the last 24 hours.",
        [({}, captures.filter(revoked=False, last_capture_at__gt=now - timedelta(hours=24)).count())],
    )

    out.family(
        "iudb_login_lockouts_active",
        "gauge",
        "Username/IP pairs currently locked out after too many failed logins.",
        [({}, _active_lockouts(now))],
    )

    _storage(out)
    return out.text()


def _storage(out: _Writer):
    """SQLite only: file size (with WAL) and time of the newest backup from manage.py backup."""
    if connection.vendor != "sqlite":
        return
    db = Path(settings.DATABASES["default"]["NAME"])
    if db.is_file():
        files = [db, db.with_name(db.name + "-wal")]
        size = sum(f.stat().st_size for f in files if f.is_file())
        out.family("iudb_database_bytes", "gauge", "Size of the SQLite database file including its WAL.", [({}, size)])
    backups = list(Path(settings.IUDB_BACKUP_DIR).glob("iudb-*.sqlite3"))
    if backups:
        newest = max(f.stat().st_mtime for f in backups)
        out.family(
            "iudb_last_backup_timestamp_seconds",
            "gauge",
            "Time of the newest SQLite backup made by manage.py backup.",
            [({}, int(newest))],
        )


def _active_lockouts(now) -> int:
    from axes.models import AccessAttempt

    cooloff = settings.AXES_COOLOFF_TIME
    if not isinstance(cooloff, timedelta):
        cooloff = timedelta(hours=cooloff)
    return AccessAttempt.objects.filter(
        failures_since_start__gte=settings.AXES_FAILURE_LIMIT,
        attempt_time__gt=now - cooloff,
    ).count()
