"""OAuth 2.1 authorization server for the MCP endpoint, as the MCP specification asks for.

- Protected resource metadata (RFC 9728) names this site as the authorization server.
- Authorization server metadata (RFC 8414) lists the endpoints below.
- Dynamic client registration (RFC 7591): public clients only (no secret), redirect URIs on
  https or on the own machine (loopback).
- Authorization code with PKCE (S256 only); the member confirms on a consent page.
- Token endpoint: code exchange and rotating refresh tokens. Resource indicators (RFC 8707)
  must name the MCP endpoint, if sent.

Everything is off unless the setting "MCP-Zugang für KI-Assistenten erlauben" is on. Guests
cannot connect assistants.
"""

from __future__ import annotations

import base64
import hashlib
import json
import secrets
from urllib.parse import urlencode, urlsplit

from django.contrib import messages
from django.contrib.auth.decorators import login_not_required
from django.db import transaction
from django.http import Http404, HttpResponseRedirect, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from accounts.models import AuditEvent
from core.models import SiteSettings
from core.net import client_ip
from core.ratelimit import over_limit

from .models import REFRESH_PREFIX, OAuthClient, OAuthCode, OAuthGrant, hash_secret

LOOPBACK_HOSTS = {"localhost", "127.0.0.1", "[::1]", "::1"}
MAX_REDIRECT_URIS = 10


def _enabled():
    if not SiteSettings.load().allow_mcp:
        raise Http404


def issuer(request) -> str:
    return request.build_absolute_uri("/").rstrip("/")


def resource_url(request) -> str:
    return request.build_absolute_uri(reverse("mcp"))


def resource_metadata_url(request) -> str:
    return request.build_absolute_uri(reverse("oauth_resource_metadata"))


def _same_resource(given: str, request) -> bool:
    return given.rstrip("/") == resource_url(request).rstrip("/")


def _json(data: dict, status: int = 200) -> JsonResponse:
    response = JsonResponse(data, status=status)
    response["Cache-Control"] = "no-store"
    response["Access-Control-Allow-Origin"] = "*"  # browser-based clients read metadata and tokens
    return response


def _oauth_error(error: str, description: str, status: int = 400) -> JsonResponse:
    return _json({"error": error, "error_description": description}, status=status)


# --- metadata ----------------------------------------------------------------------------------


@login_not_required
@require_GET
def resource_metadata(request, suffix=None):
    """RFC 9728, at /.well-known/oauth-protected-resource and …/mcp."""
    _enabled()
    return _json(
        {
            "resource": resource_url(request),
            "authorization_servers": [issuer(request)],
            "bearer_methods_supported": ["header"],
            "scopes_supported": ["mcp"],
            "resource_name": "iudb",
        }
    )


@login_not_required
@require_GET
def server_metadata(request, suffix=None):
    """RFC 8414, at /.well-known/oauth-authorization-server."""
    _enabled()
    url = request.build_absolute_uri
    return _json(
        {
            "issuer": issuer(request),
            "authorization_endpoint": url(reverse("oauth_authorize")),
            "token_endpoint": url(reverse("oauth_token")),
            "registration_endpoint": url(reverse("oauth_register")),
            "response_types_supported": ["code"],
            "grant_types_supported": ["authorization_code", "refresh_token"],
            "code_challenge_methods_supported": ["S256"],
            "token_endpoint_auth_methods_supported": ["none"],
            "scopes_supported": ["mcp"],
            "authorization_response_iss_parameter_supported": True,
            "service_documentation": url(reverse("profile")) + "#mcp",
        }
    )


# --- registration ------------------------------------------------------------------------------


def valid_redirect_uri(uri) -> bool:
    """https anywhere, http only to the own machine; no fragment."""
    if not isinstance(uri, str) or len(uri) > 500:
        return False
    parts = urlsplit(uri)
    if parts.fragment or not parts.netloc:
        return False
    if parts.scheme == "https":
        return True
    return parts.scheme == "http" and (parts.hostname or "") in LOOPBACK_HOSTS


