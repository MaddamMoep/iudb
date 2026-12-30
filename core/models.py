import re

from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models

# Effects as the game describes them (/game-help/geology, 2026-12-23). Effects on the densities and
# life conditions at generation are in the scanned values already, so they count nothing here.
DEFAULT_SPECIAL_POINTS = (
    "Asteroidengürtel = 40\n"  # up to 25 asteroid mines with 160 iron per hour each
    "Gold = 30\n"  # a gold mine, tax income x1.5
    "Ureinwohner = 10\n"  # +200 inhabitants and housing, water, storage
    "Natürliche Quelle = 5\n"  # 5-50 water per hour, may run dry
    "Alte Ruinen = 0\n"  # for the planned artefact system
    "Wenig Rohstoffe = 0\n"  # densities x0.7 at generation: in the scan already
    "Toxisch = -30\n"  # building costs and time x1.2, tax x0.5
    "Radioaktiv = -30\n"  # like toxic
    "Planetarer Ring = -50\n"  # research factor 0.5
    "Instabiler Kern = -50"  # research factor 0.5
)
# the default before 2026-12-23, replaced by migration core 0012 if an installation kept it
OLD_SPECIAL_POINTS = "Gold = 30\nNatürliche Quelle = 5\nWenig Rohstoffe = -25"
DEFAULT_TRANSFER_WEIGHTS = "Eisen = 1\nStahl = 2\nVV4A = 5\nChemie = 3\nEis = 2\nWasser = 2\nCredits = 1"
# The name ends with a non-space character, so it cannot compete with "\s*" for spaces (no ReDoS).
POINTS_LINE_RE = re.compile(r"^(.*\S)\s*[=:]\s*([+-]?\d+)$")
WEIGHT_LINE_RE = re.compile(r"^(.*\S)\s*[=:]\s*(\d+(?:[.,]\d+)?)$")


