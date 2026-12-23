"""Data growth and retention: compressed pastes, manage.py cleanup, manage.py backup."""

import importlib
import sqlite3
from datetime import timedelta
from io import StringIO

import pytest
from django.apps import apps
from django.contrib.sessions.backends.db import SessionStore
from django.contrib.sessions.models import Session
from django.core.management import CommandError, call_command
from django.urls import reverse
from django.utils import timezone
from django.utils.html import escape

from accounts.models import AuditEvent
from economy.models import PlanetStatus
from ingest.models import COMPRESS_MIN_BYTES, Paste, text_hash
from ingest.services import process, submit
from tests.helpers import fixture_text
from universe.models import Alliance, AllianceScore, Player, PlayerScore

RESEARCH = "api_research_2026-12-10.json"
migration = importlib.import_module("ingest.migrations.0002_paste_text_zlib")


def _run(*args):
    out = StringIO()
    call_command(*args, stdout=out)
    return out.getvalue()


# --- compressed pastes --------------------------------------------------------------------------


@pytest.mark.django_db
def test_large_paste_is_stored_compressed(member):
    text = fixture_text(RESEARCH)
    result = submit(text, member)
    paste = Paste.objects.get(pk=result.paste.pk)
    assert paste.is_compressed and paste.text_plain == ""
    assert len(bytes(paste.text_zlib)) < len(text.encode("utf-8")) / 5
    assert paste.raw_text == text.strip("\n")
    assert paste.sha256 == text_hash(paste.raw_text)
    assert paste.parser_key == "api_research" and paste.record_count > 0
    # The duplicate check still works on compressed texts.
    assert submit(text, member).already_known


@pytest.mark.django_db
def test_small_paste_stays_plain():
    paste = Paste.objects.create(raw_text="Kurzer Text\r\n")
    paste.refresh_from_db()
    assert not paste.is_compressed
    assert paste.text_plain == paste.raw_text == "Kurzer Text"


@pytest.mark.django_db
def test_threshold_and_replacing_the_text():
    paste = Paste.objects.create(raw_text="x" * COMPRESS_MIN_BYTES)
    assert paste.is_compressed
    paste.raw_text = "jetzt kurz"
    paste.save()
    paste.refresh_from_db()
    assert not paste.is_compressed and paste.raw_text == "jetzt kurz"
    assert paste.sha256 == text_hash("jetzt kurz")


@pytest.mark.django_db
def test_reparse_of_compressed_paste(member):
    paste = submit(fixture_text(RESEARCH), member).paste
    paste = Paste.objects.get(pk=paste.pk)
    process(paste)
    paste.refresh_from_db()
    assert paste.status == Paste.Status.OK and paste.is_compressed


@pytest.mark.django_db
def test_paste_detail_shows_compressed_text(admin_client, admin_user):
    paste = submit(fixture_text(RESEARCH), admin_user).paste
    html = admin_client.get(reverse("paste_detail", args=[paste.pk])).content.decode()
    assert escape(fixture_text(RESEARCH)[:200]) in html


@pytest.mark.django_db
def test_migration_compresses_and_restores_existing_texts():
    big, small = "y" * COMPRESS_MIN_BYTES, "klein"
    pk_big = Paste.objects.create(raw_text="a").pk
    pk_small = Paste.objects.create(raw_text=small).pk
    Paste.objects.filter(pk=pk_big).update(text_plain=big, text_zlib=None)  # as stored before 0002

    migration.compress_large(apps, None)
    stored = Paste.objects.get(pk=pk_big)
    assert stored.is_compressed and stored.text_plain == "" and stored.raw_text == big
    assert not Paste.objects.get(pk=pk_small).is_compressed

    migration.decompress_all(apps, None)
    stored = Paste.objects.get(pk=pk_big)
    assert not stored.is_compressed and stored.text_plain == big


# --- manage.py cleanup ----------------------------------------------------------------------------


@pytest.mark.django_db
def test_cleanup_deletes_old_audit_events(member, settings):
    settings.IUDB_KEEP_AUDIT_DAYS = 365
    old = AuditEvent.log(None, "account.login", "alt", user=member)
    AuditEvent.objects.filter(pk=old.pk).update(created_at=timezone.now() - timedelta(days=400))
    recent = AuditEvent.log(None, "account.login", "neu", user=member)

    out = _run("cleanup", "--dry-run", "--only", "audit")
    assert "1 würde löschen" in out and AuditEvent.objects.count() == 2

    _run("cleanup", "--only", "audit")
    assert list(AuditEvent.objects.values_list("pk", flat=True)) == [recent.pk]


@pytest.mark.django_db
def test_cleanup_zero_days_keeps_everything(member, settings):
    settings.IUDB_KEEP_AUDIT_DAYS = 0
    old = AuditEvent.log(None, "account.login", "alt", user=member)
    AuditEvent.objects.filter(pk=old.pk).update(created_at=timezone.now() - timedelta(days=4000))
    _run("cleanup", "--only", "audit")
    assert AuditEvent.objects.filter(pk=old.pk).exists()


