"""Passive capture: the userscript in a member's game tab sends the game's JSON responses.

The script wraps ``fetch`` in the game tab and forwards the responses of a few GET endpoints
the game client loads anyway (see ``CAPTURE_PATHS``). It sends no request to the game of its
own, clicks nothing and never forwards game cookies (design rule 8). It authenticates with a
personal access token (``accounts.ApiToken``), since a script posting in the background has
no page with a CSRF token. Texts are stored as ``Paste`` like any other input.
"""

from __future__ import annotations

import json
import time
from urllib.parse import urlsplit

from django.conf import settings
from django.contrib.auth.decorators import login_not_required
from django.core.cache import cache
from django.core.exceptions import RequestDataTooBig
from django.http import Http404, HttpResponse, JsonResponse
from django.template.loader import render_to_string
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_POST

from accounts.models import ApiToken, AuditEvent
from core.models import SiteSettings

from .services import submit

# Paths of the game API whose GET responses the script forwards. Only endpoints iudb has a
# parser for (``ingest/parsers/api_json.py``); messages, notepad and account stay in the game.
CAPTURE_PATHS = (
    "/research",
    "/buildings",
    "/shipyard",
    "/ranking/overview",
    "/galaxies",
    "/galaxy/systems",
    "/galaxy/system",
)
# Bump when the script changes, so the userscript managers offer the update.
SCRIPT_VERSION = "1.0.0"
SOURCE = "Userscript"


def game_hosts(game_url: str) -> list[str]:
    """Hosts the game's API responses may come from: the game host with and without "www."
    and its "api." subdomain (``https://iceuniverse.de`` loads from ``api.iceuniverse.de``)."""
    host = urlsplit(game_url).netloc.removeprefix("www.")
    return [host, f"www.{host}", f"api.{host}"] if host else []


def _answer(code: int, message: str, **data) -> JsonResponse:
    return JsonResponse({"ok": 200 <= code < 300, "message": message, **data}, status=code)


def _bearer(request) -> str:
    scheme, _, value = request.headers.get("Authorization", "").partition(" ")
    return value.strip() if scheme.lower() == "bearer" else ""


def _over_limit(token: ApiToken) -> bool:
    """At most ``IUDB_CAPTURE_PER_MINUTE`` requests per token and minute (per server process)."""
    key = f"iudb-capture:{token.pk}:{int(time.time() // 60)}"
    cache.add(key, 0, timeout=120)
    try:
        count = cache.incr(key)
    except ValueError:  # expired between add and incr
        cache.set(key, 1, timeout=120)
        count = 1
    return count > settings.IUDB_CAPTURE_PER_MINUTE


@login_not_required  # authenticated by the access token, not by the session
@csrf_exempt  # no cookie is used, so there is nothing to forge
@never_cache
@require_POST
def capture(request):
    """Take one game API response from the userscript: JSON ``{"url": …, "text": …}``."""
    if not SiteSettings.load().allow_userscript:
        return _answer(403, "Das Userscript ist in iudb ausgeschaltet.", disabled=True)
    token = ApiToken.find_valid(_bearer(request))
    if token is None:
        return _answer(401, "Zugangsschlüssel ungültig oder widerrufen.")
    token.touch()
    if _over_limit(token):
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

    result = submit(text, token.user, source=SOURCE, reprocess=False)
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
            }
        ),
    }
    script = render_to_string("ingest/iudb.user.js", context)
    return HttpResponse(script, content_type="text/javascript; charset=utf-8")
