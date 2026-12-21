"""OAuth for the MCP server: discovery, client registration, consent, tokens, revocation."""

import base64
import hashlib
import json
import secrets
from datetime import timedelta
from urllib.parse import parse_qs, urlsplit

import pytest
from django.core.cache import cache
from django.core.management import call_command
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from accounts.models import AuditEvent
from core.models import SiteSettings
from mcp.models import OAuthClient, OAuthCode, OAuthGrant

pytestmark = pytest.mark.django_db

CALLBACK = "https://claude.ai/api/mcp/auth_callback"
RESOURCE = "http://testserver/mcp"


@pytest.fixture(autouse=True)
def _setup():
    cache.clear()
    site = SiteSettings.load()
    site.allow_mcp = True
    site.save()
    yield
    cache.clear()


def pkce():
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    return verifier, challenge


def register(**extra):
    body = {"client_name": "Claude", "redirect_uris": [CALLBACK], **extra}
    return Client().post(reverse("oauth_register"), json.dumps(body), content_type="application/json")


def auth_params(client_id, challenge, **extra):
    return {
        "response_type": "code",
        "client_id": client_id,
        "redirect_uri": CALLBACK,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
        "state": "xyz",
        "resource": RESOURCE,
        "scope": "mcp",
        **extra,
    }


def token_request(**data):
    return Client().post(reverse("oauth_token"), data)


def mcp_ping(access):
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "ping"})
    headers = {"Authorization": f"Bearer {access}"}
    return Client().post(reverse("mcp"), body, content_type="application/json", headers=headers)


def connect(member_client):
    """The whole flow as a connector runs it: register, consent, code exchange."""
    client_id = register().json()["client_id"]
    verifier, challenge = pkce()
    allowed = member_client.post(reverse("oauth_authorize"), {**auth_params(client_id, challenge), "decision": "allow"})
    query = parse_qs(urlsplit(allowed["Location"]).query)
    tokens = token_request(
        grant_type="authorization_code",
        code=query["code"][0],
        redirect_uri=CALLBACK,
        client_id=client_id,
        code_verifier=verifier,
        resource=RESOURCE,
    ).json()
    return client_id, tokens


# --- discovery ---------------------------------------------------------------------------------


def test_discovery():
    unauthorized = Client().post(reverse("mcp"), "{}", content_type="application/json")
    assert unauthorized.status_code == 401
    challenge = unauthorized["WWW-Authenticate"]
    assert 'resource_metadata="http://testserver/.well-known/oauth-protected-resource"' in challenge

    for path in ("/.well-known/oauth-protected-resource", "/.well-known/oauth-protected-resource/mcp/"):
        meta = Client().get(path).json()
        assert meta["resource"] == RESOURCE and meta["authorization_servers"] == ["http://testserver"]

    server = Client().get("/.well-known/oauth-authorization-server").json()
    assert server["issuer"] == "http://testserver"
    assert server["authorization_endpoint"] == "http://testserver/oauth/authorize/"
    assert server["token_endpoint"] == "http://testserver/oauth/token/"
    assert server["registration_endpoint"] == "http://testserver/oauth/register/"
    assert server["code_challenge_methods_supported"] == ["S256"]
    assert server["token_endpoint_auth_methods_supported"] == ["none"]


def test_everything_is_off_without_the_setting():
    site = SiteSettings.load()
    site.allow_mcp = False
    site.save()
    assert Client().get("/.well-known/oauth-protected-resource").status_code == 404
    assert Client().get("/.well-known/oauth-authorization-server").status_code == 404
    assert register().status_code == 404


# --- registration ------------------------------------------------------------------------------


def test_register():
    answer = register()
    data = answer.json()
    assert answer.status_code == 201 and data["token_endpoint_auth_method"] == "none"
    client = OAuthClient.objects.get(client_id=data["client_id"])
    assert (client.name, client.redirect_uris) == ("Claude", [CALLBACK])


@pytest.mark.parametrize(
    "uris",
    [[], ["http://evil.example/cb"], ["javascript:alert(1)"], ["https://x.example/cb#frag"], "https://a.example"],
)
def test_register_rejects_bad_redirect_uris(uris):
    assert register(redirect_uris=uris).status_code == 400
    assert not OAuthClient.objects.exists()


def test_register_allows_loopback_and_is_rate_limited():
    assert register(redirect_uris=["http://127.0.0.1:33418/callback", "http://localhost/cb"]).status_code == 201
    codes = [register().status_code for _ in range(12)]
    assert 429 in codes


# --- consent and code exchange -----------------------------------------------------------------