@pytest.mark.django_db
def test_cleanup_login_logs(settings):
    from axes.models import AccessAttempt, AccessLog

    settings.IUDB_KEEP_LOGIN_LOG_DAYS = 90
    old_log = AccessLog.objects.create(username="a", ip_address="203.0.113.1", user_agent="x")
    AccessLog.objects.create(username="b", ip_address="203.0.113.2", user_agent="x")
    attempt = AccessAttempt.objects.create(
        username="a", ip_address="203.0.113.1", user_agent="x", failures_since_start=3
    )
    long_ago = timezone.now() - timedelta(days=100)
    AccessLog.objects.filter(pk=old_log.pk).update(attempt_time=long_ago)
    AccessAttempt.objects.filter(pk=attempt.pk).update(attempt_time=long_ago)

    _run("cleanup", "--only", "login_log")
    assert list(AccessLog.objects.values_list("username", flat=True)) == ["b"]
    assert not AccessAttempt.objects.exists()


@pytest.mark.django_db
def test_cleanup_expired_sessions():
    for expiry in (-60, 3600):
        store = SessionStore()
        store.set_expiry(expiry)
        store.create()
    _run("cleanup", "--only", "sessions")
    assert Session.objects.count() == 1
    assert Session.objects.get().expire_date > timezone.now()


@pytest.mark.django_db
def test_cleanup_thins_old_scores_to_one_per_day(settings):
    settings.IUDB_SCORE_FULL_DAYS = 30
    player = Player.objects.create(name="SpielerA")
    now = timezone.now()
    old_day = timezone.localtime(now - timedelta(days=40)).replace(hour=10, minute=0, second=0, microsecond=0)
    for hours, points in ((0, 100), (2, 110), (5, 120)):  # three rankings on one old day
        PlayerScore.objects.create(
            player=player, category="total", recorded_at=old_day + timedelta(hours=hours), points=points
        )
    PlayerScore.objects.create(player=player, category="research", recorded_at=old_day, points=7)
    recent = timezone.localtime(now - timedelta(days=2)).replace(hour=10, minute=0, second=0, microsecond=0)
    for hours in (0, 1):
        PlayerScore.objects.create(
            player=player, category="total", recorded_at=recent + timedelta(hours=hours), points=200
        )

    assert "2 gelöscht" in _run("cleanup", "--only", "scores")
    old_total = PlayerScore.objects.filter(category="total", recorded_at__lt=now - timedelta(days=30))
    assert list(old_total.values_list("points", flat=True)) == [120]  # the day's last value stays
    assert PlayerScore.objects.filter(category="research").count() == 1
    assert PlayerScore.objects.filter(recorded_at__gte=recent).count() == 2
    assert "0 gelöscht" in _run("cleanup", "--only", "scores")  # idempotent


@pytest.mark.django_db
def test_cleanup_thins_old_alliance_scores_to_one_per_day(settings):
    settings.IUDB_SCORE_FULL_DAYS = 30
    alliance = Alliance.objects.create(tag="AllyB")
    now = timezone.now()
    old_day = timezone.localtime(now - timedelta(days=40)).replace(hour=10, minute=0, second=0, microsecond=0)
    for hours, points in ((0, 100), (5, 120)):
        AllianceScore.objects.create(alliance=alliance, recorded_at=old_day + timedelta(hours=hours), points=points)
    AllianceScore.objects.create(alliance=alliance, recorded_at=now - timedelta(days=1), points=200)

    assert "1 gelöscht" in _run("cleanup", "--only", "scores")
    assert sorted(alliance.scores.values_list("points", flat=True)) == [120, 200]


@pytest.mark.django_db
def test_cleanup_thins_old_planet_status_to_one_per_day(member, make_user, settings):
    settings.IUDB_PLANET_STATUS_FULL_DAYS = 30
    other = make_user("SpielerB")
    now = timezone.now()
    old_day = timezone.localtime(now - timedelta(days=40)).replace(hour=10, minute=0, second=0, microsecond=0)

    def snapshot(user, seen_at, position=1, amount=0):
        paste = Paste.objects.create(raw_text=f"status {seen_at} {position}", submitted_by=user)
        status = PlanetStatus.objects.create(
            user=user,
            galaxy=1,
            system=2,
            position=position,
            resources={"eis": {"amount": amount}},
            seen_at=seen_at,
            paste=paste,
        )
        PlanetStatus.mark_latest(1, 2, position)
        return status

    for hours in (0, 2, 5):  # three pastes on one old day
        snapshot(member, old_day + timedelta(hours=hours), amount=hours)
    snapshot(member, old_day, position=3)  # another planet on that day
    snapshot(other, old_day + timedelta(hours=1))  # another member, same planet and day
    only_old_planet = snapshot(member, old_day + timedelta(hours=1), position=4)  # newest of planet 4
    recent = timezone.localtime(now - timedelta(days=2)).replace(hour=10, minute=0, second=0, microsecond=0)
    for hours in (0, 1):
        snapshot(member, recent + timedelta(hours=hours))

    assert "2 gelöscht" in _run("cleanup", "--only", "planet_status")
    old_mine = PlanetStatus.objects.filter(user=member, position=1, seen_at__lt=now - timedelta(days=30))
    assert [s.resources["eis"]["amount"] for s in old_mine] == [5]  # the day's last snapshot stays
    assert PlanetStatus.objects.filter(user=other).count() == 1
    assert PlanetStatus.objects.filter(position=3).count() == 1
    assert PlanetStatus.objects.get(pk=only_old_planet.pk).is_latest
    assert PlanetStatus.objects.filter(seen_at__gte=recent).count() == 2
    assert PlanetStatus.objects.filter(position=1, is_latest=True).get().seen_at == recent + timedelta(hours=1)
    assert Paste.objects.count() == 8  # pastes are never deleted
    assert "0 gelöscht" in _run("cleanup", "--only", "planet_status")  # idempotent


