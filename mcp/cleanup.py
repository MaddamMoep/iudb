"""Retention of OAuth data (see core/cleanup.py)."""

from datetime import timedelta

from core.cleanup import cleanup_task, delete_in_chunks


@cleanup_task("oauth", "Abgelaufene OAuth-Codes, getrennte Assistenten und unbenutzte Clients")
def cleanup_oauth(now, dry_run):
    from .models import OAuthClient, OAuthCode, OAuthGrant

    codes = OAuthCode.objects.filter(expires_at__lt=now - timedelta(days=1))
    grants = OAuthGrant.objects.filter(refresh_expires_at__lt=now) | OAuthGrant.objects.filter(revoked=True)
    # registered but never connected: clients register again when they need to
    clients = OAuthClient.objects.filter(created_at__lt=now - timedelta(days=7), grants__isnull=True)
    count = delete_in_chunks(codes, dry_run) + delete_in_chunks(grants, dry_run)
    return count + delete_in_chunks(clients, dry_run)
