from itertools import batched

from django.core.management.base import BaseCommand, CommandError

from ingest.models import Paste
from ingest.parsers.base import all_parsers, get_parser
from ingest.services import process

BATCH = 200


class Command(BaseCommand):
    help = (
        "Gespeicherte Texte neu auswerten, z. B. nach einer Parser-Änderung. "
        "Ohne Optionen: alle nicht erkannten und fehlerhaften Texte."
    )

    def add_arguments(self, parser):
        parser.add_argument("--all", action="store_true", help="Alle Texte neu auswerten")
        parser.add_argument("--parser", help="Nur Texte, die dieser Parser zuletzt erkannt hat")
        parser.add_argument("--outdated", action="store_true", help="Nur Texte mit älterer Parser-Version")
        parser.add_argument("--id", type=int, action="append", dest="ids", help="Bestimmte Text-ID(s)")
        parser.add_argument("--dry-run", action="store_true", help="Nur zählen, nichts ändern")

    def handle(self, *args, **options):
        pastes = Paste.objects.order_by("pk")
        if options["ids"]:
            pastes = pastes.filter(pk__in=options["ids"])
        elif options["parser"]:
            if get_parser(options["parser"]) is None:
                keys = ", ".join(p.key for p in all_parsers())
                raise CommandError(f"Unbekannter Parser. Vorhanden: {keys}")
            pastes = pastes.filter(parser_key=options["parser"])
        elif options["outdated"]:
            ids = [
                paste.pk
                for paste in pastes.only("pk", "parser_key", "parser_version")
                if paste.parser_key
                and get_parser(paste.parser_key)
                and get_parser(paste.parser_key).version != paste.parser_version
            ]
            pastes = pastes.filter(pk__in=ids)
        elif not options["all"]:
            pastes = pastes.filter(status__in=[Paste.Status.UNRECOGNIZED, Paste.Status.ERROR, Paste.Status.PARTIAL])

        total = pastes.count()
        if options["dry_run"]:
            self.stdout.write(f"{total} Texte würden neu ausgewertet.")
            return
        stats: dict[str, int] = {}
        # Each batch is read completely before anything is written: while a query is still open,
        # SQLite refuses every write once somebody else has saved something ("database is locked").
        for ids in batched(list(pastes.values_list("pk", flat=True)), BATCH):
            for paste in Paste.objects.filter(pk__in=ids).select_related("text_base").order_by("pk"):
                process(paste)
                stats[paste.status] = stats.get(paste.status, 0) + 1
        summary = ", ".join(f"{k}: {v}" for k, v in sorted(stats.items())) or "nichts zu tun"
        self.stdout.write(self.style.SUCCESS(f"{total} Texte neu ausgewertet ({summary})."))
