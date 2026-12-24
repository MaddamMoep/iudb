"""Resources and production per member and planet from the sidebar of pasted game pages, and the
alliance treasury."""

from datetime import datetime
from decimal import Decimal

from django.conf import settings
from django.db import models

# Storage counts as nearly full from this share on.
NEARLY_FULL = 0.9


# Resources whose amount belongs to the player, not the planet (the same on every planet): it
# counts once per member, from the newest snapshot. Their rate per hour is the planet's own.
PLAYER_WIDE = {"credits"}
# what the game API adds to the credits of a planet
CREDIT_DETAILS = ("tax_percent", "gross_per_hour", "welfare_per_hour", "player_per_hour")


def player_amounts(statuses, key: str) -> list:
    """The amount of ``key`` once per member, from their newest snapshot among ``statuses``."""
    newest = {}
    for status in statuses:
        amount = status.resources.get(key, {}).get("amount")
        if amount is not None and (status.user_id not in newest or status.seen_at > newest[status.user_id][0]):
            newest[status.user_id] = (status.seen_at, amount)
    return [amount for _, amount in newest.values()]


class PlanetStatus(models.Model):
    """Snapshot of one planet's status block at the time of a paste.

    ``resources`` maps a resource key (see ``techtree.Resource``) to
    ``{"name", "amount", "per_hour", "storage", "unlimited", "bunker"}``. The credits' amount is
    the player's balance (the same on every planet), their ``per_hour`` the planet's own net;
    from the game API they also carry ``tax_percent``, ``gross_per_hour``, ``welfare_per_hour``
    and ``player_per_hour`` (all planets). ``geology`` holds what
    the game API tells about the planet itself, keyed like the ``GeoScan`` fields:
    ``{"iron_density": {"initial", "current"}, …, "gravity", "has_moon"}``; empty for text pages.
    """

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="planet_statuses", verbose_name="Mitglied"
    )
    galaxy = models.PositiveSmallIntegerField("Galaxie")
    system = models.PositiveSmallIntegerField("System")
    position = models.PositiveSmallIntegerField("Position")
    planet_name = models.CharField("Planet", max_length=100, blank=True)
    resources = models.JSONField("Rohstoffe", default=dict)
    satisfaction = models.FloatField("Zufriedenheit (%)", null=True, blank=True)
    fp_per_hour = models.FloatField(
        "Forschungspunkte pro Stunde", null=True, blank=True, help_text="Wert des Spielers aus der Seitenleiste"
    )
    fp_planet_per_hour = models.FloatField(
        "Forschungspunkte des Planeten pro Stunde",
        null=True,
        blank=True,
        help_text="Wert des Planeten aus der Spiel-API",
    )
    population_free = models.PositiveIntegerField("Freie Bevölkerung", null=True, blank=True)
    geology = models.JSONField(
        "Planetenwerte",
        default=dict,
        blank=True,
        help_text="Dichten und Lebensbedingungen (Start- und aktueller Wert), Gravitation und Mond aus der Spiel-API",
    )
    seen_at = models.DateTimeField("Stand", db_index=True)
    is_latest = models.BooleanField(default=False, db_index=True)
    paste = models.OneToOneField("ingest.Paste", on_delete=models.CASCADE, related_name="+")

    class Meta:
        verbose_name = "Planetenstatus"
        verbose_name_plural = "Planetenstatus"
        ordering = ["galaxy", "system", "position", "-seen_at"]
        indexes = [models.Index(fields=["galaxy", "system", "position"])]

    def __str__(self):
        return f"{self.coords} ({self.user}, {self.seen_at:%d.%m.%Y %H:%M})"

    @property
    def coords(self):
        return f"{self.galaxy}:{self.system}:{self.position}"

    @property
    def geology_rows(self) -> list[tuple[str, float | None, float | None]]:
        """(label, start value, current value) of the densities and life conditions, in %."""
        labels = {
            "iron_density": "Eisendichte",
            "chem_density": "Chemiedichte",
            "ice_density": "Eisdichte",
            "life_conditions": "Lebensbedingungen",
        }
        rows = []
        for key, label in labels.items():
            values = self.geology.get(key)
            if isinstance(values, dict):
                rows.append((label, values.get("initial"), values.get("current")))
        return rows

    @classmethod
    def mark_latest(cls, galaxy, system, position):
        """Flag the newest snapshot of a planet, so lists need no subquery."""
        snapshots = cls.objects.filter(galaxy=galaxy, system=system, position=position)
        newest = snapshots.order_by("-seen_at", "-pk").first()
        snapshots.exclude(pk=getattr(newest, "pk", None)).filter(is_latest=True).update(is_latest=False)
        if newest is not None and not newest.is_latest:
            cls.objects.filter(pk=newest.pk).update(is_latest=True)

    @classmethod
    def research_rate(cls, user, latest=None) -> float | None:
        """Research points per hour of a member, None when no rate is known.

        The sidebar of a text page shows the player's rate (the same on every planet); the game
        API gives the rate of the active planet only (0 on a planet without research). When the
        newest snapshot of every planet has the planet's rate, their sum is the player's rate.
        The newer of the two counts. ``latest``: the member's newest snapshots, if already loaded."""
        player = (
            cls.objects.filter(user=user, fp_per_hour__isnull=False)
            .order_by("-seen_at", "-pk")
            .values_list("seen_at", "fp_per_hour")
            .first()
        )
        if latest is None:
            latest = list(cls.objects.filter(user=user, is_latest=True))
        if latest and all(status.fp_planet_per_hour is not None for status in latest):
            summed = (min(s.seen_at for s in latest), sum(s.fp_planet_per_hour for s in latest))
            if player is None or summed[0] > player[0]:
                return summed[1]
        return player[1] if player else None