def test_full_flow(member_client, member):
    client_id = register().json()["client_id"]
    verifier, challenge = pkce()
    params = auth_params(client_id, challenge)

    page = member_client.get(reverse("oauth_authorize"), params)
    content = page.content.decode()
    assert page.status_code == 200 and "Claude" in content and "claude.ai" in content
    assert "verlassen Allianzdaten die Allianz" in content and 'name="code_challenge"' in content

    allowed = member_client.post(reverse("oauth_authorize"), {**params, "decision": "allow"})
    target = urlsplit(allowed["Location"])
    query = parse_qs(target.query)
    assert f"{target.scheme}://{target.netloc}{target.path}" == CALLBACK
    assert query["state"] == ["xyz"] and query["iss"] == ["http://testserver"]
    assert AuditEvent.objects.filter(action="oauth.authorized").exists()

    exchange = {
        "grant_type": "authorization_code",
        "code": query["code"][0],
        "redirect_uri": CALLBACK,
        "client_id": client_id,
        "resource": RESOURCE,
    }
    assert token_request(**exchange, code_verifier="falsch" * 10).json()["error"] == "invalid_grant"
    # the failed try used the code up: a new one is needed
    allowed = member_client.post(reverse("oauth_authorize"), {**params, "decision": "allow"})
    exchange["code"] = parse_qs(urlsplit(allowed["Location"]).query)["code"][0]
    answer = token_request(**exchange, code_verifier=verifier)
    tokens = answer.json()
    assert answer.status_code == 200 and "no-store" in answer["Cache-Control"]
    assert tokens["token_type"] == "Bearer" and tokens["expires_in"] == 3600
    assert tokens["access_token"].startswith("iudba_") and tokens["refresh_token"].startswith("iudbr_")
    assert token_request(**exchange, code_verifier=verifier).json()["error"] == "invalid_grant"  # one use

    assert mcp_ping(tokens["access_token"]).json()["result"] == {}
    grant = OAuthGrant.objects.get()
    assert grant.user == member and grant.last_used_at is not None
    assert OAuthGrant.objects.filter(access_hash__contains=tokens["access_token"]).count() == 0  # hashed


def test_deny(member_client):
    client_id = register().json()["client_id"]
    _, challenge = pkce()
    denied = member_client.post(reverse("oauth_authorize"), {**auth_params(client_id, challenge), "decision": "deny"})
    query = parse_qs(urlsplit(denied["Location"]).query)
    assert query["error"] == ["access_denied"] and query["state"] == ["xyz"]
    assert not OAuthCode.objects.exists()


def test_consent_needs_login(client):
    client_id = register().json()["client_id"]
    _, challenge = pkce()
    response = client.get(reverse("oauth_authorize"), auth_params(client_id, challenge))
    assert response.status_code == 302 and reverse("login") in response["Location"]
    assert "code_challenge" in response["Location"]  # comes back to the consent page after login


def test_consent_errors(member_client, client, guest):
    client_id = register().json()["client_id"]
    _, challenge = pkce()
    # unknown client or foreign redirect URI: shown on the page, never redirected
    assert member_client.get(reverse("oauth_authorize"), auth_params("gibts-nicht", challenge)).status_code == 400
    foreign = auth_params(client_id, challenge, redirect_uri="https://evil.example/cb")
    assert member_client.get(reverse("oauth_authorize"), foreign).status_code == 400
    # other errors go back to the client
    plain = member_client.get(
        reverse("oauth_authorize"), auth_params(client_id, challenge, code_challenge_method="plain")
    )
    assert parse_qs(urlsplit(plain["Location"]).query)["error"] == ["invalid_request"]
    other = member_client.get(reverse("oauth_authorize"), auth_params(client_id, challenge, resource="https://x/mcp"))
    assert parse_qs(urlsplit(other["Location"]).query)["error"] == ["invalid_target"]
    # guests cannot connect
    client.force_login(guest)
    assert client.get(reverse("oauth_authorize"), auth_params(client_id, challenge)).status_code == 403


def test_consent_post_needs_csrf(member):
    browser = Client(enforce_csrf_checks=True)
    browser.force_login(member)
    client_id = register().json()["client_id"]
    _, challenge = pkce()
    response = browser.post(reverse("oauth_authorize"), {**auth_params(client_id, challenge), "decision": "allow"})
    assert response.status_code == 403 and not OAuthCode.objects.exists()


