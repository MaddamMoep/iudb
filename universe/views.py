from collections import defaultdict
from datetime import timedelta

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.core.paginator import Paginator
from django.db.models import Count, F, Max, Prefetch, Q, Sum
from django.db.models.functions import Lower
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from accounts.models import AuditEvent
from accounts.permissions import manager_required, submit_required
from core.models import SiteSettings
from fleet.models import surveys_by_coords
from scans.models import Planet
from scans.queries import scannable_types
from scans.rating import rate

from .activity import activity_of
from .forms import (
    PLAYER_SORTS,
    STATUS_FILTER,
    AllianceStatusForm,
    PlayerFilterForm,
    PlayerMarkForm,
    RefreshForm,
    ReservationForm,
)
from .models import (
    Alliance,
    AllianceScore,
    Galaxy,
    Occupation,
    PlanetEvent,
    Player,
    PlayerScore,
    Reservation,
    SolarSystem,
)
from .refresh import refresh_list
from .reservations import ReservationError, may_change, release, reserve
from .visibility import by_system, sights, visible, watchers


def age_bucket(dt, site) -> str:
    if dt is None:
        return ""
    days = (timezone.now() - dt).total_seconds() / 86400
    if days <= site.scan_fresh_days:
        return "fresh"
    if days >= site.scan_old_days:
        return "old"
    return "medium"


# Political map: a system takes the colour of its most important relation.
POLITICAL_ORDER = ["war", "own", "ally", "nap", "neutral"]
OVERVIEW_MODES = [("alter", "Alter"), ("scans", "Scanfortschritt"), ("politik", "Diplomatie"), ("sicht", "Sichtweite")]


def scan_progress():
    """(galaxy, system) -> [scanned, total] over the free planets that can be geo-scanned."""
    scannable = scannable_types()
    progress = defaultdict(lambda: [0, 0])
    rows = Planet.objects.filter(Q(occupation__isnull=True) | Q(occupation__owner__isnull=True)).values_list(
        "galaxy", "system", "planet_type", "latest_geoscan"
    )
    for galaxy, system, planet_type, scan in rows:
        if scan is None and planet_type not in scannable:
            continue
        entry = progress[(galaxy, system)]
        entry[1] += 1
        entry[0] += scan is not None
    return progress


def scan_state(obj, progress) -> str:
    """Map colour for the scan progress: all free planets scanned, some, none; or not seen yet."""
    done, total = progress or (0, 0)
    if obj is not None and obj.scanned_at:
        if done >= total:
            return "age-fresh"
        return "age-medium" if done else "age-old"
    if done:
        return "age-medium"  # geo scans without a system view: the total is not known
    return "known" if obj is not None and obj.discovered else "unknown"


def political_state(flags, colonies) -> str:
    for state in POLITICAL_ORDER[:-1]:
        if state in flags:
            return state
    return "neutral" if colonies else ""


