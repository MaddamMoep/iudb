"""Stores galaxy maps, solar systems, rankings and diplomacy.

The game text carries no timestamp, so the time of pasting counts as the time of observation;
only the ranking from the game API names when it was computed. Every handler compares it with
what is stored, so re-processing an older paste (``reparse``) never overwrites newer data.
"""

from datetime import datetime, timedelta

from django.urls import reverse
from django.utils import timezone

from accounts.models import AuditEvent
from ingest.handlers import Outcome, handles, player_check, refreshes
from scans.homeworld import apply_homeworld_values
from scans.models import Planet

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


@player_check
def _other_player(user, game_id: int) -> str:
    """The username is the in-game name, and the ranking of the game API gives names their ids.

    Without an id for the member's own name (no ranking yet, or renamed in the game since)
    nothing is certain, so nothing is refused."""
    own_id = Player.objects.filter(name__iexact=user.username).values_list("game_id", flat=True).first()
    if own_id is None or own_id == game_id:
        return ""
    other = Player.objects.filter(game_id=game_id).values_list("name", flat=True).first()
    return other or f"Spieler #{game_id}"


def _newer(stored, when) -> bool:
    return stored is not None and stored > when


@handles("galaxy_map")
def save_galaxy_map(record, paste):
    data = record.data
    galaxy, when = data["galaxy"], paste.submitted_at
    existing = {s.system: s for s in SolarSystem.objects.filter(galaxy=galaxy)}
    created = changed = 0
    for entry in data["systems"]:
        system = existing.get(entry["system"])
        is_new = system is None
        if is_new:
            system = SolarSystem(galaxy=galaxy, system=entry["system"])
        before = (system.discovered, system.kind, system.feature, system.mapped_at)
        if entry["status"] in {"discovered", "stargate"}:
            system.discovered = True  # "Unbekannt" is the submitter's view only and never undoes this
        if entry["status"] == "stargate":
            system.kind = "stargate"
        if entry["features"] and not _newer(system.mapped_at, when):
            system.feature = ", ".join(entry["features"])[:100]
        if not _newer(system.mapped_at, when):
            system.mapped_at = when
        if is_new:
            system.save()
            created += 1
        elif before != (system.discovered, system.kind, system.feature, system.mapped_at):
            system.save()
            changed += 1
    known = sum(1 for e in data["systems"] if e["status"] in {"discovered", "stargate"})
    message = f"{known} von {len(data['systems'])} Systemen entdeckt"
    status = "created" if created else "updated" if changed else "unchanged"
    return Outcome(status, message, reverse("universe_overview") + f"#galaxie-{galaxy}")


@handles("galaxy_list")
def save_galaxy_list(record, paste):
    when = paste.submitted_at
    created = changed = 0
    for entry in record.data["galaxies"]:
        galaxy, is_new = Galaxy.objects.get_or_create(number=entry["number"])
        if _newer(galaxy.seen_at, when):
            continue
        before = (galaxy.kind, galaxy.unlocked, galaxy.system_count, galaxy.stargate_count)
        galaxy.kind = entry.get("kind") or galaxy.kind
        for name in ("unlocked", "system_count", "stargate_count"):
            if entry.get(name) is not None:
                setattr(galaxy, name, entry[name])
        galaxy.seen_at = when
        galaxy.save()
        created += is_new
        changed += not is_new and before != (galaxy.kind, galaxy.unlocked, galaxy.system_count, galaxy.stargate_count)
    unlocked = sum(1 for entry in record.data["galaxies"] if entry.get("unlocked"))
    status = "created" if created else "updated" if changed else "unchanged"
    return Outcome(
        status, f"{len(record.data['galaxies'])} Galaxien, {unlocked} freigeschaltet", reverse("universe_overview")
    )


# A system seen again unchanged counts as a new system view once the stored one is this old.
SYSTEM_REFRESH_AFTER = timedelta(hours=6)


