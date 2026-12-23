"""Orders and offers of resources and ships between alliance members, and transports.

An order asks for items at a planet; members report what they sent as deliveries. An offer is
the other way round: a member offers items, others claim parts of it for one of their planets.
"""

from datetime import timedelta

from django.conf import settings
from django.db import models, transaction
from django.db.models import Q, Sum
from django.urls import reverse
from django.utils import timezone

# Resources that cannot be sent to another planet (energy can, as of 2026-12-16).
NOT_TRANSPORTABLE = {"bevoelkerung"}


class Order(models.Model):
    """A member asks for resources and/or ships at one of their planets."""

    class Status(models.TextChoices):
        OPEN = "open", "offen"
        DONE = "done", "erledigt"
        CANCELLED = "cancelled", "storniert"

    class Priority(models.IntegerChoices):
        LOW = 0, "niedrig"
        NORMAL = 1, "normal"
        URGENT = 2, "dringend"

    requester = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="orders", verbose_name="Besteller"
    )
    galaxy = models.PositiveSmallIntegerField("Galaxie")
    system = models.PositiveSmallIntegerField("System")
    position = models.PositiveSmallIntegerField("Position")
    purpose = models.CharField("Zweck", max_length=100, blank=True, help_text="z. B. Ausbau Werft")
    note = models.TextField("Notiz", blank=True)
    priority = models.PositiveSmallIntegerField("Priorität", choices=Priority.choices, default=Priority.NORMAL)
    status = models.CharField("Status", max_length=10, choices=Status.choices, default=Status.OPEN, db_index=True)
    created_at = models.DateTimeField("Erstellt", auto_now_add=True)
    closed_at = models.DateTimeField("Abgeschlossen", null=True, blank=True)
    closed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        help_text="Leer, wenn die Bestellung durch die letzte Lieferung erledigt wurde.",
    )
    repeat_days = models.PositiveSmallIntegerField(
        "Wiederholen alle … Tage",
        null=True,
        blank=True,
        help_text="Leer: einmalig. Sonst wird die Bestellung nach so vielen Tagen mit denselben Posten neu angelegt.",
    )
    next_repeat_at = models.DateTimeField("Nächste Wiederholung", null=True, blank=True, db_index=True)
    repeated_from = models.ForeignKey(
        "self",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="repeats",
        verbose_name="Wiederholung von",
    )

    class Meta:
        verbose_name = "Bestellung"
        verbose_name_plural = "Bestellungen"
        ordering = ["-priority", "created_at"]

    def __str__(self):
        return f"#{self.pk} {self.coords} für {self.requester}"

    def get_absolute_url(self):
        return reverse("order_detail", args=[self.pk])

    @property
    def coords(self):
        return f"{self.galaxy}:{self.system}:{self.position}"

    @property
    def is_open(self):
        return self.status == self.Status.OPEN

    def can_close(self, user) -> bool:
        """The requester, admins, HP and HC may close or cancel an order."""
        return user.can_submit and (user.pk == self.requester_id or user.can_manage_members)

    def refresh_status(self) -> None:
        """Mark the order done when every line is delivered, and open again when a delivery is
        removed from an order the last delivery had completed. Manual closes stay closed."""
        if self.status == self.Status.CANCELLED:
            return
        complete = all(line.remaining == 0 for line in self.lines.all())
        if self.status == self.Status.OPEN and complete:
            self.status, self.closed_at, self.closed_by = self.Status.DONE, timezone.now(), None
        elif self.status == self.Status.DONE and not complete and self.closed_by_id is None:
            self.status, self.closed_at = self.Status.OPEN, None
        else:
            return
        self.save(update_fields=["status", "closed_at", "closed_by"])

    @property
    def is_repeating(self) -> bool:
        """The order still has a schedule; only the newest order of a series carries it."""
        return self.next_repeat_at is not None

    def set_repeat(self, days: int | None, now=None) -> None:
        """Start, change or end the schedule (not saved). A changed interval counts from now."""
        if not days:
            self.repeat_days, self.next_repeat_at = None, None
        elif days != self.repeat_days or self.next_repeat_at is None:
            self.repeat_days, self.next_repeat_at = days, (now or timezone.now()) + timedelta(days=days)

    def repeat(self, now) -> "Order":
        """Create the next order of the series and hand the schedule over to it.

        Missed dates (e.g. the job did not run for a while) are skipped, not made up for."""
        step = timedelta(days=self.repeat_days or 1)
        next_at = self.next_repeat_at
        while next_at <= now:
            next_at += step
        copy = Order.objects.create(
            requester=self.requester,
            galaxy=self.galaxy,
            system=self.system,
            position=self.position,
            purpose=self.purpose,
            note=self.note,
            priority=self.priority,
            repeat_days=self.repeat_days,
            next_repeat_at=next_at,
            repeated_from=self,
        )
        OrderLine.objects.bulk_create(
            OrderLine(order=copy, resource_id=line.resource_id, ship_id=line.ship_id, quantity=line.quantity)
            for line in self.lines.all()
        )
        self.repeat_days, self.next_repeat_at = None, None
        self.save(update_fields=["repeat_days", "next_repeat_at"])
        return copy


