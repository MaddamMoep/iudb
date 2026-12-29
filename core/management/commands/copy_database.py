"""Take over all data from another database, e.g. when switching from SQLite to PostgreSQL."""

import time

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import connection

from core.copydb import CopyError, copy_all, open_database
from ingest.models import Paste


class Command(BaseCommand):
    help = (
        "Übernimmt alle Daten aus einer anderen Datenbank in die eingestellte (DATABASE_URL) und vergleicht "
        "danach jedes Feld. Die Quelle bleibt unverändert; bei einer Abweichung auch das Ziel. Vorher iudb "
        "anhalten, damit nichts Neues dazukommt."
    )

    def add_arguments(self, parser):
        parser.add_argument("source", help="Quelle als URL, z. B. sqlite:////data/iudb.sqlite3")
        parser.add_argument("--overwrite", action="store_true", help="Vorhandene Daten im Ziel ersetzen.")

    def handle(self, *args, **opts):
        if not opts["overwrite"] and (get_user_model().objects.exists() or Paste.objects.exists()):
            raise CommandError("Das Ziel enthält schon Daten. Mit --overwrite werden sie vollständig ersetzt.")
        start = time.monotonic()
        try:
            with open_database(opts["source"]) as source:
                counts = copy_all(source, "default")
        except CopyError as exc:
            raise CommandError(str(exc)) from exc
        for label, count in sorted(counts.items()):
            if count:
                self.stdout.write(f"{label}: {count}")
        self.stdout.write(
            f"Fertig: {sum(counts.values())} Zeilen nach {connection.vendor} kopiert und verglichen, "
            f"keine Abweichung ({time.monotonic() - start:.0f} s)."
        )
