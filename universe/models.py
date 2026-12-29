"""Universe data from galaxy views and rankings: systems, players, alliances, colonies, reservations.

Planets themselves are ``scans.Planet`` (one row per coordinate); this app adds who owns them.
"""

from django.conf import settings
from django.db import models
from django.urls import reverse
from django.utils import timezone

# Colour words of nebulae as the game names them ("Grüner Nebel"), mapped to CSS class suffixes.
NEBULA_COLORS = {
    "grün": "green",
    "gelb": "yellow",
    "blau": "blue",
    "rot": "red",
    "violett": "violet",
    "orange": "orange",
}

# What a nebula does, as the system view describes it ("Auswirkungen des Nebels", 2026-12-23). The
# effects at planet generation are in the geo scans already; the combat effects are planned.
NEBULA_EFFECTS = {
    "blue": "Entstehung: Bewohnbarkeit +100 %. Kampf (vorgesehen): Scannerwarnzeit −75 %, Schilde aus.",
    "green": "Entstehung: Eisdichte 0 bis +50 %, toxisch. Kampf (vorgesehen): Scannerwarnzeit −50 %, Schilde aus.",
    "yellow": "Entstehung: radioaktiv. Kampf (vorgesehen): Scannerwarnzeit −50 %, Schilde aus.",
    "red": "Kampf (vorgesehen): Scannerwarnzeit +100 %, Schilde aus.",
}


def nebula_of(feature: str) -> tuple[str, str] | None:
    """The nebula among a system's features: ("Grüner Nebel", "green"), or None.

    An unknown colour still counts as a nebula, with the colour "other"."""
    for part in (feature or "").split(","):
        part = part.strip()
        if part.lower().endswith(" nebel"):
            word = part.split()[0].lower()
            color = next((css for stem, css in NEBULA_COLORS.items() if word.startswith(stem)), "other")
            return part, color
    return None


class Alliance(models.Model):
    class Status(models.TextChoices):
        NEUTRAL = "", "neutral"
        ALLY = "ally", "Bündnis"
        NAP = "nap", "Nichtangriffspakt"
        WAR = "war", "Krieg"

    tag = models.CharField("Tag", max_length=20, unique=True)
    name = models.CharField("Name", max_length=100, blank=True)
    status = models.CharField("Diplomatie", max_length=10, choices=Status.choices, blank=True, default="")
    status_since = models.DateTimeField("Beziehung seit", null=True, blank=True)
    status_note = models.CharField("Notiz", max_length=200, blank=True)
    status_updated_at = models.DateTimeField(null=True, blank=True)
    member_count = models.PositiveIntegerField("Mitglieder", null=True, blank=True)
    points = models.PositiveIntegerField("Punkte", null=True, blank=True)
    avg_points = models.PositiveIntegerField("Ø Punkte", null=True, blank=True)
    rank = models.PositiveIntegerField("Rang", null=True, blank=True)
    rank_change = models.SmallIntegerField(
        "Platzveränderung", null=True, blank=True, help_text="Plätze seit der vorigen Rangliste, positiv = aufgestiegen"
    )
    ranking_updated_at = models.DateTimeField(null=True, blank=True)
    first_seen = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Allianz"
        verbose_name_plural = "Allianzen"
        ordering = ["tag"]

    def __str__(self):
        return f"[{self.tag}]"

    def get_absolute_url(self):
        return reverse("alliance_detail", args=[self.pk])

    def status_for(self, own_tag: str) -> str:
        """Diplomacy key for colours; 'own' for the alliance this installation belongs to."""
        if own_tag and self.tag.lower() == own_tag.lower():
            return "own"
        return self.status

    @classmethod
    def by_tag(cls, tag: str, name: str = ""):
        alliance = cls.objects.filter(tag__iexact=tag).first()
        if alliance is None:
            alliance = cls.objects.create(tag=tag[:20], name=name[:100])
        elif name and alliance.name != name:
            alliance.name = name[:100]
            alliance.save(update_fields=["name"])
        return alliance