def repeat_due_orders(now=None) -> list[tuple[Order, Order]]:
    """Repeat every order whose next date has come: [(old, new), ...]. Cancelled orders do not repeat."""
    now = now or timezone.now()
    due = Order.objects.filter(next_repeat_at__lte=now).exclude(status=Order.Status.CANCELLED)
    done = []
    for pk in due.values_list("pk", flat=True):
        with transaction.atomic():
            order = due.select_for_update().filter(pk=pk).first()  # still due: a parallel run may have won
            if order is not None:
                done.append((order, order.repeat(now)))
    return done


class ItemLine(models.Model):
    """One resource or ship type with a quantity: base of order and offer lines."""

    resource = models.ForeignKey(
        "techtree.Resource", on_delete=models.PROTECT, null=True, blank=True, verbose_name="Ressource"
    )
    ship = models.ForeignKey(
        "techtree.TechItem",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        limit_choices_to={"kind": "ship"},
        verbose_name="Schiff",
    )
    quantity = models.PositiveBigIntegerField("Menge")

    class Meta:
        abstract = True
        ordering = ["ship", "resource__order", "pk"]
        constraints = [
            models.CheckConstraint(
                condition=Q(resource__isnull=False, ship__isnull=True) | Q(resource__isnull=True, ship__isnull=False),
                name="%(class)s_resource_xor_ship",
            ),
            models.CheckConstraint(condition=Q(quantity__gt=0), name="%(class)s_quantity_positive"),
        ]

    def __str__(self):
        return f"{self.quantity} {self.item}"

    @property
    def item(self):
        return self.ship or self.resource


class OrderLineQuerySet(models.QuerySet):
    def with_delivered(self):
        return self.annotate(delivered_sum=Sum("deliveries__quantity"))


class OrderLine(ItemLine):
    """One resource or ship type with the ordered quantity."""

    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="lines")

    objects = OrderLineQuerySet.as_manager()

    class Meta(ItemLine.Meta):
        verbose_name = "Bestellposten"
        verbose_name_plural = "Bestellposten"

    @property
    def delivered(self) -> int:
        if hasattr(self, "delivered_sum"):
            return self.delivered_sum or 0
        return self.deliveries.aggregate(total=Sum("quantity"))["total"] or 0

    @property
    def remaining(self) -> int:
        return max(self.quantity - self.delivered, 0)

    @property
    def percent(self) -> int:
        return min(100, round(100 * self.delivered / self.quantity)) if self.quantity else 100


class Delivery(models.Model):
    """A member reports that they sent part of an order line."""

    line = models.ForeignKey(OrderLine, on_delete=models.CASCADE, related_name="deliveries")
    supplier = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="deliveries", verbose_name="Lieferant"
    )
    quantity = models.PositiveBigIntegerField("Menge")
    created_at = models.DateTimeField("Gemeldet", auto_now_add=True)
    transfer = models.ForeignKey(
        "Transfer",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="deliveries",
        help_text="Gesetzt, wenn die Lieferung aus einem eingefügten Transport- oder Schiffsübergabebericht stammt.",
    )

    class Meta:
        verbose_name = "Lieferung"
        verbose_name_plural = "Lieferungen"
        ordering = ["-created_at", "-pk"]
        constraints = [models.CheckConstraint(condition=Q(quantity__gt=0), name="delivery_quantity_positive")]

    def __str__(self):
        return f"{self.quantity} {self.line.item} von {self.supplier}"

    def can_delete(self, user) -> bool:
        """The supplier, admins, HP and HC; the requester too if a report booked it, so a
        transport booked on the wrong order can be assigned again."""
        if not user.can_submit:
            return False
        if user.pk == self.supplier_id or user.can_manage_members:
            return True
        return self.transfer_id is not None and user.pk == self.line.order.requester_id


