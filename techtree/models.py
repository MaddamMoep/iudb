from django.conf import settings
from django.db import models
from django.urls import reverse
from django.utils.text import slugify


def make_slug(name: str) -> str:
    return slugify(name.replace("ß", "ss").replace("ä", "ae").replace("ö", "oe").replace("ü", "ue"))[:120] or "x"


class Resource(models.Model):
    """Resource type. Created automatically while parsing because the alpha may add new ones."""

    key = models.SlugField(max_length=50, unique=True)
    name = models.CharField(max_length=50)
    order = models.PositiveSmallIntegerField(default=100)

    class Meta:
        verbose_name = "Ressource"
        verbose_name_plural = "Ressourcen"
        ordering = ["order", "name"]

    def __str__(self):
        return self.name

    # Known names and spellings -> canonical key and sort order
    ALIASES = {
        "eisen": ("eisen", "Eisen", 10),
        "stahl": ("stahl", "Stahl", 20),
        "vv4a": ("vv4a", "VV4A", 30),
        "chemie": ("chemie", "Chemie", 40),
        "chem. elemente": ("chemie", "Chemie", 40),
        "chemische elemente": ("chemie", "Chemie", 40),
        "eis": ("eis", "Eis", 50),
        "wasser": ("wasser", "Wasser", 60),
        "energie": ("energie", "Energie", 70),
        "credits": ("credits", "Credits", 80),
        "bevölkerung": ("bevoelkerung", "Bevölkerung", 90),
        "arbeitskräfte": ("bevoelkerung", "Bevölkerung", 90),
        "einwohner": ("bevoelkerung", "Bevölkerung", 90),
    }

    @classmethod
    def key_for(cls, raw_name: str) -> str:
        """Canonical key of a resource name without touching the database: "Chem. Elemente" -> "chemie"."""
        normalized = raw_name.strip().lower()
        return cls.ALIASES[normalized][0] if normalized in cls.ALIASES else make_slug(raw_name)[:50]

    @classmethod
    def for_name(cls, raw_name: str) -> "Resource":
        normalized = raw_name.strip().lower()
        key, name, order = cls.ALIASES.get(normalized, (make_slug(raw_name)[:50], raw_name.strip()[:50], 100))
        obj, _ = cls.objects.get_or_create(key=key, defaults={"name": name, "order": order})
        return obj


