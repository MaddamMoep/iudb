import csv
from datetime import timedelta
from urllib.parse import parse_qsl

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, Max
from django.http import HttpResponse, QueryDict
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from accounts.models import AuditEvent
from accounts.permissions import submit_required
from core.models import SiteSettings
from economy.models import PlanetStatus
from fleet.models import surveys_by_coords
from ingest.models import Paste
from techtree.models import MemberPlanet
from techtree.views import queue_state
from universe.models import Reservation, SolarSystem

from .claims import ClaimError, claim, claim_all, extend, may_change, release
from .filters import PresetForm, ScanFilterForm, UnscannedFilterForm, preset_query
from .models import FilterPreset, GeoScan, Planet, ScanClaim
from .queries import scanned_planets, unscanned_planets
from .rating import WEIGHTS, gravity_note, rate, score_info


def _filtered(request):
    form = ScanFilterForm(request.GET or None, user=request.user)
    return form, form.filter(scanned_planets())


# Query parameter that shows the unfiltered list instead of loading the default preset.
SHOW_ALL = "alle"


def _preset_context(request):
    current = preset_query(request.GET)
    presets = list(FilterPreset.objects.filter(user=request.user)) if request.user.can_submit else []
    return {
        "presets": presets,
        "current_query": current,
        "current_params": parse_qsl(current),
        "current_preset": next((p for p in presets if p.query == current), None),
        "filter_active": any(name != "sort" and request.GET.get(name) for name in ScanFilterForm.base_fields),
    }


def scan_list(request):
    if not request.GET and request.user.can_submit:
        default = FilterPreset.objects.filter(user=request.user, is_default=True).first()
        # Rebuild the query from the known filter fields so the redirect stays on this page.
        query = preset_query(QueryDict(default.query)) if default else ""
        if query:
            return redirect(f"{reverse('scan_list')}?{query}")
    form, planets = _filtered(request)
    page = Paginator(planets, 100).get_page(request.GET.get("page"))
    site = SiteSettings.load()
    rows = [_rated(planet, planet.latest_geoscan, site) for planet in page]
    surveys = surveys_by_coords((p.galaxy, p.system, p.position) for p in page)
    nebulae = _nebulae({(p.galaxy, p.system) for p in page})
    for planet in page:
        planet.surveys = surveys.get((planet.galaxy, planet.system, planet.position), [])
        planet.nebula = nebulae.get((planet.galaxy, planet.system))
    context = {
        "form": form,
        "page": page,
        "rows": rows,
        "sort": request.GET.get("sort", "life"),
        "site": site,
        "weights": WEIGHTS,
        "show_all": SHOW_ALL,
        "htmx": bool(request.headers.get("HX-Request")),
        **_preset_context(request),
    }
    template = "scans/_scan_table.html" if request.headers.get("HX-Request") else "scans/scan_list.html"
    return render(request, template, context)


def _unscanned_context(request, notice=""):
    planets = unscanned_planets()
    present = set(planets.values_list("planet_type", flat=True).distinct())
    form = UnscannedFilterForm(request.GET or None, types=present, user=request.user)
    page = Paginator(form.filter(planets), 100).get_page(request.GET.get("page"))
    systems = {(p.galaxy, p.system) for p in page}
    surveys = surveys_by_coords((p.galaxy, p.system, p.position) for p in page)
    nebulae = _nebulae(systems)
    views = {
        (s.galaxy, s.system): s.scanned_at
        for s in SolarSystem.objects.filter(
            galaxy__in={g for g, _ in systems}, system__in={n for _, n in systems}, scanned_at__isnull=False
        )
    }
    free_per_system: dict[tuple, int] = {}
    for planet in page:
        key = (planet.galaxy, planet.system)
        planet.surveys = surveys.get((planet.galaxy, planet.system, planet.position), [])
        planet.nebula = nebulae.get(key)
        planet.system_seen_at = views.get(key)
        planet.claim = planet.active_claims[0] if planet.active_claims else None
        planet.claim_changeable = planet.claim is not None and may_change(planet.claim, request.user)
        if planet.claim is None:
            free_per_system[key] = free_per_system.get(key, 0) + 1
    for planet in page:
        planet.system_free = free_per_system.get((planet.galaxy, planet.system), 0)
    return {
        "form": form,
        "page": page,
        "filter_active": any(request.GET.get(name) for name in UnscannedFilterForm.base_fields),
        "htmx": bool(request.headers.get("HX-Request")),
        "back": request.GET.urlencode(),
        "notice": notice,
        "claim_days": SiteSettings.load().scan_claim_days,
    }