@refreshes("galaxy_system")
def system_view_is_old(record) -> bool:
    recent = timezone.now() - SYSTEM_REFRESH_AFTER
    return not SolarSystem.objects.filter(
        galaxy=record.data["galaxy"], system=record.data["system"], scanned_at__gte=recent
    ).exists()


@handles("galaxy_system")
def save_solar_system(record, paste):
    data = record.data
    when = paste.submitted_at
    system, created = SolarSystem.objects.get_or_create(galaxy=data["galaxy"], system=data["system"])
    url = system.get_absolute_url()
    if _newer(system.scanned_at, when):
        # The API names no central object, so a newer API view leaves it empty: an older page fills it.
        if data.get("center") and not system.center:
            system.center = data["center"][:50]
            system.save(update_fields=["center"])
            return Outcome("updated", "Neuere Systemansicht vorhanden; Zentralobjekt ergänzt.", url)
        return Outcome("skipped", "Es gibt schon eine neuere Systemansicht.", url)

    system.discovered = True
    system.kind = data.get("kind") or ""
    system.center = (data.get("center") or system.center)[:50]  # the API names no central object
    if data.get("features"):
        system.feature = ", ".join(data["features"])[:100]
    if data.get("position_count"):
        system.position_count = data["position_count"]
    first_scan = system.scanned_at is None
    system.scanned_at, system.scanned_by = when, paste.submitted_by
    system.save()

    events, homeworlds, released, colonies = [], [], 0, 0
    for entry in data["planets"]:
        planet, _ = Planet.objects.get_or_create(
            galaxy=data["galaxy"], system=data["system"], position=entry["position"]
        )
        _update_planet_types(planet, entry)
        owner = _owner(entry, when)
        colonies += owner is not None
        event = _apply_occupation(planet, owner, entry, paste, when)
        if event:
            events.append(event)
        if owner is not None:
            released += _release_reservations(planet, owner, when)
            if apply_homeworld_values(planet, paste, when):
                homeworlds.append(planet.coords)

    parts = [f"{colonies} besiedelt"]
    if events:
        parts.append("Änderungen: " + "; ".join(events))
    if homeworlds:
        parts.append("Werte auf Heimatplanet gesetzt: " + ", ".join(homeworlds))
    if released:
        parts.append(f"{released} Reservierung(en) beendet")
    if data["kind"] == "stargate":
        parts = ["Sternentor"]
    status = "created" if created or first_scan else "updated"
    return Outcome(status, ", ".join(parts), url)


@handles("planet_detail")
def save_planet_detail(record, paste):
    """One planet from its detail view: type, owner, alliance and planet name."""
    data = record.data
    when = paste.submitted_at
    planet, _ = Planet.objects.get_or_create(galaxy=data["galaxy"], system=data["system"], position=data["position"])
    url = planet.get_absolute_url()
    occupation = Occupation.objects.filter(planet=planet).select_related("owner").first()
    if occupation is not None and _newer(occupation.seen_at, when):
        return Outcome("skipped", "Es gibt schon neuere Angaben zu diesem Planeten.", url)

    if data["planet_type"]:
        _update_planet_types(planet, {"planet_type": data["planet_type"], "object_type": planet.object_type})
    if data["occupied"] is None:
        return Outcome("updated", "Planetentyp übernommen; Besitz unklar, nicht geändert.", url)

    owner = _owner(data, when) if data["occupied"] else None
    same_owner = occupation is not None and occupation.owner_id == (owner.pk if owner else None)
    entry = {
        "planet_name": data["planet_name"] if owner else "",
        "points": occupation.points if same_owner else None,  # the detail view shows no points
    }
    event = _apply_occupation(planet, owner, entry, paste, when)
    released = _release_reservations(planet, owner, when) if owner else 0
    if owner is None:
        parts = ["unbesetzt"]
    else:
        parts = [f"{owner.name} [{owner.alliance.tag}]" if owner.alliance else owner.name]
    if event:
        parts.append(event)
    if released:
        parts.append(f"{released} Reservierung(en) beendet")
    return Outcome("created" if occupation is None else "updated", ", ".join(parts), url)