class TechItem(models.Model):
    class Kind(models.TextChoices):
        RESEARCH = "research", "Forschung"
        BUILDING = "building", "Gebäude"
        SHIP = "ship", "Schiff"
        DEFENSE = "defense", "Verteidigung"
        OTHER = "other", "Sonstiges"

    name = models.CharField(max_length=150)
    slug = models.SlugField(max_length=120, unique=True)
    game_id = models.CharField(
        "Spiel-ID",
        max_length=120,
        blank=True,
        db_index=True,
        help_text="Interner Schlüssel des Spiels aus einem API-Import, z. B. kolonie_felsige_planeten.",
    )
    kind = models.CharField("Art", max_length=10, choices=Kind.choices, default=Kind.RESEARCH, db_index=True)
    category = models.CharField("Kategorie", max_length=100, blank=True, db_index=True)
    description = models.TextField("Beschreibung", blank=True)
    fp = models.PositiveIntegerField("Forschungspunkte", null=True, blank=True)
    duration = models.CharField("Dauer", max_length=100, blank=True)
    effects = models.JSONField("Wirkung", default=list, blank=True)
    attributes = models.JSONField(
        "Weitere Angaben", default=dict, blank=True, help_text="z. B. evo, max_level, points, workers, levels"
    )
    is_placeholder = models.BooleanField(
        "Platzhalter",
        default=False,
        help_text="Nur als Voraussetzung bekannt, eigene Seite noch nicht eingefügt.",
    )
    can_scan = models.BooleanField(
        "Kann sondieren", null=True, blank=True, help_text="Schiff kann Geosondierungen fliegen (laut Flotten-API)."
    )
    can_scan_seen_at = models.DateTimeField("Sondierfähigkeit gesehen", null=True, blank=True)
    source_paste = models.ForeignKey("ingest.Paste", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    first_seen = models.DateTimeField(auto_now_add=True)
    last_confirmed = models.DateTimeField(
        "Angaben vom", null=True, blank=True, help_text="Zeitpunkt des neuesten Textes mit Angaben zu diesem Eintrag."
    )
    details_at = models.DateTimeField(
        "Kosten und Voraussetzungen vom",
        null=True,
        blank=True,
        help_text="Neuester Text mit neutralen Kosten oder Voraussetzungen (nicht: Gebäudeliste als Text).",
    )

    class Meta:
        verbose_name = "Techtree-Eintrag"
        verbose_name_plural = "Techtree"
        ordering = ["kind", "name"]

    def __str__(self):
        return self.name

    def get_absolute_url(self):
        return reverse("tech_detail", args=[self.slug])

    @staticmethod
    def slug_candidates(name: str, kind: str | None = None) -> list[str]:
        """Slugs an item may have. The game uses some names for a research and a building
        ("Biosphären"); the second one gets the kind as suffix."""
        base = make_slug(name)
        return [base, f"{base[:110]}-{kind}"] if kind else [base]

    @classmethod
    def free_slug(cls, name: str, kind: str | None = None) -> str:
        candidates = cls.slug_candidates(name, kind)
        for slug in candidates:
            if not cls.objects.filter(slug=slug).exists():
                return slug
        number = 2
        while cls.objects.filter(slug=f"{candidates[-1][:110]}-{number}").exists():
            number += 1
        return f"{candidates[-1][:110]}-{number}"

    @classmethod
    def find(cls, name: str, kind: str | None = None, game_id: str = "") -> "TechItem | None":
        """Existing item by game id (if given), otherwise by name.

        An item of another kind only matches if it is a placeholder without game id: its kind
        was a guess (e.g. an unlock without group). A matching name of the same kind wins over a
        differing game id: the game uses aliases ("beste_pornoseiten" in the research list,
        "wo_finde_ich_die_besten_pornoseiten" in the unlocks of a building).
        """
        if game_id:
            by_id = cls.objects.filter(game_id=game_id)
            if kind:
                by_id = by_id.filter(kind=kind)
            item = by_id.order_by("pk").first()
            if item is not None:
                return item
        for slug in cls.slug_candidates(name, kind):
            item = cls.objects.filter(slug=slug).first()
            if item is None:
                continue
            if kind and item.kind != kind and (not item.is_placeholder or item.game_id):
                continue
            return item
        return None

    @classmethod
    def find_ship(cls, name: str, game_id: str = "") -> tuple[str, "TechItem | None"]:
        """(display name, ship item) for a ship named on a page or by the game API.

        The API names ships by game id only. Its German name comes from the ship item, or, while
        that is only a placeholder named after the id ("gorgol 9"), from the prototype research
        with the same game id ("Gorgol 9 (Hyperraumtransporter Klasse 1)"). The ship item is then
        looked up by that name, as for a text page, so text and API give the same result."""
        if not game_id:
            return name, cls.find(name, cls.Kind.SHIP)
        item = cls.find(name, cls.Kind.SHIP, game_id)
        if item is not None and not item.is_placeholder:
            return item.name, item
        named = cls.objects.filter(game_id=game_id, is_placeholder=False).order_by("pk").first()
        if named is None:
            return (item.name if item is not None else name), item
        return named.name, cls.find(named.name, cls.Kind.SHIP)

    @classmethod
    def get_or_placeholder(cls, name: str, kind: str | None = None, game_id: str = "") -> "TechItem":
        item = cls.find(name, kind, game_id)
        if item is None:
            return cls.objects.create(
                name=name[:150],
                slug=cls.free_slug(name, kind),
                kind=kind or cls.Kind.RESEARCH,
                game_id=game_id,
                is_placeholder=True,
            )
        changed = []
        if item.is_placeholder and kind and item.kind != kind:
            item.kind = kind  # e.g. first seen as an unlock without kind, now known as a building
            changed.append("kind")
        if game_id and not item.game_id:
            item.game_id = game_id
            changed.append("game_id")
        if changed:
            item.save(update_fields=changed)
        return item


class Cost(models.Model):
    item = models.ForeignKey(TechItem, on_delete=models.CASCADE, related_name="costs")
    resource = models.ForeignKey(Resource, on_delete=models.PROTECT, related_name="+")
    amount = models.BigIntegerField()

    class Meta:
        constraints = [models.UniqueConstraint(fields=["item", "resource"], name="cost_unique")]
        ordering = ["resource__order"]

    def __str__(self):
        return f"{self.item}: {self.amount} {self.resource}"


class Requirement(models.Model):
    """``item`` requires ``requires`` (or one of its ``alternatives``). ``origin`` is the page
    that stated it: when that page is pasted again, exactly its statements are replaced."""

    item = models.ForeignKey(TechItem, on_delete=models.CASCADE, related_name="requirements")
    requires = models.ForeignKey(TechItem, on_delete=models.CASCADE, related_name="unlocks")
    min_level = models.PositiveSmallIntegerField(null=True, blank=True)
    origin = models.ForeignKey(TechItem, on_delete=models.CASCADE, related_name="+")
    # items that fulfil the requirement instead of ``requires`` (game API "gebaeude_alternativen")
    alternatives = models.ManyToManyField(TechItem, blank=True, related_name="+", verbose_name="oder stattdessen")

    class Meta:
        constraints = [models.UniqueConstraint(fields=["item", "requires", "origin"], name="requirement_unique")]

    def __str__(self):
        return f"{self.item} braucht {self.requires}"


class TechItemRevision(models.Model):
    """What a pasted text changed on an item (e.g. after a game patch)."""

    item = models.ForeignKey(TechItem, on_delete=models.CASCADE, related_name="revisions")
    paste = models.ForeignKey("ingest.Paste", on_delete=models.CASCADE, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    changes = models.JSONField(default=dict)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.item} ({self.created_at:%d.%m.%Y})"


class MemberPlanet(models.Model):
    """An own planet of a member as the game API names it, with its build queue and buildings.

    The construction status (all planets at once) gives id, name, coordinates and the queue; the
    buildings of one planet come from its own response, which names the planet by id only."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="game_planets", verbose_name="Mitglied"
    )
    game_id = models.PositiveIntegerField("Planet-ID im Spiel")
    name = models.CharField("Planet", max_length=100, blank=True)
    galaxy = models.PositiveSmallIntegerField("Galaxie", null=True, blank=True)
    system = models.PositiveSmallIntegerField("System", null=True, blank=True)
    position = models.PositiveSmallIntegerField("Position", null=True, blank=True)
    slots = models.PositiveSmallIntegerField("Bauplätze", null=True, blank=True)
    queue_seen_at = models.DateTimeField("Bauschleife vom", null=True, blank=True)
    # one entry per order, see ``techtree.ship_queue``
    queue_ships = models.JSONField("Schiffe in der Bauschleife", default=list, blank=True)
    buildings_seen_at = models.DateTimeField("Gebäude vom", null=True, blank=True)

    class Meta:
        verbose_name = "Planet eines Mitglieds"
        verbose_name_plural = "Planeten der Mitglieder"
        ordering = ["user__username", "galaxy", "system", "position", "game_id"]
        constraints = [models.UniqueConstraint(fields=["user", "game_id"], name="memberplanet_unique")]

    def __str__(self):
        return f"{self.user}: {self.name or self.game_id}"

    @property
    def coords(self) -> str:
        if None in (self.galaxy, self.system, self.position):
            return ""
        return f"{self.galaxy}:{self.system}:{self.position}"


class Construction(models.Model):
    """A building in construction on a member's planet (construction status)."""

    planet = models.ForeignKey(MemberPlanet, on_delete=models.CASCADE, related_name="constructions")
    order_id = models.PositiveBigIntegerField("Auftrag (Spiel-ID)", null=True, blank=True)
    item = models.ForeignKey("TechItem", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    game_id = models.CharField("Gebäude (Spiel-ID)", max_length=100)
    name = models.CharField("Gebäude", max_length=150)
    level = models.PositiveSmallIntegerField("Stufe", null=True, blank=True)
    started_at = models.DateTimeField("Beginn", null=True, blank=True)
    completes_at = models.DateTimeField("Fertig", null=True, blank=True)
    cancellable = models.BooleanField("Abbrechbar", default=False)
    refund = models.JSONField("Erstattung beim Abbruch", default=dict, blank=True)
    first_seen_at = models.DateTimeField(
        "Neu eingereiht laut Meldung vom",
        null=True,
        blank=True,
        help_text="Erste Meldung mit diesem Auftrag; leer, wenn es keine frühere Meldung zum Vergleich gab.",
    )

    class Meta:
        verbose_name = "Gebäude im Bau"
        verbose_name_plural = "Gebäude im Bau"
        ordering = ["completes_at", "pk"]

    def __str__(self):
        return f"{self.planet}: {self.name}"


class PlanetBuilding(models.Model):
    """How many of a building one planet of a member has (planet buildings)."""

    planet = models.ForeignKey(MemberPlanet, on_delete=models.CASCADE, related_name="buildings")
    item = models.ForeignKey("TechItem", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    game_id = models.CharField("Gebäude (Spiel-ID)", max_length=100)
    name = models.CharField("Gebäude", max_length=150)
    count = models.PositiveIntegerField("Fertig", default=0)
    active = models.PositiveIntegerField("Aktiv", default=0)
    in_progress = models.PositiveIntegerField("Im Bau", default=0)
    level = models.PositiveSmallIntegerField("Höchste Stufe", null=True, blank=True)

    class Meta:
        verbose_name = "Gebäude auf einem Planeten"
        verbose_name_plural = "Gebäude auf den Planeten"
        ordering = ["name"]
        constraints = [models.UniqueConstraint(fields=["planet", "game_id"], name="planetbuilding_unique")]

    def __str__(self):
        return f"{self.planet}: {self.count} × {self.name}"


class OwnedTech(models.Model):
    """What a member has already researched/built (for the path planner)."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="owned_tech")
    item = models.ForeignKey(TechItem, on_delete=models.CASCADE, related_name="+")
    count = models.PositiveIntegerField(
        "Anzahl", null=True, blank=True, help_text="Gebäude: Anzahl auf allen Planeten zusammen (aus dem Gebäude-JSON)."
    )
    counted_at = models.DateTimeField("Anzahl vom", null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["user", "item"], name="ownedtech_unique")]

    def __str__(self):
        return f"{self.user}: {self.item}"


class CostFactor(models.Model):
    """A member's personal factor on the neutral costs and build time of an item.

    The tech tree stores neutral values only; bonuses and penalties differ between players
    (government, later maybe other sources). They come from the member's own building JSON
    (``costDetails``) and are applied when the member looks at costs or plans a path.
    """

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="cost_factors")
    item = models.ForeignKey(TechItem, on_delete=models.CASCADE, related_name="+")
    government = models.CharField("Regierungsform", max_length=50, blank=True)
    cost = models.FloatField("Kostenfaktor", default=1)
    time = models.FloatField("Zeitfaktor", default=1)
    observed_at = models.DateTimeField("Stand")
    paste = models.ForeignKey("ingest.Paste", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")

    class Meta:
        verbose_name = "Kostenfaktor"
        verbose_name_plural = "Kostenfaktoren"
        constraints = [models.UniqueConstraint(fields=["user", "item"], name="costfactor_unique")]

    def __str__(self):
        return f"{self.user}: {self.item} ×{self.cost:g}/×{self.time:g}"

    @property
    def is_neutral(self) -> bool:
        return self.cost == 1 and self.time == 1


class Government(models.Model):
    """A government ("Staatsform") of the game with its effects, from the ruler info page."""

    key = models.CharField("Schlüssel", max_length=50, unique=True, help_text="wie in der Spiel-API, z. B. demokratie")
    name = models.CharField("Name", max_length=100)
    summary = models.CharField("Kurzbeschreibung", max_length=200, blank=True)
    effects = models.JSONField("Wirkung", default=list, blank=True)
    updated_at = models.DateTimeField("Stand", null=True, blank=True)

    class Meta:
        verbose_name = "Staatsform"
        verbose_name_plural = "Staatsformen"
        ordering = ["name"]

    def __str__(self):
        return self.name


class MemberGovernment(models.Model):
    """The government a member has chosen, as stated by their ruler info page."""

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="government")
    government = models.ForeignKey(Government, on_delete=models.PROTECT, related_name="members")
    observed_at = models.DateTimeField("Stand")
    paste = models.ForeignKey("ingest.Paste", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")

    class Meta:
        verbose_name = "Staatsform eines Mitglieds"
        verbose_name_plural = "Staatsformen der Mitglieder"

    def __str__(self):
        return f"{self.user}: {self.government}"