def universe_overview(request):
    mode = request.GET.get("ansicht", "alter")
    if mode not in dict(OVERVIEW_MODES):
        mode = "alter"
    site = SiteSettings.load()
    own_tag = site.alliance_tag
    systems = {(s.galaxy, s.system): s for s in SolarSystem.objects.all()}

    colonies = defaultdict(int)
    flags = defaultdict(set)
    for g, s, tag, status in Occupation.objects.filter(owner__isnull=False).values_list(
        "planet__galaxy", "planet__system", "owner__alliance__tag", "owner__alliance__status"
    ):
        colonies[(g, s)] += 1
        if tag and own_tag and tag.lower() == own_tag.lower():
            flags[(g, s)].add("own")
        elif status:
            flags[(g, s)].add(status)
    reserved = set(Reservation.objects.active().values_list("planet__galaxy", "planet__system"))
    geoscanned = set(Planet.objects.filter(latest_geoscan__isnull=False).values_list("galaxy", "system"))
    progress = scan_progress() if mode == "scans" else {}

    planet_max = dict(Planet.objects.values_list("galaxy").annotate(top=Max("system")))
    known = {g.number: g for g in Galaxy.objects.all()}
    # galaxies from the API list: only unlocked ones get a grid, locked ones are listed below
    galaxy_numbers = sorted({g for g, _ in systems} | set(planet_max) | {n for n, g in known.items() if g.unlocked})
    sizes = {
        galaxy: max(
            [s for g, s in systems if g == galaxy]
            + [planet_max.get(galaxy, 0), (known[galaxy].system_count or 0) if galaxy in known else 0]
        )
        for galaxy in galaxy_numbers
    }
    seen_by = by_system(sights(), sizes) if mode == "sicht" else {}
    galaxies = []
    for galaxy in galaxy_numbers:
        info, top = known.get(galaxy), sizes[galaxy]
        cells, counts = [], defaultdict(int)
        for number in range(1, top + 1):
            key = (galaxy, number)
            obj = systems.get(key)
            politics = political_state(flags.get(key, ()), colonies.get(key, 0))
            if politics:
                counts[politics] += 1
            if obj is not None and obj.scanned_at:
                state = "age-" + age_bucket(obj.scanned_at, site)
                counts["scanned"] += 1
            elif obj is not None and obj.discovered:
                state = "known"
                counts["discovered"] += 1
            else:
                state = "unknown"
            if mode == "scans":
                state = scan_state(obj, progress.get(key))
                counts[state.replace("-", "_")] += 1
            names = seen_by.get(key, ())
            if mode == "sicht":
                state = "see-me" if request.user.username in names else "see-alliance" if names else "known"
                counts[state.replace("-", "_")] += 1
                counts["see_any"] += bool(names)
            cells.append(
                {
                    "number": number,
                    "obj": obj,
                    "state": state,
                    "politics": politics,
                    "colonies": colonies.get(key, 0),
                    "flags": sorted(flags.get(key, ())),
                    "reserved": key in reserved,
                    "geo": key in geoscanned,
                    "progress": progress.get(key),
                    "seen_by": sorted(names, key=str.lower),
                }
            )
        galaxies.append({"number": galaxy, "cells": cells, "counts": counts, "size": top, "info": info})

    context = {
        "mode": mode,
        "modes": OVERVIEW_MODES,
        "galaxies": galaxies,
        "locked_galaxies": [g for n, g in sorted(known.items()) if n not in galaxy_numbers],
        "stats": {
            "players": Player.objects.count(),
            "alliances": Alliance.objects.count(),
            "colonies": sum(colonies.values()),
            "reservations": Reservation.objects.active().count(),
        },
    }
    return render(request, "universe/overview.html", context)


def _percent(part, total):
    return round(100 * part / total, 1) if total else None


def statistics(request):
    """Per galaxy: how much of it we know and who lives there. Per alliance: colonies by galaxy
    and the share of all known colonies and of all alliance points."""
    site = SiteSettings.load()
    known = {g.number: g for g in Galaxy.objects.all()}
    system_rows = SolarSystem.objects.values_list("galaxy", "system", "discovered", "scanned_at")
    colonies = list(
        Occupation.objects.filter(owner__isnull=False).values_list(
            "planet__galaxy", "planet__system", "owner_id", "owner__alliance_id"
        )
    )
    geo = dict(
        Planet.objects.filter(latest_geoscan__isnull=False).values_list("galaxy").annotate(n=Count("pk")).order_by()
    )

    per_galaxy = defaultdict(lambda: {"top": 0, "known": 0, "viewed": 0, "players": set(), "alliances": set()})
    for galaxy, system, discovered, scanned_at in system_rows:
        row = per_galaxy[galaxy]
        row["top"] = max(row["top"], system)
        row["known"] += bool(discovered or scanned_at)
        row["viewed"] += scanned_at is not None
    colony_count = defaultdict(int)
    for galaxy, system, owner, alliance in colonies:
        row = per_galaxy[galaxy]
        row["top"] = max(row["top"], system)
        row["players"].add(owner)
        if alliance:
            row["alliances"].add(alliance)
        colony_count[galaxy] += 1
    for number, info in known.items():
        if info.unlocked or number in per_galaxy:
            per_galaxy[number]["top"] = max(per_galaxy[number]["top"], info.system_count or 0)

    galaxies = []
    for number in sorted(per_galaxy):
        row = per_galaxy[number]
        size = row["top"]
        galaxies.append(
            {
                "number": number,
                "info": known.get(number),
                "size": size,
                "known": row["known"],
                "viewed": row["viewed"],
                "known_pct": _percent(row["known"], size),
                "viewed_pct": _percent(row["viewed"], size),
                "colonies": colony_count[number],
                "players": len(row["players"]),
                "alliances": len(row["alliances"]),
                "geoscans": geo.get(number, 0),
            }
        )
    totals = {key: sum(g[key] for g in galaxies) for key in ("size", "known", "viewed", "colonies", "geoscans")}
    totals["known_pct"] = _percent(totals["known"], totals["size"])
    totals["viewed_pct"] = _percent(totals["viewed"], totals["size"])
    totals["players"] = len({owner for _, _, owner, _ in colonies})
    totals["alliances"] = len({alliance for *_, alliance in colonies if alliance})

    # alliances: colonies per galaxy, shares of colonies and points
    columns = [g["number"] for g in galaxies if g["colonies"]]
    by_alliance = defaultdict(lambda: defaultdict(int))
    players_by_alliance = defaultdict(set)
    for galaxy, _, owner, alliance in colonies:
        by_alliance[alliance][galaxy] += 1
        players_by_alliance[alliance].add(owner)
    all_points = Alliance.objects.aggregate(total=Sum("points"))["total"] or 0
    alliance_objs = Alliance.objects.in_bulk([pk for pk in by_alliance if pk])
    alliances = []
    for pk, counts in by_alliance.items():
        alliance = alliance_objs.get(pk)
        total = sum(counts.values())
        alliances.append(
            {
                "alliance": alliance,
                "dip": alliance.status_for(site.alliance_tag) if alliance else "",
                "players": len(players_by_alliance[pk]),
                "colonies": total,
                "per_galaxy": [counts.get(number, 0) for number in columns],
                "colony_pct": _percent(total, len(colonies)),
                "points_pct": _percent(alliance.points or 0, all_points) if alliance and alliance.points else None,
            }
        )
    alliances.sort(
        key=lambda r: (r["alliance"] is None, -r["colonies"], r["alliance"].tag.lower() if r["alliance"] else "")
    )
    context = {"galaxies": galaxies, "totals": totals, "columns": columns, "alliances": alliances}
    return render(request, "universe/statistics.html", context)