def unscanned_list(request):
    """Known planets of a type that can be geo-scanned, without any geo scan yet."""
    context = _unscanned_context(request)
    template = "scans/_unscanned_table.html" if context["htmx"] else "scans/unscanned_list.html"
    return render(request, template, context)


def _after_claim(request, notice: str, ok: bool):
    """Back to the list with its filters: the table alone for htmx, otherwise a redirect."""
    back = request.POST.get("back", "")
    if request.headers.get("HX-Request"):
        request.GET = QueryDict(back)
        context = _unscanned_context(request, notice=notice)
        context["notice_ok"] = ok
        return render(request, "scans/_unscanned_table.html", context)
    (messages.success if ok else messages.error)(request, notice)
    return redirect(reverse("scan_unscanned") + (f"?{back}" if back else ""))


@require_POST
@submit_required
def claim_planet(request, pk):
    planet = get_object_or_404(Planet, pk=pk)
    try:
        new = claim(planet, request.user)
    except ClaimError as error:
        return _after_claim(request, str(error), ok=False)
    AuditEvent.log(request, "scan_claim.created", f"{planet.coords} für eine Sondierung übernommen")
    return _after_claim(
        request, f"{planet.coords} übernommen bis {timezone.localtime(new.expires_at):%d.%m. %H:%M}.", ok=True
    )


@require_POST
@submit_required
def claim_system(request, galaxy, system):
    """Claim the free planets of one system that the list shows with its current filters."""
    params = QueryDict(request.POST.get("back", ""))
    planets = unscanned_planets()
    form = UnscannedFilterForm(
        params or None, types=set(planets.values_list("planet_type", flat=True)), user=request.user
    )
    shown = list(form.filter(planets).filter(galaxy=galaxy, system=system))
    new = claim_all(shown, request.user)
    if not new:
        return _after_claim(request, f"Im System {galaxy}:{system} ist kein freier Planet mehr.", ok=False)
    coords = ", ".join(claim.planet.coords for claim in new)
    AuditEvent.log(request, "scan_claim.created", f"System {galaxy}:{system} für Sondierungen übernommen: {coords}")
    return _after_claim(request, f"{len(new)} Planeten in {galaxy}:{system} übernommen.", ok=True)


def _own_claim(request, pk):
    found = get_object_or_404(ScanClaim.objects.active().select_related("planet", "user"), pk=pk)
    return found if may_change(found, request.user) else None


@require_POST
@submit_required
def claim_release(request, pk):
    found = _own_claim(request, pk)
    if found is None:
        return _after_claim(request, "Nur die eigene Übernahme oder als Admin, HP oder HC.", ok=False)
    release(found)
    AuditEvent.log(request, "scan_claim.released", f"Übernahme von {found.planet.coords} ({found.user}) freigegeben")
    return _after_claim(request, f"{found.planet.coords} freigegeben.", ok=True)


@require_POST
@submit_required
def claim_extend(request, pk):
    found = _own_claim(request, pk)
    if found is None:
        return _after_claim(request, "Nur die eigene Übernahme oder als Admin, HP oder HC.", ok=False)
    extend(found)
    AuditEvent.log(request, "scan_claim.extended", f"Übernahme von {found.planet.coords} ({found.user}) verlängert")
    return _after_claim(
        request, f"{found.planet.coords} verlängert bis {timezone.localtime(found.expires_at):%d.%m. %H:%M}.", ok=True
    )