def _update_planet_types(planet, entry):
    fields = []
    if entry["planet_type"] and planet.planet_type != entry["planet_type"][:50]:
        planet.planet_type = entry["planet_type"][:50]
        fields.append("planet_type")
    if planet.object_type != entry["object_type"][:50]:
        planet.object_type = entry["object_type"][:50]
        fields.append("object_type")
    if fields:
        planet.save(update_fields=fields + ["updated_at"])


def _owner(entry, when):
    if not entry["owner"]:
        return None
    player = Player.by_name(entry["owner"])
    alliance = Alliance.by_tag(entry["alliance_tag"]) if entry["alliance_tag"] else None
    player.set_alliance(alliance, entry.get("alliance_rank"), when)  # the page shows no rank: None keeps it
    if not _newer(player.last_seen_at, when):
        player.last_seen_at = when
    player.save()
    return player


def _apply_occupation(planet, owner, entry, paste, when) -> str:
    """Store the occupation; return a short description of an ownership change, if any."""
    occupation = Occupation.objects.filter(planet=planet).select_related("owner").first()
    values = {
        "owner": owner,
        "planet_name": entry["planet_name"][:100],
        "points": entry["points"],
        "seen_at": when,
        "seen_by": paste.submitted_by,
        "paste": paste,
    }
    if occupation is None:
        Occupation.objects.create(planet=planet, **values)
        return ""
    if _newer(occupation.seen_at, when):
        return ""
    old = occupation.owner
    for name, value in values.items():
        setattr(occupation, name, value)
    occupation.save()
    if (old.pk if old else None) == (owner.pk if owner else None):
        return ""
    if old and owner:
        kind = PlanetEvent.Kind.CHANGED
    else:
        kind = PlanetEvent.Kind.COLONIZED if owner else PlanetEvent.Kind.ABANDONED
    PlanetEvent.objects.get_or_create(
        planet=planet,
        paste=paste,
        defaults={
            "kind": kind,
            "seen_at": when,
            "old_owner": old.name if old else "",
            "new_owner": owner.name if owner else "",
        },
    )
    if kind == PlanetEvent.Kind.CHANGED:
        return f"{planet.coords} {old.name} → {owner.name}"
    if owner:
        return f"{planet.coords} von {owner.name} besiedelt"
    return f"{planet.coords} von {old.name} verlassen"


def _release_reservations(planet, owner, when) -> int:
    released = 0
    for reservation in Reservation.objects.active().filter(planet=planet, created_at__lte=when).select_related("user"):
        own = reservation.user.username.lower() == owner.name.lower()
        reservation.released_at = when
        reservation.release_reason = "selbst besiedelt" if own else f"besiedelt von {owner.name}"[:100]
        reservation.save(update_fields=["released_at", "release_reason"])
        released += 1
    return released


def _remove_marker_duplicate(name: str) -> None:
    """Delete the player "<name>Du" that parser version 1 created from the game's "Du" badge.

    Only players without planets are deleted; their scores came from the same rankings and are
    stored again for the right player.
    """
    Player.objects.filter(name__iexact=name + "Du", planets__isnull=True).delete()


def _ranked_at(data: dict, paste):
    """When the game computed the ranking (game API, since 2026-12-22), else the paste time."""
    if data.get("ranked_at"):
        ranked_at = datetime.fromisoformat(data["ranked_at"])
        if ranked_at <= paste.submitted_at:
            return ranked_at
    return paste.submitted_at


# The game computes the ranking every 12 hours (since 2026-12-22).
RANKING_INTERVAL = timedelta(hours=12)