def member_planets(request):
    """Known planets of the active members, matched by in-game name (= username, any case)."""
    members = list(get_user_model().objects.filter(is_active=True).order_by("username"))
    by_name = {member.username.lower(): member for member in members}
    occupations = (
        Occupation.objects.annotate(owner_lower=Lower("owner__name"))
        .filter(owner_lower__in=list(by_name))
        .select_related("planet", "planet__latest_geoscan", "owner")
        .order_by("planet__galaxy", "planet__system", "planet__position")
    )
    planets = defaultdict(list)
    for occupation in occupations:
        planets[by_name[occupation.owner.name.lower()].pk].append(occupation)
    found = {(s.galaxy, s.system, s.position): s for s in sights()}
    for occupation in (o for owned in planets.values() for o in owned):
        planet = occupation.planet
        occupation.sight = found.get((planet.galaxy, planet.system, planet.position))
    rows = [(member, planets.get(member.pk, [])) for member in members]
    rows.sort(key=lambda row: (not row[1], row[0].username.lower()))
    total = sum(len(found) for _, found in rows)
    return render(request, "universe/member_planets.html", {"rows": rows, "total": total})


def system_refresh(request):
    """Systems in sight whose view is old or missing: opening them in the game brings iudb up to date."""
    form = RefreshForm(request.GET or None)
    data = form.cleaned_data if form.is_valid() else {}
    days = data.get("days")
    if days is None:
        days = SiteSettings.load().scan_fresh_days
    whole_alliance = data.get("whom") == "alliance"
    found = refresh_list(request.user, days, whole_alliance)
    if data.get("sort") == "system":
        found.systems.sort(key=lambda s: (s.galaxy, s.system))
    form.fields["days"].widget.attrs["placeholder"] = SiteSettings.load().scan_fresh_days
    context = {"form": form, "found": found, "days": days, "whole_alliance": whole_alliance}
    return render(request, "universe/refresh.html", context)


