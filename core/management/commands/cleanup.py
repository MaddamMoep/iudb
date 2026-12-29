from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from core.cleanup import all_tasks


class Command(BaseCommand):
    help = (
        "Löscht abgelaufene Daten nach den Aufbewahrungsfristen (Protokolle, Sitzungen, alte "
        "Punktestände) und legt eingefügte Texte platzsparend ab; diese werden nie gelöscht. "
        "Zum täglichen Aufruf gedacht."
    )

    def add_arguments(self, parser):
        parser.add_argument("--dry-run", action="store_true", help="Nur zählen, nichts ändern.")
        parser.add_argument("--only", nargs="+", metavar="AUFGABE", help="Nur diese Aufgaben ausführen.")
        parser.add_argument("--list", action="store_true", help="Aufgaben auflisten.")

    def handle(self, *args, **opts):
        tasks = all_tasks()
        if opts["list"]:
            for task in tasks:
                self.stdout.write(f"{task.key:20s} {task.label}")
            return
        if opts["only"]:
            unknown = set(opts["only"]) - {task.key for task in tasks}
            if unknown:
                raise CommandError(f"Unbekannte Aufgabe: {', '.join(sorted(unknown))}")
            tasks = [task for task in tasks if task.key in opts["only"]]

        now = timezone.now()
        total = 0
        for task in tasks:
            count = task.func(now, opts["dry_run"])
            total += count
            self.stdout.write(f"{task.label}: {count} {task.planned if opts['dry_run'] else task.done}")
        suffix = " (Probelauf)" if opts["dry_run"] else ""
        self.stdout.write(self.style.SUCCESS(f"Fertig: {total} Einträge{suffix}."))