@pytest.mark.django_db
def test_cleanup_never_touches_pastes(member, settings):
    settings.IUDB_KEEP_AUDIT_DAYS = 1
    paste = Paste.objects.create(raw_text="alt", submitted_by=member)
    Paste.objects.filter(pk=paste.pk).update(submitted_at=timezone.now() - timedelta(days=4000))
    _run("cleanup")
    assert Paste.objects.filter(pk=paste.pk).exists()


@pytest.mark.django_db
def test_cleanup_list_and_unknown_task():
    out = _run("cleanup", "--list")
    for key in ("audit", "login_log", "planet_status", "scores", "sessions"):
        assert key in out
    with pytest.raises(CommandError, match="Unbekannte Aufgabe"):
        _run("cleanup", "--only", "gibtsnicht")


# --- manage.py backup -----------------------------------------------------------------------------


@pytest.fixture
def sqlite_file(tmp_path, settings, monkeypatch):
    """Point the backup command at a small SQLite file (the test database lives in memory)."""
    from django.db import connection

    if connection.vendor != "sqlite":
        pytest.skip("manage.py backup gibt es nur für SQLite")
    db = tmp_path / "iudb.sqlite3"
    con = sqlite3.connect(db)
    con.execute("create table t (x)")
    con.execute("insert into t values (42)")
    con.commit()
    con.close()
    monkeypatch.setitem(settings.DATABASES["default"], "NAME", str(db))
    settings.IUDB_BACKUP_DIR = tmp_path / "backups"
    return db


@pytest.mark.django_db
def test_backup_copies_and_rotates(sqlite_file, settings):
    backup_dir = settings.IUDB_BACKUP_DIR
    backup_dir.mkdir()
    for name in ("2026-01-01", "2026-01-02", "2026-01-03", "2026-01-03-120000"):
        (backup_dir / f"iudb-{name}.sqlite3").write_bytes(b"alt")
    (backup_dir / "andere-datei.txt").write_text("bleibt")

    out = _run("backup", "--keep", "2")
    (today,) = backup_dir.glob(f"iudb-{timezone.localdate():%Y-%m-%d}-*.sqlite3")
    assert "Gesichert" in out
    assert sqlite3.connect(today).execute("select x from t").fetchone() == (42,)
    # all backups of the two newest days stay, old names without a time count by their date
    names = sorted(p.name for p in backup_dir.iterdir())
    assert names == ["andere-datei.txt", "iudb-2026-01-03-120000.sqlite3", "iudb-2026-01-03.sqlite3", today.name]


@pytest.mark.django_db
def test_second_backup_of_a_day_keeps_the_first(sqlite_file, settings, monkeypatch):
    from datetime import datetime

    moments = iter([datetime(2026, 12, 23, 3, 30), datetime(2026, 12, 23, 11, 5)])
    monkeypatch.setattr(timezone, "localtime", lambda *args: next(moments))
    _run("backup")
    _run("backup")
    names = sorted(p.name for p in settings.IUDB_BACKUP_DIR.iterdir())
    assert names == ["iudb-2026-12-23-033000.sqlite3", "iudb-2026-12-23-110500.sqlite3"]


@pytest.mark.django_db
def test_backup_shows_in_metrics(sqlite_file, settings, client):
    settings.IUDB_METRICS_TOKEN = "geheim"
    _run("backup")
    body = client.get(reverse("metrics"), HTTP_AUTHORIZATION="Bearer geheim").content.decode()
    assert "iudb_database_bytes " in body
    assert "iudb_last_backup_timestamp_seconds " in body


def test_backup_refuses_other_databases(monkeypatch):
    from django.db import connection

    monkeypatch.setattr(connection, "vendor", "postgresql")
    with pytest.raises(CommandError, match="Nur für SQLite"):
        _run("backup")