def system_detail(request, galaxy, system):
    site = SiteSettings.load()
    solar = SolarSystem.objects.filter(galaxy=galaxy, system=system).select_related("scanned_by").first()
    planets = {
        p.position: p
        for p in Planet.objects.filter(galaxy=galaxy, system=system).select_related(
            "occupation__owner__alliance", "latest_geoscan"
        )
    }
    # a system without data still gets a page, so the ‹ › navigation never runs into a 404
    known = Galaxy.objects.filter(number=galaxy).values_list("system_count", flat=True).first()
    if system < 1 or (known and system > known and solar is None and not planets):
        raise Http404("Dieses System gibt es nicht.")
    reservations = {
        r.planet_id: r for r in Reservation.objects.active().filter(planet__in=planets.values()).select_related("user")
    }
    count = max([(solar.position_count or 0) if solar else 0, *planets])
    surveys = surveys_by_coords((galaxy, system, position) for position in range(1, count + 1))
    rows = []
    for position in range(1, count + 1):
        planet = planets.get(position)
        occupation = getattr(planet, "occupation", None) if planet else None
        scan = planet.latest_geoscan if planet else None
        owner = occupation.owner if occupation else None
        rows.append(
            {
                "position": position,
                "planet": planet,
                "occupation": occupation,
                "owner": owner,
                "dip": owner.alliance.status_for(site.alliance_tag) if owner and owner.alliance else "",
                "scan": scan,
                "rating": rate(scan, site) if scan else None,
                "reservation": reservations.get(planet.pk) if planet else None,
                "surveys": surveys.get((galaxy, system, position), []),
                "free": planet is not None and occupation is not None and owner is None,
            }
        )
    events = PlanetEvent.objects.filter(planet__galaxy=galaxy, planet__system=system).select_related("planet")[:20]
    context = {
        "galaxy": galaxy,
        "system": system,
        "solar": solar,
        "rows": rows,
        "events": events,
        "age": age_bucket(solar.scanned_at, site) if solar else "",
        "watchers": watchers(sights(), galaxy, system),
        "reserve_form": ReservationForm(can_choose_user=request.user.can_manage_members),
        "prev": system - 1 if system > 1 else None,
        "next": system + 1 if not known or system < known else None,
    }
    return render(request, "universe/system_detail.html", context)


def _relations(own_tag) -> dict[str, Q]:
    """Diplomacy key -> the players it covers. Every player belongs to exactly one."""
    own = Q(alliance__tag__iexact=own_tag) if own_tag else Q(pk__in=[])
    relations = {status: Q(alliance__status=status) & ~own for status in ("war", "nap", "ally")}
    neutral = Q(alliance__isnull=False, alliance__status="") & ~own
    return {**relations, "own": own, "neutral": neutral, "none": Q(alliance__isnull=True)}


def _player_groups(own_tag) -> list[dict]:
    """The known players by mark and by the diplomacy of their alliance, as links into the list."""
    relations = _relations(own_tag)
    counts = Player.objects.aggregate(
        **{f"mark_{mark}": Count("pk", filter=Q(mark=mark)) for mark in Player.Mark.values},
        **{f"status_{key}": Count("pk", filter=condition) for key, condition in relations.items()},
    )
    labels = dict(STATUS_FILTER)
    groups = [("mark", mark, label) for mark, label in Player.Mark.choices]
    groups += [("status", key, labels[key]) for key in relations]
    return [
        {"query": f"{field}={key}", "field": field, "key": key, "label": label, "count": counts[f"{field}_{key}"]}
        for field, key, label in groups
        if counts[f"{field}_{key}"]
    ]


def _player_queryset(form, own_tag, user):
    players = Player.objects.select_related("alliance").annotate(planet_count=Count("planets"))
    sort = "points"
    if form.is_valid():
        data = form.cleaned_data
        if data["q"]:
            players = players.filter(name__icontains=data["q"].strip())
        if data["alliance"]:
            players = players.filter(alliance__tag=data["alliance"])
        status = data["status"]
        if status:
            players = players.filter(_relations(own_tag)[status])
        if data["mark"]:
            players = players.exclude(mark="") if data["mark"] == "any" else players.filter(mark=data["mark"])
        if data["galaxy"] is not None:
            players = players.filter(planets__planet__galaxy=data["galaxy"]).distinct()
        if data["visible"]:
            seen = Occupation.objects.filter(visible(data["visible"], user, prefix="planet__"), owner__isnull=False)
            players = players.filter(pk__in=seen.values("owner_id"))
        sort = data.get("sort") or "points"
    order = PLAYER_SORTS.get(sort, PLAYER_SORTS["points"])
    # Names sort without regard to case: SQLite and PostgreSQL would put "hypa" after "Xer0o".
    by_name = Lower("name")
    if sort in {"points", "rank", "seen"}:
        field = order[0].lstrip("-")
        expression = F(field).desc(nulls_last=True) if order[0].startswith("-") else F(field).asc(nulls_last=True)
        # equal points (e.g. 0 for new players): the game's rank decides, then the name
        tie = [F("rank").asc(nulls_last=True)] if field == "points" else []
        return players.order_by(expression, *tie, by_name), sort
    return players.order_by(*[by_name if key == "name" else key for key in order]), sort