def parse_points(text: str) -> list[tuple[str, int]]:
    """Parse lines like "Gold = 30" into (name, points). Empty lines and "#" comments are skipped.

    Raises ``ValueError`` with a German message for the settings form.
    """
    result = []
    for number, line in enumerate((text or "").splitlines(), start=1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        match = POINTS_LINE_RE.match(line)
        if not match:
            raise ValueError(f"Zeile {number}: erwartet „Name = Punkte“, z. B. „Gold = 30“.")
        result.append((match.group(1).strip(), int(match.group(2))))
    return result


def parse_weights(text: str) -> list[tuple[str, float]]:
    """Parse lines like "Stahl = 2" or "Energie = 0,5" into (name, factor); like ``parse_points``."""
    result = []
    for number, line in enumerate((text or "").splitlines(), start=1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        match = WEIGHT_LINE_RE.match(line)
        if not match:
            raise ValueError(f"Zeile {number}: erwartet „Ressource = Faktor“, z. B. „Stahl = 2“ oder „Eis = 1,5“.")
        result.append((match.group(1).strip(), float(match.group(2).replace(",", "."))))
    return result


class SiteSettings(models.Model):
    """Installation settings the admin can change at runtime (exactly one row)."""

    alliance_name = models.CharField("Allianzname", max_length=100, default="Meine Allianz")
    alliance_tag = models.CharField("Allianztag", max_length=20, blank=True)
    game_url = models.URLField("Spiel-URL", default="https://iceuniverse.de")

    rating_outstanding_points = models.PositiveSmallIntegerField(
        "Bewertung „herausragend“ ab Punkten",
        default=500,
        help_text="Für Planeten weit über dem Üblichen, z. B. in Chaosgalaxien.",
    )
    rating_very_good_points = models.PositiveSmallIntegerField(
        "Bewertung „sehr gut“ ab Punkten",
        default=325,
        help_text="Verteilung der Punkte prüfen: manage.py rating_stats",
    )
    rating_medium_points = models.PositiveSmallIntegerField("Bewertung „mittel“ ab Punkten", default=225)
    rating_moon_points = models.SmallIntegerField(
        "Punkte für einen Mond", default=25, help_text="Fließt in die Punktzahl der Geoscans ein."
    )
    rating_special_points = models.TextField(
        "Punkte für Besonderheiten",
        default=DEFAULT_SPECIAL_POINTS,
        blank=True,
        help_text="Eine Besonderheit pro Zeile: „Name = Punkte“, negative Werte erlaubt. "
        "Der Name wird im Text der Besonderheiten gesucht (Groß-/Kleinschreibung egal).",
    )
    rating_genetics_points = models.PositiveSmallIntegerField(
        "Abzug je Genetikpunkt",
        default=10,
        help_text="Ohne Genetik lassen sich 0,5 g bis 2 g besiedeln. Unter 0,5 g braucht 2 GP, "
        "bis 5 g 7 GP, bis 12 g 12 GP. 0 = Gravitation zählt nicht.",
    )
    scan_fresh_days = models.PositiveSmallIntegerField(
        "Scan gilt als frisch bis (Tage)", default=3, validators=[MinValueValidator(1)]
    )
    scan_old_days = models.PositiveSmallIntegerField(
        "Scan gilt als veraltet ab (Tage)",
        default=14,
        validators=[MinValueValidator(1), MaxValueValidator(3650)],
    )
    reservation_days = models.PositiveSmallIntegerField(
        "Planetenreservierung gilt (Tage)",
        default=14,
        validators=[MinValueValidator(1), MaxValueValidator(365)],
        help_text="Danach verfällt eine Reservierung, wenn sie nicht verlängert wird.",
    )
    scan_claim_days = models.PositiveSmallIntegerField(
        "Übernahme für Sondierung gilt (Tage)",
        default=3,
        validators=[MinValueValidator(1), MaxValueValidator(60)],
        help_text="So lange gilt ein Planet auf „Noch nicht gescannt“ als übernommen, wenn die Übernahme nicht "
        "verlängert wird. Ein Geoscan des Planeten beendet sie sofort.",
    )
    transfer_weights = models.TextField(
        "Wertigkeit der Ressourcen für Transfers",
        default=DEFAULT_TRANSFER_WEIGHTS,
        blank=True,
        help_text="Eine Ressource pro Zeile: „Name = Faktor“, z. B. „Stahl = 2“. Daraus werden die Punkte "
        "im Transfer-Ranking berechnet (Menge × Faktor). Nicht genannte Ressourcen zählen mit Faktor 1.",
    )
    guests_see_economy = models.BooleanField(
        "Gäste sehen Wirtschaftsdaten",
        default=False,
        help_text="Produktion, Rohstoffbestände und Transfers der Mitglieder auch für Gäste anzeigen.",
    )
    allow_bookmarklet = models.BooleanField(
        "Bookmarklet „An iudb senden“ erlauben",
        default=True,
        help_text="Mitglieder senden die offene Spielseite mit einem Lesezeichen an iudb, statt sie zu kopieren "
        "und einzufügen. Ausgeschaltet nimmt iudb nichts mehr per Bookmarklet an.",
    )
    allow_userscript = models.BooleanField(
        "Userscript (passives Erfassen) erlauben",
        default=True,
        help_text="Ein Userscript im Spiel-Tab eines Mitglieds sendet Forschung, Gebäude, Werft, Rangliste und "
        "Galaxieansichten, sobald das Mitglied sie öffnet, mit einem persönlichen Zugangsschlüssel. "
        "Ausgeschaltet nimmt iudb nichts mehr per Userscript an.",
    )
    allow_mcp = models.BooleanField(
        "MCP-Zugang für KI-Assistenten erlauben",
        default=False,
        help_text="Mitglieder verbinden iudb mit einem KI-Assistenten (Claude, ChatGPT, …) und fragen ihn nach Scans, "
        "Spielern, Bestellungen oder Forschung; er liest mit ihren Rechten. Achtung: Fragen und Antworten gehen an "
        "den Anbieter des Assistenten, die Daten verlassen also die Allianz.",
    )
    allow_mcp_write = models.BooleanField(
        "KI-Assistenten dürfen auch schreiben",
        default=False,
        help_text="Zusätzlich zum MCP-Zugang: Ein verbundener Assistent darf im Namen des Mitglieds Spielseiten "
        "einfügen, Planeten reservieren und freigeben, Lieferungen zu Bestellungen eintragen und Angebote annehmen. "
        "Alles wird im Protokoll vermerkt. Gäste können nie schreiben.",
    )

    class Meta:
        verbose_name = "Einstellungen"
        verbose_name_plural = "Einstellungen"

    def __str__(self):
        return "Einstellungen"

    def save(self, *args, **kwargs):
        self.pk = 1
        super().save(*args, **kwargs)

    def special_points(self) -> list[tuple[str, int]]:
        """Configured points per special property; invalid settings count as none."""
        try:
            return parse_points(self.rating_special_points)
        except ValueError:
            return []

    def counted_special_points(self) -> list[tuple[str, int]]:
        """The special properties that change the score (points other than 0)."""
        return [(name, points) for name, points in self.special_points() if points]

    def transfer_weight_list(self) -> list[tuple[str, float]]:
        """Configured factor per resource name for the transfer ranking; invalid settings count as none."""
        try:
            return parse_weights(self.transfer_weights)
        except ValueError:
            return []

    @classmethod
    def load(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj
