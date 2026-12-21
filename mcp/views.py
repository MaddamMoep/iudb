"""MCP endpoint: lets a member ask iudb from an AI assistant (Model Context Protocol).

Stateless "streamable HTTP" transport with plain JSON answers: every JSON-RPC request is one
POST and gets one JSON response; notifications get 202 without a body. No server-sent events,
no sessions. Authenticated by a personal access token (``Authorization: Bearer iudb_…``), the
same as the userscript, or by an OAuth access token of a connected assistant (``oauth.py``);
the tools read, and if the settings allow it write, with that member's rights (see ``tools.py``).
"""

from __future__ import annotations

import json
import logging
from urllib.parse import urlsplit

from django.conf import settings
from django.contrib.auth.decorators import login_not_required
from django.http import HttpResponse, JsonResponse
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt

from accounts.models import ApiToken
from core.models import SiteSettings
from core.ratelimit import over_limit
from core.version import iudb_version

from .models import OAuthGrant
from .oauth import resource_metadata_url
from .tools import TOOLS, Context, ToolError

log = logging.getLogger(__name__)

# Newest first; the answer to "initialize" repeats the client's version if it is known.
PROTOCOL_VERSIONS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")

INSTRUCTIONS = (
    "iudb ist die Datenbank einer Allianz im Browserspiel IceUniverse. Koordinaten schreibt man "
    "Galaxie:System:Position, z. B. 3:42:3. Die Werte stammen aus Spielseiten, die Mitglieder eingefügt haben, "
    "und können veraltet sein; das Datum steht jeweils dabei. Antworte auf Deutsch und verlinke Planeten, Spieler "
    "und Bestellungen mit der url aus den Ergebnissen."
)

# JSON-RPC error codes
PARSE_ERROR, INVALID_REQUEST, METHOD_NOT_FOUND, INVALID_PARAMS = -32700, -32600, -32601, -32602


def _error(request_id, code: int, message: str) -> dict:
    return {"jsonrpc": "2.0", "id": request_id, "error": {"code": code, "message": message}}


def _result(request_id, result: dict) -> dict:
    return {"jsonrpc": "2.0", "id": request_id, "result": result}


def _http_error(status: int, message: str, request=None) -> JsonResponse:
    response = JsonResponse(_error(None, INVALID_REQUEST, message), status=status)
    if status == 401:
        # tells OAuth clients where to find the authorization server (RFC 9728)
        response["WWW-Authenticate"] = (
            f'Bearer realm="iudb", resource_metadata="{resource_metadata_url(request)}", scope="mcp"'
        )
    return response


def _authenticate(request):
    """(member, rate-limit key) for a personal access token or an OAuth access token, or None."""
    scheme, _, value = request.headers.get("Authorization", "").partition(" ")
    if scheme.lower() != "bearer":
        return None
    value = value.strip()
    token = ApiToken.find_valid(value)
    if token is not None:
        token.touch()
        return token.user, f"token:{token.pk}"
    grant = OAuthGrant.find_access(value)
    if grant is not None:
        grant.touch()
        return grant.user, f"grant:{grant.pk}"
    return None


def _origin_ok(request) -> bool:
    """Browsers send Origin; only this site may call from a page (protection against DNS rebinding).
    Assistants and bridges send none."""
    origin = request.headers.get("Origin")
    return not origin or urlsplit(origin).netloc == request.get_host()


def _initialize(params: dict) -> dict:
    wanted = params.get("protocolVersion") if isinstance(params, dict) else None
    return {
        "protocolVersion": wanted if wanted in PROTOCOL_VERSIONS else PROTOCOL_VERSIONS[0],
        "capabilities": {"tools": {"listChanged": False}},
        "serverInfo": {"name": "iudb", "title": "iudb", "version": iudb_version()},
        "instructions": INSTRUCTIONS,
    }


def _call_tool(ctx: Context, params: dict) -> dict:
    name = params.get("name")
    arguments = params.get("arguments") or {}
    tool = TOOLS.get(name)
    if tool is None:
        raise LookupError(f"Unbekanntes Tool: {name}")
    if not tool.available(ctx):
        return {
            "content": [{"type": "text", "text": "Schreiben per KI-Assistent ist in iudb nicht erlaubt."}],
            "isError": True,
        }
    if not isinstance(arguments, dict):
        raise TypeError("arguments muss ein Objekt sein.")
    unknown = set(arguments) - set(tool.schema["properties"])
    try:
        if unknown:
            raise ToolError("Unbekannte Argumente: " + ", ".join(sorted(unknown)))
        data = tool.run(ctx, arguments)
    except ToolError as error:
        return {"content": [{"type": "text", "text": str(error)}], "isError": True}
    text = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    return {"content": [{"type": "text", "text": text}], "structuredContent": data, "isError": False}


def _handle(message, ctx: Context) -> dict | None:
    """Answer one JSON-RPC message; None for a notification."""
    if not isinstance(message, dict) or message.get("jsonrpc") != "2.0" or not isinstance(message.get("method"), str):
        return _error(message.get("id") if isinstance(message, dict) else None, INVALID_REQUEST, "Ungültige Anfrage.")
    if "id" not in message:
        return None  # notification, e.g. notifications/initialized
    request_id, method, params = message["id"], message["method"], message.get("params") or {}
    if method == "initialize":
        return _result(request_id, _initialize(params))
    if method == "ping":
        return _result(request_id, {})
    if method == "tools/list":
        return _result(request_id, {"tools": [tool.describe() for tool in TOOLS.values() if tool.available(ctx)]})
    if method == "tools/call":
        try:
            return _result(request_id, _call_tool(ctx, params if isinstance(params, dict) else {}))
        except (LookupError, TypeError) as error:
            return _error(request_id, INVALID_PARAMS, str(error))
    return _error(request_id, METHOD_NOT_FOUND, f"Methode nicht unterstützt: {method}")


@login_not_required  # authenticated by the access token, not by the session
@csrf_exempt  # no cookie is used, so there is nothing to forge
@never_cache
def endpoint(request):
    if request.method != "POST":
        # no server-sent event stream and no sessions in this stateless server
        response = HttpResponse(status=405)
        response["Allow"] = "POST"
        return response
    if not SiteSettings.load().allow_mcp:
        return _http_error(403, "Der MCP-Zugang ist in iudb ausgeschaltet.")
    if not _origin_ok(request):
        return _http_error(403, "Fremder Origin.")
    found = _authenticate(request)
    if found is None:
        return _http_error(401, "Zugangsschlüssel ungültig, abgelaufen oder widerrufen.", request)
    user, key = found
    if over_limit(f"mcp:{key}", settings.IUDB_MCP_PER_MINUTE):
        return _http_error(429, "Zu viele Anfragen, bitte kurz warten.")
    try:
        message = json.loads(request.body)
    except (ValueError, UnicodeDecodeError):
        return JsonResponse(_error(None, PARSE_ERROR, "Kein gültiges JSON."), status=400)

    ctx = Context(user=user, site=SiteSettings.load(), base_url=request.build_absolute_uri, request=request)
    if isinstance(message, list):  # batches (older protocol versions)
        answers = [answer for answer in (_handle(m, ctx) for m in message) if answer is not None]
        return JsonResponse(answers, safe=False) if answers else HttpResponse(status=202)
    answer = _handle(message, ctx)
    if answer is None:
        return HttpResponse(status=202)
    if "result" in answer and message.get("method") == "tools/call":
        log.info("mcp tool=%s user=%s", (message.get("params") or {}).get("name"), user.username)
    return JsonResponse(answer)