def player_list(request):
    site = SiteSettings.load()
    form = PlayerFilterForm(request.GET or None)
    players, sort = _player_queryset(form, site.alliance_tag, request.user)
    players = players.prefetch_related(
        Prefetch(
            "planets",
            queryset=Occupation.objects.select_related("planet").order_by(
                "planet__galaxy", "planet__system", "planet__position"
            ),
        )
    )
    wanted = form.cleaned_data["activity"] if form.is_valid() else ""
    activity = None
    if wanted or sort == "silent":  # estimated in Python, so it needs all players, not only the page
        players = list(players)
        activity = activity_of(players)
        if wanted:
            players = [p for p in players if activity[p.pk].activity == wanted]
        if sort == "silent":  # longest first, unknown last; the sort keeps the order by name
            players.sort(key=lambda p: -(activity[p.pk].without_gain or timedelta(-1)))
    page = Paginator(players, 100).get_page(request.GET.get("page"))
    if activity is None:
        activity = activity_of(page)
    members = {name.lower() for name in get_user_model().objects.values_list("username", flat=True)}
    rows = [
        (
            player,
            player.alliance.status_for(site.alliance_tag) if player.alliance else "",
            player.name.lower() in members,
            activity[player.pk],
        )
        for player in page
    ]
    context = {"form": form, "page": page, "rows": rows, "sort": sort}
    if request.headers.get("HX-Request"):
        return render(request, "universe/_player_table.html", context)
    context["groups"] = _player_groups(site.alliance_tag)
    return render(request, "universe/player_list.html", context)


def player_detail(request, pk):
    site = SiteSettings.load()
    player = get_object_or_404(Player.objects.select_related("alliance", "marked_by"), pk=pk)
    occupations = player.planets.select_related("planet", "planet__latest_geoscan").order_by(
        "planet__galaxy", "planet__system", "planet__position"
    )
    planets = [(o, rate(o.planet.latest_geoscan, site) if o.planet.latest_geoscan else None) for o in occupations]
    scores = list(PlayerScore.objects.filter(player=player, category="total").order_by("recorded_at"))
    events = PlanetEvent.objects.filter(Q(old_owner__iexact=player.name) | Q(new_owner__iexact=player.name))
    context = {
        "player": player,
        "dip": player.alliance.status_for(site.alliance_tag) if player.alliance else "",
        "activity": activity_of([player])[player.pk],
        "planets": planets,
        "scores": scores[-30:],
        "spark": _sparkline([s.points for s in scores[-30:] if s.points is not None]),
        "events": events.select_related("planet")[:30],
        "mark_form": PlayerMarkForm(instance=player) if request.user.can_manage_members else None,
    }
    return render(request, "universe/player_detail.html", context)


@require_POST
@manager_required
def player_mark(request, pk):
    """Mark a single player as enemy or friend, or take the mark away."""
    player = get_object_or_404(Player, pk=pk)
    form = PlayerMarkForm(request.POST, instance=player)
    if not form.is_valid():
        messages.error(request, "Markierung nicht gespeichert: bitte Auswahl und Notiz prüfen (höchstens 200 Zeichen).")
    elif form.has_changed():
        player = form.save(commit=False)
        player.marked_by, player.marked_at = request.user, timezone.now()
        player.save(update_fields=["mark", "mark_note", "marked_by", "marked_at"])
        AuditEvent.log(
            request,
            "player.marked",
            f"Markierung {player.name} → {player.get_mark_display() or 'keine'}",
            data={"note": player.mark_note},
        )
        messages.success(request, f"Markierung von {player.name} gespeichert.")
    return redirect(player)


def _sparkline(values, width=240, height=40):
    if len(values) < 2:
        return ""
    low, high = min(values), max(values)
    span = (high - low) or 1
    step = width / (len(values) - 1)
    return " ".join(f"{i * step:.1f},{height - (v - low) / span * (height - 4) - 2:.1f}" for i, v in enumerate(values))


def alliance_list(request):
    site = SiteSettings.load()
    alliances = Alliance.objects.annotate(
        player_count=Count("players", distinct=True), planet_count=Count("players__planets", distinct=True)
    )
    alliances = alliances.order_by(F("rank").asc(nulls_last=True), "tag")
    rows = [(a, a.status_for(site.alliance_tag)) for a in alliances]
    return render(request, "universe/alliance_list.html", {"rows": rows})


