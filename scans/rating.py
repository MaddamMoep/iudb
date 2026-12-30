"""Rating of geo scans.

- **Score** (``score_parts``/``score_info``): a number for comparing planets, modelled on the
  rating of the old iwdb::

      iron density + chemical density + ice density / 2 + life conditions / 4
      + points for a moon + points per special property
      - points per genetics point (GP) needed to colonize the planet's gravity

  Moon, special and genetics points are site settings; their defaults follow the effects the
  game describes (``/game-help/geology`` and the "Genetik" tab, see docs/rating.md). The iwdb divisor for cost/duration
  modifiers is left out: game reports have none.
- **Tier** (``rate``): "herausragend", "sehr gut", "mittel" or "schwach" by score thresholds
  (site settings).
  An ice planet without life conditions is marked "Eisquelle" instead, whatever its score.

``score_expression`` computes the same score in the database (for sorting and filtering on
all supported databases). Keep it in step with ``score_parts``.
"""

from __future__ import annotations

from dataclasses import dataclass

from django.db.models import Case, F, FloatField, Q, Value, When
from django.db.models.functions import Coalesce

from core.models import SiteSettings

ICE_PREFIX = "eis"

# (field, divisor, label) of the base score
WEIGHTS = [
    ("iron_density", 1, "Eisendichte"),
    ("chem_density", 1, "Chemiedichte"),
    ("ice_density", 2, "Eisdichte / 2"),
    ("life_conditions", 4, "Lebensbedingungen / 4"),
]


# Gravity without genetics, and the genetics points ("GP") needed beyond it, from the "Genetik" tab
# (2026-12-23): "Dont jump around" (2 GP) lowers the minimum to 0 g, "Da bin ich platt" (7 GP)
# raises the maximum to 5 g, "Ich bin Platt V2.0" (5 GP more) to 12 g. Above that no colony.
GRAVITY_MIN = 0.5
GRAVITY_MAX = 2.0
GENETICS_LOW = 2  # below 0.5 g
GENETICS_STEPS = [(5.0, 7), (12.0, 12)]  # (up to g, GP)
GRAVITY_LIMIT = GENETICS_STEPS[-1][0]


def genetics_needed(gravity: float | None) -> int:
    """Genetics points needed to colonize at this gravity (0 within 0.5 g to 2 g).

    Above 12 g no trait helps; it counts like the last step."""
    if gravity is None or GRAVITY_MIN <= gravity <= GRAVITY_MAX:
        return 0
    if gravity < GRAVITY_MIN:
        return GENETICS_LOW
    return next((gp for limit, gp in GENETICS_STEPS if gravity <= limit), GENETICS_STEPS[-1][1])


def gravity_note(gravity: float | None) -> str:
    """What colonizing at this gravity takes, in German ("" within the default range)."""
    if gravity is not None and gravity > GRAVITY_LIMIT:
        return "nicht besiedelbar"
    gp = genetics_needed(gravity)
    return f"braucht {gp} GP Genetik" if gp else ""


def is_ice_source(scan) -> bool:
    return not scan.life_conditions and (scan.planet_type or "").strip().lower().startswith(ICE_PREFIX)


def rate(scan, settings_obj: SiteSettings | None = None, points: float | None = None):
    """Tier of a geo scan as (key, label). ``points`` saves computing the score again."""
    if scan is None:
        return ("none", "–")
    if is_ice_source(scan):
        return ("ice", "Eisquelle")
    settings_obj = settings_obj or SiteSettings.load()
    if points is None:
        points = score_info(scan, settings_obj).value
    if points is None:
        return ("none", "–")
    return tier_for_points(points, settings_obj)


def tier_for_points(points: float, settings_obj: SiteSettings):
    if points >= settings_obj.rating_outstanding_points:
        return ("outstanding", "herausragend")
    if points >= settings_obj.rating_very_good_points:
        return ("very-good", "sehr gut")
    if points >= settings_obj.rating_medium_points:
        return ("medium", "mittel")
    return ("weak", "schwach")


def score_parts(scan, settings_obj: SiteSettings | None = None) -> list[tuple[str, float]] | None:
    """Breakdown of the score as (German label, points), or None if the scan has no measurements."""
    if scan is None or all(getattr(scan, field) is None for field, _, _ in WEIGHTS):
        return None
    settings_obj = settings_obj or SiteSettings.load()
    parts = [(label, getattr(scan, field) / divisor) for field, divisor, label in WEIGHTS if getattr(scan, field)]
    if scan.has_moon and settings_obj.rating_moon_points:
        parts.append(("Mond", float(settings_obj.rating_moon_points)))
    specials = (scan.specials or "").casefold()
    for name, points in settings_obj.special_points():
        if points and name.casefold() in specials:
            parts.append((name, float(points)))
    gp = genetics_needed(scan.gravity)
    if gp and settings_obj.rating_genetics_points:
        label = f"Gravitation {scan.gravity:.2f} g ({gravity_note(scan.gravity)})".replace(".", ",")
        parts.append((label, -float(gp * settings_obj.rating_genetics_points)))
    return parts


@dataclass
class Score:
    """Score with its breakdown, for templates."""

    value: float | None
    parts: list[tuple[str, float]]


def score_info(scan, settings_obj: SiteSettings | None = None) -> Score:
    parts = score_parts(scan, settings_obj)
    if parts is None:
        return Score(None, [])
    return Score(sum(points for _, points in parts), parts)


def score_expression(settings_obj: SiteSettings, prefix: str = "") -> Case:
    """The score as an ORM expression. ``prefix`` is e.g. ``"latest_geoscan__"`` on planets."""
    zero = Value(0.0, output_field=FloatField())
    terms = [
        Coalesce(F(prefix + field), zero, output_field=FloatField()) / Value(float(divisor))
        for field, divisor, _ in WEIGHTS
    ]
    terms.append(
        Case(
            When(**{prefix + "has_moon": True}, then=Value(float(settings_obj.rating_moon_points))),
            default=zero,
            output_field=FloatField(),
        )
    )
    for name, points in settings_obj.special_points():
        terms.append(
            Case(
                When(**{prefix + "specials__icontains": name}, then=Value(float(points))),
                default=zero,
                output_field=FloatField(),
            )
        )
    if per_gp := settings_obj.rating_genetics_points:
        gravity = prefix + "gravity"
        steps = [When(**{gravity + "__lt": GRAVITY_MIN}, then=Value(-float(GENETICS_LOW * per_gp)))]
        lower = GRAVITY_MAX
        for limit, gp in GENETICS_STEPS:
            steps.append(When(**{gravity + "__gt": lower, gravity + "__lte": limit}, then=Value(-float(gp * per_gp))))
            lower = limit
        steps.append(When(**{gravity + "__gt": lower}, then=Value(-float(GENETICS_STEPS[-1][1] * per_gp))))
        terms.append(Case(*steps, default=zero, output_field=FloatField()))
    total = terms[0]
    for term in terms[1:]:
        total = total + term
    no_measurements = Q()
    for field, _, _ in WEIGHTS:
        no_measurements &= Q(**{prefix + field + "__isnull": True})
    return Case(
        When(no_measurements, then=Value(None, output_field=FloatField())),
        default=total,
        output_field=FloatField(),
    )
