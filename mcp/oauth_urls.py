"""OAuth endpoints and discovery documents at the site root (see oauth.py)."""

from django.urls import path, re_path

from . import oauth

urlpatterns = [
    # RFC 9728: at the root and with the path of the MCP endpoint inserted
    re_path(
        r"^\.well-known/oauth-protected-resource(?P<suffix>/mcp/?)?$",
        oauth.resource_metadata,
        name="oauth_resource_metadata",
    ),
    re_path(r"^\.well-known/oauth-authorization-server(?P<suffix>/.*)?$", oauth.server_metadata),
    path("oauth/register/", oauth.register, name="oauth_register"),
    path("oauth/authorize/", oauth.authorize, name="oauth_authorize"),
    path("oauth/token/", oauth.token, name="oauth_token"),
    path("oauth/verbindungen/<int:pk>/trennen/", oauth.grant_revoke, name="oauth_grant_revoke"),
]