class Offer(models.Model):
    """A member offers resources and/or ships; others claim parts of it for one of their planets."""

    class Status(models.TextChoices):
        OPEN = "open", "offen"
        DONE = "done", "vergeben"
        CANCELLED = "cancelled", "zurückgezogen"

    provider = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="offers", verbose_name="Anbieter"
    )
    galaxy = models.PositiveSmallIntegerField("Galaxie")
    system = models.PositiveSmallIntegerField("System")
    position = models.PositiveSmallIntegerField("Position")
    note = models.TextField("Notiz", blank=True)
    status = models.CharField("Status", max_length=10, choices=Status.choices, default=Status.OPEN, db_index=True)
    created_at = models.DateTimeField("Erstellt", auto_now_add=True)
    closed_at = models.DateTimeField("Abgeschlossen", null=True, blank=True)
    closed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        help_text="Leer, wenn das Angebot durch die letzte Annahme vergeben wurde.",
    )

    class Meta:
        verbose_name = "Angebot"
        verbose_name_plural = "Angebote"
        ordering = ["-created_at", "-pk"]

    def __str__(self):
        return f"#{self.pk} von {self.provider} ab {self.coords}"

    def get_absolute_url(self):
        return reverse("offer_detail", args=[self.pk])

    @property
    def coords(self):
        return f"{self.galaxy}:{self.system}:{self.position}"

    @property
    def is_open(self):
        return self.status == self.Status.OPEN

    def can_manage(self, user) -> bool:
        """The provider, admins, HP and HC may edit, close or withdraw an offer."""
        return user.can_submit and (user.pk == self.provider_id or user.can_manage_members)

    def can_claim(self, user) -> bool:
        return self.is_open and user.can_submit and user.pk != self.provider_id

    def refresh_status(self) -> None:
        """Mark the offer as given away when every line is claimed, and open again when a claim
        is removed from an offer the last claim had completed. Manual closes stay closed."""
        if self.status == self.Status.CANCELLED:
            return
        complete = all(line.remaining == 0 for line in self.lines.all())
        if self.status == self.Status.OPEN and complete:
            self.status, self.closed_at, self.closed_by = self.Status.DONE, timezone.now(), None
        elif self.status == self.Status.DONE and not complete and self.closed_by_id is None:
            self.status, self.closed_at = self.Status.OPEN, None
        else:
            return
        self.save(update_fields=["status", "closed_at", "closed_by"])


class OfferLineQuerySet(models.QuerySet):
    def with_claimed(self):
        return self.annotate(claimed_sum=Sum("claims__quantity"))


class OfferLine(ItemLine):
    """One resource or ship type with the offered quantity."""

    offer = models.ForeignKey(Offer, on_delete=models.CASCADE, related_name="lines")

    objects = OfferLineQuerySet.as_manager()

    class Meta(ItemLine.Meta):
        verbose_name = "Angebotsposten"
        verbose_name_plural = "Angebotsposten"

    @property
    def claimed(self) -> int:
        if hasattr(self, "claimed_sum"):
            return self.claimed_sum or 0
        return self.claims.aggregate(total=Sum("quantity"))["total"] or 0

    @property
    def remaining(self) -> int:
        return max(self.quantity - self.claimed, 0)

    @property
    def percent(self) -> int:
        return min(100, round(100 * self.claimed / self.quantity)) if self.quantity else 100


class OfferClaim(models.Model):
    """A member claims part of an offer line for one of their planets; the provider sends it."""

    line = models.ForeignKey(OfferLine, on_delete=models.CASCADE, related_name="claims")
    claimer = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="offer_claims", verbose_name="Empfänger"
    )
    galaxy = models.PositiveSmallIntegerField("Galaxie")
    system = models.PositiveSmallIntegerField("System")
    position = models.PositiveSmallIntegerField("Position")
    quantity = models.PositiveBigIntegerField("Menge")
    created_at = models.DateTimeField("Angenommen", auto_now_add=True)
    sent_at = models.DateTimeField("Verschickt", null=True, blank=True)
    transfer = models.ForeignKey(
        "Transfer",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="claims",
        help_text="Gesetzt, wenn ein eingefügter Transport- oder Schiffsübergabebericht die Annahme als verschickt "
        "markiert hat.",
    )

    class Meta:
        verbose_name = "Annahme"
        verbose_name_plural = "Annahmen"
        ordering = ["created_at", "pk"]
        constraints = [models.CheckConstraint(condition=Q(quantity__gt=0), name="offerclaim_quantity_positive")]

    def __str__(self):
        return f"{self.quantity} {self.line.item} für {self.claimer} an {self.coords}"

    @property
    def coords(self):
        return f"{self.galaxy}:{self.system}:{self.position}"

    def can_delete(self, user) -> bool:
        """The claimer may withdraw an unsent claim; the provider and managers may remove any."""
        if not user.can_submit:
            return False
        if user.pk == self.line.offer.provider_id or user.can_manage_members:
            return True
        return user.pk == self.claimer_id and self.sent_at is None

    def can_mark_sent(self, user) -> bool:
        return user.can_submit and (user.pk == self.line.offer.provider_id or user.can_manage_members)


