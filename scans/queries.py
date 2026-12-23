"""Read-only queries of the scans app for other pages (the start page)."""

from django.db.models import Prefetch

from core.models import SiteSettings
from universe.models import Reservation

from .filters import ScanFilterForm
from .models import Planet, ScanClaim
from .rating import rate, score_info

# Body types that offer "Geosondierung" in the system view (as of 2026-12-15). Types seen in any
# geo scan count as well, so a new planet type needs no change here once someone has scanned one.
SCANNABLE_TYPES = {"Gesteinsplanet", "Eisplanet", "Gasriese", "Asteroidenfeld"}


def scannable_types() -> set[str]:
    """Planet types that can be geo-scanned."""
    return SCANNABLE_TYPES | set(
        Planet.objects.filter(latest_geoscan__isnull=False).values_list("latest_geoscan__planet_type", flat=True)
    )


def _with_reservations(planets):
    """Active reservations as ``planet.active_reservations``."""
    return planets.prefetch_related(
        Prefetch(
            "reservations",
            queryset=Reservation.objects.active().select_related("user"),
            to_attr="active_reservations",
        )
    )


def scanned_planets():
    """Planets with a geo scan, as the scan list shows them: latest scan, owner, reservations."""
    return _with_reservations(
        Planet.objects.filter(latest_geoscan__isnull=False).select_related(
            "latest_geoscan", "latest_geoscan__submitted_by", "occupation__owner__alliance"
        )
    )


def unscanned_planets(types=None):
    """Known planets of a type that can be geo-scanned, without any geo scan yet.

    Active claims for a survey are on ``planet.active_claims`` (at most one)."""
    types = scannable_types() if types is None else types
    return _with_reservations(
        Planet.objects.filter(latest_geoscan__isnull=True, planet_type__in=types).select_related(
            "occupation__owner__alliance"
        )
    ).prefetch_related(
        Prefetch("scan_claims", queryset=ScanClaim.objects.active().select_related("user"), to_attr="active_claims")
    )


def best_free_planets(user, limit: int = 5) -> list[tuple]:
    """Free, unreserved planets with the highest score of their latest scan.

    Rows like the scan list: (planet, tier, score). ``planet.fits_user`` tells whether the
    gravity lies in the user's colonizable range (profile).
    """
    form = ScanFilterForm({"occupancy": "unreserved", "sort": "score"}, user=user)
    planets = form.filter(Planet.objects.filter(latest_geoscan__isnull=False).select_related("latest_geoscan"))
    site = SiteSettings.load()
    low, high = user.gravity_range
    rows = []
    for planet in planets.filter(score__isnull=False)[:limit]:
        scan = planet.latest_geoscan
        points = score_info(scan, site)
        planet.fits_user = scan.gravity is not None and low <= scan.gravity <= high
        rows.append((planet, rate(scan, site, points.value), points))
    return rows


def rated_scans(scans) -> list[tuple]:
    """(scan, tier, score) for each geo scan."""
    site = SiteSettings.load()
    rows = []
    for scan in scans:
        points = score_info(scan, site)
        rows.append((scan, rate(scan, site, points.value), points))
    return rows
