"""Solar systems worth opening in the game: in sight, but with an old system view or none."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta

from django.db.models import Count, Max
from django.utils import timezone

from scans.models import Planet

from .models import Galaxy, Occupation, SolarSystem
from .visibility import by_system, sights


@dataclass
class StaleSystem:
    galaxy: int
    system: int
    scanned_at: datetime | None = None  # None: nobody has sent a view of it yet
    stargate: bool = False
    colonies: int = 0
    others: list[str] = field(default_factory=list)  # members who see it: all of them, or besides the user


@dataclass
class RefreshList:
    systems: list[StaleSystem]  # never seen first, then the oldest views
    in_sight: int  # all systems in sight, up to date or not


def galaxy_sizes() -> dict[int, int]:
    """Systems per galaxy: as the game says, or the highest number seen so far."""
    sizes = dict(Galaxy.objects.filter(system_count__isnull=False).values_list("number", "system_count"))
    for model in (SolarSystem, Planet):
        for galaxy, top in model.objects.order_by().values_list("galaxy").annotate(top=Max("system")):
            sizes[galaxy] = max(sizes.get(galaxy, 0), top)
    return sizes


def refresh_list(user, days: int, whole_alliance: bool = False) -> RefreshList:
    """What ``user`` (or any member) can refresh: views older than ``days`` and missing ones."""
    seen_by = by_system(sights(), galaxy_sizes())
    if not whole_alliance:
        seen_by = {key: names for key, names in seen_by.items() if user.username in names}
    views = {(s.galaxy, s.system): s for s in SolarSystem.objects.all()}
    colonies = {
        (galaxy, system): count
        for galaxy, system, count in Occupation.objects.filter(owner__isnull=False)
        .order_by()
        .values_list("planet__galaxy", "planet__system")
        .annotate(count=Count("pk"))
    }
    since = timezone.now() - timedelta(days=days)
    stale = []
    for key, names in seen_by.items():
        view = views.get(key)
        scanned_at = view.scanned_at if view else None
        if scanned_at is None or scanned_at < since:
            stale.append(
                StaleSystem(
                    *key,
                    scanned_at=scanned_at,
                    stargate=view is not None and view.kind == "stargate",
                    colonies=colonies.get(key, 0),
                    others=sorted(names if whole_alliance else names - {user.username}, key=str.lower),
                )
            )
    stale.sort(key=lambda s: (s.scanned_at is not None, s.scanned_at or since, s.galaxy, s.system))
    return RefreshList(stale, len(seen_by))