def _nebulae(systems) -> dict:
    """(galaxy, system) -> (name, colour) of the nebula, for the systems that lie in one."""
    if not systems:
        return {}
    galaxies = {g for g, _ in systems}
    numbers = {s for _, s in systems}
    found = SolarSystem.objects.filter(galaxy__in=galaxies, system__in=numbers).exclude(feature="")
    return {(s.galaxy, s.system): s.nebula for s in found if (s.galaxy, s.system) in systems and s.nebula}


def planet_detail(request, galaxy, system, position):
    planet = get_object_or_404(Planet, galaxy=galaxy, system=system, position=position)
    scans = planet.geoscans.select_related("submitted_by", "paste").order_by("-reported_at")
    site = SiteSettings.load()
    occupation = getattr(planet, "occupation", None)
    rows = [_rated(scan, scan, site) for scan in scans]
    # the owner's own view of the planet (game API); text pages leave ``geology`` empty
    status = (
        PlanetStatus.objects.filter(galaxy=galaxy, system=system, position=position, is_latest=True)
        .select_related("user")
        .first()
    )
    # a member's own planet: its buildings and build queue from the game API
    own = (
        MemberPlanet.objects.filter(galaxy=galaxy, system=system, position=position, user__is_active=True)
        .select_related("user")
        .prefetch_related("buildings__item", "constructions__item")
        .order_by("-queue_seen_at")
        .first()
    )
    solar = SolarSystem.objects.filter(galaxy=galaxy, system=system).first()
    context = {
        "planet": planet,
        "nebula": solar.nebula if solar else None,
        "own": own,
        # what a member builds is economy data, like the page "Bauschleifen"
        "queue": queue_state(own, timezone.now())
        if own and own.queue_seen_at and request.user.can_see_economy
        else None,
        "scans": rows,
        "latest_points": rows[0][2] if rows else None,
        "gravity_note": gravity_note(rows[0][0].gravity) if rows else "",
        "occupation": occupation,
        "reservation": Reservation.objects.active().filter(planet=planet).select_related("user").first(),
        "status": status if status is not None and status.geology else None,
        "surveys": surveys_by_coords([(planet.galaxy, planet.system, planet.position)]).get(
            (planet.galaxy, planet.system, planet.position), []
        ),
    }
    return render(request, "scans/planet_detail.html", context)


def scan_csv(request):
    _, planets = _filtered(request)
    response = HttpResponse(content_type="text/csv; charset=utf-8")
    stamp = timezone.localtime().strftime("%Y-%m-%d")
    response["Content-Disposition"] = f'attachment; filename="geoscans-{stamp}.csv"'
    response.write("\ufeff")  # BOM so Excel shows umlauts correctly
    writer = csv.writer(response, delimiter=";")
    writer.writerow(
        [
            "Koordinaten",
            "Planetentyp",
            "Lebensbedingungen",
            "Bewertung",
            "Punkte",
            "Eisendichte",
            "Chemiedichte",
            "Eisdichte",
            "Gravitation",
            "Mond",
            "Besonderheiten",
            "Berichtszeit",
            "Eingefügt von",
        ]
    )
    site = SiteSettings.load()
    for planet in planets:
        scan = planet.latest_geoscan
        points = score_info(scan, site)
        writer.writerow(
            [
                planet.coords,
                scan.planet_type,
                _num(scan.life_conditions),
                rate(scan, site, points.value)[1],
                _num(points.value),
                _num(scan.iron_density),
                _num(scan.chem_density),
                _num(scan.ice_density),
                _num(scan.gravity),
                {True: "ja", False: "nein"}.get(scan.has_moon, ""),
                scan.specials,
                timezone.localtime(scan.reported_at).strftime("%d.%m.%Y %H:%M"),
                "Heimatplanet-Werte"
                if scan.homeworld_default
                else scan.submitted_by.username
                if scan.submitted_by
                else "",
            ]
        )
    return response


def _rated(obj, scan, site):
    """(object, tier, score) for a table row."""
    points = score_info(scan, site)
    return obj, rate(scan, site, points.value), points


def _num(value):
    if value is None:
        return ""
    return f"{round(value, 2):g}".replace(".", ",")


