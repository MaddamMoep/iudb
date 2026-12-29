"""manage.py copy_database: all rows arrive unchanged, in both directions."""

import os
import sqlite3
import subprocess
import sys
from datetime import UTC, datetime
from io import StringIO

import pytest
from django.conf import settings
from django.contrib.auth.models import Group, Permission
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connections
from django.db.backends.base.base import BaseDatabaseWrapper

from accounts.models import AuditEvent, User
from core import copydb
from ingest.models import Paste
from scans.models import Planet

WHEN = datetime(2026, 12, 29, 7, 42, 16, 813579, tzinfo=UTC)


@pytest.fixture(scope="module")
def empty_file(tmp_path_factory):
    """An empty SQLite database with all migrations, made once as in production: by DATABASE_URL."""
    path = tmp_path_factory.mktemp("copydb") / "empty.sqlite3"
    env = {
        **os.environ,
        "DATABASE_URL": f"sqlite:///{path.as_posix()}",
        "DJANGO_SETTINGS_MODULE": "config.settings_test",
    }
    command = [sys.executable, "manage.py", "migrate", "--noinput", "-v", "0"]
    subprocess.run(command, cwd=settings.BASE_DIR, env=env, check=True, capture_output=True)
    return path


@pytest.fixture
def other(empty_file, tmp_path, db, monkeypatch):
    """URL of a migrated SQLite file that the test may open although Django's test case only
    knows the databases from the settings."""

    def ensure_connection(self):
        if self.connection is None:
            self.connect()

    monkeypatch.setattr(BaseDatabaseWrapper, "ensure_connection", ensure_connection)
    path = tmp_path / "other.sqlite3"
    path.write_bytes(empty_file.read_bytes())
    return f"sqlite:///{path.as_posix()}"


@pytest.fixture
def data(db):
    user = User.objects.create_user("Mitglied Ä", password="geheim-genug-1")
    group = Group.objects.create(name="Gruppe")
    group.permissions.add(Permission.objects.order_by("pk").last())
    user.groups.add(group)
    big = Paste.objects.create(raw_text="Größe äöü\n" * 2000, submitted_by=user)
    small = Paste.objects.create(raw_text="kurz", result=[{"b": 1, "a": None}])
    Paste.objects.filter(pk=big.pk).update(submitted_at=WHEN)
    Planet.objects.create(galaxy=1, system=2, position=3)
    AuditEvent.objects.create(action="test", data={"x": [1, 2.5, "ü"]})
    return {"user": user, "big": big, "small": small}


def _run(*args):
    out = StringIO()
    call_command("copy_database", *args, stdout=out)
    return out.getvalue()


def test_round_trip_keeps_every_value(data, other):
    with copydb.open_database(other, "other") as alias:
        copydb.copy_all("default", alias)
    Paste.objects.all().delete()
    User.objects.update(username="geändert")

    out = _run(other, "--overwrite")
    assert "keine Abweichung" in out
    assert "ingest.Paste: 2" in out
    big = Paste.objects.get(pk=data["big"].pk)
    assert big.submitted_at == WHEN  # with microseconds, not set to now
    assert big.is_compressed and big.raw_text == data["big"].raw_text
    user = User.objects.get(pk=data["user"].pk)
    assert user.username == "Mitglied Ä" and user.check_password("geheim-genug-1")
    assert user.groups.get().permissions.get() == Permission.objects.order_by("pk").last()
    # the next id does not collide
    assert Paste.objects.create(raw_text="neu").pk > data["small"].pk


def test_refuses_a_target_with_data(data, other):
    with pytest.raises(CommandError, match="--overwrite"):
        _run(other)


def test_missing_file_is_not_created(db, tmp_path):
    path = tmp_path / "fehlt.sqlite3"
    with pytest.raises(CommandError, match="nicht gefunden"):
        _run(f"sqlite:///{path.as_posix()}")
    assert not path.exists()


def test_refuses_different_migrations(db, other):
    con = sqlite3.connect(other.removeprefix("sqlite:///"))
    con.execute("delete from django_migrations where app = 'ingest' and name like '0002%'")
    con.commit()
    con.close()
    with pytest.raises(CommandError, match="Migrationsstand: ingest.0002"):
        _run(other)


def test_difference_leaves_the_target_unchanged(data, other, monkeypatch):
    compare = copydb.compare
    monkeypatch.setattr(copydb, "compare", lambda m, *a: ["Paste 1: result"] if m is Paste else compare(m, *a))
    with pytest.raises(CommandError, match="weicht von der Quelle ab"):
        _run(other, "--overwrite")
    assert Paste.objects.count() == 2


def test_compare_finds_a_changed_field(data, other):
    with copydb.open_database(other, "other") as alias:
        copydb.copy_all("default", alias)
        Paste.objects.using(alias).filter(pk=data["small"].pk).update(message="anders")
        assert copydb.compare(Paste, "default", alias) == [f"ingest.Paste {data['small'].pk}: message"]
        Paste.objects.using(alias).filter(pk=data["small"].pk).delete()
        assert copydb.compare(Paste, "default", alias) == ["ingest.Paste: 2 Zeilen in der Quelle, 1 im Ziel"]
    assert "other" not in connections.settings
