from django.conf import settings
from django.db import models
from django.utils import timezone

GEO_SURVEY = "Geosondierung"
OUTBOUND = "Hinflug"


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
        """Geo surveys on their way to the target."""
        return self.filter(mission=GEO_SURVEY, direction=OUTBOUND)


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
    def ships_text(self):
        return ", ".join(f"{s.get('count')} × {s.get('name')}" for s in self.ships)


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
