"""Retention of the planet status history (see core/cleanup.py)."""

from datetime import timedelta

from django.conf import settings
from django.utils import timezone

from core.cleanup import cleanup_task, delete_pks


@cleanup_task("planet_status", "Ältere Planetenstatus (auf einen pro Tag ausgedünnt)")
def thin_planet_status(now, dry_run):
    """Keep every snapshot of the last ``IUDB_PLANET_STATUS_FULL_DAYS`` days; before that only the
    last one per member, planet and (local) day.

    Almost every paste carries the status sidebar, so this table grows with every paste, while the
    pages only read the newest snapshot per planet. The newest snapshot is always the last of its
    day, so it is never deleted. The paste itself stays; re-parsing it adds the snapshot again and
    the next run thins it again.
    """
    from .models import PlanetStatus

    days = settings.IUDB_PLANET_STATUS_FULL_DAYS
    if days <= 0:
        return 0
    old = PlanetStatus.objects.filter(seen_at__lt=now - timedelta(days=days)).order_by("-seen_at", "-pk")
    seen, drop = set(), []
    for pk, user_id, galaxy, system, position, seen_at in old.values_list(
        "pk", "user_id", "galaxy", "system", "position", "seen_at"
    ):
        key = (user_id, galaxy, system, position, timezone.localdate(seen_at))
        if key in seen:
            drop.append(pk)
        else:
            seen.add(key)
    return delete_pks(PlanetStatus, drop, dry_run)