def _same_ranking_time(category: str, entries: list[dict], when):
    """The time of the stored ranking a text copy repeats, else ``when``.

    The text page does not say when its ranking was computed. If the previous stored ranking is less
    than one interval old and has the same points for every player, the copy shows that ranking
    again. One point of difference is allowed: page and API may round differently."""
    before = PlayerScore.objects.filter(category=category, recorded_at__lt=when)
    previous = before.filter(recorded_at__gt=when - RANKING_INTERVAL).order_by("-recorded_at").first()
    if previous is None:
        return when
    stored = {
        name.lower(): points
        for name, points in PlayerScore.objects.filter(category=category, recorded_at=previous.recorded_at).values_list(
            "player__name", "points"
        )
    }
    for entry in entries:
        points = stored.get(entry["name"][:50].lower())
        if points is None or entry["points"] is None or abs(points - entry["points"]) > 1:
            return when
    return previous.recorded_at


def _with_id(name: str, game_id: int) -> str:
    """A unique stand-in for a player whose name now belongs to another one."""
    suffix = f" (#{game_id})"
    return name[: 50 - len(suffix)] + suffix


def _merge_player(player, other) -> None:
    """Move everything of ``other`` (the same player under another name) to ``player`` and delete it.
    The caller saves ``player``."""
    Occupation.objects.filter(owner=other).update(owner=player)
    known = set(player.scores.values_list("category", "recorded_at"))
    moved = [pk for pk, *key in other.scores.values_list("pk", "category", "recorded_at") if tuple(key) not in known]
    PlayerScore.objects.filter(pk__in=moved).update(player=player)
    groups = {
        "ranking_updated_at": ("points", "points_building", "points_research", "rank", "rank_change"),
        "alliance_updated_at": ("alliance", "alliance_rank"),
        "last_seen_at": (),
        "marked_at": ("mark", "mark_note", "marked_by"),
    }
    for time_field, fields in groups.items():
        theirs, ours = getattr(other, time_field), getattr(player, time_field)
        if theirs is not None and (ours is None or theirs > ours):
            for name in (time_field, *fields):
                setattr(player, name, getattr(other, name))
    other.delete()


def _ranked_player(entry: dict, when) -> tuple[Player, bool]:
    """(player, created) of a ranking entry: by the game's player id if the ranking has it, else by name.

    The caller saves the player. A new name in a ranking that is not older than the stored one
    renames the player; a row that a galaxy view or text page created under the other name is
    merged into it."""
    name, game_id = entry["name"][:50], entry.get("game_id")
    named = Player.objects.filter(name__iexact=name).first()
    if game_id is None:
        return (named, False) if named else (Player.objects.create(name=name), True)

    player = Player.objects.filter(game_id=game_id).first()
    created = player is None
    if created:
        if named is None:
            return Player.objects.create(name=name, game_id=game_id), True
        if named.game_id is None:
            named.game_id = game_id
            return named, False
        player = Player.objects.create(name=_with_id(name, game_id), game_id=game_id)
        outdated = _newer(named.ranking_updated_at, when)  # the name's later holder keeps it
    else:
        if named is not None and named.pk == player.pk:
            return player, False
        outdated = _newer(player.ranking_updated_at, when)

    if named is not None and named.game_id is None:
        seen = [t for t in (named.ranking_updated_at, named.alliance_updated_at, named.last_seen_at) if t]
        # an old name seen again after the rename belongs to someone else
        if outdated and any(t > player.ranking_updated_at for t in seen):
            return player, created
        _merge_player(player, named)
        named = None
    if not outdated:
        if named is not None:
            named.name = _with_id(named.name, named.game_id)
            named.save(update_fields=["name"])
        player.name = name
    return player, created


def _by_exact(rows, attribute: str) -> dict:
    """Rows by name or tag, without those that differ from another one only in case: lookups
    ignore case, so which one is meant is left to the query."""
    groups: dict[str, list] = {}
    for row in rows:
        groups.setdefault(getattr(row, attribute).lower(), []).append(row)
    return {getattr(group[0], attribute): group[0] for group in groups.values() if len(group) == 1}


