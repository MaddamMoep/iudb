"""OAuth 2.1 for the MCP server: registered clients, authorization codes, connected assistants.

AI assistants that cannot send a fixed header (connectors in claude.ai, Claude Desktop, ChatGPT)
register themselves (RFC 7591), send the member through a consent page and get short-lived
access tokens with a refresh token. Only hashes of codes and tokens are stored.
"""

from __future__ import annotations

import hashlib
import secrets
from datetime import timedelta

from django.conf import settings
from django.db import models
from django.utils import timezone

ACCESS_PREFIX = "iudba_"
REFRESH_PREFIX = "iudbr_"
CODE_PREFIX = "iudbc_"
ACCESS_LIFETIME = timedelta(hours=1)
CODE_LIFETIME = timedelta(minutes=10)


def hash_secret(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def new_secret(prefix: str) -> str:
    return prefix + secrets.token_urlsafe(32)


class OAuthClient(models.Model):
    """A client that registered itself (dynamic client registration). Public client: no secret."""

    client_id = models.CharField(max_length=64, unique=True, editable=False)
    name = models.CharField("Name", max_length=100, blank=True)
    redirect_uris = models.JSONField("Weiterleitungsadressen", default=list)
    created_at = models.DateTimeField("Registriert", auto_now_add=True)
    last_used_at = models.DateTimeField("Zuletzt benutzt", null=True, blank=True)

    class Meta:
        verbose_name = "OAuth-Client"
        verbose_name_plural = "OAuth-Clients"

    def __str__(self):
        return self.name or self.client_id

    @classmethod
    def register(cls, *, name: str, redirect_uris: list[str]) -> OAuthClient:
        return cls.objects.create(client_id=secrets.token_urlsafe(24), name=name, redirect_uris=redirect_uris)

    @property
    def display_name(self) -> str:
        return self.name or "Unbenannter Assistent"


class OAuthCode(models.Model):
    """Authorization code: one use, ten minutes, bound to client, redirect URI and PKCE challenge."""

    code_hash = models.CharField(max_length=64, unique=True)
    client = models.ForeignKey(OAuthClient, on_delete=models.CASCADE, related_name="+")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    redirect_uri = models.CharField(max_length=500)
    code_challenge = models.CharField(max_length=128)
    resource = models.CharField(max_length=500, blank=True)
    expires_at = models.DateTimeField()
    used = models.BooleanField(default=False)

    class Meta:
        verbose_name = "OAuth-Code"
        verbose_name_plural = "OAuth-Codes"

    def __str__(self):
        return f"Code für {self.client} ({self.user})"

    @classmethod
    def issue(cls, **fields) -> str:
        code = new_secret(CODE_PREFIX)
        cls.objects.create(code_hash=hash_secret(code), expires_at=timezone.now() + CODE_LIFETIME, **fields)
        return code


class OAuthGrant(models.Model):
    """A connected assistant of a member. The refresh token is rotated on every use."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="oauth_grants", verbose_name="Mitglied"
    )
    client = models.ForeignKey(OAuthClient, on_delete=models.CASCADE, related_name="grants", verbose_name="Client")
    access_hash = models.CharField(max_length=64, unique=True)
    access_expires_at = models.DateTimeField()
    refresh_hash = models.CharField(max_length=64, unique=True)
    refresh_expires_at = models.DateTimeField()
    created_at = models.DateTimeField("Verbunden", auto_now_add=True)
    last_used_at = models.DateTimeField("Zuletzt benutzt", null=True, blank=True)
    revoked = models.BooleanField("Widerrufen", default=False)

    class Meta:
        verbose_name = "Verbundener Assistent"
        verbose_name_plural = "Verbundene Assistenten"
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.client} ({self.user})"

    def rotate(self) -> dict:
        """New access and refresh token; the old ones stop working. Returns the token response."""
        access, refresh = new_secret(ACCESS_PREFIX), new_secret(REFRESH_PREFIX)
        now = timezone.now()
        self.access_hash, self.refresh_hash = hash_secret(access), hash_secret(refresh)
        self.access_expires_at = now + ACCESS_LIFETIME
        self.refresh_expires_at = now + timedelta(days=settings.IUDB_OAUTH_REFRESH_DAYS)
        self.save()
        return {
            "access_token": access,
            "token_type": "Bearer",
            "expires_in": int(ACCESS_LIFETIME.total_seconds()),
            "refresh_token": refresh,
            "scope": "mcp",
        }

    @classmethod
    def create_for(cls, *, user, client) -> tuple[OAuthGrant, dict]:
        grant = cls(user=user, client=client)
        return grant, grant.rotate()

    @classmethod
    def find_access(cls, token: str) -> OAuthGrant | None:
        """The grant of a valid access token whose member may still submit, or None."""
        if not token.startswith(ACCESS_PREFIX):
            return None
        grant = (
            cls.objects.select_related("user", "client")
            .filter(access_hash=hash_secret(token), revoked=False, access_expires_at__gt=timezone.now())
            .first()
        )
        return grant if grant is not None and grant.user.can_submit else None

    def touch(self):
        now = timezone.now()
        if self.last_used_at is None or now - self.last_used_at > timedelta(minutes=5):
            self.last_used_at = now
            self.save(update_fields=["last_used_at"])
            OAuthClient.objects.filter(pk=self.client_id).update(last_used_at=now)
