"""Tools of the MCP server.

Each tool is a function ``(ctx, args) -> dict`` registered with ``@tool``. It reads with the
rights of the token's member and reuses the querysets and filter forms of the pages, so the
assistant sees what the member sees on the site. Write tools (``write=True``) are offered only
when the setting allows them and the member may submit; they reuse the services of the pages
and log to the audit log like them. Keys are English identifiers; values and
labels are German like the site. A tool raises ``ToolError`` with a German message for wrong
input; the endpoint turns it into a tool result with ``isError``.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import timedelta

from django.conf import settings
from django.db.models import Prefetch, Q
from django.urls import reverse
from django.utils import timezone

from accounts.models import Absence, AuditEvent
from core.models import SiteSettings
from economy.models import (
    CREDIT_DETAILS,
    NEARLY_FULL,
    PLAYER_WIDE,
    PlanetStatus,
    TreasurySnapshot,
    TreasuryTransaction,
    member_totals,
    player_amounts,
)
from fleet.defense import flights_to, pledge_states
from fleet.incoming import incoming
from fleet.models import Attack, FleetSnapshot, Flight, PlanetWatch, ShipOrder, Yard, surveys_by_coords
from ingest.parsers.util import format_coords, parse_coords
from ingest.services import submit
from logistics.booking import BookingError, book_claim, book_delivery
from logistics.incoming import shipments_by_order
from logistics.models import Offer, OfferClaim, OfferLine, Order, OrderLine
from logistics.views import TRANSFER_PERIODS, period_start, transfer_rankings
from scans.filters import PROPERTY_FILTERS, SORTS, ScanFilterForm, UnscannedFilterForm
from scans.models import Planet, ScanClaim
from scans.queries import scanned_planets, unscanned_planets
from scans.rating import rate, score_info
from techtree.costs import government_factors, member_government
from techtree.graph import plan_for
from techtree.models import MemberPlanet, OwnedTech, PlanetBuilding, TechItem
from techtree.views import queue_state
from universe.activity import ACTIVE, INACTIVE, QUIET, UNKNOWN, Activity, activity_of, newest_ranking
from universe.models import Alliance, AllianceScore, Occupation, Player, PlayerScore, Reservation, SolarSystem
from universe.reservations import ReservationError, may_change, release, reserve
from universe.visibility import sights, watchers

MAX_LIMIT = 50


class ToolError(Exception):
    """Wrong input or nothing found; the message goes to the assistant."""


@dataclass
class Context:
    user: object
    site: SiteSettings
    base_url: Callable[[str], str]  # absolute URL for a site path
    request: object = None  # for the audit log (IP address)

    @property
    def may_write(self) -> bool:
        return self.site.allow_mcp_write and self.user.can_submit


@dataclass
class Tool:
    name: str
    title: str
    description: str
    schema: dict
    run: Callable[[Context, dict], dict]
    write: bool = False
    idempotent: bool = True

    def describe(self) -> dict:
        annotations = {"readOnlyHint": not self.write, "openWorldHint": False}
        if self.write:
            annotations.update(destructiveHint=False, idempotentHint=self.idempotent)
        return {
            "name": self.name,
            "title": self.title,
            "description": self.description,
            "inputSchema": self.schema,
            "annotations": annotations,
        }

    def available(self, ctx: Context) -> bool:
        return not self.write or ctx.may_write


TOOLS: dict[str, Tool] = {}


def tool(
    name: str,
    title: str,
    description: str,
    properties: dict,
    required: tuple = (),
    write: bool = False,
    idempotent: bool = True,
):
    def register(func):
        schema = {"type": "object", "properties": properties, "additionalProperties": False}
        if required:
            schema["required"] = list(required)
        TOOLS[name] = Tool(name, title, description, schema, func, write, idempotent)
        return func

    return register


# --- helpers -----------------------------------------------------------------------------------


def _round(n: float | None, digits: int = 1):
    return None if n is None else round(n, digits)


def _date(value):
    return timezone.localtime(value).strftime("%Y-%m-%d %H:%M") if value else None


def _limit(args: dict, default: int = 20) -> int:
    value = args.get("limit", default)
    if not isinstance(value, int) or value < 1:
        raise ToolError("limit muss eine positive ganze Zahl sein.")
    return min(value, MAX_LIMIT)


def _coords(args: dict, key: str = "coords") -> tuple[int, int, int]:
    found = parse_coords(str(args.get(key) or ""))
    if found is None:
        raise ToolError(f"{key}: Koordinaten wie 3:42:3 angeben.")
    return found


def _owner(occupation) -> dict | None:
    if occupation is None or occupation.owner is None:
        return None
    player = occupation.owner
    return {"player": player.name, "alliance": player.alliance.tag if player.alliance else None}


def _reservation(planet) -> dict | None:
    reservations = getattr(planet, "active_reservations", None)
    if reservations is None:
        reservations = list(Reservation.objects.active().filter(planet=planet).select_related("user"))
    if not reservations:
        return None
    first = reservations[0]
    return {"member": first.user.username if first.user else None, "until": _date(first.expires_at)}


def _scan(scan, site) -> dict:
    points = score_info(scan, site)
    _, label = rate(scan, site, points.value)
    return {
        "reported_at": _date(scan.reported_at),
        "planet_type": scan.planet_type,
        "life_conditions": _round(scan.life_conditions),
        "score": _round(points.value),
        "rating": label,
        "iron_density": _round(scan.iron_density),
        "chem_density": _round(scan.chem_density),
        "ice_density": _round(scan.ice_density),
        "ice_amount": scan.ice_amount,
        "gravity": _round(scan.gravity, 2),
        "moon": scan.has_moon,
        "specials": scan.specials or None,
        "submitted_by": scan.submitted_by.username if scan.submitted_by else None,
        "homeworld_default": scan.homeworld_default,
    }


def _form_error(form) -> ToolError:
    parts = [f"{name}: {' '.join(errors)}" for name, errors in form.errors.items()]
    return ToolError("Ungültige Filter – " + "; ".join(parts))


# --- scans and planets -------------------------------------------------------------------------

SCAN_FILTERS = {
    "galaxy": {"type": "integer", "description": "Galaxie"},
    "system_from": {"type": "integer", "description": "System von"},
    "system_to": {"type": "integer", "description": "System bis"},
    "planet_type": {"type": "string", "description": "Planetentyp, z. B. Gesteinsplanet"},
    "min_life": {"type": "integer", "description": "Lebensbedingungen ab (%)"},
    "rating": {
        "type": "string",
        "enum": ["outstanding", "very-good", "medium", "weak", "ice"],
        "description": "Bewertung: herausragend, sehr gut oder besser, mittel oder besser, schwach, Eisquelle",
    },
    "min_score": {"type": "integer", "description": "Punkte der Bewertung ab"},
    "min_iron": {"type": "integer", "description": "Eisendichte ab (%)"},
    "min_chem": {"type": "integer", "description": "Chemiedichte ab (%)"},
    "min_icedens": {"type": "integer", "description": "Eisdichte ab (%)"},
    "grav_from": {"type": "number", "description": "Gravitation von"},
    "grav_to": {"type": "number", "description": "Gravitation bis"},
    "special": {"type": "string", "description": "Besonderheit enthält, z. B. Gold"},
    "must": {
        "type": "array",
        "items": {"type": "string"},
        "description": 'Planet hat alle diese Besonderheiten oder Nebel, z. B. ["Gold", "Planetarer Ring"]',
    },
    "without": {
        "type": "array",
        "items": {"type": "string"},
        "description": 'Planet hat keine dieser Besonderheiten oder Nebel, z. B. ["Instabiler Kern", "Roter Nebel"]',
    },
    "moon": {"type": "boolean", "description": "mit (true) oder ohne (false) Mond"},
    "max_age": {"type": "integer", "description": "Scan höchstens so viele Tage alt"},
    "occupancy": {
        "type": "string",
        "enum": ["free", "unreserved", "taken"],
        "description": "free: nicht besiedelt; unreserved: frei und nicht reserviert; taken: besiedelt",
    },
    "visible": {
        "type": "string",
        "enum": ["me", "alliance"],
        "description": "in Sichtweite: me: eines meiner Planeten; alliance: irgendeines Mitglieds",
    },
    "fits_me": {"type": "boolean", "description": "nur Planeten, deren Gravitation ich besiedeln kann (Profil)"},
    "sort": {"type": "string", "enum": list(SORTS), "description": "Sortierung, Standard: life"},
    "limit": {"type": "integer", "description": f"höchstens so viele Treffer (Standard 20, max. {MAX_LIMIT})"},
}


@tool(
    "search_scans",
    "Geoscans suchen",
    "Sucht Planeten mit Geoscan wie die Scanliste von iudb: Filter nach Galaxie, Systembereich, Typ, Bewertung, "
    "Dichten, Gravitation, Besonderheiten, Mond, Alter und Besiedlung. Liefert je Planet die Werte des neuesten "
    "Scans, Besitzer und Reservierung.",
    SCAN_FILTERS,
)
def search_scans(ctx: Context, args: dict) -> dict:
    data = {}
    for name, value in args.items():
        if name == "limit":
            continue
        if name in PROPERTY_FILTERS:
            data[name] = [str(v) for v in value] if isinstance(value, list) else [str(value)]
            continue
        if isinstance(value, bool):
            value = ("1" if value else "0") if name == "moon" else ("on" if value else "")
        data[name] = str(value)
    form = ScanFilterForm(data, user=ctx.user)
    if not form.is_valid():
        raise _form_error(form)
    unknown = [n for name in PROPERTY_FILTERS for n in form.cleaned_data[name] if n not in form.properties]
    if unknown:
        known = ", ".join(form.properties.names()) or "keine"
        raise ToolError(f"Unbekannte Besonderheit: {', '.join(unknown)}. Bekannt: {known}.")
    planets = form.filter(scanned_planets())
    limit = _limit(args)
    rows = []
    for planet in planets[:limit]:
        rows.append(
            {
                "coords": planet.coords,
                "url": ctx.base_url(planet.get_absolute_url()),
                **_scan(planet.latest_geoscan, ctx.site),
                "owner": _owner(getattr(planet, "occupation", None)),
                "reserved": _reservation(planet),
            }
        )
    return {"total": planets.count(), "shown": len(rows), "planets": rows}


@tool(
    "get_planet",
    "Planet",
    "Ein Planet mit allen Geoscans (neueste zuerst), Besitzer, Reservierung und Besitzerwechseln. "
    "homeworld_default: kein Scan, sondern die festen Werte eines Heimatplaneten.",
    {"coords": {"type": "string", "description": "Koordinaten, z. B. 3:42:3"}},
    required=("coords",),
)
def get_planet(ctx: Context, args: dict) -> dict:
    galaxy, system, position = _coords(args)
    planet = Planet.objects.filter(galaxy=galaxy, system=system, position=position).first()
    if planet is None:
        raise ToolError(f"Planet {format_coords(galaxy, system, position)} ist in iudb nicht bekannt.")
    occupation = getattr(planet, "occupation", None)
    scans = planet.geoscans.select_related("submitted_by").order_by("-reported_at")[:10]
    events = planet.events.order_by("-seen_at")[:10]
    return {
        "coords": planet.coords,
        "url": ctx.base_url(planet.get_absolute_url()),
        "planet_type": planet.planet_type or None,
        "owner": _owner(occupation),
        "planet_name": occupation.planet_name if occupation and occupation.planet_name else None,
        "owner_seen_at": _date(occupation.seen_at) if occupation else None,
        "reserved": _reservation(planet),
        "geoscans": [_scan(scan, ctx.site) for scan in scans],
        "owner_changes": [
            {
                "seen_at": _date(event.seen_at),
                "kind": event.get_kind_display(),
                "old_owner": event.old_owner or None,
                "new_owner": event.new_owner or None,
            }
            for event in events
        ],
    }


def _scan_claim(planet) -> dict | None:
    claims = getattr(planet, "active_claims", None)
    if not claims:
        return None
    return {"member": claims[0].user.username, "until": _date(claims[0].expires_at)}


@tool(
    "unscanned_planets",
    "Ungescannte Planeten",
    "Bekannte Planeten, die man geoscannen kann, aber noch keinen Geoscan haben. Mit near nach Nähe zu einer "
    "Position sortiert (gleiche Galaxie, Systemabstand). claimed_by nennt, wer den Planeten für eine Sondierung "
    "übernommen hat (claim=free: nur nicht übernommene, claim=mine: nur eigene).",
    {
        "galaxy": {"type": "integer", "description": "Galaxie"},
        "system_from": {"type": "integer", "description": "System von"},
        "system_to": {"type": "integer", "description": "System bis"},
        "planet_type": {"type": "string", "description": "Planetentyp"},
        "occupancy": SCAN_FILTERS["occupancy"],
        "visible": SCAN_FILTERS["visible"],
        "claim": {"type": "string", "enum": ["free", "mine"], "description": "Übernahme für eine Sondierung"},
        "near": {"type": "string", "description": "Koordinaten, z. B. 3:42:3; nur diese Galaxie, nach Abstand"},
        "limit": SCAN_FILTERS["limit"],
    },
)
def unscanned(ctx: Context, args: dict) -> dict:
    data = {k: str(v) for k, v in args.items() if k in UnscannedFilterForm.base_fields}
    planets = unscanned_planets()
    form = UnscannedFilterForm(data, types=set(planets.values_list("planet_type", flat=True).distinct()), user=ctx.user)
    if not form.is_valid():
        raise _form_error(form)
    planets = form.filter(planets)
    limit = _limit(args)
    if args.get("near"):
        galaxy, system, _ = _coords(args, "near")
        candidates = list(planets.filter(galaxy=galaxy, system__gte=system - 25, system__lte=system + 25))
        candidates.sort(key=lambda p: (abs(p.system - system), p.system, p.position))
        total, shown = len(candidates), candidates[:limit]
    else:
        total, shown = planets.count(), list(planets[:limit])
    rows = [
        {
            "coords": p.coords,
            "url": ctx.base_url(p.get_absolute_url()),
            "planet_type": p.planet_type,
            "owner": _owner(getattr(p, "occupation", None)),
            "reserved": _reservation(p),
            "claimed_by": _scan_claim(p),
        }
        for p in shown
    ]
    result = {"total": total, "shown": len(rows), "planets": rows}
    if args.get("near"):
        result["note"] = "Nur Systeme im Abstand von höchstens 25 in derselben Galaxie."
    return result


# --- universe ----------------------------------------------------------------------------------


def _status(alliance: Alliance | None, site) -> str | None:
    if alliance is None:
        return None
    key = alliance.status_for(site.alliance_tag)
    return "eigene Allianz" if key == "own" else (alliance.get_status_display() or "keine Beziehung")


ACTIVITY_HELP = (
    f"activity schätzt die Aktivität aus dem Punkteverlauf bis zur neuesten Rangliste: {ACTIVE} (Zuwachs in den "
    f"letzten {settings.IUDB_ACTIVITY_ACTIVE_HOURS} h), {QUIET} (bis {settings.IUDB_ACTIVITY_INACTIVE_HOURS} h ohne "
    f"Zuwachs), {INACTIVE} (länger ohne Zuwachs), {UNKNOWN} (Verlauf reicht nicht aus). "
    "absent: true = als abwesend eingetragen."
)


def _activity_fields(activity: Activity) -> dict:
    fields = {
        "last_points_change_at": _date(activity.last_points_change_at),
        "activity": activity.activity,
        "points_24h": activity.points_24h,
        "points_72h": activity.points_72h,
    }
    if activity.absent:
        fields["absent"] = True
    return fields


def _player_history(player, limit: int = 20) -> list[dict]:
    """The newest rankings with this player; a category missing from a ranking gives None."""
    fields = {"total": "points", "building": "points_building", "research": "points_research"}
    scores = PlayerScore.objects.filter(player=player, category__in=fields)
    times = list(scores.order_by("-recorded_at").values_list("recorded_at", flat=True).distinct()[:limit])
    rows = {
        time: {"recorded_at": _date(time), **dict.fromkeys(fields.values()), "rank": None, "rank_change": None}
        for time in times
    }
    for score in scores.filter(recorded_at__in=times):
        row = rows[score.recorded_at]
        row[fields[score.category]] = score.points
        if score.category == "total":
            row["rank"], row["rank_change"] = score.rank, score.rank_change
    return list(rows.values())


@tool(
    "find_player",
    "Spieler",
    "Spieler nach Name (exakt oder Teil des Namens): Allianz, Diplomatiestatus, Punkte, Rang, bekannte Planeten und "
    "Punktezuwachs der letzten 24 und 72 h; bei genau einem Treffer auch der Punkteverlauf (score_history, neueste "
    "zuerst). " + ACTIVITY_HELP,
    {"name": {"type": "string", "description": "Spielername oder ein Teil davon"}},
    required=("name",),
)
def find_player(ctx: Context, args: dict) -> dict:
    name = str(args.get("name") or "").strip()
    if not name:
        raise ToolError("name angeben.")
    players = list(Player.objects.filter(name__iexact=name).select_related("alliance"))
    if not players:
        players = list(Player.objects.filter(name__icontains=name).select_related("alliance").order_by("name")[:10])
    if not players:
        raise ToolError(f"Kein Spieler „{name}“ bekannt.")
    activity = activity_of(players)
    rows = []
    for player in players:
        planets = player.planets.select_related("planet").order_by(
            "planet__galaxy", "planet__system", "planet__position"
        )
        rows.append(
            {
                "name": player.name,
                "url": ctx.base_url(player.get_absolute_url()),
                "alliance": player.alliance.tag if player.alliance else None,
                "alliance_rank": player.alliance_rank or None,
                "diplomacy": _status(player.alliance, ctx.site),
                "mark": player.get_mark_display() or None,
                "mark_note": player.mark_note or None,
                "points": player.points,
                "points_building": player.points_building,
                "points_research": player.points_research,
                "rank": player.rank,
                "ranking_updated_at": _date(player.ranking_updated_at),
                "last_seen_at": _date(player.last_seen_at),
                "planets": [
                    {"coords": o.planet.coords, "name": o.planet_name or None, "points": o.points} for o in planets
                ],
                **_activity_fields(activity[player.pk]),
            }
        )
    if len(players) == 1:
        rows[0]["score_history"] = _player_history(players[0])
    return {"players": rows}


def _whole_number(args: dict, key: str, minimum: int = 1) -> int | None:
    value = args.get(key)
    if value is None:
        return None
    if type(value) is not int or value < minimum:
        raise ToolError(f"{key} muss eine ganze Zahl ab {minimum} sein.")
    return value


def _inactive_candidates(ctx: Context, args: dict):
    """The players the filters of ``inactive_players`` leave."""
    players = Player.objects.select_related("alliance")
    planets = {
        lookup: value
        for lookup, value in (
            ("planet__galaxy", _whole_number(args, "galaxy")),
            ("planet__system__gte", _whole_number(args, "system_from")),
            ("planet__system__lte", _whole_number(args, "system_to")),
        )
        if value is not None
    }
    if planets:
        owners = Occupation.objects.filter(owner__isnull=False, **planets).values("owner_id")
        players = players.filter(pk__in=owners)
    if args.get("alliance"):
        tag = str(args["alliance"]).strip().strip("[]")
        alliance = Alliance.objects.filter(tag__iexact=tag).first()
        if alliance is None:
            raise ToolError(f"Keine Allianz „{tag}“ bekannt.")
        players = players.filter(alliance=alliance)
    players = list(players)
    wanted = args.get("diplomacy")
    if wanted is not None:
        if wanted not in DIPLOMACY:
            raise ToolError("diplomacy: " + ", ".join(DIPLOMACY) + " angeben.")
        tag = ctx.site.alliance_tag
        players = [p for p in players if ((p.alliance.status_for(tag) if p.alliance else "") or "neutral") == wanted]
    return players


DIPLOMACY = ["own", "ally", "nap", "war", "neutral"]


@tool(
    "inactive_players",
    "Vermutlich inaktive Spieler",
    "Spieler aller Allianzen und ohne Allianz, deren Punkte seit mehr als min_hours Stunden nicht gestiegen sind, "
    "längste Zeit zuerst. Das ist eine Schätzung aus den Ranglisten, kein Beweis: Lange Aufträge (z. B. KIS 2 Tage, "
    "Kolonisationszentrum 18 h) lassen auch aktive Spieler still wirken, und Punkte steigen nach dem letzten Login "
    "weiter, bis Bauschleife und Forschung leer sind; Inaktivität fällt also verzögert auf. Gemessen wird bis zur "
    "neuesten Rangliste (ranking_at), nicht bis jetzt. Spieler ohne ausreichenden Verlauf (unknown) und als abwesend "
    "eingetragene Mitglieder (absent) sind nur gezählt.",
    {
        "galaxy": {"type": "integer", "description": "nur Spieler mit bekanntem Planeten in dieser Galaxie"},
        "system_from": {"type": "integer", "description": "… und in einem System ab dieser Nummer"},
        "system_to": {"type": "integer", "description": "… und in einem System bis zu dieser Nummer"},
        "alliance": {"type": "string", "description": "nur diese Allianz (Tag)"},
        "diplomacy": {
            "type": "string",
            "enum": DIPLOMACY,
            "description": "own: eigene Allianz, ally: Bündnis, nap: Nichtangriffspakt, war: Krieg, "
            "neutral: keine Beziehung oder ohne Allianz",
        },
        "min_hours": {
            "type": "integer",
            "description": "mehr als so viele Stunden ohne Punktezuwachs "
            f"(Standard {settings.IUDB_ACTIVITY_INACTIVE_HOURS})",
        },
        "limit": SCAN_FILTERS["limit"],
    },
)
def inactive_players(ctx: Context, args: dict) -> dict:
    limit = _limit(args)
    min_hours = _whole_number(args, "min_hours", minimum=0)
    if min_hours is None:
        min_hours = settings.IUDB_ACTIVITY_INACTIVE_HOURS
    players = _inactive_candidates(ctx, args)
    activity = activity_of(players)
    known = [p for p in players if activity[p.pk].activity != UNKNOWN]
    silent = [p for p in known if activity[p.pk].idle > timedelta(hours=min_hours)]
    found = [p for p in silent if not activity[p.pk].absent]
    found.sort(key=lambda p: (-activity[p.pk].without_gain, p.name.lower()))
    shown = found[:limit]
    planets: dict[int, list] = {}
    occupations = Occupation.objects.filter(owner__in=shown).select_related("planet")
    for o in occupations.order_by("planet__galaxy", "planet__system", "planet__position"):
        planets.setdefault(o.owner_id, []).append({"coords": o.planet.coords, "name": o.planet_name or None})
    return {
        "ranking_at": _date(newest_ranking()),
        "min_hours": min_hours,
        "total": len(found),
        "shown": len(shown),
        "unknown": len(players) - len(known),
        "absent": len(silent) - len(found),
        "players": [
            {
                "name": p.name,
                "url": ctx.base_url(p.get_absolute_url()),
                "alliance": p.alliance.tag if p.alliance else None,
                "diplomacy": _status(p.alliance, ctx.site),
                "points": p.points,
                "rank": p.rank,
                "activity": activity[p.pk].activity,
                "last_points_change_at": _date(activity[p.pk].last_points_change_at),
                "hours_without_gain": _round(activity[p.pk].without_gain / timedelta(hours=1)),
                "planets": planets.get(p.pk, []),
            }
            for p in shown
        ],
    }


@tool(
    "get_alliance",
    "Allianz",
    "Allianz nach Tag: Diplomatiestatus, Punkte, Rang, Mitglieder mit Punkten, Planetenzahl und "
    "Punktezuwachs der letzten 24 und 72 h und der Punkteverlauf aus den eingefügten Ranglisten (neueste zuerst). "
    + ACTIVITY_HELP,
    {"tag": {"type": "string", "description": "Allianz-Tag, z. B. ABC"}},
    required=("tag",),
)
def get_alliance(ctx: Context, args: dict) -> dict:
    tag = str(args.get("tag") or "").strip().strip("[]")
    alliance = Alliance.objects.filter(tag__iexact=tag).first() if tag else None
    if alliance is None:
        raise ToolError(f"Keine Allianz „{tag}“ bekannt.")
    members = list(alliance.players.order_by("-points", "name"))
    activity = activity_of(members)
    scores = AllianceScore.objects.filter(alliance=alliance).order_by("-recorded_at")[:20]
    return {
        "tag": alliance.tag,
        "name": alliance.name or None,
        "url": ctx.base_url(alliance.get_absolute_url()),
        "diplomacy": _status(alliance, ctx.site),
        "diplomacy_note": alliance.status_note or None,
        "points": alliance.points,
        "rank": alliance.rank,
        "member_count": alliance.member_count,
        "members": [
            {
                "name": p.name,
                "points": p.points,
                "rank": p.rank,
                "alliance_rank": p.alliance_rank or None,
                "planets": p.planets.count(),
                **_activity_fields(activity[p.pk]),
            }
            for p in members
        ],
        "score_history": [
            {
                "recorded_at": _date(score.recorded_at),
                "points": score.points,
                "avg_points": score.avg_points,
                "member_count": score.member_count,
                "rank": score.rank,
                "rank_change": score.rank_change,
            }
            for score in scores
        ],
    }


@tool(
    "solar_system",
    "Sonnensystem",
    "Ein Sonnensystem wie die Systemansicht: Zentralobjekt, Besonderheit, Stand der Systemansicht und jede "
    "Position mit Planetentyp, Besitzer, Allianz und Diplomatie, Reservierung, Übernahme für eine Sondierung, "
    "laufenden Sondierungsflügen und dem neuesten Geoscan (Bewertung, Punkte, Lebensbedingungen, Dichten).",
    {
        "galaxy": {"type": "integer", "description": "Galaxie"},
        "system": {"type": "integer", "description": "System"},
    },
    required=("galaxy", "system"),
)
def solar_system(ctx: Context, args: dict) -> dict:
    galaxy, system = args.get("galaxy"), args.get("system")
    if not isinstance(galaxy, int) or not isinstance(system, int) or galaxy < 1 or system < 1:
        raise ToolError("galaxy und system als positive ganze Zahlen angeben.")
    solar = SolarSystem.objects.filter(galaxy=galaxy, system=system).first()
    planets = {
        p.position: p
        for p in Planet.objects.filter(galaxy=galaxy, system=system)
        .select_related("occupation__owner__alliance", "latest_geoscan__submitted_by")
        .prefetch_related(
            Prefetch(
                "reservations",
                queryset=Reservation.objects.active().select_related("user"),
                to_attr="active_reservations",
            ),
            Prefetch(
                "scan_claims", queryset=ScanClaim.objects.active().select_related("user"), to_attr="active_claims"
            ),
        )
    }
    if solar is None and not planets:
        raise ToolError(f"Zum System {galaxy}:{system} hat iudb keine Daten.")
    count = max([(solar.position_count or 0) if solar else 0, *planets])
    surveys = surveys_by_coords((galaxy, system, position) for position in range(1, count + 1))
    positions = []
    for position in range(1, count + 1):
        planet = planets.get(position)
        flights = surveys.get((galaxy, system, position), [])
        if planet is None:
            positions.append({"coords": format_coords(galaxy, system, position), "known": False})
            continue
        occupation = getattr(planet, "occupation", None)
        owner = occupation.owner if occupation else None
        scan = planet.latest_geoscan
        positions.append(
            {
                "coords": planet.coords,
                "url": ctx.base_url(planet.get_absolute_url()),
                "planet_type": planet.planet_type or None,
                "owner": _owner(occupation),
                "planet_name": occupation.planet_name if occupation and occupation.planet_name else None,
                "diplomacy": _status(owner.alliance, ctx.site) if owner else None,
                "mark": (owner.get_mark_display() or None) if owner else None,
                "reserved": _reservation(planet),
                "claimed_by": _scan_claim(planet),
                "surveys_on_the_way": [
                    {"member": f.user.username if f.user else None, "arrives_at": _date(f.arrival_at)} for f in flights
                ],
                "geoscan": _scan(scan, ctx.site) if scan else None,
            }
        )
    return {
        "system": f"{galaxy}:{system}",
        "url": ctx.base_url(reverse("system_detail", args=[galaxy, system])),
        "center": (solar.center or None) if solar else None,
        "feature": (solar.feature or None) if solar else None,
        "stargate": bool(solar and solar.kind == "stargate"),
        "scanned_at": _date(solar.scanned_at) if solar else None,
        "visible_to": [member.username for member in watchers(sights(), galaxy, system)],
        "positions": positions,
    }


# --- members -----------------------------------------------------------------------------------


@tool(
    "absences",
    "Abwesenheiten",
    "Aktuelle und kommende Abwesenheiten der Mitglieder.",
    {},
)
def absences(ctx: Context, args: dict) -> dict:
    today = timezone.localdate()
    rows = Absence.objects.not_over(today).filter(user__is_active=True).select_related("user").order_by("start")
    return {
        "today": today.isoformat(),
        "absences": [
            {
                "member": a.user.username,
                "from": a.start.isoformat(),
                "to": a.end.isoformat(),
                "now": a.is_current(today),
                "note": a.note or None,
            }
            for a in rows
        ],
    }


# --- logistics ---------------------------------------------------------------------------------


@tool(
    "orders",
    "Bestellungen",
    "Bestellungen von Rohstoffen und Schiffen mit dem, was noch fehlt. under_way: laut Flugaufträgen "
    "unterwegs, noch nicht als geliefert gezählt. Standard: offene Bestellungen.",
    {
        "status": {"type": "string", "enum": ["open", "done", "cancelled", "all"], "description": "Standard: open"},
        "mine": {"type": "boolean", "description": "nur meine Bestellungen"},
        "id": {"type": "integer", "description": "nur diese Bestellung"},
        "limit": SCAN_FILTERS["limit"],
    },
)
def orders(ctx: Context, args: dict) -> dict:
    status = args.get("status") or "open"
    if status not in {"open", "done", "cancelled", "all"}:
        raise ToolError("status: open, done, cancelled oder all.")
    lines = Prefetch("lines", queryset=OrderLine.objects.with_delivered().select_related("resource", "ship"))
    found = Order.objects.select_related("requester").prefetch_related(lines).order_by("-priority", "created_at")
    if args.get("id") is not None:
        found = found.filter(pk=args["id"])
    elif status != "all":
        found = found.filter(status=status)
    if args.get("mine"):
        found = found.filter(requester=ctx.user)
    limit = _limit(args)
    total, found = found.count(), list(found[:limit])
    under_way = shipments_by_order([o for o in found if o.is_open]) if ctx.user.can_see_economy else {}
    rows = [
        {
            "id": order.pk,
            "url": ctx.base_url(order.get_absolute_url()),
            "status": order.get_status_display(),
            "priority": order.get_priority_display(),
            "requester": order.requester.username if order.requester else None,
            "target": order.coords,
            "purpose": order.purpose or None,
            "note": order.note or None,
            "created_at": _date(order.created_at),
            "repeat_days": order.repeat_days,
            "lines": [
                {
                    "item": str(line.item),
                    "quantity": line.quantity,
                    "delivered": line.delivered,
                    "missing": line.remaining,
                }
                for line in order.lines.all()
            ],
            "under_way": [
                {
                    "member": s.flight.user.username,
                    "arrival_at": _date(s.flight.arrival_at),
                    "items": {str(line.item): n for line in order.lines.all() if (n := s.amount_for(line))},
                }
                for s in under_way.get(order.pk, [])
            ],
        }
        for order in found
    ]
    return {"total": total, "shown": len(rows), "orders": rows}


@tool(
    "offers",
    "Angebote",
    "Angebote von Rohstoffen und Schiffen, die Mitglieder übrig haben, mit dem, was noch zu haben ist, und wer "
    "schon etwas angenommen hat. Standard: offene Angebote.",
    {
        "status": {"type": "string", "enum": ["open", "done", "cancelled", "all"], "description": "Standard: open"},
        "mine": {"type": "boolean", "description": "nur meine Angebote und die, von denen ich etwas angenommen habe"},
        "item": {"type": "string", "description": "nur Angebote mit diesem Rohstoff oder Schiff (Teil des Namens)"},
        "id": {"type": "integer", "description": "nur dieses Angebot"},
        "limit": SCAN_FILTERS["limit"],
    },
)
def offers(ctx: Context, args: dict) -> dict:
    status = args.get("status") or "open"
    if status not in {"open", "done", "cancelled", "all"}:
        raise ToolError("status: open, done, cancelled oder all.")
    claims = Prefetch("claims", queryset=OfferClaim.objects.select_related("claimer").order_by("created_at"))
    lines = Prefetch(
        "lines", queryset=OfferLine.objects.with_claimed().select_related("resource", "ship").prefetch_related(claims)
    )
    found = Offer.objects.select_related("provider").prefetch_related(lines).order_by("-created_at")
    if args.get("id") is not None:
        found = found.filter(pk=args["id"])
    elif status != "all":
        found = found.filter(status=status)
    if args.get("mine"):
        found = found.filter(Q(provider=ctx.user) | Q(lines__claims__claimer=ctx.user))
    if args.get("item"):
        item = str(args["item"]).strip()
        found = found.filter(Q(lines__resource__name__icontains=item) | Q(lines__ship__name__icontains=item))
    found = found.distinct()
    limit = _limit(args)
    rows = [
        {
            "id": offer.pk,
            "url": ctx.base_url(offer.get_absolute_url()),
            "status": offer.get_status_display(),
            "provider": offer.provider.username if offer.provider else None,
            "from": offer.coords,
            "note": offer.note or None,
            "created_at": _date(offer.created_at),
            "lines": [
                {
                    "item": str(line.item),
                    "quantity": line.quantity,
                    "claimed": line.claimed,
                    "available": line.remaining,
                    "claims": [
                        {
                            "member": claim.claimer.username if claim.claimer else None,
                            "quantity": claim.quantity,
                            "to": claim.coords,
                            "sent": claim.sent_at is not None,
                        }
                        for claim in line.claims.all()
                    ],
                }
                for line in offer.lines.all()
            ],
        }
        for offer in found[:limit]
    ]
    return {"total": found.count(), "shown": len(rows), "offers": rows}


# --- economy and ships (like the pages: not for guests unless the settings allow it) -----------


def _economy_allowed(ctx: Context):
    if not ctx.user.can_see_economy:
        raise ToolError("Wirtschaftsdaten sind für dich nicht freigegeben.")


def _member_filter(args: dict, field: str = "user__username") -> dict:
    name = str(args.get("member") or "").strip()
    return {f"{field}__iexact": name} if name else {}


@tool(
    "economy",
    "Wirtschaft der Mitglieder",
    "Rohstoffbestand, Produktion pro Stunde und Lager je Planet der Mitglieder (Stand der zuletzt eingefügten "
    "Seite), Forschungspunkte pro Stunde, fast volle Lager (ab 90 %) und Summen über alle Planeten.",
    {
        "member": {"type": "string", "description": "nur dieses Mitglied (iudb-Name)"},
        "resource": {"type": "string", "description": "nur dieser Rohstoff (Teil des Namens), z. B. Eisen"},
        "nearly_full": {"type": "boolean", "description": "nur Planeten mit einem fast vollen Lager"},
    },
)
def economy(ctx: Context, args: dict) -> dict:
    _economy_allowed(ctx)
    wanted = str(args.get("resource") or "").strip().lower()
    statuses = (
        PlanetStatus.objects.filter(is_latest=True, user__is_active=True, **_member_filter(args))
        .select_related("user")
        .order_by("user__username", "galaxy", "system", "position")
    )
    planets, totals = [], {}
    for status in statuses:
        resources = {}
        for values in status.resources.values():
            name = values.get("name") or "?"
            if wanted and wanted not in name.lower():
                continue
            amount, storage = values.get("amount"), values.get("storage")
            full = bool(
                amount is not None and storage and not values.get("unlimited") and amount >= storage * NEARLY_FULL
            )
            resources[name] = {
                "amount": amount,
                "per_hour": values.get("per_hour"),
                "storage": None if values.get("unlimited") else storage,
                "nearly_full": full,
                # credits from the game API: tax, welfare, the rate of all planets
                **{key: values[key] for key in CREDIT_DETAILS if values.get(key) is not None},
            }
            total = totals.setdefault(name, {"amount": 0, "per_hour": 0})
            total["amount"] += amount or 0
            total["per_hour"] += values.get("per_hour") or 0
        if args.get("nearly_full") and not any(r["nearly_full"] for r in resources.values()):
            continue
        planets.append(
            {
                "member": status.user.username,
                "coords": status.coords,
                "planet_name": status.planet_name or None,
                "seen_at": _date(status.seen_at),
                "fp_per_hour": status.fp_per_hour,
                "fp_planet_per_hour": status.fp_planet_per_hour,
                "satisfaction": status.satisfaction,
                "resources": resources,
            }
        )
    # the credit balance belongs to the member: once per member, not once per planet
    for key in PLAYER_WIDE:
        names = {s.resources[key].get("name") for s in statuses if key in s.resources}
        for name in names & set(totals):
            totals[name]["amount"] = sum(player_amounts(statuses, key))
    return {
        "planets": planets,
        "totals": totals,
        "note": "Summen über alle gezeigten Planeten; der Credits-Kontostand gilt je Mitglied und zählt einmal.",
    }


@tool(
    "incoming_fleets",
    "Anflüge",
    "Fremde Flotten im Anflug auf Planeten der Mitglieder: Ziel, Ankunft, Herkunft mit Besitzer, Auftrag und "
    "Diplomatie, dazu die Vorwarnzeit je Planet. suspicious: nicht von der eigenen oder einer verbündeten Allianz. "
    "Schiffe nennt das Spiel nicht.",
    {},
)
def incoming_fleets(ctx: Context, args: dict) -> dict:
    _economy_allowed(ctx)
    return {
        "url": ctx.base_url(reverse("incoming_fleets")),
        "fleets": [
            {
                "member": f.watch.user.username,
                "target": f.watch.coords,
                "planet_name": f.watch.planet_name or None,
                "arrival_at": _date(f.arrival_at),
                "from": f.origin or None,
                "from_planet": f.origin_name or None,
                "owner": f.owner.name if f.owner else None,
                "mission": f.mission,
                "unloading": f.unloading,
                "diplomacy": f.diplomacy_label,
                "suspicious": f.suspicious,
                "seen_at": _date(f.watch.observed_at),
            }
            for f in incoming(timezone.now())
        ],
        "warning_times": [
            {"member": w.user.username, "planet": w.coords, "minutes": w.warning_minutes, "scanners": w.scanners}
            for w in PlanetWatch.objects.filter(user__is_active=True).select_related("user")
        ],
        "note": "Die Daten kommen nur, wenn das angeflogene Mitglied im Spiel seine Flottenseite öffnet.",
    }


@tool(
    "defense_plans",
    "Gemeinsame Abwehr",
    "Eingetragene Angriffe auf Planeten der Allianz und Übungen (drill: true, es kommt kein Angriff): Ziel, "
    "Ankunft, Angreifer und die zugesagten Schiffe mit der spätesten Startzeit.",
    {},
)
def defense_plans(ctx: Context, args: dict) -> dict:
    _economy_allowed(ctx)
    plans = []
    for attack in Attack.objects.open():
        plans.append(
            {
                "url": ctx.base_url(attack.get_absolute_url()),
                "drill": attack.is_drill,
                "target": attack.coords,
                "arrival_at": _date(attack.arrival_at),
                "attacker": attack.attacker or None,
                "note": attack.note or None,
                "pledges": [
                    {
                        "member": s.pledge.user.username,
                        "from": s.pledge.origin,
                        "ship": s.pledge.ship,
                        "count": s.pledge.count,
                        "leave_by": _date(s.departure),
                        "under_way": s.flight is not None,
                    }
                    for s in pledge_states(attack, flights_to(attack))
                ],
            }
        )
    return {"url": ctx.base_url(reverse("attack_list")), "plans": plans}


@tool(
    "member_ships",
    "Schiffe der Mitglieder",
    "Schiffe der Mitglieder je Planet (aus der Flottenübersicht), laufende Flüge, offene Bauaufträge in der Werft "
    "und Werftplätze.",
    {
        "member": {"type": "string", "description": "nur dieses Mitglied (iudb-Name)"},
        "ship": {"type": "string", "description": "nur dieses Schiff (Teil des Namens)"},
    },
)
def member_ships(ctx: Context, args: dict) -> dict:
    _economy_allowed(ctx)
    ship = str(args.get("ship") or "").strip()
    member = _member_filter(args)
    snapshots = (
        FleetSnapshot.objects.filter(user__is_active=True, **member)
        .select_related("user")
        .prefetch_related("ships__item")
        .order_by("user__username", "galaxy", "system", "position")
    )
    fleets, totals = [], {}
    for snapshot in snapshots:
        ships = [s for s in snapshot.ships.all() if not ship or ship.lower() in s.name.lower()]
        for stock in ships:
            totals[stock.name] = totals.get(stock.name, 0) + stock.count
        if ships:
            fleets.append(
                {
                    "member": snapshot.user.username,
                    "coords": snapshot.coords,
                    "planet_name": snapshot.planet_name or None,
                    "seen_at": _date(snapshot.observed_at),
                    "ships": [
                        {
                            "name": s.name,
                            "count": s.count,
                            "status": s.status or None,
                            "can_scan": s.item.can_scan if s.item else None,
                        }
                        for s in ships
                    ],
                }
            )
    flights = Flight.objects.active().filter(user__is_active=True, **member).select_related("user")
    orders = ShipOrder.objects.open().filter(
        snapshot__user__is_active=True, **_member_filter(args, "snapshot__user__username")
    )
    yards = Yard.objects.filter(snapshot__user__is_active=True, **_member_filter(args, "snapshot__user__username"))
    if ship:
        flights = [f for f in flights if ship.lower() in f.ships_text.lower()]
        orders = orders.filter(ship__icontains=ship)
    return {
        "totals": dict(sorted(totals.items(), key=lambda item: item[0].lower())),
        "fleets": fleets,
        "flights": [
            {
                "member": f.user.username,
                "mission": f.mission,
                "direction": f.direction or None,
                "from": f.origin,
                "to": f.target,
                "arrival_at": _date(f.arrival_at),
                "survey_result_at": _date(f.result_at),
                "recall": f.recall or None,
                "ships": f.ships_text,
                "cargo": None if f.cargo is None else {c["resource"]: c["amount"] for c in f.cargo},
            }
            for f in flights
        ],
        "build_orders": [
            {
                "member": o.snapshot.user.username,
                "ship": o.ship,
                "planet_name": o.planet_name or None,
                "ordered": o.ordered,
                "done": o.done,
                "in_progress": o.in_progress,
                "waiting": o.waiting,
                "next_finish_at": _date(o.next_finish_at),
                "last_finish_at": _date(o.last_finish_at),
            }
            for o in orders.select_related("snapshot__user")
        ],
        "shipyards": [
            {
                "member": y.snapshot.user.username,
                "planet_name": y.planet_name or None,
                "shipyard": y.name,
                "slots": y.slots,
                "occupied": y.occupied,
                "available": y.available,
            }
            for y in yards.select_related("snapshot__user", "building")
        ],
    }


# --- tech tree ---------------------------------------------------------------------------------


def _money(value):
    return None if value is None else float(value)


@tool(
    "transfer_ranking",
    "Transfer-Ranking",
    "Ranking der Transporte zwischen Mitgliedern wie auf der Seite Transfers: wer am meisten geliefert und "
    "erhalten hat und die Bilanz (geliefert minus erhalten), jeweils mit Punkten (Mengen mal Rohstoff-Faktor aus "
    "den Einstellungen) und Mengen je Rohstoff. Übergebene Schiffe für Bestellungen oder Angebote und "
    "Buchungen der Allianzkasse zählen mit; Transporte zwischen eigenen Planeten nicht.",
    {
        "period": {
            "type": "string",
            "enum": [key for key, _ in TRANSFER_PERIODS],
            "description": "Zeitraum in Tagen oder all, Standard 30",
        },
        "member": {"type": "string", "description": "nur diesen Spieler (Spielname)"},
        "limit": SCAN_FILTERS["limit"],
    },
)
def transfer_ranking(ctx: Context, args: dict) -> dict:
    _economy_allowed(ctx)
    period = str(args.get("period") or "30")
    if period not in dict(TRANSFER_PERIODS):
        raise ToolError("period: 7, 30, 90 oder all angeben.")
    limit = _limit(args)
    member = str(args.get("member") or "").strip().lower()
    result = {
        "period": dict(TRANSFER_PERIODS)[period],
        "url": ctx.base_url(reverse("transfer_list") + f"?period={period}"),
    }
    for key, (columns, rows) in transfer_rankings(period_start(period), ctx.site).items():
        entries = []
        for rank, (name, values, points, ship_points, ships, treasury_points) in enumerate(rows, start=1):
            if member and name.lower() != member:
                continue
            entries.append(
                {
                    "rank": rank,
                    "player": name,
                    "points": points,
                    "amounts": {column: _round(value) for column, value in zip(columns, values, strict=True) if value},
                    "ship_points": ship_points or None,
                    "ships": [{"ship": ship, "count": count} for count, ship in ships] or None,
                    "treasury_points": treasury_points or None,
                }
            )
        result[key] = entries[:limit]
    result["weights"] = {name: factor for name, factor in ctx.site.transfer_weight_list()}
    return result


@tool(
    "alliance_treasury",
    "Allianzkasse",
    "Allianzkasse: Kassenstand und Steuereinstellungen (Stand der zuletzt eingefügten Kassenseite), Ein- und "
    "Auszahlungen je Mitglied aus dem Kassenbuch und die letzten Buchungen.",
    {
        "member": {"type": "string", "description": "nur dieses Mitglied (Spielname)"},
        "limit": SCAN_FILTERS["limit"],
    },
)
def alliance_treasury(ctx: Context, args: dict) -> dict:
    _economy_allowed(ctx)
    limit = _limit(args)
    bookings = TreasuryTransaction.objects.all()
    name = str(args.get("member") or "").strip()
    if name:  # a payout "A → B" belongs to B (``payee_name``)
        bookings = bookings.filter(Q(member_name__iexact=name) | Q(member_name__iendswith=f"→ {name}"))
    latest = TreasurySnapshot.objects.first()
    return {
        "url": ctx.base_url(reverse("treasury")),
        "balance": _money(latest.balance) if latest else None,
        "seen_at": _date(latest.seen_at) if latest else None,
        "tax": {
            "model": latest.tax_model or None,
            "rate": latest.tax_rate,
            "interval": latest.tax_interval or None,
            "next_settlement": _date(latest.next_settlement),
        }
        if latest
        else None,
        "members": [
            {
                "member": row["member_name"] or None,
                "deposits": _money(row["deposits"]) or 0,
                "withdrawals": -(_money(row["withdrawals"]) or 0),
                "total": _money(row["total"]),
                "bookings": row["count"],
                "last": _date(row["last"]),
            }
            for row in member_totals(bookings)
        ],
        "recent_bookings": [
            {
                "booked_at": _date(b.booked_at),
                "kind": b.kind,
                "member": b.member_name or None,
                "amount": _money(b.amount),
                "balance_after": _money(b.balance),
            }
            for b in bookings[:limit]
        ],
    }


@tool(
    "member_buildings",
    "Gebäude der Mitglieder",
    "Gebäude der aktiven Mitglieder wie auf der Seite Gebäude der Mitglieder: Anzahl auf allen Planeten "
    "zusammen (aus dem Gebäude-JSON der Spiel-API) oder nur vorhanden (aus Textkopien oder von Hand markiert), "
    "und, wo das Userscript die Gebäudeliste eines Planeten geschickt hat, die Anzahl je Planet.",
    {
        "building": {"type": "string", "description": "nur dieses Gebäude (Teil des Namens)"},
        "member": {"type": "string", "description": "nur dieses Mitglied (iudb-Name)"},
    },
)
def member_buildings(ctx: Context, args: dict) -> dict:
    marks = OwnedTech.objects.filter(
        item__kind=TechItem.Kind.BUILDING, user__is_active=True, **_member_filter(args)
    ).select_related("item", "user")
    building = str(args.get("building") or "").strip()
    if building:
        marks = marks.filter(item__name__icontains=building)
    buildings: dict[str, dict] = {}
    for mark in marks.order_by("item__name", "user__username"):
        entry = buildings.setdefault(
            mark.item.name, {"building": mark.item.name, "category": mark.item.category or None, "members": []}
        )
        entry["members"].append(
            {"member": mark.user.username, "count": mark.count, "counted_at": _date(mark.counted_at)}
        )
    per_planet = PlanetBuilding.objects.filter(
        planet__user__is_active=True, **_member_filter(args, "planet__user__username")
    ).select_related("planet__user")
    if building:
        per_planet = per_planet.filter(name__icontains=building)
    for row in per_planet:
        entry = buildings.setdefault(row.name, {"building": row.name, "category": None, "members": []})
        entry.setdefault("planets", []).append(
            {
                "member": row.planet.user.username,
                "planet": row.planet.name or None,
                "coords": row.planet.coords or None,
                "count": row.count,
                "active": row.active,
                "in_progress": row.in_progress,
                "seen_at": _date(row.planet.buildings_seen_at),
            }
        )
    return {
        "url": ctx.base_url(reverse("member_buildings")),
        "buildings": list(buildings.values()),
        "note": "count null: das Gebäude ist vorhanden, die Anzahl aber nicht bekannt.",
    }


@tool(
    "member_constructions",
    "Bauschleifen der Mitglieder",
    "Was die Mitglieder auf ihren Planeten bauen (Spiel-API, mit dem Userscript): je Planet Bauplätze, freie "
    "Plätze, Gebäude im Bau mit Fertigstellung, wartende Gebäude, wann die Schleife endet, und Schiffe im Bau.",
    {"member": {"type": "string", "description": "nur dieses Mitglied (iudb-Name)"}},
)
def member_constructions(ctx: Context, args: dict) -> dict:
    _economy_allowed(ctx)
    now = timezone.now()
    planets = (
        MemberPlanet.objects.filter(user__is_active=True, queue_seen_at__isnull=False, **_member_filter(args))
        .select_related("user")
        .prefetch_related("constructions")
    )

    def entry(c):
        return {
            "building": c.name,
            "level": c.level,
            "starts_at": _date(c.started_at),
            "completes_at": _date(c.completes_at),
        }

    rows = []
    for planet in planets:
        state = queue_state(planet, now)
        rows.append(
            {
                "member": planet.user.username,
                "planet": planet.name or None,
                "coords": planet.coords or None,
                "slots": planet.slots,
                "free_slots": state["free"],
                "building": [entry(c) for c in state["running"]],
                "waiting": [entry(c) for c in state["waiting"]],
                "queue_ends_at": _date(state["queue_ends_at"]),
                "ships": [
                    {
                        "ship": s.name,
                        "shipyard": s.yard,
                        "ordered": s.ordered,
                        "done": s.done,
                        "in_progress": s.running,
                        "waiting": s.waiting,
                        "next_finish_at": _date(s.next_at),
                        "last_finish_at": _date(s.ends_at),
                        "last_finish_estimated": s.estimated,
                    }
                    for s in state["ships"]
                ],
                "seen_at": _date(planet.queue_seen_at),
            }
        )
    return {"url": ctx.base_url(reverse("member_constructions")), "planets": rows}


@tool(
    "tech_plan",
    "Weg zu Forschung oder Gebäude",
    "Was mir noch fehlt bis zu einer Forschung, einem Gebäude oder Schiff: Schritte in Reihenfolge mit "
    "Forschungspunkten und Kosten (mit meinem Regierungsfaktor), Summen und direkte Voraussetzungen. Bereits "
    "erforschte oder gebaute Stufen sind abgezogen.",
    {
        "name": {"type": "string", "description": "Name der Forschung, des Gebäudes oder Schiffs (oder ein Teil)"},
        "ignore_owned": {"type": "boolean", "description": "alles zählen, auch was ich schon habe"},
    },
    required=("name",),
)
def tech_plan(ctx: Context, args: dict) -> dict:
    name = str(args.get("name") or "").strip()
    if not name:
        raise ToolError("name angeben.")
    items = TechItem.objects.filter(is_placeholder=False)
    matches = list(items.filter(name__iexact=name)) or list(items.filter(name__icontains=name).order_by("name")[:10])
    if not matches:
        raise ToolError(f"Nichts mit „{name}“ im Techtree.")
    if len(matches) > 1:
        return {
            "ambiguous": True,
            "candidates": [{"name": i.name, "kind": i.get_kind_display(), "category": i.category} for i in matches],
        }
    target = matches[0]
    owned = (
        set()
        if args.get("ignore_owned")
        else set(OwnedTech.objects.filter(user=ctx.user).values_list("item_id", flat=True))
    )
    government = member_government(ctx.user)
    plan = plan_for(target, owned, government_factors(government.key) if government else {})
    requirements = target.requirements.filter(origin=target).select_related("requires")
    return {
        "target": target.name,
        "kind": target.get_kind_display(),
        "url": ctx.base_url(target.get_absolute_url()),
        "owned": target.pk in owned,
        "requires": [
            {"name": r.requires.name, "min_level": r.min_level, "owned": r.requires_id in owned} for r in requirements
        ],
        "steps": [
            {
                "name": step.name,
                "kind": step.get_kind_display(),
                "category": step.category or None,
                "fp": step.fp,
                "duration": step.duration or None,
                "costs": {c.resource.name: c.amount for c in step.plan_costs},
            }
            for step in plan.steps
        ],
        "total_fp": plan.total_fp,
        "total_costs": plan.totals,
        "personal_factors": plan.personal,
        "unknown_costs": [step.name for step in plan.unknown_cost],
        "cycle": plan.cycle,
    }


# --- write tools (setting "KI-Assistenten dürfen auch schreiben", members only) -----------------


def _log(ctx: Context, action: str, message: str):
    AuditEvent.log(ctx.request, action, f"{message} (per MCP)", user=ctx.user)


ITEMS = {
    "type": "object",
    "additionalProperties": {"type": "integer", "minimum": 1},
    "description": "Menge je Rohstoff oder Schiff, Name wie in der Bestellung bzw. im Angebot, z. B. "
    '{"Eisen": 5000, "Stahl": 2000}',
}


def _line_data(lines, items, what: str) -> dict:
    """Form data ``line_<pk>`` = quantity for item names given by the assistant."""
    if not isinstance(items, dict) or not items:
        raise ToolError("items: mindestens einen Rohstoff oder ein Schiff mit Menge angeben.")
    names = ", ".join(f"{line.item.name} (offen {line.remaining})" for line in lines if line.remaining > 0)
    data = {}
    for name, quantity in items.items():
        if not isinstance(quantity, int) or isinstance(quantity, bool) or quantity < 1:
            raise ToolError(f"items: Menge für „{name}“ muss eine positive ganze Zahl sein.")
        wanted = str(name).strip().lower()
        found = [line for line in lines if line.item.name.lower() == wanted] or [
            line for line in lines if wanted and wanted in line.item.name.lower()
        ]
        if len(found) != 1:
            raise ToolError(
                f"„{name}“ passt zu {'keiner' if not found else 'mehreren'} Position(en) {what}. "
                f"Offen: {names or 'nichts'}."
            )
        line = found[0]
        if line.remaining <= 0:
            raise ToolError(f"{line.item.name} ist {what} nicht mehr offen. Offen: {names or 'nichts'}.")
        data[f"line_{line.pk}"] = str(quantity)
    return data


@tool(
    "submit_page",
    "Spielseite einfügen",
    "Fügt den Text einer Spielseite in iudb ein, wie die Seite „Einfügen“ (Strg+A, Strg+C im Spiel): Geoscans, "
    "Techtree, Forschung, Gebäude, Rangliste, Galaxie und weitere Seiten werden erkannt und ausgewertet. Den Text "
    "unverändert übergeben, nicht zusammenfassen. Ein schon bekannter Text wird nicht doppelt gespeichert.",
    {"text": {"type": "string", "description": "kompletter kopierter Text der Spielseite"}},
    required=("text",),
    write=True,
)
def submit_page(ctx: Context, args: dict) -> dict:
    text = args.get("text")
    if not isinstance(text, str) or not text.strip():
        raise ToolError("text: den kopierten Text der Spielseite angeben.")
    if len(text) > settings.IUDB_MAX_PASTE_CHARS:
        raise ToolError(f"Der Text ist zu lang (höchstens {settings.IUDB_MAX_PASTE_CHARS} Zeichen).")
    result = submit(text, ctx.user, source="MCP")
    paste = result.paste
    if not result.already_known:
        _log(ctx, "paste.submitted", f"Text #{paste.pk} eingefügt: {paste.parser_key or 'nicht erkannt'}")
    return {
        "paste": paste.pk,
        "url": ctx.base_url(reverse("paste_detail", args=[paste.pk])),
        "already_known": result.already_known,
        "recognized_as": paste.parser_key or None,
        "status": paste.get_status_display(),
        "message": paste.message or None,
        "records": result.counts,
    }


def _planet_for_reservation(args: dict) -> Planet:
    galaxy, system, position = _coords(args)
    planet = (
        Planet.objects.select_related("occupation__owner")
        .filter(galaxy=galaxy, system=system, position=position)
        .first()
    )
    if planet is None:
        raise ToolError(f"Planet {format_coords(galaxy, system, position)} ist in iudb nicht bekannt.")
    return planet


@tool(
    "reserve_planet",
    "Planet reservieren",
    "Reserviert einen freien Planeten für mich („bitte nicht besiedeln“), für die in iudb eingestellte Zahl von "
    "Tagen. Geht nicht, wenn er besiedelt oder schon reserviert ist.",
    {
        "coords": {"type": "string", "description": "Koordinaten, z. B. 3:42:3"},
        "note": {"type": "string", "description": "Notiz, z. B. wofür (optional)"},
    },
    required=("coords",),
    write=True,
    idempotent=False,
)
def reserve_planet(ctx: Context, args: dict) -> dict:
    planet = _planet_for_reservation(args)
    try:
        reservation = reserve(planet, ctx.user, ctx.user, str(args.get("note") or "")[:200])
    except ReservationError as error:
        raise ToolError(str(error)) from error
    _log(ctx, "reservation.created", f"{planet.coords} reserviert für {ctx.user}")
    return {
        "coords": planet.coords,
        "url": ctx.base_url(planet.get_absolute_url()),
        "reserved_for": ctx.user.username,
        "until": _date(reservation.expires_at),
    }


@tool(
    "release_reservation",
    "Reservierung freigeben",
    "Gibt die aktive Reservierung eines Planeten frei: die eigene, als Admin, HP oder HC auch die anderer.",
    {"coords": {"type": "string", "description": "Koordinaten, z. B. 3:42:3"}},
    required=("coords",),
    write=True,
)
def release_reservation(ctx: Context, args: dict) -> dict:
    planet = _planet_for_reservation(args)
    reservation = Reservation.objects.active().filter(planet=planet).select_related("user").first()
    if reservation is None:
        raise ToolError(f"{planet.coords} ist nicht reserviert.")
    if not may_change(reservation, ctx.user):
        raise ToolError(
            f"{planet.coords} ist für {reservation.user} reserviert; nur die eigene Reservierung oder "
            "als Admin, HP oder HC."
        )
    release(reservation, ctx.user)
    _log(ctx, "reservation.released", f"Reservierung {planet.coords} freigegeben")
    return {"coords": planet.coords, "released": True, "was_for": reservation.user.username}


@tool(
    "add_delivery",
    "Lieferung eintragen",
    "Trägt ein, was ich für eine offene Bestellung verschickt habe. Mengen höchstens so viel, wie noch fehlt "
    "(siehe Tool orders). Liefert die Bestellung danach.",
    {
        "order_id": {"type": "integer", "description": "Nummer der Bestellung"},
        "items": ITEMS,
    },
    required=("order_id", "items"),
    write=True,
    idempotent=False,
)
def add_delivery(ctx: Context, args: dict) -> dict:
    order_id = args.get("order_id")
    order = Order.objects.filter(pk=order_id).first() if isinstance(order_id, int) else None
    if order is None:
        raise ToolError(f"Keine Bestellung #{order_id}.")
    lines = list(OrderLine.objects.with_delivered().filter(order=order).select_related("resource", "ship"))
    data = _line_data(lines, args.get("items"), f"in Bestellung #{order.pk}")
    try:
        order, items = book_delivery(order.pk, ctx.user, data)
    except BookingError as error:
        raise ToolError(str(error)) from error
    summary = ", ".join(f"{quantity} {line.item}" for line, quantity in items)
    _log(ctx, "order.delivery", f"Lieferung zu Bestellung #{order.pk}: {summary}")
    return {"booked": summary, "order": orders(ctx, {"id": order.pk, "status": "all"})["orders"][0]}


@tool(
    "claim_offer",
    "Angebot annehmen",
    "Nimmt von einem offenen Angebot eines anderen Mitglieds etwas an, für einen meiner Planeten. Mengen höchstens "
    "so viel, wie noch zu haben ist (siehe Tool offers). Der Anbieter sieht die Annahme am Angebot.",
    {
        "offer_id": {"type": "integer", "description": "Nummer des Angebots"},
        "target": {"type": "string", "description": "mein Zielplanet, z. B. 3:42:3"},
        "items": ITEMS,
    },
    required=("offer_id", "target", "items"),
    write=True,
    idempotent=False,
)
def claim_offer(ctx: Context, args: dict) -> dict:
    offer_id = args.get("offer_id")
    offer = Offer.objects.filter(pk=offer_id).first() if isinstance(offer_id, int) else None
    if offer is None:
        raise ToolError(f"Kein Angebot #{offer_id}.")
    lines = list(OfferLine.objects.with_claimed().filter(offer=offer).select_related("resource", "ship"))
    data = _line_data(lines, args.get("items"), f"in Angebot #{offer.pk}")
    data["target"] = str(args.get("target") or "")
    try:
        offer, items, target = book_claim(offer.pk, ctx.user, data)
    except BookingError as error:
        raise ToolError(str(error)) from error
    summary = ", ".join(f"{quantity} {line.item}" for line, quantity in items)
    _log(ctx, "offer.claimed", f"Angebot #{offer.pk}: {summary} an {target}")
    return {"claimed": summary, "to": target, "offer": offers(ctx, {"id": offer.pk, "status": "all"})["offers"][0]}