class _PlayerRanking:
    """Stores the entries of one player ranking.

    Almost all players are known under the same name; they are loaded and saved together. New,
    renamed and ambiguous ones go through ``_ranked_player`` one by one."""

    FIELDS = {
        "total": ("alliance", "alliance_rank", "alliance_updated_at", "rank", "rank_change", "ranking_updated_at"),
    }
    POINTS = {"total": "points", "building": "points_building", "research": "points_research"}

    def __init__(self, category: str, when, partial: bool):
        self.category, self.when, self.partial = category, when, partial
        self.points_field = self.POINTS.get(category)
        self.fields = [*self.FIELDS.get(category, ()), *([self.points_field] if self.points_field else [])]
        self.alliances = _by_exact(Alliance.objects.all(), "tag") if category == "total" else {}
        self.changed: dict[int, Player] = {}
        self.new_scores: list[PlayerScore] = []
        self._load()

    def _load(self) -> None:
        # Locked in a fixed order, so two rankings at once do not deadlock or overwrite each other.
        players = Player.objects.select_for_update().order_by("pk").prefetch_related("alliance")
        self.players = _by_exact(players, "name")
        scores = PlayerScore.objects.filter(category=self.category, recorded_at=self.when)
        self.scored = set(scores.values_list("player_id", flat=True))

    def add(self, entry: dict) -> bool:
        """Store an entry; whether the player is new."""
        player = self.players.get(entry["name"][:50])
        known = player is not None and entry.get("game_id") in (None, player.game_id)
        if not known or entry.get("is_self"):
            return self._add_single(entry)
        if player.pk not in self.scored:
            self.scored.add(player.pk)
            self.new_scores.append(self._score(player, entry))
        before = [getattr(player, Player._meta.get_field(name).attname) for name in self.fields]
        self._apply(player, entry)
        if before != [getattr(player, Player._meta.get_field(name).attname) for name in self.fields]:
            self.changed[player.pk] = player
        return False

    def _add_single(self, entry: dict) -> bool:
        self.save()  # what follows reads and changes players in the database
        player, is_new = _ranked_player(entry, self.when)
        if entry.get("is_self"):
            _remove_marker_duplicate(entry["name"])
        if not PlayerScore.objects.filter(player=player, category=self.category, recorded_at=self.when).exists():
            self._score(player, entry).save()
        self._apply(player, entry)
        player.save()
        self._load()
        return is_new

    def _score(self, player, entry: dict) -> PlayerScore:
        return PlayerScore(
            player=player,
            category=self.category,
            recorded_at=self.when,
            points=entry["points"],
            rank=entry["rank"],
            rank_change=entry.get("rank_change"),
            partial=self.partial,
        )

    def _apply(self, player, entry: dict) -> None:
        """Set the player's current values unless they come from a newer ranking."""
        if _newer(player.ranking_updated_at, self.when):
            return
        if self.category == "total":
            player.set_alliance(self._alliance(entry["tag"]), entry["alliance_rank"], self.when)
            player.rank = entry["rank"]
            player.rank_change = entry.get("rank_change")
            player.ranking_updated_at = self.when
        if self.points_field:
            setattr(player, self.points_field, entry["points"])

    def _alliance(self, tag: str) -> Alliance | None:
        if not tag:
            return None
        if tag not in self.alliances:
            self.alliances[tag] = Alliance.by_tag(tag)
        return self.alliances[tag]

    def save(self) -> None:
        # ignore_conflicts: another ranking of the same time may be processed right now
        PlayerScore.objects.bulk_create(self.new_scores, ignore_conflicts=True)
        if self.changed:
            Player.objects.bulk_update(self.changed.values(), self.fields)
        self.new_scores, self.changed = [], {}


