from django.core.management.base import BaseCommand

from accounts.models import AuditEvent
from logistics.models import repeat_due_orders


class Command(BaseCommand):
    help = (
        "Legt fällige wiederkehrende Bestellungen mit denselben Posten neu an. Zum täglichen Aufruf "
        "gedacht, z. B. zusammen mit cleanup."
    )

    def handle(self, *args, **opts):
        repeated = repeat_due_orders()
        for old, new in repeated:
            AuditEvent.log(
                None,
                "order.repeated",
                f"Bestellung #{new.pk} als Wiederholung von #{old.pk} angelegt",
                user=old.requester,
            )
            self.stdout.write(f"Bestellung #{new.pk} für {new.requester} an {new.coords} (Wiederholung von #{old.pk})")
        self.stdout.write(self.style.SUCCESS(f"Fertig: {len(repeated)} Bestellung(en) neu angelegt."))