@login_not_required
@csrf_exempt  # called by clients, not by browsers with a session
@require_POST
def register(request):
    _enabled()
    if over_limit(f"oauth-register:{client_ip(request)}", 10):
        return _oauth_error("too_many_requests", "Zu viele Registrierungen, bitte später erneut versuchen.", 429)
    try:
        data = json.loads(request.body)
    except (ValueError, UnicodeDecodeError):
        return _oauth_error("invalid_client_metadata", "Kein gültiges JSON.")
    if not isinstance(data, dict):
        return _oauth_error("invalid_client_metadata", "Kein JSON-Objekt.")
    uris = data.get("redirect_uris")
    if not isinstance(uris, list) or not uris or len(uris) > MAX_REDIRECT_URIS:
        return _oauth_error("invalid_redirect_uri", "redirect_uris fehlt oder ist zu lang.")
    if not all(valid_redirect_uri(uri) for uri in uris):
        return _oauth_error("invalid_redirect_uri", "Nur https-Adressen oder http auf localhost.")
    grant_types = data.get("grant_types") or ["authorization_code", "refresh_token"]
    if not isinstance(grant_types, list) or not set(grant_types) <= {"authorization_code", "refresh_token"}:
        return _oauth_error("invalid_client_metadata", "Nur authorization_code und refresh_token.")
    name = data.get("client_name")
    name = " ".join(name.split())[:100] if isinstance(name, str) else ""
    client = OAuthClient.register(name=name, redirect_uris=uris)
    return _json(
        {
            "client_id": client.client_id,
            "client_id_issued_at": int(client.created_at.timestamp()),
            "client_name": client.name,
            "redirect_uris": uris,
            "grant_types": ["authorization_code", "refresh_token"],
            "response_types": ["code"],
            "token_endpoint_auth_method": "none",
        },
        status=201,
    )


# --- authorization (consent page) --------------------------------------------------------------


class AuthorizeError(Exception):
    """An error shown on the page, because the client or its redirect URI cannot be trusted."""


def _check_request(request, params) -> dict:
    """Validate an authorization request. Errors about the client or the redirect URI raise
    ``AuthorizeError``; other errors are returned as ``{"redirect_error": …}`` for the client."""
    client = OAuthClient.objects.filter(client_id=params.get("client_id", "")).first()
    if client is None:
        raise AuthorizeError("Unbekannter Client. Bitte die Verbindung im Assistenten neu einrichten.")
    redirect_uri = params.get("redirect_uri") or (client.redirect_uris[0] if len(client.redirect_uris) == 1 else "")
    if redirect_uri not in client.redirect_uris:
        raise AuthorizeError("Die Weiterleitungsadresse gehört nicht zu diesem Client.")
    found = {"client": client, "redirect_uri": redirect_uri, "state": params.get("state", "")}
    if params.get("response_type") != "code":
        return {**found, "redirect_error": ("unsupported_response_type", "Nur response_type=code.")}
    challenge = params.get("code_challenge", "")
    if params.get("code_challenge_method") != "S256" or not 43 <= len(challenge) <= 128:
        return {**found, "redirect_error": ("invalid_request", "PKCE mit S256 ist nötig.")}
    resource = params.get("resource", "")
    if resource and not _same_resource(resource, request):
        return {**found, "redirect_error": ("invalid_target", "Unbekannte Ressource.")}
    return {**found, "code_challenge": challenge, "resource": resource}


def _back_to_client(request, found, **params) -> HttpResponseRedirect:
    query = {**params, "iss": issuer(request)}
    if found["state"]:
        query["state"] = found["state"]
    separator = "&" if urlsplit(found["redirect_uri"]).query else "?"
    return HttpResponseRedirect(found["redirect_uri"] + separator + urlencode(query))


@never_cache
@require_http_methods(["GET", "POST"])
def authorize(request):
    """The member sees which assistant asks for access and allows or denies it."""
    _enabled()
    params = request.GET if request.method == "GET" else request.POST
    try:
        found = _check_request(request, params)
    except AuthorizeError as error:
        return render(request, "mcp/authorize.html", {"problem": str(error)}, status=400)
    if "redirect_error" in found:
        error, description = found["redirect_error"]
        return _back_to_client(request, found, error=error, error_description=description)
    if not request.user.can_submit:
        return render(
            request, "mcp/authorize.html", {"problem": "Gäste können keine Assistenten verbinden."}, status=403
        )
    client = found["client"]
    if request.method == "POST":
        if request.POST.get("decision") != "allow":
            return _back_to_client(request, found, error="access_denied", error_description="Abgelehnt.")
        code = OAuthCode.issue(
            client=client,
            user=request.user,
            redirect_uri=found["redirect_uri"],
            code_challenge=found["code_challenge"],
            resource=found["resource"],
        )
        AuditEvent.log(request, "oauth.authorized", f"Assistent „{client.display_name}“ verbunden (MCP)")
        return _back_to_client(request, found, code=code)
    hidden = {
        key: params.get(key, "")
        for key in (
            "client_id",
            "redirect_uri",
            "response_type",
            "state",
            "code_challenge",
            "code_challenge_method",
            "resource",
            "scope",
        )
    }
    context = {
        "client": client,
        "redirect_host": urlsplit(found["redirect_uri"]).netloc,
        "hidden": hidden,
        "write": SiteSettings.load().allow_mcp_write,
    }
    return render(request, "mcp/authorize.html", context)


