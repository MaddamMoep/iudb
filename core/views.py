import hmac
from datetime import timedelta

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_not_required
from django.http import Http404, HttpResponse
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache

from accounts.models import AuditEvent
from accounts.permissions import admin_required
from fleet import strike
from fleet.defense import alerts
from fleet.incoming import incoming
from ingest.models import Paste
from logistics.models import Order
from planning.team import open_goals_of
from scans.models import GeoScan, Planet
from scans.queries import best_free_planets, rated_scans
from techtree.models import OwnedTech, TechItem
from universe.models import Alliance, Player, Reservation
from universe.refresh import refresh_list

from .forms import SiteSettingsForm
from .metrics import render_metrics
from .models import SiteSettings

# How long the start page tells a member that an admin acted for them.
ACTED_FOR_DAYS = 7


def _acted_for(request) -> list[AuditEvent]:
    """When admins acted for the member in the last days, for the member's own eyes."""
    if request.acting_admin is not None:
        return []
    since = timezone.now() - timedelta(days=ACTED_FOR_DAYS)
    events = AuditEvent.objects.filter(user=request.user, action="acting.started", created_at__gte=since)
    return list(events.select_related("acting_admin")[:5])


def home(request):
    """Start page: key figures, best free planets, newest scans and recent activity."""
    known = TechItem.objects.filter(is_placeholder=False).count()
    owned = OwnedTech.objects.filter(user=request.user).count()
    recent_pastes = list(Paste.objects.select_related("submitted_by").order_by("-submitted_at")[:8])
    can_submit = request.user.can_submit
    context = {
        "stale_systems": len(refresh_list(request.user, SiteSettings.load().scan_fresh_days).systems)
        if can_submit
        else 0,
        "acted_for_me": _acted_for(request),
        "threats": [f for f in incoming(timezone.now()) if f.suspicious] if request.user.can_see_economy else [],
        "attacks": alerts(request.user) if request.user.can_see_economy else [],
        "strikes": strike.alerts(request.user, timezone.now()) if can_submit else [],
        "team_goals": open_goals_of(request.user, timezone.now()) if can_submit else [],
        "planet_count": Planet.objects.count(),
        "geoscan_count": GeoScan.objects.surveyed().count(),
        "geoscans_week": GeoScan.objects.surveyed()
        .filter(paste__submitted_at__gte=timezone.now() - timedelta(days=7))
        .count(),
        "techitem_count": known,
        "owned_count": owned,
        "owned_percent": min(100, round(100 * owned / known)) if known else 0,
        "player_count": Player.objects.count(),
        "alliance_count": Alliance.objects.count(),
        "open_orders": Order.objects.filter(status=Order.Status.OPEN).count(),
        "best_free": best_free_planets(request.user),
        "recent_scans": rated_scans(
            GeoScan.objects.surveyed().select_related("planet", "submitted_by").order_by("-reported_at")[:6]
        ),
        "recent_pastes": recent_pastes,
        "last_paste": recent_pastes[0] if recent_pastes else None,
        "my_reservations": Reservation.objects.active()
        .filter(user=request.user)
        .select_related("planet")
        .order_by("expires_at")[:5],
    }
    return render(request, "core/home.html", context)


@admin_required
def site_settings(request):
    obj = SiteSettings.load()
    form = SiteSettingsForm(request.POST or None, instance=obj)
    if request.method == "POST" and form.is_valid():
        form.save()
        AuditEvent.log(request, "settings.changed", "Einstellungen geändert", data=form.cleaned_data)
        messages.success(request, "Einstellungen gespeichert.")
        return redirect("site_settings")
    return render(request, "core/settings.html", {"form": form})


@login_not_required
def healthz(request):
    return HttpResponse("ok", content_type="text/plain")


@login_not_required
@never_cache
def metrics(request):
    """Prometheus metrics. Off unless IUDB_METRICS_TOKEN is set; then a bearer token is required.

    Answers 404 both when disabled and for a wrong token, so the endpoint does not reveal itself.
    """
    token = settings.IUDB_METRICS_TOKEN
    if not token:
        raise Http404
    header = request.headers.get("Authorization", "")
    scheme, _, given = header.partition(" ")
    if scheme.lower() != "bearer" or not hmac.compare_digest(given.strip().encode(), token.encode()):
        raise Http404
    return HttpResponse(render_metrics(), content_type="text/plain; version=0.0.4; charset=utf-8")
