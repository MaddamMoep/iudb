from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from accounts.models import AuditEvent
from accounts.permissions import admin_required, submit_required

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
            result = submit(text, request.user, source=source)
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
    context = {
        "form": form,
        "results": results,
        "parsers": all_parsers(),
        "planet_hint": _needs_planet_hint(request.user),
    }
    return render(request, "ingest/paste_form.html", context)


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
    paste = get_object_or_404(Paste.objects.select_related("submitted_by"), pk=pk)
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
