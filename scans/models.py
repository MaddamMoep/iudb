from django.conf import settings
from django.db import models
from django.db.models import F, Q
from django.urls import reverse
from django.utils import timezone


class Planet(models.Model):
    galaxy = models.PositiveSmallIntegerField("Galaxie")
    system = models.PositiveSmallIntegerField("System")
    position = models.PositiveSmallIntegerField("Position")
    planet_type = models.CharField("Planetentyp", max_length=50, blank=True)
    object_type = models.CharField("Objekttyp", max_length=50, blank=True)
    latest_geoscan = models.ForeignKey("GeoScan", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Planet"
        verbose_name_plural = "Planeten"
        ordering = ["galaxy", "system", "position"]
        constraints = [models.UniqueConstraint(fields=["galaxy", "system", "position"], name="planet_unique_coords")]

    def __str__(self):
        return self.coords

    def get_absolute_url(self):
        return reverse("planet_detail", args=[self.galaxy, self.system, self.position])

    @property
    def coords(self):
        return f"{self.galaxy}:{self.system}:{self.position}"

    def refresh_latest(self):
        self.latest_geoscan = self.geoscans.order_by("-reported_at", "-pk").first()
        if self.latest_geoscan and self.latest_geoscan.planet_type:
            self.planet_type = self.latest_geoscan.planet_type
        self.save(update_fields=["latest_geoscan", "planet_type", "updated_at"])


class GeoScanQuerySet(models.QuerySet):
    def surveyed(self):
        """Real surveys only, without the known values of homeworlds (``homeworld_default``)."""
        return self.filter(homeworld_default=False)


class GeoScan(models.Model):
    planet = models.ForeignKey(Planet, on_delete=models.CASCADE, related_name="geoscans")
    reported_at = models.DateTimeField("Berichtszeit", db_index=True)
    reported_at_estimated = models.BooleanField(
        "Zeit geschätzt", default=False, help_text="Kein Datum im Bericht gefunden, Einfügezeit verwendet."
    )
    submitted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="geoscans"
    )
    paste = models.ForeignKey("ingest.Paste", on_delete=models.CASCADE, related_name="geoscans")

    planet_type = models.CharField("Planetentyp", max_length=50, blank=True)
    object_type = models.CharField("Objekttyp", max_length=50, blank=True)
    life_conditions = models.FloatField("Lebensbedingungen (%)", null=True, blank=True, db_index=True)
    ice_amount = models.BigIntegerField("Eisvorkommen", null=True, blank=True)
    iron_density = models.FloatField("Eisendichte (%)", null=True, blank=True)
    chem_density = models.FloatField("Chemiedichte (%)", null=True, blank=True)
    ice_density = models.FloatField("Eisdichte (%)", null=True, blank=True)
    gravity = models.FloatField("Gravitation", null=True, blank=True)
    has_moon = models.BooleanField("Mond", null=True, blank=True)
    specials = models.CharField("Besonderheiten", max_length=500, blank=True)
    extra = models.JSONField("Weitere Felder", default=dict, blank=True)
    homeworld_default = models.BooleanField(
        "Heimatplanet-Werte",
        default=False,
        help_text="Kein Scan: die festen Werte eines Heimatplaneten, weil der letzte Scan älter ist.",
    )

    objects = GeoScanQuerySet.as_manager()

    class Meta:
        verbose_name = "Geoscan"
        verbose_name_plural = "Geoscans"
        ordering = ["-reported_at"]
        constraints = [models.UniqueConstraint(fields=["planet", "reported_at"], name="geoscan_unique_planet_time")]

    def __str__(self):
        return f"Geoscan {self.planet.coords} vom {self.reported_at:%d.%m.%Y %H:%M}"


class FilterPreset(models.Model):
    """A member's saved filter for the scan list, stored as a normalized query string."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="scan_presets")
    name = models.CharField("Name", max_length=50)
    query = models.CharField("Filter", max_length=1500, blank=True)
    is_default = models.BooleanField(
        "Standard", default=False, help_text="Wird geladen, wenn die Scanliste ohne Filter geöffnet wird."
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Filtervorlage"
        verbose_name_plural = "Filtervorlagen"
        ordering = ["name"]
        constraints = [models.UniqueConstraint(fields=["user", "name"], name="filterpreset_unique_name")]

    def __str__(self):
        return f"{self.name} ({self.user})"


class ScanClaimQuerySet(models.QuerySet):
    def active(self):
        """Not released, not expired, and no geo scan of the planet reported since the claim."""
        return self.filter(released_at__isnull=True, expires_at__gt=timezone.now()).filter(
            Q(planet__latest_geoscan__isnull=True) | Q(planet__latest_geoscan__reported_at__lt=F("created_at"))
        )


class ScanClaim(models.Model):
    """A member takes a planet for a geo survey ("Scan übernehmen"), so others survey other planets.

    Not a reservation (``universe.Reservation``, "bitte nicht besiedeln"): any planet can be
    claimed, also an occupied one. A claim ends when it is released, when it expires, or as soon as
    a geo scan of the planet arrives."""

    planet = models.ForeignKey(Planet, on_delete=models.CASCADE, related_name="scan_claims")
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="scan_claims", verbose_name="Mitglied"
    )
    created_at = models.DateTimeField("übernommen", default=timezone.now)
    expires_at = models.DateTimeField("bis")
    released_at = models.DateTimeField("freigegeben", null=True, blank=True)

    objects = ScanClaimQuerySet.as_manager()

    class Meta:
        verbose_name = "Übernahme für Sondierung"
        verbose_name_plural = "Übernahmen für Sondierung"
        ordering = ["expires_at"]

    def __str__(self):
        return f"{self.planet} für {self.user}"
