"""Passive capture: the userscript in a member's game tab sends the game's JSON responses.

The script wraps ``fetch`` in the game tab and forwards the responses of a few GET endpoints
the game client loads anyway (see ``CAPTURE_PATHS``). It sends no request to the game of its
own, clicks nothing and never forwards game cookies (design rule 8). It authenticates with a
personal access token (``accounts.ApiToken``), since a script posting in the background has
no page with a CSRF token. Texts are stored as ``Paste`` like any other input.
"""

from __future__ import annotations

import json
from urllib.parse import urlsplit

from django.conf import settings
from django.contrib.auth.decorators import login_not_required
from django.core.exceptions import RequestDataTooBig
from django.http import Http404, HttpResponse, JsonResponse
from django.template.loader import render_to_string
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_POST

from accounts.models import ApiToken, AuditEvent
from core.models import SiteSettings
from core.ratelimit import over_limit

from .parsers.api_player import CAPTURE_KEY
from .services import submit

# Paths of the game API whose GET responses the script forwards. Only endpoints iudb has a
# parser for (``ingest/parsers/api_json.py``, ``api_player.py``, ``api_alliance.py``). Of the
# messages only the fleet reports are forwarded; private messages, notepad, account and the
# alliance's messages and applications stay in the game.
CAPTURE_PATHS = (
    "/research",
    "/buildings",
    "/shipyard",
    "/ranking/overview",
    "/galaxies",
    "/galaxy/systems",
    "/galaxy/system",
    "/planet",
    "/fleet",
    "/fleet/flights",
    "/messages/fleet-reports",
    "/alliances/me",
    "/alliances/diplomacy",
    "/alliances/treasury",
    "/alliances/treasury/history",
    "/alliances/tax",
    "/alliances/tax/personal",
    "/government",
    "/genetics",
    "/planet/construction-status",
    "/planet-buildings",
    "/fleet/planet-movements",
)
# Responses that do not name their planet: stored together with the path and query they came
# from (see ``ingest/parsers/api_player.py``, ``unwrap``). The response itself is kept as text.
WITH_URL = ("/planet-buildings", "/fleet/planet-movements")
# Bump when the script changes, so the userscript managers offer the update.
SCRIPT_VERSION = "1.5.0"
# The script sends each URL at most once per this many seconds: the game reloads some views in
# the background (/research about every 30 seconds) with a slightly different body each time.
SCRIPT_MIN_INTERVAL = 600
# Paths the game does not reload in the background: a changed body is sent at once, so a
# finished survey arrives when the member reopens the fleet reports or the system.
SCRIPT_INSTANT_PATHS = ("/messages/fleet-reports", "/galaxy/system")
# Paths whose unchanged body is sent again after SCRIPT_MIN_INTERVAL: iudb decides whether the
# visit counts as a new observation (``handlers.refreshes``).
SCRIPT_REPEAT_PATHS = ("/galaxy/system",)
SOURCE = "Userscript"


def game_hosts(game_url: str) -> list[str]:
    """Hosts the game's API responses may come from: the game host with and without "www."
    and its "api." subdomain (``https://iceuniverse.de`` loads from ``api.iceuniverse.de``)."""
    host = urlsplit(game_url).netloc.removeprefix("www.")
    return [host, f"www.{host}", f"api.{host}"] if host else []


def _answer(code: int, message: str, **data) -> JsonResponse:
    return JsonResponse({"ok": 200 <= code < 300, "message": message, **data}, status=code)


@login_not_required  # authenticated by the access token, not by the session
@csrf_exempt  # no cookie is used, so there is nothing to forge
@never_cache
@require_POST
def capture(request):
    """Take one game API response from the userscript: JSON ``{"url": …, "text": …}``."""
    if not SiteSettings.load().allow_userscript:
        return _answer(403, "Das Userscript ist in iudb ausgeschaltet.", disabled=True)
    token = ApiToken.from_request(request)
    if token is None:
        return _answer(401, "Zugangsschlüssel ungültig oder widerrufen.")
    token.touch()
    if over_limit(f"capture:{token.pk}", settings.IUDB_CAPTURE_PER_MINUTE):
        return _answer(429, "Zu viele Anfragen, bitte kurz warten.")
    try:
        payload = json.loads(request.body)
    except RequestDataTooBig:
        return _answer(413, "Der Text ist zu lang.")
    except (ValueError, UnicodeDecodeError):
        return _answer(400, "Ungültige Anfrage (kein JSON).")
    if not isinstance(payload, dict):
        return _answer(400, "Ungültige Anfrage (kein JSON-Objekt).")
    text, url = payload.get("text"), payload.get("url")
    if not isinstance(text, str) or not text.strip():
        return _answer(400, "Kein Text.")
    if len(text) > settings.IUDB_MAX_PASTE_CHARS:
        return _answer(413, "Der Text ist zu lang.")
    page = urlsplit(url if isinstance(url, str) else "")
    if page.path not in CAPTURE_PATHS:
        return _answer(400, "Diese Spielseite nimmt iudb per Userscript nicht an.")

    if page.path in WITH_URL:
        source_url = page.path + (f"?{page.query}" if page.query else "")
        text = json.dumps({CAPTURE_KEY: {"url": source_url}, "response": text}, ensure_ascii=False)
    result = submit(text, token.user, source=SOURCE, live=True)
    token.touch_capture()  # also for known texts: the monitoring only asks whether the hook still works
    paste = result.paste
    if not result.already_known:
        AuditEvent.log(
            request,
            "paste.submitted",
            f"Text #{paste.pk} per Userscript ({page.path}): {paste.parser_key or 'nicht erkannt'}"[:250],
            user=token.user,
        )
    message = "Schon bekannt." if result.already_known else f"Gespeichert: {paste.get_status_display()}."
    return _answer(
        200,
        message,
        paste=paste.pk,
        parser=paste.parser_key or "",
        status=paste.status,
        already_known=result.already_known,
    )


@login_not_required  # contains no secret; userscript managers fetch updates without a session
@require_GET
def userscript(request):
    """The userscript with this iudb's address and the game's hosts filled in."""
    site = SiteSettings.load()
    hosts = game_hosts(site.game_url)
    if not site.allow_userscript or not hosts:
        raise Http404
    scheme = urlsplit(site.game_url).scheme or "https"
    script_url = request.build_absolute_uri(reverse("userscript"))
    context = {
        "version": SCRIPT_VERSION,
        "name": " ".join(f"iudb – passives Erfassen ({site.alliance_tag or site.alliance_name or 'iudb'})".split()),
        "matches": [f"{scheme}://{host}/*" for host in hosts[:2]],
        "connect": urlsplit(script_url).hostname,
        "script_url": script_url,
        "config": json.dumps(
            {
                "captureUrl": request.build_absolute_uri(reverse("capture")),
                "profileUrl": request.build_absolute_uri(reverse("profile")),
                "hosts": hosts,
                "paths": list(CAPTURE_PATHS),
                "minInterval": SCRIPT_MIN_INTERVAL,
                "instantPaths": list(SCRIPT_INSTANT_PATHS),
                "repeatPaths": list(SCRIPT_REPEAT_PATHS),
            }
        ),
    }
    script = render_to_string("ingest/iudb.user.js", context)
    return HttpResponse(script, content_type="text/javascript; charset=utf-8")