def test_expired_code(member_client):
    client_id = register().json()["client_id"]
    verifier, challenge = pkce()
    allowed = member_client.post(reverse("oauth_authorize"), {**auth_params(client_id, challenge), "decision": "allow"})
    OAuthCode.objects.update(expires_at=timezone.now() - timedelta(seconds=1))
    code = parse_qs(urlsplit(allowed["Location"]).query)["code"][0]
    answer = token_request(
        grant_type="authorization_code", code=code, redirect_uri=CALLBACK, client_id=client_id, code_verifier=verifier
    )
    assert answer.json()["error"] == "invalid_grant"


def test_token_endpoint_errors():
    assert token_request(grant_type="authorization_code", client_id="x").status_code == 401
    client_id = register().json()["client_id"]
    assert token_request(grant_type="password", client_id=client_id).json()["error"] == "unsupported_grant_type"
    assert token_request(grant_type="refresh_token", client_id=client_id, refresh_token="iudbr_x").status_code == 400


# --- refresh, expiry, revocation ---------------------------------------------------------------


def test_refresh_rotates(member_client):
    client_id, tokens = connect(member_client)
    answer = token_request(grant_type="refresh_token", refresh_token=tokens["refresh_token"], client_id=client_id)
    new = answer.json()
    assert answer.status_code == 200 and new["refresh_token"] != tokens["refresh_token"]
    assert mcp_ping(tokens["access_token"]).status_code == 401  # the old access token is gone
    assert mcp_ping(new["access_token"]).status_code == 200
    again = token_request(grant_type="refresh_token", refresh_token=tokens["refresh_token"], client_id=client_id)
    assert again.json()["error"] == "invalid_grant"  # the old refresh token is gone too
    other_client = register().json()["client_id"]
    stolen = token_request(grant_type="refresh_token", refresh_token=new["refresh_token"], client_id=other_client)
    assert stolen.json()["error"] == "invalid_grant"  # bound to its client


def test_expired_access_token(member_client):
    _, tokens = connect(member_client)
    OAuthGrant.objects.update(access_expires_at=timezone.now() - timedelta(seconds=1))
    assert mcp_ping(tokens["access_token"]).status_code == 401


def test_revoke_in_the_profile(member_client, member, make_user):
    client_id, tokens = connect(member_client)
    grant = OAuthGrant.objects.get()
    profile = member_client.get(reverse("profile")).content.decode()
    assert "Verbundene Assistenten" in profile and "Claude" in profile

    other = Client()
    other.force_login(make_user("andere"))
    assert other.post(reverse("oauth_grant_revoke", args=[grant.pk])).status_code == 404

    member_client.post(reverse("oauth_grant_revoke", args=[grant.pk]))
    assert mcp_ping(tokens["access_token"]).status_code == 401
    refresh = token_request(grant_type="refresh_token", refresh_token=tokens["refresh_token"], client_id=client_id)
    assert refresh.json()["error"] == "invalid_grant"
    assert AuditEvent.objects.filter(action="oauth.revoked").exists()


def test_member_becoming_guest_loses_access(member_client, member):
    client_id, tokens = connect(member_client)
    member.role = "guest"
    member.save()
    assert mcp_ping(tokens["access_token"]).status_code == 401
    refresh = token_request(grant_type="refresh_token", refresh_token=tokens["refresh_token"], client_id=client_id)
    assert refresh.json()["error"] == "invalid_grant"


def test_cleanup(member_client):
    connect(member_client)
    unused = OAuthClient.register(name="alt", redirect_uris=[CALLBACK])
    OAuthClient.objects.filter(pk=unused.pk).update(created_at=timezone.now() - timedelta(days=8))
    OAuthCode.objects.update(expires_at=timezone.now() - timedelta(days=2))
    call_command("cleanup", verbosity=0)
    assert not OAuthCode.objects.exists() and not OAuthClient.objects.filter(pk=unused.pk).exists()
    assert OAuthGrant.objects.count() == 1  # still connected


def test_mcp_answers_with_and_without_slash(member_client):
    """claude.ai posts to /mcp as entered; a redirect to /mcp/ would turn the POST into a GET."""
    _, tokens = connect(member_client)
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "ping"})
    headers = {"Authorization": f"Bearer {tokens['access_token']}"}
    for path in ("/mcp", "/mcp/"):
        response = Client().post(path, body, content_type="application/json", headers=headers)
        assert response.status_code == 200 and response.json()["result"] == {}
    # the resource may be named with or without the slash
    client_id = register().json()["client_id"]
    _, challenge = pkce()
    page = member_client.get(reverse("oauth_authorize"), auth_params(client_id, challenge, resource=RESOURCE + "/"))
    assert page.status_code == 200