HIGHSCORE_PERIODS = [("7", "7 Tage"), ("30", "30 Tage"), ("90", "90 Tage"), ("all", "alle")]
# Parsers whose pastes count as a system view (text copy or the API's solar system JSON).
SYSTEM_VIEW_PARSERS = ["galaxy_system", "api_system"]


def highscore(request):
    """Ranking of members by submitted geo scans, system views and recognized pastes."""
    period = request.GET.get("period", "30")
    if period not in dict(HIGHSCORE_PERIODS):
        period = "30"
    pastes = Paste.objects.filter(submitted_by__isnull=False, status__in=[Paste.Status.OK, Paste.Status.PARTIAL])
    scans = GeoScan.objects.filter(submitted_by__isnull=False)
    if period != "all":
        since = timezone.now() - timedelta(days=int(period))
        pastes = pastes.filter(submitted_at__gte=since)
        scans = scans.filter(paste__submitted_at__gte=since)

    rows: dict[int, dict] = {}

    def row(user_id):
        return rows.setdefault(user_id, {"geoscans": 0, "systems": 0, "pastes": 0, "last": None})

    for user_id, count in scans.values_list("submitted_by").annotate(n=Count("pk")).order_by():
        row(user_id)["geoscans"] = count
    systems = pastes.filter(parser_key__in=SYSTEM_VIEW_PARSERS)
    for user_id, count in systems.values_list("submitted_by").annotate(n=Count("pk")).order_by():
        row(user_id)["systems"] = count
    totals = pastes.values_list("submitted_by").annotate(n=Count("pk"), last=Max("submitted_at")).order_by()
    for user_id, count, last in totals:
        row(user_id).update(pastes=count, last=last)

    users = get_user_model().objects.in_bulk(rows)
    ranking = [dict(values, user=users[pk]) for pk, values in rows.items() if pk in users]
    ranking.sort(key=lambda r: (-r["geoscans"], -r["systems"], -r["pastes"], r["user"].username.lower()))
    context = {"periods": HIGHSCORE_PERIODS, "period": period, "ranking": ranking}
    return render(request, "scans/highscore.html", context)


def _back_to_list(query):
    url = reverse("scan_list")
    return redirect(f"{url}?{query}" if query else f"{url}?{SHOW_ALL}")


@require_POST
@submit_required
def preset_save(request):
    form = PresetForm(request.POST)
    query = preset_query(request.POST)
    if not form.is_valid():
        messages.error(request, "Bitte einen Namen für den Filter angeben.")
        return _back_to_list(query)
    if len(query) > FilterPreset._meta.get_field("query").max_length:
        messages.error(request, "Dieser Filter ist zu lang zum Speichern.")
        return _back_to_list(query)
    name, is_default = form.cleaned_data["name"].strip(), form.cleaned_data["is_default"]
    with transaction.atomic():
        if is_default:
            FilterPreset.objects.filter(user=request.user, is_default=True).update(is_default=False)
        preset, created = FilterPreset.objects.update_or_create(
            user=request.user, name=name, defaults={"query": query, "is_default": is_default}
        )
    messages.success(request, f"Filter „{preset.name}“ {'gespeichert' if created else 'aktualisiert'}.")
    return _back_to_list(query)


@require_POST
@submit_required
def preset_delete(request, pk):
    preset = get_object_or_404(FilterPreset, pk=pk, user=request.user)
    preset.delete()
    messages.success(request, f"Filter „{preset.name}“ gelöscht.")
    return _back_to_list(preset_query(request.POST))


@require_POST
@submit_required
def preset_default(request, pk):
    preset = get_object_or_404(FilterPreset, pk=pk, user=request.user)
    with transaction.atomic():
        make_default = not preset.is_default
        FilterPreset.objects.filter(user=request.user, is_default=True).update(is_default=False)
        if make_default:
            preset.is_default = True
            preset.save(update_fields=["is_default"])
    if make_default:
        messages.success(request, f"„{preset.name}“ wird jetzt beim Öffnen der Scanliste geladen.")
    else:
        messages.success(request, "Kein Standardfilter mehr: die Scanliste öffnet ungefiltert.")
    return _back_to_list(preset.query)
