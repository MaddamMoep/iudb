"""Rating of geo scans.

- **Score** (``score_parts``/``score_info``): a number for comparing planets, modelled on the
  rating of the old iwdb::

      iron density + chemical density + ice density / 2 + life conditions / 4
      + points for a moon + points per special property
      - points per g of gravity above 1 g (up to a maximum)

  Moon, special and gravity points are site settings; their defaults follow the effects the
  game describes (``/game-help/geology``, see docs/rating.md). The iwdb divisor for cost/duration
  modifiers is left out: game reports have none.
- **Tier** (``rate``): "sehr gut", "mittel" or "schwach" by score thresholds (site settings).
  An ice planet without life conditions is marked "Eisquelle" instead, whatever its score.

``score_expression`` computes the same score in the database (for sorting and filtering on
all supported databases). Keep it in step with ``score_parts``.
"""

from __future__ import annotations

from dataclasses import dataclass

from django.db.models import Case, F, FloatField, Q, Value, When
from django.db.models.functions import Coalesce, Least

from core.models import SiteSettings

ICE_PREFIX = "eis"

# (field, divisor, label) of the base score
WEIGHTS = [
    ("iron_density", 1, "Eisendichte"),
    ("chem_density", 1, "Chemiedichte"),
    ("ice_density", 2, "Eisdichte / 2"),
    ("life_conditions", 4, "Lebensbedingungen / 4"),
]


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
    penalty = gravity_penalty(scan.gravity, settings_obj)
    if penalty:
        parts.append((f"Gravitation {scan.gravity:.2f} g".replace(".", ","), -penalty))
    return parts


def gravity_penalty(gravity: float | None, settings_obj: SiteSettings) -> float:
    """Points off for gravity above 1 g: the game takes 20 % population growth per g above 1 g."""
    if gravity is None or gravity <= 1 or not settings_obj.rating_gravity_points:
        return 0.0
    return min((gravity - 1) * settings_obj.rating_gravity_points, float(settings_obj.rating_gravity_max_points))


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
    if settings_obj.rating_gravity_points:
        excess = (F(prefix + "gravity") - Value(1.0)) * Value(float(settings_obj.rating_gravity_points))
        terms.append(
            Case(
                When(
                    **{prefix + "gravity__gt": 1},
                    then=-Least(excess, Value(float(settings_obj.rating_gravity_max_points))),
                ),
                default=zero,
                output_field=FloatField(),
            )
        )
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
