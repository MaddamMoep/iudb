"""Reserving and releasing planets, shared by the pages and the MCP tools."""

from __future__ import annotations

from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from core.models import SiteSettings
from scans.models import Planet

from .models import Reservation


class ReservationError(Exception):
    """The planet cannot be reserved or the reservation not changed; the message is German."""


def reserve(planet: Planet, user, created_by, note: str = "") -> Reservation:
    """Reserve a free planet for ``user`` for the configured number of days."""
    occupation = getattr(planet, "occupation", None)
    if occupation is not None and occupation.owner_id:
        raise ReservationError(f"{planet.coords} ist besiedelt und kann nicht reserviert werden.")
    days = SiteSettings.load().reservation_days
    with transaction.atomic():
        # lock the planet row so two members cannot reserve the same planet at once
        Planet.objects.select_for_update().get(pk=planet.pk)
        taken = Reservation.objects.active().filter(planet=planet).select_related("user").first()
        if taken is not None:
            raise ReservationError(f"{planet.coords} ist schon für {taken.user} reserviert.")
        return Reservation.objects.create(
            planet=planet,
            user=user,
            note=note,
            created_by=created_by,
            expires_at=timezone.now() + timedelta(days=days),
        )


def may_change(reservation: Reservation, user) -> bool:
    """Own reservations, or any as admin, HP or HC."""
    return reservation.user_id == user.pk or user.can_manage_members


def release(reservation: Reservation, by) -> None:
    reservation.released_at = timezone.now()
    reservation.release_reason = f"freigegeben von {by}"[:100]
    reservation.save(update_fields=["released_at", "release_reason"])
