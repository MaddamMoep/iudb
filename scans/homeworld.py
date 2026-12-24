"""Known values of homeworlds.

When a new player joins, the game turns a planet into their homeworld and replaces its properties:
100 % for all densities and life conditions, 1 g and a moon (the same on every homeworld seen in
the game API's ``/planet`` response, 2026-12-24). A geo scan from before that is wrong from then on.
"""

from .models import GeoScan

HOMEWORLD = "Heimatplanet"  # Planet.object_type, as the system view names it
HOMEWORLD_VALUES = {
    "life_conditions": 100.0,
    "iron_density": 100.0,
    "chem_density": 100.0,
    "ice_density": 100.0,
    "gravity": 1.0,
    "has_moon": True,
}


def apply_homeworld_values(planet, paste, when) -> bool:
    """Put the homeworld values on top of an outdated scan; return whether that was needed.

    ``when`` is the time ``paste`` showed the planet as a homeworld. The scan itself is kept, and a
    later scan replaces these values. Planets without a scan stay unscanned."""
    latest = planet.latest_geoscan
    if planet.object_type != HOMEWORLD or latest is None or latest.reported_at >= when:
        return False
    if all(getattr(latest, name) == value for name, value in HOMEWORLD_VALUES.items()):
        return False
    # Only once per settlement: a scan made after that is right, whatever it says.
    known = planet.geoscans.filter(homeworld_default=True)
    settled = planet.events.order_by("-seen_at").first()
    if settled is not None:
        known = known.filter(reported_at__gte=settled.seen_at)
    if known.exists():
        return False
    GeoScan.objects.create(
        planet=planet,
        paste=paste,
        reported_at=when,
        planet_type=planet.planet_type,
        object_type=HOMEWORLD,
        homeworld_default=True,
        **HOMEWORLD_VALUES,
    )
    planet.refresh_latest()
    return True
