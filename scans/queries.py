"""Read-only queries of the scans app for other pages (the start page)."""

from core.models import SiteSettings

from .filters import ScanFilterForm
from .models import Planet
from .rating import rate, score_info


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
