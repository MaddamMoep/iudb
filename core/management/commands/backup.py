"""Consistent copy of the SQLite database with rotation.

Uses SQLite's online backup API (works while iudb is running, also in WAL mode). PostgreSQL and
MariaDB have their own dump tools; see docs/operations.md.
"""

import sqlite3
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import connection
from django.utils import timezone

PREFIX = "iudb-"
SUFFIX = ".sqlite3"


class Command(BaseCommand):
    help = (
        "Sichert die SQLite-Datenbank nach IUDB_BACKUP_DIR (eine Datei je Lauf, mit Datum und Uhrzeit "
        "im Namen) und behält alle Sicherungen der neuesten IUDB_BACKUP_KEEP Tage. Für PostgreSQL/MariaDB "
        "deren Dump-Werkzeuge nutzen."
    )

    def add_arguments(self, parser):
        parser.add_argument("--dir", help="Zielverzeichnis (Standard: IUDB_BACKUP_DIR).")
        parser.add_argument(
            "--keep", type=int, help="Anzahl Tage, deren Sicherungen bleiben (Standard: IUDB_BACKUP_KEEP)."
        )

    def handle(self, *args, **opts):
        if connection.vendor != "sqlite":
            raise CommandError(
                "Nur für SQLite. Für PostgreSQL pg_dump, für MariaDB mariadb-dump verwenden (docs/operations.md)."
            )
        source = Path(settings.DATABASES["default"]["NAME"])
        target_dir = Path(opts["dir"] or settings.IUDB_BACKUP_DIR)
        keep = opts["keep"] if opts["keep"] is not None else settings.IUDB_BACKUP_KEEP
        if keep < 1:
            raise CommandError("--keep muss mindestens 1 sein.")
        target_dir.mkdir(parents=True, exist_ok=True)

        # One file per run: a backup right before a deploy must not replace the night's backup.
        target = target_dir / f"{PREFIX}{timezone.localtime():%Y-%m-%d-%H%M%S}{SUFFIX}"
        partial = target.with_name(target.name + ".tmp")
        partial.unlink(missing_ok=True)
        src = sqlite3.connect(f"file:{source.as_posix()}?mode=ro", uri=True)
        dst = sqlite3.connect(partial)
        try:
            with dst:
                src.backup(dst)
        finally:
            dst.close()
            src.close()
        partial.replace(target)
        self.stdout.write(f"Gesichert: {target} ({target.stat().st_size / 1024:.0f} KiB)")

        # Names start with the date ("iudb-2026-12-23-033000", older ones "iudb-2026-12-23"), so the
        # days sort as text. All backups of the newest ``keep`` days stay.
        backups = list(target_dir.glob(f"{PREFIX}*{SUFFIX}"))
        days = sorted({_day(path) for path in backups}, reverse=True)
        for old in sorted(path for path in backups if _day(path) not in days[:keep]):
            old.unlink()
            self.stdout.write(f"Alte Sicherung entfernt: {old.name}")


def _day(path: Path) -> str:
    """The date part of a backup name: "iudb-2026-12-23-033000.sqlite3" -> "2026-12-23"."""
    return path.name[len(PREFIX) : len(PREFIX) + 10]
