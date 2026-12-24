"""Claiming planets for a geo survey on "Noch nicht gescannt"."""

from __future__ import annotations

from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from core.models import SiteSettings

from .models import Planet, ScanClaim


class ClaimError(Exception):
    """The planet cannot be claimed or the claim not changed; the message is German."""


def may_change(claim: ScanClaim, user) -> bool:
    """Own claims, or any as admin, HP or HC."""
    return claim.user_id == user.pk or user.can_manage_members


def _until():
    return timezone.now() + timedelta(days=SiteSettings.load().scan_claim_days)


def claim(planet: Planet, user) -> ScanClaim:
    """Claim one planet for ``user``; refused if someone already holds it."""
    with transaction.atomic():
        # lock the planet row so two members cannot claim the same planet at once
        Planet.objects.select_for_update().get(pk=planet.pk)
        taken = ScanClaim.objects.active().filter(planet=planet).select_related("user").first()
        if taken is not None:
            who = "dir" if taken.user_id == user.pk else str(taken.user)
            raise ClaimError(f"{planet.coords} ist schon von {who} übernommen.")
        return ScanClaim.objects.create(planet=planet, user=user, expires_at=_until())


def claim_all(planets, user) -> list[ScanClaim]:
    """Claim every planet of ``planets`` that nobody holds yet; returns the new claims."""
    until = _until()
    with transaction.atomic():
        ids = list(
            Planet.objects.select_for_update().filter(pk__in=[p.pk for p in planets]).values_list("pk", flat=True)
        )
        taken = set(ScanClaim.objects.active().filter(planet__in=ids).values_list("planet", flat=True))
        free = [p for p in planets if p.pk in ids and p.pk not in taken]
        return ScanClaim.objects.bulk_create(ScanClaim(planet=p, user=user, expires_at=until) for p in free)


def extend(claim: ScanClaim) -> None:
    claim.expires_at = _until()
    claim.save(update_fields=["expires_at"])


def release(claim: ScanClaim) -> None:
    claim.released_at = timezone.now()
    claim.save(update_fields=["released_at"])
