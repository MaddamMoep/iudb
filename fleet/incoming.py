"""Fleets of other players on their way to the members' planets."""

from __future__ import annotations

from datetime import datetime

from ingest.parsers.util import parse_coords
from universe.models import Occupation

from .models import ForeignFleet


def incoming(now: datetime) -> list[ForeignFleet]:
    """Foreign fleets that have not arrived yet, soonest first, each with ``owner``: the player on
    the planet it comes from as far as the galaxy view shows, else None."""
    fleets = list(
        ForeignFleet.objects.filter(incoming=True, recalled=False, arrival_at__gt=now, watch__user__is_active=True)
        .select_related("watch__user")
        .order_by("arrival_at", "pk")
    )
    origins = {fleet.origin: parse_coords(fleet.origin) for fleet in fleets if fleet.origin}
    owners = {}
    if origins:
        rows = Occupation.objects.filter(
            owner__isnull=False,
            planet__galaxy__in={c[0] for c in origins.values()},
            planet__system__in={c[1] for c in origins.values()},
            planet__position__in={c[2] for c in origins.values()},
        ).select_related("planet", "owner")
        for row in rows:
            owners[f"{row.planet.galaxy}:{row.planet.system}:{row.planet.position}"] = row.owner
    for fleet in fleets:
        fleet.owner = owners.get(fleet.origin)
    return fleets