# Credits in the treasury have up to six decimals.
MONEY = {"max_digits": 24, "decimal_places": 6}


class TreasurySnapshot(models.Model):
    """The alliance treasury page at the time of a paste: balance, tax settings and the
    submitter's own tax statement ("Meine Steuerabrechnung")."""

    paste = models.OneToOneField("ingest.Paste", on_delete=models.CASCADE, related_name="+")
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        related_name="treasury_snapshots",
        verbose_name="Eingefügt von",
    )
    seen_at = models.DateTimeField("Stand", db_index=True)
    balance = models.DecimalField("Kassenstand", null=True, blank=True, **MONEY)
    tax_model = models.CharField("Steuermodell", max_length=100, blank=True)
    tax_rate = models.FloatField("Steuersatz (%)", null=True, blank=True)
    tax_interval = models.CharField("Intervall", max_length=50, blank=True)
    period_start = models.DateTimeField("Beginn der Steuerperiode", null=True, blank=True)
    next_settlement = models.DateTimeField("Nächste Abrechnung", null=True, blank=True)
    income = models.DecimalField("Bisher erfasstes Einkommen", null=True, blank=True, **MONEY)
    extra = models.JSONField("Weitere Angaben", default=dict, blank=True)

    class Meta:
        verbose_name = "Kassenstand"
        verbose_name_plural = "Kassenstände"
        ordering = ["-seen_at", "-pk"]

    def __str__(self):
        return f"Allianzkasse {self.seen_at:%d.%m.%Y %H:%M}"

    @property
    def expected_tax(self) -> Decimal | None:
        """Tax on the income recorded so far, if the model is an income tax."""
        if self.income is None or self.tax_rate is None or "einkommen" not in self.tax_model.lower():
            return None
        return self.income * Decimal(str(self.tax_rate)) / 100

    @property
    def last_settlement(self) -> dict | None:
        """Newest entry of "Meine Steuerhistorie", with ``at`` as datetime and amounts as Decimal."""
        history = self.extra.get("tax_history") or []
        # Pastes parsed before parser version 2 kept the history as plain lines.
        if not history or not isinstance(history[0], dict):
            return None
        entry = history[0]
        return {
            **entry,
            "at": datetime.fromisoformat(entry["at"]) if entry.get("at") else None,
            "amount": Decimal(entry["amount"]) if entry.get("amount") else None,
            "due": Decimal(entry["due"]) if entry.get("due") else None,
        }


def payee_name(member_name: str) -> str:
    """The member a treasury booking belongs to.

    A payout shows who paid it out and who got it: "SpielerB → SpielerA" belongs to SpielerA. Deposits and
    the alliance tax show only the member."""
    return member_name.rsplit("→", 1)[-1].strip()


def member_totals(bookings) -> list[dict]:
    """Deposits, withdrawals, total, count and last booking per member (``payee_name``), highest total first.

    Summed in Python because the payee is only part of ``member_name``. Deposits or withdrawals are
    None if the member has none."""
    rows: dict[str, dict] = {}
    for member_name, amount, booked_at in bookings.order_by().values_list("member_name", "amount", "booked_at"):
        name = payee_name(member_name)
        row = rows.setdefault(
            name,
            {"member_name": name, "deposits": None, "withdrawals": None, "total": 0, "count": 0, "last": booked_at},
        )
        if amount:
            side = "deposits" if amount > 0 else "withdrawals"
            row[side] = (row[side] or 0) + amount
        row["total"] += amount
        row["count"] += 1
        row["last"] = max(row["last"], booked_at)
    return sorted(rows.values(), key=lambda row: (-row["total"], row["member_name"]))


class TreasuryTransaction(models.Model):
    """One entry of the treasury's transaction history. Stored once, however often it is pasted.

    ``member_name`` is kept as the game shows it (with "A → B" for payouts, which also keeps the
    key stable); ``member`` is the member the booking belongs to (``payee_name``).
    """

    key = models.CharField(max_length=40, unique=True, editable=False)
    kind = models.CharField("Art", max_length=50)
    member_name = models.CharField("Mitglied (Spielname)", max_length=100, blank=True)
    member = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="treasury_transactions",
        verbose_name="Mitglied",
    )
    booked_at = models.DateTimeField("Zeitpunkt", db_index=True)
    amount = models.DecimalField("Betrag", **MONEY)
    balance = models.DecimalField("Stand danach", null=True, blank=True, **MONEY)
    paste = models.ForeignKey("ingest.Paste", on_delete=models.SET_NULL, null=True, related_name="+")

    class Meta:
        verbose_name = "Kassenbuchung"
        verbose_name_plural = "Kassenbuchungen"
        # Entries of the same minute keep the game's order: they are stored oldest first.
        ordering = ["-booked_at", "-pk"]

    def __str__(self):
        return f"{self.kind} {self.member_name} {self.amount} ({self.booked_at:%d.%m.%Y %H:%M})"
