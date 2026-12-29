import json
from urllib.parse import urlsplit

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_not_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_POST

from accounts.models import AuditEvent
from accounts.permissions import admin_required, submit_required
from core.models import SiteSettings

from .forms import PasteForm
from .models import Paste
from .parsers.base import all_parsers
from .parsers.util import parse_coords
from .services import process, submit


def _needs_planet_hint(user) -> bool:
    """True if iudb knows no planet of the member: no home planet in the profile and no stored
    planet status. The compact sidebar of the game names no planet, so its data would be skipped."""
    return not parse_coords(user.home_planet) and not user.planet_statuses.exists()


@submit_required
def paste_new(request):
    form = PasteForm(request.POST or None, request.FILES or None)
    results = []
    if request.method == "POST" and form.is_valid():
        for source, text in form.texts():
            result = submit(text, request.user, source=source, entered_by=request.acting_admin)
            results.append(result)
            if not result.already_known:
                how = "eingefügt" if source == "Eingefügter Text" else f"hochgeladen ({source})"
                AuditEvent.log(
                    request,
                    "paste.submitted",
                    f"Text #{result.paste.pk} {how}: {result.paste.parser_key or 'nicht erkannt'}"[:250],
                )
        # show an empty form right away, so the next page can be pasted without another click
        form = PasteForm()
    site = SiteSettings.load()
    context = {
        "form": form,
        "results": results,
        "parsers": all_parsers(),
        "planet_hint": _needs_planet_hint(request.user),
        "bookmarklet_code": bookmarklet_code(request) if site.allow_bookmarklet else "",
    }
    return render(request, "ingest/paste_form.html", context)


def game_origins(game_url: str) -> list[str]:
    """Origins of the game a bookmarklet message may come from: the game URL with and without "www."."""
    parts = urlsplit(game_url)
    if not parts.scheme or not parts.netloc:
        return []
    host = parts.netloc.removeprefix("www.")
    return [f"{parts.scheme}://{host}", f"{parts.scheme}://www.{host}"]


def bookmarklet_code(request) -> str:
    """The bookmarklet "An iudb senden" as a javascript: URL.

    Clicked in the game tab, it opens the iudb popup and hands it the page text by postMessage,
    once the popup reports ready. The text never leaves the browser except to iudb, the member
    triggers every send, and the POST comes from the iudb page itself with a CSRF token: no
    token in the bookmarklet and no cross-site cookie are needed. Contains no "%" on purpose,
    since browsers URL-decode javascript: URLs.
    """
    url = request.build_absolute_uri(reverse("bookmarklet"))
    origin = "{0.scheme}://{0.netloc}".format(urlsplit(url))
    return (
        "javascript:(function(){"
        f"var u={json.dumps(url)},o={json.dumps(origin)},t=document.body.innerText;"
        "if(!t.trim()){alert('Auf dieser Seite ist kein Text.');return;}"
        "var w=window.open(u,'iudb','width=560,height=680');"
        "if(!w){alert('iudb: Das Fenster wurde blockiert. Bitte Pop-ups für das Spiel erlauben.');return;}"
        "function h(e){if(e.source!==w||e.origin!==o||e.data!=='iudb-ready')return;"
        "window.removeEventListener('message',h);"
        "w.postMessage({type:'iudb-page',text:t,url:location.href},o);}"
        "window.addEventListener('message',h);"
        "})();"
    )


@login_not_required  # answers with a hint instead of the login page, which would cut the link to the game tab
@never_cache
@require_http_methods(["GET", "POST"])
def bookmarklet(request):
    """Popup the bookmarklet opens from a game tab.

    GET shows a waiting page whose script takes the page text from the game tab (only from the
    game's origin and only from the window that opened it) and submits it with this page's CSRF
    token. POST stores and parses it like the paste page.
    """
    site = SiteSettings.load()
    user = request.user
    context = {
        "origins": game_origins(site.game_url),
        "problem": "",
        "result": None,
        "max_chars": f"{settings.IUDB_MAX_PASTE_CHARS:,}".replace(",", "."),
    }
    if not site.allow_bookmarklet:
        context["problem"] = "disabled"
    elif not user.is_authenticated:
        context["problem"] = "login"
    elif not user.can_submit:
        context["problem"] = "guest"
    elif request.method == "POST":
        text = request.POST.get("text", "")
        if not text.strip():
            context["problem"] = "empty"
        elif len(text) > settings.IUDB_MAX_PASTE_CHARS:
            context["problem"] = "too_long"
        else:
            result = submit(text, user, source="Bookmarklet")
            context["result"] = result
            if not result.already_known:
                page = urlsplit(request.POST.get("url", "")).path[:80]
                AuditEvent.log(
                    request,
                    "paste.submitted",
                    f"Text #{result.paste.pk} per Bookmarklet ({page or '?'}): "
                    f"{result.paste.parser_key or 'nicht erkannt'}"[:250],
                )
    response = render(request, "ingest/bookmarklet.html", context)
    # Django sends "same-origin" by default, which would cut the popup off from the game tab
    # that opened it (window.opener), so the page text could not arrive.
    response["Cross-Origin-Opener-Policy"] = "unsafe-none"
    return response


def paste_list(request):
    pastes = Paste.objects.select_related("submitted_by").defer("text_plain", "text_zlib")
    if not request.user.is_alliance_admin:
        pastes = pastes.filter(submitted_by=request.user)
    status = request.GET.get("status")
    if status in Paste.Status.values:
        pastes = pastes.filter(status=status)
    page = Paginator(pastes, 50).get_page(request.GET.get("page"))
    return render(request, "ingest/paste_list.html", {"page": page, "statuses": Paste.Status.choices})


def paste_detail(request, pk):
    paste = get_object_or_404(Paste.objects.select_related("submitted_by", "entered_by"), pk=pk)
    if not request.user.is_alliance_admin and paste.submitted_by_id != request.user.pk:
        raise PermissionDenied
    return render(request, "ingest/paste_detail.html", {"paste": paste, "parsers": all_parsers()})


@admin_required
@require_POST
def paste_reparse(request, pk):
    paste = get_object_or_404(Paste, pk=pk)
    parser_key = request.POST.get("parser") or None
    process(paste, parser_key=parser_key)
    AuditEvent.log(request, "paste.reparsed", f"Text #{paste.pk} neu ausgewertet ({paste.parser_key})")
    messages.success(request, f"Neu ausgewertet: {paste.get_status_display()}.")
    return redirect("paste_detail", pk=paste.pk)


@admin_required
@require_POST
def paste_delete(request, pk):
    paste = get_object_or_404(Paste, pk=pk)
    AuditEvent.log(request, "paste.deleted", f"Text #{paste.pk} samt daraus erzeugten Scans gelöscht")
    paste.delete()
    messages.success(request, "Text und daraus erzeugte Scans gelöscht.")
    return redirect("paste_list")
