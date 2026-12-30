from datetime import timedelta

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.urls import reverse
from django.utils import timezone

GEO_SURVEY = "Geosondierung"
OUTBOUND = "Hinflug"
SCANNING = "Sondiert"
UNLOADING = "Entlädt"
DELIVERY_MISSIONS = ("Transport", "Schiffsübergabe")


class FleetSnapshot(models.Model):
    """The ships on one planet of a member, from their newest fleet overview of that planet."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="fleet_snapshots")
    galaxy = models.PositiveSmallIntegerField("Galaxie")
    system = models.PositiveSmallIntegerField("System")
    position = models.PositiveSmallIntegerField("Position")
    planet_name = models.CharField("Planet", max_length=100, blank=True)
    observed_at = models.DateTimeField("Stand")
    paste = models.ForeignKey("ingest.Paste", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")

    class Meta:
        verbose_name = "Schiffsbestand"
        verbose_name_plural = "Schiffsbestände"
        ordering = ["user__username", "galaxy", "system", "position"]
        constraints = [
            models.UniqueConstraint(fields=["user", "galaxy", "system", "position"], name="fleetsnapshot_unique")
        ]

    def __str__(self):
        return f"{self.user}: {self.coords}"

    @property
    def coords(self):
        return f"{self.galaxy}:{self.system}:{self.position}"


class ShipStock(models.Model):
    snapshot = models.ForeignKey(FleetSnapshot, on_delete=models.CASCADE, related_name="ships")
    name = models.CharField("Schiff", max_length=150)
    item = models.ForeignKey("techtree.TechItem", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    status = models.CharField("Status", max_length=100, blank=True)
    count = models.PositiveIntegerField("Anzahl")
    crew = models.PositiveIntegerField("Besatzung", null=True, blank=True)

    class Meta:
        verbose_name = "Schiff"
        verbose_name_plural = "Schiffe"
        ordering = ["name"]

    def __str__(self):
        return f"{self.count} × {self.name}"


class FlightQuerySet(models.QuerySet):
    def active(self):
        return self.filter(arrival_at__gt=timezone.now())

    def surveys(self):
        """Geo surveys on their way to the target or scanning there."""
        return self.filter(mission=GEO_SURVEY, direction__in=[OUTBOUND, SCANNING])

    def deliveries(self):
        """Transports and ship transfers on their way to the target or unloading there."""
        return self.filter(mission__in=DELIVERY_MISSIONS, direction__in=[OUTBOUND, UNLOADING])


class Flight(models.Model):
    """An active flight of a member from their fleet overview, e.g. a scout on a geo survey."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="flights")
    mission = models.CharField("Auftrag", max_length=100)
    direction = models.CharField("Richtung", max_length=50, blank=True)
    origin = models.CharField("Start", max_length=20)
    galaxy = models.PositiveSmallIntegerField("Galaxie")
    system = models.PositiveSmallIntegerField("System")
    position = models.PositiveSmallIntegerField("Position")
    arrival_at = models.DateTimeField("Ankunft", db_index=True)
    ships = models.JSONField("Schiffe", default=list, blank=True)
    crew = models.PositiveIntegerField("Besatzung", null=True, blank=True)
    fuel = models.CharField("Treibstoffrest", max_length=100, blank=True)
    # [{"resource": "Energie", "amount": 5000}]; only the game API names it, None = unknown
    cargo = models.JSONField("Ladung", null=True, blank=True)
    scan_seconds = models.PositiveIntegerField("Sondierdauer (s)", null=True, blank=True)
    recall = models.CharField("Rückruf", max_length=200, blank=True)
    observed_at = models.DateTimeField("Stand")
    paste = models.ForeignKey("ingest.Paste", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")

    objects = FlightQuerySet.as_manager()

    class Meta:
        verbose_name = "Flugauftrag"
        verbose_name_plural = "Flugaufträge"
        ordering = ["arrival_at"]

    def __str__(self):
        return f"{self.mission} {self.origin} → {self.target}"

    @property
    def target(self):
        return f"{self.galaxy}:{self.system}:{self.position}"

    @property
    def result_at(self):
        """When a geo survey's result is there: the end of the scan (after the arrival when outbound)."""
        if self.mission != GEO_SURVEY:
            return None
        if self.direction == SCANNING:
            return self.arrival_at
        if self.direction == OUTBOUND and self.scan_seconds:
            return self.arrival_at + timedelta(seconds=self.scan_seconds)
        return None

    @property
    def hands_over_ships(self) -> bool:
        return self.mission == DELIVERY_MISSIONS[1]

    @property
    def ships_text(self):
        return ", ".join(f"{s.get('count')} × {s.get('name')}" for s in self.ships)


class ShipyardSnapshot(models.Model):
    """The newest copy of a member's shipyard page; replaces the build orders as a whole.

    Kept also without orders, so that re-processing an older page does not bring back orders
    that a newer page no longer shows.
    """

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="shipyard_snapshot")
    planet_name = models.CharField("Aktiver Planet", max_length=100, blank=True)
    running = models.PositiveIntegerField("Im Bau", null=True, blank=True)
    waiting = models.PositiveIntegerField("Wartend", null=True, blank=True)
    observed_at = models.DateTimeField("Stand")
    paste = models.ForeignKey("ingest.Paste", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")

    class Meta:
        verbose_name = "Werftstand"
        verbose_name_plural = "Werftstände"
        ordering = ["user__username"]

    def __str__(self):
        return f"{self.user}: {self.observed_at:%d.%m. %H:%M}"


class ShipOrderQuerySet(models.QuerySet):
    def open(self):
        """Orders with ships still waiting or in production (or without a known end)."""
        now = timezone.now()
        return self.filter(Q(waiting__gt=0) | Q(last_finish_at__gt=now) | Q(last_finish_at__isnull=True))


class ShipOrder(models.Model):
    """A build order in a member's shipyard."""

    snapshot = models.ForeignKey(ShipyardSnapshot, on_delete=models.CASCADE, related_name="orders")
    number = models.PositiveIntegerField("Auftrag")
    ship = models.CharField("Schiff", max_length=150)
    item = models.ForeignKey("techtree.TechItem", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    planet_name = models.CharField("Planet", max_length=100, blank=True)
    shipyard = models.CharField("Werft", max_length=100, blank=True)
    ordered = models.PositiveIntegerField("Bestellt", null=True, blank=True)
    done = models.PositiveIntegerField("Fertig", null=True, blank=True)
    in_progress = models.PositiveIntegerField("Im Bau", null=True, blank=True)
    waiting = models.PositiveIntegerField("Wartend", null=True, blank=True)
    next_finish_at = models.DateTimeField("Nächstes fertig", null=True, blank=True)
    last_finish_at = models.DateTimeField("Letztes im Bau fertig", null=True, blank=True, db_index=True)

    objects = ShipOrderQuerySet.as_manager()

    class Meta:
        verbose_name = "Bauauftrag"
        verbose_name_plural = "Bauaufträge"
        ordering = ["snapshot__user__username", "number"]

    def __str__(self):
        return f"#{self.number} {self.ordered or '?'} × {self.ship}"


class YardSnapshot(models.Model):
    """The shipyards of a member from their newest shipyard JSON; replaced as a whole.

    Separate from ``ShipyardSnapshot``: the text page has the orders, the JSON the slots, and a
    newer paste of one must not block the other.
    """

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="yard_snapshot")
    observed_at = models.DateTimeField("Stand")
    paste = models.ForeignKey("ingest.Paste", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")

    class Meta:
        verbose_name = "Werftplätze-Stand"
        verbose_name_plural = "Werftplätze-Stände"
        ordering = ["user__username"]

    def __str__(self):
        return f"{self.user}: {self.observed_at:%d.%m. %H:%M}"


class Yard(models.Model):
    """One shipyard on a member's planet with its build slots."""

    snapshot = models.ForeignKey(YardSnapshot, on_delete=models.CASCADE, related_name="yards")
    planet_game_id = models.PositiveIntegerField("Planet-ID im Spiel", null=True, blank=True)
    planet_name = models.CharField("Planet", max_length=100, blank=True)
    yard_type = models.CharField("Werft (Spiel-ID)", max_length=100)
    building = models.ForeignKey(
        "techtree.TechItem", on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    slots = models.PositiveIntegerField("Bauplätze", null=True, blank=True)
    occupied = models.PositiveIntegerField("Belegt", null=True, blank=True)
    available = models.PositiveIntegerField("Frei", null=True, blank=True)

    class Meta:
        verbose_name = "Werft"
        verbose_name_plural = "Werften"
        ordering = ["snapshot__user__username", "planet_name", "yard_type"]

    def __str__(self):
        return f"{self.planet_name}: {self.name}"

    @property
    def name(self):
        if self.building is not None:
            return self.building.name
        text = self.yard_type.replace("_", " ")
        return text[:1].upper() + text[1:]


class PlanetWatch(models.Model):
    """What the scanners of a member's planet report: warning time and fleets of other players.

    Kept also without fleets, so that re-processing an older response does not bring back fleets
    that a newer one no longer shows.
    """

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="planet_watches")
    galaxy = models.PositiveSmallIntegerField("Galaxie")
    system = models.PositiveSmallIntegerField("System")
    position = models.PositiveSmallIntegerField("Position")
    planet_name = models.CharField("Planet", max_length=100, blank=True)
    warning_minutes = models.PositiveIntegerField("Vorwarnzeit (min)", null=True, blank=True)
    scanners = models.PositiveIntegerField("Flottenscanner", null=True, blank=True)
    observed_at = models.DateTimeField("Stand")
    paste = models.ForeignKey("ingest.Paste", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")

    class Meta:
        verbose_name = "Planetenüberwachung"
        verbose_name_plural = "Planetenüberwachung"
        ordering = ["user__username", "galaxy", "system", "position"]
        constraints = [
            models.UniqueConstraint(fields=["user", "galaxy", "system", "position"], name="planetwatch_unique")
        ]

    def __str__(self):
        return f"{self.user}: {self.coords}"

    @property
    def coords(self):
        return f"{self.galaxy}:{self.system}:{self.position}"


# Diplomacy codes of the game API for a foreign fleet. Only "own" has been seen (2026-12-29); the
# others are those of ``/alliances/diplomacy``.
DIPLOMACY_LABELS = {"own": "eigene Allianz", "ally": "Bündnis", "nap": "Nichtangriffspakt", "war": "Krieg"}


class ForeignFleet(models.Model):
    """A fleet of another player at a member's planet, as the game shows it: without player and ships."""

    watch = models.ForeignKey(PlanetWatch, on_delete=models.CASCADE, related_name="fleets")
    origin = models.CharField("Herkunft", max_length=20, blank=True)
    origin_name = models.CharField("Planet", max_length=100, blank=True)
    mission = models.CharField("Auftrag", max_length=100, blank=True)
    diplomacy = models.CharField("Diplomatie", max_length=30, blank=True)
    incoming = models.BooleanField("Im Anflug", default=True)
    unloading = models.BooleanField("Entlädt", default=False)
    recalled = models.BooleanField("Zurückgerufen", default=False)
    arrival_at = models.DateTimeField("Ankunft", db_index=True)

    class Meta:
        verbose_name = "Fremde Flotte"
        verbose_name_plural = "Fremde Flotten"
        ordering = ["arrival_at", "pk"]

    def __str__(self):
        return f"{self.mission} {self.origin} → {self.watch.coords}"

    @property
    def diplomacy_label(self):
        return DIPLOMACY_LABELS.get(self.diplomacy, self.diplomacy or "unbekannt")

    @property
    def suspicious(self) -> bool:
        """Not from the own or an allied alliance."""
        return self.diplomacy not in ("own", "ally")


class AttackQuerySet(models.QuerySet):
    def open(self):
        """Attacks still to come and not called off."""
        return self.filter(closed_at__isnull=True, arrival_at__gt=timezone.now())


class Attack(models.Model):
    """An expected attack on a planet, entered by a member so that others can promise ships.

    A drill works the same but is marked as such everywhere, so nobody takes it for real."""

    galaxy = models.PositiveSmallIntegerField("Galaxie")
    system = models.PositiveSmallIntegerField("System")
    position = models.PositiveSmallIntegerField("Position")
    arrival_at = models.DateTimeField("Ankunft", db_index=True)
    attacker = models.CharField("Angreifer", max_length=100, blank=True)
    note = models.CharField("Notiz", max_length=500, blank=True)
    is_drill = models.BooleanField("Übung", default=False)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    created_at = models.DateTimeField("Eingetragen", auto_now_add=True)
    closed_at = models.DateTimeField("Beendet", null=True, blank=True)

    objects = AttackQuerySet.as_manager()

    class Meta:
        verbose_name = "Angriff"
        verbose_name_plural = "Angriffe"
        ordering = ["arrival_at", "pk"]

    def __str__(self):
        return f"{self.kind} {self.coords}"

    def get_absolute_url(self):
        return reverse("attack_detail", args=[self.pk])

    @property
    def kind(self):
        return "Übung" if self.is_drill else "Angriff"

    @property
    def coords(self):
        return f"{self.galaxy}:{self.system}:{self.position}"

    @property
    def target(self) -> tuple[int, int, int]:
        return self.galaxy, self.system, self.position

    @property
    def is_open(self) -> bool:
        return self.closed_at is None and self.arrival_at > timezone.now()


class Pledge(models.Model):
    """Ships a member promises to send against an attack, from one planet and of one type."""

    attack = models.ForeignKey(Attack, on_delete=models.CASCADE, related_name="pledges")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    origin = models.CharField("Von", max_length=20)
    ship = models.CharField("Schiff", max_length=150)
    item = models.ForeignKey("techtree.TechItem", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    count = models.PositiveIntegerField("Anzahl")
    updated_at = models.DateTimeField("Stand", auto_now=True)

    class Meta:
        verbose_name = "Schiffszusage"
        verbose_name_plural = "Schiffszusagen"
        ordering = ["user__username", "origin", "ship"]
        constraints = [models.UniqueConstraint(fields=["attack", "user", "origin", "ship"], name="pledge_unique")]

    def __str__(self):
        return f"{self.user}: {self.count} × {self.ship}"


class StrikeQuerySet(models.QuerySet):
    def open(self):
        """Not called off, and with a wave still to come or none yet."""
        coming = models.Exists(Wave.objects.filter(strike=models.OuterRef("pk"), arrival_at__gt=timezone.now()))
        planned = models.Exists(Wave.objects.filter(strike=models.OuterRef("pk")))
        return self.filter(coming | ~planned, closed_at__isnull=True)


class Strike(models.Model):
    """An attack of the alliance on a foreign planet, planned together in one or more waves.

    iudb only plans: everyone sends their ships in the game themselves. ``Attack`` is the other
    direction, an attack on a planet of the alliance."""

    galaxy = models.PositiveSmallIntegerField("Galaxie")
    system = models.PositiveSmallIntegerField("System")
    position = models.PositiveSmallIntegerField("Position")
    note = models.CharField("Notiz", max_length=500, blank=True)
    window_minutes = models.PositiveSmallIntegerField(
        "Zeitfenster (Minuten)",
        default=15,
        help_text="So weit dürfen die Ankünfte einer Welle auseinanderliegen. In IceWars kämpften Flotten "
        "gemeinsam, die innerhalb von 15 Minuten ankamen; in IceUniverse ist das noch nicht geprüft.",
    )
    is_drill = models.BooleanField("Übung", default=False)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    created_at = models.DateTimeField("Erstellt", auto_now_add=True)
    closed_at = models.DateTimeField("Beendet", null=True, blank=True)

    objects = StrikeQuerySet.as_manager()

    class Meta:
        verbose_name = "Angriffsplan"
        verbose_name_plural = "Angriffspläne"
        ordering = ["-created_at", "-pk"]

    def __str__(self):
        return f"{self.kind} {self.coords}"

    def get_absolute_url(self):
        return reverse("strike_detail", args=[self.pk])

    @property
    def kind(self):
        return "Übungsangriff" if self.is_drill else "Angriffsplan"

    @property
    def coords(self):
        return f"{self.galaxy}:{self.system}:{self.position}"

    @property
    def target(self) -> tuple[int, int, int]:
        return self.galaxy, self.system, self.position

    @property
    def window(self) -> timedelta:
        return timedelta(minutes=self.window_minutes)


class Wave(models.Model):
    """Ships that arrive together: at ``arrival_at`` or up to the plan's window before it.

    Has the same attributes as ``Attack`` where ``fleet.defense`` needs them."""

    strike = models.ForeignKey(Strike, on_delete=models.CASCADE, related_name="waves")
    name = models.CharField("Name", max_length=60, help_text="z. B. Kriegsschiffe, Bomber, Transporter")
    arrival_at = models.DateTimeField("Ankunft", db_index=True)

    class Meta:
        verbose_name = "Welle"
        verbose_name_plural = "Wellen"
        ordering = ["arrival_at", "pk"]

    def __str__(self):
        return f"{self.strike}: {self.name}"

    @property
    def target(self) -> tuple[int, int, int]:
        return self.strike.target

    @property
    def earliest_at(self):
        return self.arrival_at - self.strike.window

    @property
    def is_open(self) -> bool:
        return self.strike.closed_at is None and self.arrival_at > timezone.now()


class WavePledge(models.Model):
    """Ships a member promises for a wave, from one planet and of one type."""

    wave = models.ForeignKey(Wave, on_delete=models.CASCADE, related_name="pledges")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    origin = models.CharField("Von", max_length=20)
    ship = models.CharField("Schiff", max_length=150)
    item = models.ForeignKey("techtree.TechItem", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    count = models.PositiveIntegerField("Anzahl")
    updated_at = models.DateTimeField("Stand", auto_now=True)

    class Meta:
        verbose_name = "Schiffszusage für einen Angriff"
        verbose_name_plural = "Schiffszusagen für Angriffe"
        ordering = ["user__username", "origin", "ship"]
        constraints = [models.UniqueConstraint(fields=["wave", "user", "origin", "ship"], name="wavepledge_unique")]

    def __str__(self):
        return f"{self.user}: {self.count} × {self.ship}"


def surveys_by_coords(coords) -> dict[tuple[int, int, int], list[Flight]]:
    """Active geo surveys to the given (galaxy, system, position) targets."""
    wanted = set(coords)
    if not wanted:
        return {}
    galaxies = {c[0] for c in wanted}
    systems = {c[1] for c in wanted}
    found: dict[tuple[int, int, int], list[Flight]] = {}
    flights = Flight.objects.active().surveys().filter(galaxy__in=galaxies, system__in=systems).select_related("user")
    for flight in flights:
        key = (flight.galaxy, flight.system, flight.position)
        if key in wanted:
            found.setdefault(key, []).append(flight)
    return found