class Transfer(models.Model):
    """A transport or ship hand-over between two players, from a pasted transport or ship
    transfer report.

    Sender and receiver may both paste their report; the key fields keep one record.
    """

    sent_at = models.DateTimeField("Zeit", db_index=True)
    sender_name = models.CharField("Absender", max_length=100)
    receiver_name = models.CharField("Empfänger", max_length=100)
    sender = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="transfers_sent"
    )
    receiver = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="transfers_received"
    )
    start = models.CharField("Start", max_length=20)
    target = models.CharField("Ziel", max_length=20)
    status_text = models.CharField("Status", max_length=100, blank=True)
    paste = models.ForeignKey("ingest.Paste", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    matched_at = models.DateTimeField(
        null=True, blank=True, help_text="Wann der Transport mit offenen Bestellungen abgeglichen wurde."
    )

    class Meta:
        verbose_name = "Transfer"
        verbose_name_plural = "Transfers"
        ordering = ["-sent_at", "-pk"]
        constraints = [
            models.UniqueConstraint(
                fields=["sent_at", "sender_name", "receiver_name", "start", "target"], name="transfer_unique_report"
            )
        ]

    def __str__(self):
        return f"{self.sender_name} → {self.receiver_name} ({self.sent_at:%d.%m.%Y %H:%M})"


class TransferItem(models.Model):
    transfer = models.ForeignKey(Transfer, on_delete=models.CASCADE, related_name="items")
    resource = models.ForeignKey("techtree.Resource", on_delete=models.PROTECT, verbose_name="Ressource")
    delivered = models.PositiveBigIntegerField("Übergeben", default=0)
    expired = models.PositiveBigIntegerField("Verfallen", default=0)
    returned = models.PositiveBigIntegerField("Rückfracht", default=0)

    class Meta:
        verbose_name = "Transferposten"
        verbose_name_plural = "Transferposten"
        ordering = ["resource__order"]
        constraints = [models.UniqueConstraint(fields=["transfer", "resource"], name="transferitem_unique_resource")]

    def __str__(self):
        return f"{self.delivered} {self.resource}"


class TransferShip(models.Model):
    """Ships handed over with a ship transfer report ("Schiffsübergabebericht")."""

    transfer = models.ForeignKey(Transfer, on_delete=models.CASCADE, related_name="ships")
    ship = models.ForeignKey(
        "techtree.TechItem", on_delete=models.SET_NULL, null=True, blank=True, related_name="+", verbose_name="Schiff"
    )
    ship_name = models.CharField("Schiffstyp", max_length=150)
    count = models.PositiveIntegerField("Anzahl", default=0)
    crew = models.PositiveIntegerField("Besatzung", default=0)

    class Meta:
        verbose_name = "übergebenes Schiff"
        verbose_name_plural = "übergebene Schiffe"
        ordering = ["ship_name"]
        constraints = [models.UniqueConstraint(fields=["transfer", "ship_name"], name="transfership_unique_name")]

    def __str__(self):
        return f"{self.count} {self.ship_name}"


class ShipValue(models.Model):
    """How a ship type counts in the transfer ranking, set by admins on "Schiffe im Ranking".

    Without a row a ship counts with its build costs from the tech tree. The values change the
    ranking only, never the tech tree."""

    class Mode(models.TextChoices):
        STANDARD = "standard", "Standard (Techtree)"
        CUSTOM = "custom", "eigene Werte"
        EXCLUDED = "excluded", "zählt nicht"

    ship = models.OneToOneField(
        "techtree.TechItem",
        on_delete=models.CASCADE,
        related_name="ranking_value",
        limit_choices_to={"kind": "ship"},
        verbose_name="Schiff",
    )
    mode = models.CharField("Wertung", max_length=10, choices=Mode.choices, default=Mode.STANDARD)
    changed_at = models.DateTimeField("geändert", auto_now=True)
    changed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        verbose_name="geändert von",
    )

    class Meta:
        verbose_name = "Schiffswert im Ranking"
        verbose_name_plural = "Schiffswerte im Ranking"

    def __str__(self):
        return f"{self.ship}: {self.get_mode_display()}"


class ShipValueCost(models.Model):
    """A value per resource that replaces the ship's build cost of that resource in the ranking."""

    value = models.ForeignKey(ShipValue, on_delete=models.CASCADE, related_name="costs")
    resource = models.ForeignKey("techtree.Resource", on_delete=models.PROTECT, related_name="+")
    amount = models.PositiveBigIntegerField("Wert")

    class Meta:
        verbose_name = "Schiffswert je Ressource"
        verbose_name_plural = "Schiffswerte je Ressource"
        ordering = ["resource__order"]
        constraints = [models.UniqueConstraint(fields=["value", "resource"], name="shipvaluecost_unique")]

    def __str__(self):
        return f"{self.value.ship}: {self.amount} {self.resource}"