@handles("player_ranking")
def save_player_ranking(record, paste):
    data = record.data
    when = _ranked_at(data, paste)
    category = data["category"]
    if not data.get("ranked_at"):
        when = _same_ranking_time(category, data["players"], when)
    ranking = _PlayerRanking(category, when, partial=not data.get("complete", True))
    created = sum(ranking.add(entry) for entry in data["players"])
    ranking.save()
    updated = len(data["players"])
    message = f"{updated} Spieler ({created} neu)"
    return Outcome("updated" if updated else "unchanged", message, reverse("player_list"))


@handles("alliance_ranking")
def save_alliance_ranking(record, paste):
    data = record.data
    when = _ranked_at(data, paste)
    if data["category"] != "total":
        return Outcome("skipped", "Nur die Gesamtwertung der Allianzen wird übernommen.", reverse("alliance_list"))
    known = _by_exact(Alliance.objects.select_for_update().order_by("pk"), "tag")
    scored = set(AllianceScore.objects.filter(recorded_at=when).values_list("alliance_id", flat=True))
    scores, changed = [], {}
    count = 0
    for entry in data["alliances"]:
        alliance = known.get(entry["tag"])
        if alliance is None or (entry["name"] and alliance.name != entry["name"]):
            alliance = Alliance.by_tag(entry["tag"], entry["name"])
            alliance = changed.get(alliance.pk, alliance)
        if alliance.pk not in scored:
            scored.add(alliance.pk)
            scores.append(
                AllianceScore(
                    alliance=alliance,
                    recorded_at=when,
                    points=entry["points"],
                    avg_points=entry["avg_points"],
                    member_count=entry["members"],
                    rank=entry["rank"],
                    rank_change=entry.get("rank_change"),
                )
            )
        if _newer(alliance.ranking_updated_at, when):
            continue
        alliance.member_count = entry["members"]
        alliance.points = entry["points"]
        alliance.avg_points = entry["avg_points"]
        alliance.rank = entry["rank"]
        alliance.rank_change = entry.get("rank_change")
        alliance.ranking_updated_at = when
        changed[alliance.pk] = alliance
        count += 1
    AllianceScore.objects.bulk_create(scores, ignore_conflicts=True)
    fields = ["member_count", "points", "avg_points", "rank", "rank_change", "ranking_updated_at"]
    if changed:
        Alliance.objects.bulk_update(changed.values(), fields)
    return Outcome("updated" if count else "unchanged", f"{count} Allianzen", reverse("alliance_list"))


@handles("diplomacy")
def save_diplomacy(record, paste):
    submitter = paste.submitted_by
    url = reverse("alliance_list")
    if submitter is None or not submitter.can_manage_members:
        return Outcome("skipped", "Diplomatie übernehmen nur Admin, HP und HC. Der Text ist gespeichert.", url)

    data = record.data
    when = paste.submitted_at
    listed, changes = set(), []
    for relation in data["relations"]:
        alliance = Alliance.by_tag(relation["tag"], relation["name"])
        listed.add(alliance.pk)
        if not relation["status"] or _newer(alliance.status_updated_at, when):
            continue
        if alliance.status != relation["status"]:
            changes.append(f"[{alliance.tag}] → {Alliance.Status(relation['status']).label}")
        alliance.status = relation["status"]
        alliance.status_since = relation["since"]
        alliance.status_updated_at = when
        alliance.save()

    if data.get("complete"):
        # the game lists every NAP and war; relations missing from the list have ended
        for alliance in Alliance.objects.filter(status__in=["nap", "war"]).exclude(pk__in=listed):
            if _newer(alliance.status_updated_at, when):
                continue
            changes.append(f"[{alliance.tag}] → neutral")
            alliance.status, alliance.status_since, alliance.status_updated_at = "", None, when
            alliance.save()

    if changes:
        AuditEvent.log(None, "diplomacy.paste", "Diplomatie übernommen: " + ", ".join(changes), user=submitter)
    message = ", ".join(changes) if changes else f"{len(data['relations'])} Beziehungen, keine Änderung"
    return Outcome("updated" if changes else "unchanged", message, url)