class Player(models.Model):
    class Mark(models.TextChoices):
        ENEMY = "enemy", "Feind"
        FRIEND = "friend", "Freund"

    name = models.CharField("Name", max_length=50, unique=True)
    # Only the ranking of the game API names it; it keeps the history together when a player is renamed.
    game_id = models.PositiveIntegerField("Spieler-ID im Spiel", null=True, blank=True, unique=True)
    alliance = models.ForeignKey(
        Alliance, on_delete=models.SET_NULL, null=True, blank=True, related_name="players", verbose_name="Allianz"
    )
    alliance_rank = models.CharField("Allianzrang", max_length=10, blank=True)
    alliance_updated_at = models.DateTimeField(null=True, blank=True)
    points = models.PositiveIntegerField("Punkte", null=True, blank=True)
    points_building = models.PositiveIntegerField("Gebäudepunkte", null=True, blank=True)
    points_research = models.PositiveIntegerField("Forschungspunkte", null=True, blank=True)
    rank = models.PositiveIntegerField("Rang", null=True, blank=True)
    rank_change = models.SmallIntegerField(
        "Platzveränderung", null=True, blank=True, help_text="Plätze seit der vorigen Rangliste, positiv = aufgestiegen"
    )
    ranking_updated_at = models.DateTimeField(null=True, blank=True)
    last_seen_at = models.DateTimeField("Zuletzt in der Galaxie gesehen", null=True, blank=True)
    # Set by admins, HP and HC for this one player, apart from the diplomacy of the alliance.
    mark = models.CharField("Markierung", max_length=10, choices=Mark.choices, blank=True, default="")
    mark_note = models.CharField("Notiz", max_length=200, blank=True)
    marked_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    marked_at = models.DateTimeField(null=True, blank=True)
    first_seen = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Spieler"
        verbose_name_plural = "Spieler"
        ordering = ["name"]

    def __str__(self):
        return self.name

    def get_absolute_url(self):
        return reverse("player_detail", args=[self.pk])

    @classmethod
    def by_name(cls, name: str):
        player = cls.objects.filter(name__iexact=name).first()
        return player or cls.objects.create(name=name[:50])

    def set_alliance(self, alliance, rank, when) -> bool:
        """Apply alliance membership seen at ``when`` unless newer information exists."""
        if self.alliance_updated_at and self.alliance_updated_at > when:
            return False
        rank = rank if rank is not None else (self.alliance_rank if alliance == self.alliance else "")
        changed = self.alliance_id != (alliance.pk if alliance else None) or self.alliance_rank != rank
        self.alliance, self.alliance_rank, self.alliance_updated_at = alliance, rank, when
        return changed


class PlayerScore(models.Model):
    """Points of a player at the time a ranking was pasted (history)."""

    player = models.ForeignKey(Player, on_delete=models.CASCADE, related_name="scores")
    category = models.CharField(max_length=10)  # total / building / research / other
    recorded_at = models.DateTimeField()
    points = models.PositiveIntegerField(null=True)
    rank = models.PositiveIntegerField(null=True)
    rank_change = models.SmallIntegerField(null=True)  # places gained since the previous ranking
    # From a copy that did not hold the whole ranking: players missing from it say nothing.
    partial = models.BooleanField(default=False)

    class Meta:
        ordering = ["-recorded_at"]
        constraints = [models.UniqueConstraint(fields=["player", "category", "recorded_at"], name="playerscore_unique")]

    def __str__(self):
        return f"{self.player} {self.category} {self.recorded_at:%d.%m.%Y}"


class AllianceScore(models.Model):
    """Total points of an alliance at the time a ranking was pasted (history)."""

    alliance = models.ForeignKey(Alliance, on_delete=models.CASCADE, related_name="scores")
    recorded_at = models.DateTimeField()
    points = models.PositiveIntegerField(null=True)
    avg_points = models.PositiveIntegerField(null=True)
    member_count = models.PositiveIntegerField(null=True)
    rank = models.PositiveIntegerField(null=True)
    rank_change = models.SmallIntegerField(null=True)  # places gained since the previous ranking

    class Meta:
        ordering = ["-recorded_at"]
        constraints = [models.UniqueConstraint(fields=["alliance", "recorded_at"], name="alliancescore_unique")]

    def __str__(self):
        return f"[{self.alliance.tag}] {self.recorded_at:%d.%m.%Y}"


class Galaxy(models.Model):
    """A galaxy as listed by the game (only from the API so far)."""

    number = models.PositiveSmallIntegerField("Galaxie", unique=True)
    kind = models.CharField("Typ", max_length=20, blank=True, help_text="z. B. normal oder chaos")
    unlocked = models.BooleanField("Freigeschaltet", null=True, blank=True)
    system_count = models.PositiveSmallIntegerField("Systeme", null=True, blank=True)
    stargate_count = models.PositiveSmallIntegerField("Sternentore", null=True, blank=True)
    seen_at = models.DateTimeField("Stand", null=True, blank=True)

    class Meta:
        verbose_name = "Galaxie"
        verbose_name_plural = "Galaxien"
        ordering = ["number"]

    def __str__(self):
        return f"Galaxie {self.number}"