def alliance_detail(request, pk):
    site = SiteSettings.load()
    alliance = get_object_or_404(Alliance, pk=pk)
    players = (
        alliance.players.annotate(planet_count=Count("planets"))
        .prefetch_related(
            Prefetch(
                "planets",
                queryset=Occupation.objects.select_related("planet").order_by(
                    "planet__galaxy", "planet__system", "planet__position"
                ),
            )
        )
        .order_by("-points", "name")
    )
    activity = activity_of(players)
    scores = list(AllianceScore.objects.filter(alliance=alliance).order_by("recorded_at"))[-30:]
    context = {
        "ally": alliance,  # "alliance" is taken by the site settings context processor
        "scores": scores,
        "spark": _sparkline([s.points for s in scores if s.points is not None]),
        "dip": alliance.status_for(site.alliance_tag),
        "rows": [(player, activity[player.pk]) for player in players],
        "form": AllianceStatusForm(instance=alliance),
        "is_own": alliance.status_for(site.alliance_tag) == "own",
    }
    return render(request, "universe/alliance_detail.html", context)


@require_POST
@manager_required
def alliance_status(request, pk):
    alliance = get_object_or_404(Alliance, pk=pk)
    form = AllianceStatusForm(request.POST, instance=alliance)
    if form.is_valid():
        alliance = form.save(commit=False)
        alliance.status_updated_at = timezone.now()
        alliance.save()
        AuditEvent.log(
            request,
            "alliance.status",
            f"Diplomatie [{alliance.tag}] → {alliance.get_status_display()}",
            data={"note": alliance.status_note},
        )
        messages.success(request, f"Status von [{alliance.tag}] gespeichert.")
    return _back(request, alliance.get_absolute_url())


def reservation_list(request):
    now = timezone.now()
    active = Reservation.objects.active().select_related("planet", "user", "planet__latest_geoscan")
    since = now - timedelta(days=14)
    ended = (
        Reservation.objects.filter(
            Q(released_at__gte=since) | Q(released_at__isnull=True, expires_at__lte=now, expires_at__gte=since)
        )
        .select_related("planet", "user")
        .order_by("-expires_at")[:50]
    )
    return render(request, "universe/reservation_list.html", {"active": active, "ended": ended})


@require_POST
@submit_required
def reservation_create(request):
    site = SiteSettings.load()
    form = ReservationForm(request.POST, can_choose_user=request.user.can_manage_members)
    if not form.is_valid():
        messages.error(request, "Reservierung ungültig.")
        return _back(request, "reservation_list")
    planet = get_object_or_404(Planet.objects.select_related("occupation__owner"), pk=form.cleaned_data["planet"])
    user = form.cleaned_data.get("user") or request.user
    try:
        reserve(planet, user, request.user, form.cleaned_data["note"])
    except ReservationError as error:
        messages.error(request, str(error))
        return _back(request, "reservation_list")
    AuditEvent.log(request, "reservation.created", f"{planet.coords} reserviert für {user}")
    messages.success(request, f"{planet.coords} ist für {user} reserviert ({site.reservation_days} Tage).")
    return _back(request, "reservation_list")


def _own_or_manager(request, reservation):
    if not may_change(reservation, request.user):
        messages.error(request, "Nur die eigene Reservierung oder als Admin, HP oder HC.")
        return False
    return True


@require_POST
@submit_required
def reservation_release(request, pk):
    reservation = get_object_or_404(Reservation.objects.select_related("planet", "user"), pk=pk)
    if _own_or_manager(request, reservation) and reservation.is_active:
        release(reservation, request.user)
        AuditEvent.log(request, "reservation.released", f"Reservierung {reservation.planet.coords} freigegeben")
        messages.success(request, f"Reservierung für {reservation.planet.coords} freigegeben.")
    return _back(request, "reservation_list")


@require_POST
@submit_required
def reservation_extend(request, pk):
    site = SiteSettings.load()
    reservation = get_object_or_404(Reservation.objects.select_related("planet"), pk=pk)
    if _own_or_manager(request, reservation) and reservation.is_active:
        reservation.expires_at = timezone.now() + timedelta(days=site.reservation_days)
        reservation.save(update_fields=["expires_at"])
        messages.success(request, f"Reservierung für {reservation.planet.coords} verlängert.")
    return _back(request, "reservation_list")


def _back(request, fallback):
    target = request.POST.get("next", "")
    if target and url_has_allowed_host_and_scheme(target, {request.get_host()}, request.is_secure()):
        return redirect(target)
    return redirect(fallback)