# --- token endpoint ----------------------------------------------------------------------------


def _pkce_ok(verifier: str, challenge: str) -> bool:
    if not 43 <= len(verifier) <= 128:
        return False
    digest = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    return secrets.compare_digest(digest, challenge)


def _client_from(request) -> OAuthClient | None:
    client_id = request.POST.get("client_id", "")
    if not client_id and request.headers.get("Authorization", "").lower().startswith("basic "):
        try:  # public clients may still send their id as HTTP basic user with an empty secret
            raw = base64.b64decode(request.headers["Authorization"][6:]).decode()
            client_id = raw.partition(":")[0]
        except (ValueError, UnicodeDecodeError):
            return None
    return OAuthClient.objects.filter(client_id=client_id).first() if client_id else None


@login_not_required
@csrf_exempt  # called by clients, not by browsers with a session
@never_cache
@require_POST
def token(request):
    _enabled()
    client = _client_from(request)
    if client is None:
        return _oauth_error("invalid_client", "Unbekannter Client.", 401)
    if over_limit(f"oauth-token:{client.pk}", 30):
        return _oauth_error("too_many_requests", "Zu viele Anfragen.", 429)
    grant_type = request.POST.get("grant_type")
    resource = request.POST.get("resource", "")
    if resource and not _same_resource(resource, request):
        return _oauth_error("invalid_target", "Unbekannte Ressource.")
    if grant_type == "authorization_code":
        return _exchange_code(request, client)
    if grant_type == "refresh_token":
        return _refresh(request, client)
    return _oauth_error("unsupported_grant_type", "Nur authorization_code und refresh_token.")


def _exchange_code(request, client):
    with transaction.atomic():
        code = (
            OAuthCode.objects.select_for_update()
            .select_related("user")
            .filter(code_hash=hash_secret(request.POST.get("code", "")), client=client)
            .first()
        )
        if code is None or code.used or code.expires_at <= timezone.now():
            return _oauth_error("invalid_grant", "Code ungültig, abgelaufen oder schon benutzt.")
        code.used = True
        code.save(update_fields=["used"])
    if request.POST.get("redirect_uri", code.redirect_uri) != code.redirect_uri:
        return _oauth_error("invalid_grant", "redirect_uri passt nicht.")
    if not _pkce_ok(request.POST.get("code_verifier", ""), code.code_challenge):
        return _oauth_error("invalid_grant", "PKCE-Prüfung fehlgeschlagen.")
    if not code.user.can_submit:
        return _oauth_error("invalid_grant", "Das Konto darf keine Assistenten verbinden.")
    _, answer = OAuthGrant.create_for(user=code.user, client=client)
    OAuthClient.objects.filter(pk=client.pk).update(last_used_at=timezone.now())
    return _json(answer)


def _refresh(request, client):
    value = request.POST.get("refresh_token", "")
    if not value.startswith(REFRESH_PREFIX):
        return _oauth_error("invalid_grant", "Refresh-Token ungültig.")
    with transaction.atomic():
        grant = (
            OAuthGrant.objects.select_for_update()
            .select_related("user")
            .filter(refresh_hash=hash_secret(value), client=client, revoked=False)
            .first()
        )
        if grant is None or grant.refresh_expires_at <= timezone.now() or not grant.user.can_submit:
            return _oauth_error("invalid_grant", "Refresh-Token ungültig, abgelaufen oder widerrufen.")
        answer = grant.rotate()
    return _json(answer)


# --- connected assistants in the profile -------------------------------------------------------


@require_POST
def grant_revoke(request, pk):
    grant = get_object_or_404(OAuthGrant, pk=pk, user=request.user, revoked=False)
    grant.revoked = True
    grant.save(update_fields=["revoked"])
    AuditEvent.log(request, "oauth.revoked", f"Assistent „{grant.client.display_name}“ getrennt (MCP)")
    messages.success(request, f"Verbindung zu „{grant.client.display_name}“ getrennt.")
    return redirect(reverse("profile") + "#mcp")