class SolarSystem(models.Model):
    galaxy = models.PositiveSmallIntegerField("Galaxie")
    system = models.PositiveSmallIntegerField("System")
    discovered = models.BooleanField("Entdeckt", default=False)
    kind = models.CharField("Art", max_length=20, blank=True)  # "" or "stargate"
    center = models.CharField("Zentralobjekt", max_length=50, blank=True)
    feature = models.CharField("Besonderheit", max_length=100, blank=True)
    position_count = models.PositiveSmallIntegerField("Positionen", null=True, blank=True)
    scanned_at = models.DateTimeField("Systemansicht vom", null=True, blank=True)
    scanned_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    mapped_at = models.DateTimeField("Galaxiekarte vom", null=True, blank=True)

    class Meta:
        verbose_name = "Sonnensystem"
        verbose_name_plural = "Sonnensysteme"
        ordering = ["galaxy", "system"]
        constraints = [models.UniqueConstraint(fields=["galaxy", "system"], name="solarsystem_unique_coords")]

    def __str__(self):
        return f"{self.galaxy}:{self.system}"

    def get_absolute_url(self):
        return reverse("system_detail", args=[self.galaxy, self.system])

    @property
    def nebula(self) -> tuple[str, str] | None:
        return nebula_of(self.feature)


class Occupation(models.Model):
    """Who held a planet when the system was last seen (owner empty = free)."""

    planet = models.OneToOneField("scans.Planet", on_delete=models.CASCADE, related_name="occupation")
    owner = models.ForeignKey(
        Player, on_delete=models.SET_NULL, null=True, blank=True, related_name="planets", verbose_name="Besitzer"
    )
    planet_name = models.CharField("Planetenname", max_length=100, blank=True)
    points = models.PositiveIntegerField("Punkte", null=True, blank=True)
    seen_at = models.DateTimeField("Gesehen")
    seen_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    paste = models.ForeignKey("ingest.Paste", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")

    class Meta:
        verbose_name = "Besiedlung"
        verbose_name_plural = "Besiedlungen"

    def __str__(self):
        return f"{self.planet}: {self.owner or 'frei'}"


class PlanetEvent(models.Model):
    class Kind(models.TextChoices):
        COLONIZED = "colonized", "besiedelt"
        CHANGED = "changed", "Besitzer gewechselt"
        ABANDONED = "abandoned", "verlassen"

    planet = models.ForeignKey("scans.Planet", on_delete=models.CASCADE, related_name="events")
    kind = models.CharField(max_length=10, choices=Kind.choices)
    seen_at = models.DateTimeField()
    old_owner = models.CharField(max_length=50, blank=True)
    new_owner = models.CharField(max_length=50, blank=True)
    paste = models.ForeignKey("ingest.Paste", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")

    class Meta:
        verbose_name = "Planetenänderung"
        verbose_name_plural = "Planetenänderungen"
        ordering = ["-seen_at", "-pk"]
        constraints = [models.UniqueConstraint(fields=["planet", "paste"], name="planetevent_unique_paste")]

    def __str__(self):
        return f"{self.planet} {self.get_kind_display()}"


class ReservationQuerySet(models.QuerySet):
    def active(self):
        return self.filter(released_at__isnull=True, expires_at__gt=timezone.now())


class Reservation(models.Model):
    """A member claims a free planet ("bitte nicht besiedeln")."""

    planet = models.ForeignKey("scans.Planet", on_delete=models.CASCADE, related_name="reservations")
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="reservations", verbose_name="Für"
    )
    note = models.CharField("Notiz", max_length=200, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+")
    expires_at = models.DateTimeField("Gültig bis")
    released_at = models.DateTimeField(null=True, blank=True)
    release_reason = models.CharField(max_length=100, blank=True)

    objects = ReservationQuerySet.as_manager()

    class Meta:
        verbose_name = "Reservierung"
        verbose_name_plural = "Reservierungen"
        ordering = ["expires_at"]

    def __str__(self):
        return f"{self.planet} für {self.user}"

    @property
    def is_active(self):
        return self.released_at is None and self.expires_at > timezone.now()
