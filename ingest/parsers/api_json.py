"""JSON responses of the game's web API (``api.iceuniverse.de``), copied by a member.

The game front end loads its data as JSON. A member can copy a response from the browser's
developer tools (tab "Netzwerk", e.g. ``/research``, ``/buildings?planetId=…``, ``/shipyard``,
``/ranking/overview``, ``/galaxies`` or the galaxy and system views) and paste or upload it
like any other page. iudb never contacts the API and
never handles session cookies.

The API is **unofficial and undocumented** (as of 2026-12-10); whether its use is allowed is
not confirmed. Fields may change at any time, so the parsers are tolerant: unknown fields are
ignored, missing fields are allowed. Only the static catalogue values are kept; values that
depend on the player or planet are used at most for the submitter's own "owned" marks and
personal cost factors (government).
Data about other players (``firstResearcher``) is dropped.

Tech items reference each other by game id (``kolonie_felsige_planeten``), not by name. Ids
whose name is in the same response are resolved; the others are passed on with the game id
and a provisional name made from the id, which the tech tree resolves by game id or slug.
"""

from __future__ import annotations

import json
from datetime import datetime
from functools import lru_cache

from .base import ParsedRecord, Parser, ParseResult, register

UNOFFICIAL = "Inoffizieller API-Import: Die Werte sind nicht offiziell bestätigt und können sich jederzeit ändern."

# normalized resource keys of the API -> names the tech tree knows (``Resource.ALIASES``)
RESOURCE_NAMES = {
    "iron": "Eisen",
    "steel": "Stahl",
    "vv4a": "VV4A",
    "chemicals": "Chemie",
    "ice": "Eis",
    "water": "Wasser",
    "energy": "Energie",
    "credits": "Credits",
    "population": "Bevölkerung",
    "research_points": "Forschungspunkte",
    "satisfaction": "Zufriedenheit",
}
# German keys in "kosten"/"bringt" that name a resource
GERMAN_RESOURCES = {
    "eisen",
    "stahl",
    "vv4a",
    "chemische_elemente",
    "eis",
    "wasser",
    "energie",
    "credits",
    "bevoelkerung",
    "forschungspunkte",
    "zufriedenheit",
}
# groups in "ermoeglicht" -> tech item kind; other groups (levels, declarations) are not items
ENABLE_KINDS = {
    "forschungen": "research",
    "gebaeude": "building",
    "prototypen": "ship",
    "schiffe": "ship",
    "verteidigungsanlagen": "defense",
}
NAME_GROUPS = {"building": "gebaeude", "ship": "schiffe"}  # groups in "unlockNames"
RANKING_CATEGORIES = {
    "total": ("total", "totalPoints", "Gesamtpunkte"),
    "buildings": ("building", "buildingPoints", "Gebäudepunkte"),
    "research": ("research", "researchPoints", "Forschungspunkte"),
}


@lru_cache(maxsize=4)
def load(text: str) -> dict | None:
    """The pasted text as a JSON object, or None if it is no JSON object."""
    text = text.strip()
    if not text.startswith("{"):
        return None
    try:
        data = json.loads(text)
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def _dicts(value) -> list[dict]:
    return [entry for entry in value if isinstance(entry, dict)] if isinstance(value, list) else []


def _ids(value) -> list[str]:
    return [entry for entry in value if isinstance(entry, str) and entry] if isinstance(value, list) else []


def _number(value):
    """Numbers sometimes come as strings ("10168.37"); whole floats become int."""
    if isinstance(value, str):
        try:
            value = float(value)
        except ValueError:
            return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return int(value) if float(value).is_integer() else value


def _de(value) -> str:
    """Number in German format for effect texts: 1.000 or 2,5."""
    if isinstance(value, int):
        return f"{value:,}".replace(",", ".")
    return f"{value:,.2f}".rstrip("0").rstrip(".").replace(",", " ").replace(".", ",").replace(" ", ".")


def _provisional_name(game_id: str) -> str:
    # "kleine_eisenmine" -> "kleine eisenmine": same slug as the display name "kleine Eisenmine"
    return game_id.replace("_", " ")


def _ref(game_id: str, kind: str, names: dict[str, str]) -> dict:
    return {"name": names.get(game_id) or _provisional_name(game_id), "level": None, "kind": kind, "game_id": game_id}


def _duration(hours) -> str:
    """Build time in the format of the building page ("3 Std.", "5 Minuten")."""
    hours = _number(hours)
    if hours is None or hours <= 0:
        return ""
    minutes = round(hours * 60)
    if minutes < 60:
        return f"{minutes} Minuten"
    if minutes % 60 == 0:
        return f"{minutes // 60} Std."
    return f"{minutes // 60} Std. {minutes % 60} Min."


def _hms_hours(text) -> float | None:
    """'03:00:00' -> 3.0, '2 Tage 00:00:00' -> 48.0"""
    if not isinstance(text, str):
        return None
    days = 0
    words = text.split()
    if len(words) == 3 and words[1].lower() in ("tag", "tage"):
        try:
            days = int(words[0])
        except ValueError:
            return None
        text = words[2]
    parts = text.split(":")
    try:
        numbers = [int(part) for part in parts]
    except ValueError:
        return None
    while len(numbers) < 3:
        numbers.append(0)
    return days * 24 + numbers[0] + numbers[1] / 60 + numbers[2] / 3600


def _normalized_costs(costs) -> dict[str, int]:
    if not isinstance(costs, dict):
        return {}
    result = {}
    for key, value in costs.items():
        amount = _number(value)
        if amount and key in RESOURCE_NAMES and key != "population":
            result[RESOURCE_NAMES[key]] = amount
    return result


def _german_costs(costs, skip=("forschungspunkte", "bevoelkerung")) -> dict[str, int]:
    if not isinstance(costs, dict):
        return {}
    result = {}
    for key, value in costs.items():
        amount = _number(value)
        if amount and key not in skip:
            result[key.replace("_", " ")] = amount
    return result


def _plain_effects(values) -> list[str]:
    """{"forschung_prozent": 8} -> ["forschung prozent: 8"], as on the research dialog."""
    if not isinstance(values, dict):
        return []
    effects = []
    for key, value in values.items():
        number = _number(value)
        if number is not None and number != 0:
            effects.append(f"{key.replace('_', ' ')}: {_de(number)}")
        elif isinstance(value, str) and value:
            effects.append(f"{key.replace('_', ' ')}: {value}")
    return effects


def _enables(groups, names_by_kind: dict[str, dict[str, str]], own_id: str) -> list[dict]:
    if not isinstance(groups, dict):
        return []
    items = []
    for group, kind in ENABLE_KINDS.items():
        for game_id in _ids(groups.get(group)):
            if kind == "research" and game_id == own_id:
                continue
            items.append(_ref(game_id, kind, names_by_kind.get(kind, {})))
    return items


# --------------------------------------------------------------------------- research


def _research_record(entry: dict, research_names: dict[str, str]) -> ParsedRecord:
    game_id, name = entry["id"], entry["name"]
    costs = entry.get("kosten") if isinstance(entry.get("kosten"), dict) else {}
    requires_groups = entry.get("voraussetzungen") if isinstance(entry.get("voraussetzungen"), dict) else {}
    unlock_names = entry.get("unlockNames") if isinstance(entry.get("unlockNames"), dict) else {}
    names_by_kind = {"research": research_names}
    for kind, group in NAME_GROUPS.items():
        if isinstance(unlock_names.get(group), dict):
            names_by_kind[kind] = {k: v for k, v in unlock_names[group].items() if isinstance(v, str)}

    requires = [_ref(rid, "research", research_names) for rid in _ids(requires_groups.get("forschungen"))]
    requires += [
        _ref(bid, "building", names_by_kind.get("building", {})) for bid in _ids(requires_groups.get("gebaeude"))
    ]

    attributes: dict = {}
    if _number(entry.get("evolution")) is not None:
        attributes["evo"] = _number(entry["evolution"])
    if "wiederholbar" in entry:
        attributes["repeatable"] = bool(entry["wiederholbar"])
    if "platzhalter" in entry:
        attributes["game_placeholder"] = bool(entry["platzhalter"])
    if "temporarilyDisabled" in entry:
        reason = entry.get("temporaryLockReason")
        attributes["temporarily_disabled"] = (reason or "ja") if entry["temporarilyDisabled"] else ""

    status = entry.get("status")
    data = {
        "kind": "research",
        "game_id": game_id,
        "name": name,
        "category": entry.get("gebiet") if isinstance(entry.get("gebiet"), str) else "",
        "description": entry.get("beschreibung") if isinstance(entry.get("beschreibung"), str) else "",
        "fp": _number(costs.get("forschungspunkte")),
        "costs": _german_costs(costs),
        "duration": "",
        "requires": requires,
        "requires_known": True,
        "enables": _enables(entry.get("ermoeglicht"), names_by_kind, game_id),
        "effects": _plain_effects(entry.get("bringt")),
        "attributes": attributes,
        # player status: only the submitter's own "owned" mark
        "owned": status == "completed" or entry.get("completed") is True if status or "completed" in entry else None,
        "source": "api",
    }
    warnings = [] if data["fp"] is not None or data["costs"] else ["Keine Forschungskosten gefunden."]
    return ParsedRecord(kind="tech_item", label=f"Forschung {name}", data=data, warnings=warnings)


@register
class ApiResearchParser(Parser):
    key = "api_research"
    label = "Forschung (JSON aus der Spiel-API, inoffiziell)"
    version = 1

    def recognize(self, text: str) -> float:
        data = load(text)
        if data is None or not _dicts(data.get("research")):
            return 0.0
        first = _dicts(data["research"])[0]
        return 0.99 if "id" in first and ("kosten" in first or "voraussetzungen" in first) else 0.3

    def parse(self, text: str) -> ParseResult:
        result = ParseResult(warnings=[UNOFFICIAL])
        data = load(text) or {}
        entries = [e for e in _dicts(data.get("research")) if isinstance(e.get("id"), str) and e.get("name")]
        skipped = len(_dicts(data.get("research"))) - len(entries)
        if skipped:
            result.warnings.append(f"{skipped} Einträge ohne id oder Namen übersprungen.")
        names = {e["id"]: e["name"] for e in entries}
        unknown: set[str] = set()
        for entry in entries:
            record = _research_record(entry, names)
            result.records.append(record)
            references = record.data["requires"] + record.data["enables"]
            unknown.update(r["game_id"] for r in references if r["kind"] == "research" and r["game_id"] not in names)
        if unknown:
            result.warnings.append(
                f"{len(unknown)} Forschungs-IDs werden verwendet, stehen aber nicht im Katalog: "
                + ", ".join(sorted(unknown)[:10])
            )
        if not entries:
            result.warnings.append("Keine Forschung im JSON gefunden.")
        return result


# --------------------------------------------------------------------------- buildings


def _level_rows(levels) -> list[dict]:
    """[{stufe, kosten, bringt}] -> table rows like on the building page.

    ``bringt`` is the increase per level, not the sum.
    """
    rows = []
    for level in _dicts(levels):
        row = {"Stufe": _number(level.get("stufe"))}
        row.update(_german_costs(level.get("kosten"), skip=()))
        bringt = level.get("bringt") if isinstance(level.get("bringt"), dict) else {}
        for key, value in bringt.items():
            if _number(value) is not None:
                row[f"+ {key.replace('_', ' ')}"] = _number(value)
        rows.append(row)
    columns = list(dict.fromkeys(column for row in rows for column in row))
    return [{column: row.get(column, "") for column in columns} for row in rows]


def _building_effects(entry: dict) -> list[str]:
    effects = []
    production = entry.get("production") if isinstance(entry.get("production"), dict) else {}
    consumption = entry.get("consumption") if isinstance(entry.get("consumption"), dict) else {}
    for key, value in production.items():
        amount = _number(value)
        if amount and key in RESOURCE_NAMES:
            effects.append(f"{'+' if amount > 0 else '−'}{_de(abs(amount))} {RESOURCE_NAMES[key]}")
    bringt = entry.get("bringt") if isinstance(entry.get("bringt"), dict) else {}
    if not production:
        effects += _plain_effects({k: v for k, v in bringt.items() if k in GERMAN_RESOURCES})
    # effects without a normalized counterpart, e.g. "forschung_prozent"
    effects += _plain_effects({k: v for k, v in bringt.items() if k not in GERMAN_RESOURCES})
    for key, value in consumption.items():
        amount = _number(value)
        if amount and key in RESOURCE_NAMES:
            effects.append(f"Betriebskosten: −{_de(abs(amount))} {RESOURCE_NAMES[key]}/h")
    if not consumption:
        upkeep = entry.get("betriebskosten") if isinstance(entry.get("betriebskosten"), dict) else {}
        effects += [f"Betriebskosten: −{e}" for e in _plain_effects(upkeep)]
    if _number(entry.get("wasser_energie_pro_stunde")):
        effects.append(f"Wasser-Energie pro Stunde: {_de(_number(entry['wasser_energie_pro_stunde']))}")
    return effects


def _limit(entry: dict) -> tuple[int | None, str]:
    limit = _number(entry.get("maxCount"))
    if limit is None:
        limit = _number(entry.get("maximale_anzahl"))
    if entry.get("maximale_anzahl_global"):
        return limit, "Spieler"
    if entry.get("maximale_anzahl_je_planet_mit_mond"):
        return limit, "Planet mit Mond"
    return limit, "Planet"


def _notes(entry: dict, building_names: dict[str, str]) -> list[str]:
    """Developer notes and requirements the tech tree cannot model: shown, not interpreted."""
    notes = []
    for key in ("bringt_quelltext", "quelltext_anomalie", "kosten_hinweis"):
        if isinstance(entry.get(key), str) and entry[key].strip():
            notes.append(entry[key].strip())
    if entry.get("weitere_stufen_laut_quelle"):
        notes.append("Laut Quelle gibt es weitere Stufen.")
    requires = entry.get("voraussetzungen") if isinstance(entry.get("voraussetzungen"), dict) else {}
    group = _ids(requires.get("gebaeude_gruppe"))
    if group:
        names = ", ".join(building_names.get(gid) or _provisional_name(gid) for gid in group)
        notes.append(f"Gebäudegruppe als Voraussetzung: {names}")
    for extra in requires.get("weitere_komplexe_voraussetzungen") or []:
        if isinstance(extra, dict):
            text = " ".join(str(extra[key]) for key in ("typ", "wert") if extra.get(key))
        else:
            text = str(extra)
        if text.strip():
            notes.append(f"Weitere Voraussetzung: {text.strip()}")
    return notes


def _building_owned(entry: dict) -> bool | None:
    """Built anywhere by the submitter (``globalCount`` counts all planets)."""
    for key in ("globalCount", "localCount"):
        count = _number(entry.get(key))
        if count is not None:
            return count > 0
    level_info = entry.get("levelInformation") if isinstance(entry.get("levelInformation"), dict) else {}
    level = _number(level_info.get("completedLevel"))
    if level is not None:
        return level > 0
    return entry["alreadyOwned"] if isinstance(entry.get("alreadyOwned"), bool) else None


def _building_count(entry: dict) -> int | None:
    """How many the submitter has built on all planets together (``globalCount``)."""
    count = _number(entry.get("globalCount"))
    return None if count is None else max(int(count), 0)


def _cost_factor(cost_details: dict) -> dict | None:
    """The submitter's personal cost and time factor for this building, from the government.

    Planet features ("featureCostFactor") are left out: the building JSON is loaded per planet
    and does not name it. The increase with the number built is left out as well.
    """
    cost = _number(cost_details.get("governmentCostFactor"))
    time = _number(cost_details.get("governmentTimeFactor"))
    if cost is None and time is None:
        return None
    government = cost_details.get("governmentType")
    return {
        "government": government.strip() if isinstance(government, str) else "",
        "cost": cost if cost and cost > 0 else 1,
        "time": time if time and time > 0 else 1,
    }


def _first_level(levels) -> dict:
    """The entry of level 1 with its costs, {} for a building without levels."""
    for level in _dicts(levels):
        if _number(level.get("stufe")) == 1 and isinstance(level.get("kosten"), dict):
            return level
    return {}


def _building_record(entry: dict, building_names: dict[str, str]) -> ParsedRecord:
    game_id, name = entry["id"], entry["name"]
    requires_groups = entry.get("voraussetzungen") if isinstance(entry.get("voraussetzungen"), dict) else {}
    cost_details = entry.get("costDetails") if isinstance(entry.get("costDetails"), dict) else {}

    # Neutral catalogue values only. "costs" and "buildTimeHours" are the submitter's own values
    # ("effectiveCosts": government, planet features, number built); they are used only when
    # nothing neutral is in the entry, and then count as observed.
    costs = _normalized_costs(cost_details.get("baseCosts")) or _german_costs(entry.get("kosten"))
    costs_tentative = False
    if not costs and not cost_details and _normalized_costs(entry.get("costs")):
        costs, costs_tentative = _normalized_costs(entry.get("costs")), True
    hours = cost_details.get("baseBuildTimeHours")
    if _number(hours) is None:
        hours = _hms_hours(entry.get("dauer"))
    if _number(hours) is None and not costs_tentative and not cost_details:
        hours = entry.get("buildTimeHours")
    # For a building with levels "baseCosts" are those of the next level on the planet the list was
    # loaded for, so they differ from list to list. Level 1 is the same for everyone.
    first_level = _first_level(entry.get("levels") or entry.get("stufen"))
    if first_level:
        costs, costs_tentative = _german_costs(first_level["kosten"]), False
        if _number(_hms_hours(first_level.get("dauer"))) is not None:
            hours = _hms_hours(first_level["dauer"])

    attributes: dict = {}
    workers = _number(entry.get("populationRequired"))
    if workers is None and isinstance(entry.get("kosten"), dict):
        workers = _number(entry["kosten"].get("bevoelkerung"))
    if first_level and _number(first_level["kosten"].get("bevoelkerung")) is not None:
        workers = _number(first_level["kosten"]["bevoelkerung"])
    if workers is not None:
        attributes["workers"] = workers
    points = _number(entry.get("points"))
    if points is None:
        points = _number(entry.get("punkte"))
    if _number(first_level.get("punkte")) is not None:
        points = _number(first_level["punkte"])
    if points is not None:
        attributes["points"] = points
    limit, scope = _limit(entry)
    if limit:
        attributes["limit"], attributes["limit_scope"] = limit, scope
    levels = _level_rows(entry.get("levels") or entry.get("stufen"))
    if levels:
        attributes["levels"] = levels
        attributes["max_level"] = len(levels)
    if not costs and not levels:
        attributes["free"] = True
    for key, attribute in (("kolotyp", "colony_types"), ("planeteigenschaften", "planet_features")):
        values = [str(v) for v in requires_groups.get(key) or [] if v]
        if key == "planeteigenschaften":
            values += [str(v) for v in requires_groups.get("planetentyp") or [] if v]
        attributes[attribute] = ", ".join(values)
    destroyable = [str(v) for v in entry.get("zerstoerbar_durch") or [] if v]
    if destroyable:
        attributes["destroyable_by"] = destroyable
    notes = _notes(entry, building_names)
    if notes:
        attributes["notes"] = notes

    research_ids = _ids(entry.get("researchRequirements")) or _ids(requires_groups.get("forschungen"))
    building_ids = _ids(entry.get("buildingRequirements")) or _ids(requires_groups.get("gebaeude"))
    requires = [_ref(rid, "research", {}) for rid in research_ids]
    # "gebaeude_alternativen" (since 2026-12-22): a required building another one can stand in
    # for, e.g. {"kleines_stahlwerk": ["grosses_stahlwerk"]}
    alternatives = requires_groups.get("gebaeude_alternativen")
    alternatives = alternatives if isinstance(alternatives, dict) else {}
    for bid in building_ids:
        ref = _ref(bid, "building", building_names)
        ref["alternatives"] = [_ref(alt, "building", building_names) for alt in _ids(alternatives.get(bid))]
        requires.append(ref)

    data = {
        "kind": "building",
        "game_id": game_id,
        "name": name,
        "category": "",  # the API has no building categories; the page's categories are kept
        "description": entry.get("beschreibung") if isinstance(entry.get("beschreibung"), str) else "",
        "fp": None,
        "costs": costs,
        "costs_tentative": costs_tentative,
        "duration": _duration(hours),
        "cost_factor": _cost_factor(cost_details),
        "requires": requires,
        "requires_known": True,
        "enables": _enables(entry.get("ermoeglicht"), {"building": building_names}, game_id),
        "effects": _building_effects(entry),
        "attributes": attributes,
        "owned": _building_owned(entry),
        "owned_count": _building_count(entry),
        "source": "api",
    }
    return ParsedRecord(kind="tech_item", label=f"Gebäude {name}", data=data)


def _drop_stand_in_unlocks(records: list[ParsedRecord]) -> None:
    """Drop unlocks that only stand in for a requirement.

    The game lists a building that can replace a required one ("gebaeude_alternativen") under
    "ermoeglicht" as well, e.g. "grosses Stahlwerk" enables "kleines Forschungslabor". As an
    unlock it would become a requirement of its own, so the lab would need both steel works.
    """
    stand_ins: dict[str, set[str]] = {}  # building -> buildings that only replace a requirement
    for record in records:
        requires = record.data["requires"]
        hard = {r["game_id"] for r in requires}
        stand_ins[record.data["game_id"]] = {a["game_id"] for r in requires for a in r.get("alternatives", [])} - hard
    for record in records:
        own = record.data["game_id"]
        record.data["enables"] = [
            e
            for e in record.data["enables"]
            if not (e["kind"] == "building" and own in stand_ins.get(e["game_id"], set()))
        ]


@register
class ApiBuildingsParser(Parser):
    key = "api_buildings"
    label = "Gebäude (JSON aus der Spiel-API, inoffiziell)"
    # 2: owned_count from globalCount; 3: neutral base costs, personal cost factors;
    # 4: alternatives of required buildings; 5: costs of level 1 for buildings with levels
    version = 5

    def recognize(self, text: str) -> float:
        data = load(text)
        if data is None or not _dicts(data.get("buildings")):
            return 0.0
        first = _dicts(data["buildings"])[0]
        return 0.99 if "id" in first and ("costs" in first or "kosten" in first) else 0.3

    def parse(self, text: str) -> ParseResult:
        result = ParseResult(warnings=[UNOFFICIAL])
        data = load(text) or {}
        entries = [e for e in _dicts(data.get("buildings")) if isinstance(e.get("id"), str) and e.get("name")]
        skipped = len(_dicts(data.get("buildings"))) - len(entries)
        if skipped:
            result.warnings.append(f"{skipped} Einträge ohne id oder Namen übersprungen.")
        names = {e["id"]: e["name"] for e in entries}
        unknown: set[str] = set()
        for entry in entries:
            record = _building_record(entry, names)
            result.records.append(record)
            unknown.update(
                r["game_id"] for r in record.data["requires"] if r["kind"] == "building" and r["game_id"] not in names
            )
        _drop_stand_in_unlocks(result.records)
        if unknown:
            result.warnings.append(
                f"{len(unknown)} Gebäude-IDs werden verwendet, stehen aber nicht im Katalog: "
                + ", ".join(sorted(unknown)[:10])
            )
        if not entries:
            result.warnings.append("Kein Gebäude im JSON gefunden.")
        return result


# --------------------------------------------------------------------------- shipyard

# value groups of a ship -> section title on the detail page
SHIP_SECTIONS = {
    "daten": "Flugdaten",
    "zivile_daten": "Ladekapazität",
    "kampfdaten": "Kampfdaten",
    "effektivitaet": "Effektivität gegen (%)",
    "spionagefaehigkeiten": "Spionage",
}
SHIP_LABELS = {
    "geschwindigkeit_sol": "Geschwindigkeit Sol",
    "geschwindigkeit_gal": "Geschwindigkeit Gal",
    "verbrauch_chemische_elemente": "Verbrauch Chemie",
    "ladekapazitaet_klasse_1": "Klasse 1",
    "ladekapazitaet_klasse_2": "Klasse 2",
    "ladekapazitaet_bevoelkerung": "Bevölkerung",
    "planetare_def": "Planetare Verteidigung",
    "orbitale_def": "Orbitale Verteidigung",
}
# words of API keys written without umlauts
UMLAUT_WORDS = {
    "bevoelkerung": "Bevölkerung",
    "effektivitaet": "Effektivität",
    "gebaeudespionage": "Gebäudespionage",
    "jaeger": "Jäger",
    "ladekapazitaet": "Ladekapazität",
    "zerstoerer": "Zerstörer",
}


def _key_label(key: str) -> str:
    """'panzerung_kinetisch' -> 'Panzerung kinetisch'."""
    if key in SHIP_LABELS:
        return SHIP_LABELS[key]
    words = [UMLAUT_WORDS.get(word, word) for word in key.split("_") if word]
    text = " ".join(words)
    return text[:1].upper() + text[1:]


def _ship_tables(entry: dict) -> dict[str, list[list]]:
    """Value groups as [label, value] rows; numbers and short texts ("n / a") are kept."""
    tables = {}
    for group, title in SHIP_SECTIONS.items():
        values = entry.get(group) if isinstance(entry.get(group), dict) else {}
        rows = []
        for key, value in values.items():
            number = _number(value)
            if isinstance(number, int):
                rows.append([_key_label(key), number])
            elif number is not None:  # 1.5 -> "1,5": the page formats whole numbers only
                rows.append([_key_label(key), _de(number)])
            elif isinstance(value, str) and value.strip():
                rows.append([_key_label(key), value.strip()])
        if rows:
            tables[title] = rows
    return tables


def _texts(value) -> list[str]:
    return [str(v).strip() for v in value if str(v).strip()] if isinstance(value, list) else []


def _ship_record(entry: dict) -> ParsedRecord:
    game_id, name = entry["id"], entry["name"]
    costs = entry.get("kosten") if isinstance(entry.get("kosten"), dict) else {}
    requires_groups = entry.get("voraussetzungen") if isinstance(entry.get("voraussetzungen"), dict) else {}
    requires = [_ref(rid, "research", {}) for rid in _ids(requires_groups.get("forschungen"))]
    requires += [_ref(bid, "building", {}) for bid in _ids(requires_groups.get("gebaeude"))]

    attributes: dict = {}
    crew = _number(costs.get("bevoelkerung"))
    if crew is not None:
        attributes["crew"] = crew
    # alternatives (any one of them builds the ship), so not requirements of the tech tree
    attributes["shipyards"] = _ids(entry.get("werften"))
    attributes["actions"] = _texts(entry.get("aktionen"))
    attributes["specials"] = _texts(entry.get("besonderheiten"))
    attributes["ship_tables"] = _ship_tables(entry)
    if "temporarilyDisabled" in entry:
        reason = entry.get("temporaryLockReason")
        attributes["temporarily_disabled"] = (reason or "ja") if entry["temporarilyDisabled"] else ""

    data = {
        "kind": "ship",
        "game_id": game_id,
        "name": name,
        "category": "",
        "description": entry.get("beschreibung") if isinstance(entry.get("beschreibung"), str) else "",
        "fp": None,
        "costs": _german_costs(costs),
        "duration": _duration(_hms_hours(entry.get("dauer"))),
        "requires": requires,
        "requires_known": True,
        "enables": [],
        "effects": [],
        "attributes": attributes,
        # "unlocked" only says the research is done, not that the submitter owns such a ship
        "owned": None,
        "source": "api",
    }
    warnings = [] if data["costs"] else ["Keine Baukosten gefunden."]
    return ParsedRecord(kind="tech_item", label=f"Schiff {name}", data=data, warnings=warnings)


def _yards_record(data: dict) -> ParsedRecord | None:
    """The submitter's shipyards per planet (``planets[].yards``): slots, occupied, available.

    None when the response has no ``planets`` list; a planet without shipyards is kept, so the
    handler knows its shipyards are gone.
    """
    if not isinstance(data.get("planets"), list):
        return None
    planets = []
    for planet in _dicts(data["planets"]):
        yards = []
        for yard in _dicts(planet.get("yards")):
            if not isinstance(yard.get("yardType"), str) or not yard["yardType"]:
                continue
            yards.append(
                {
                    "type": yard["yardType"],
                    "slots": _number(yard.get("slots")),
                    "occupied": _number(yard.get("occupied")),
                    "available": _number(yard.get("available")),
                }
            )
        planets.append(
            {
                "planet_id": _number(planet.get("planetId")),
                "name": str(planet.get("name") or ""),
                "yards": yards,
            }
        )
    count = sum(len(p["yards"]) for p in planets)
    return ParsedRecord(kind="shipyard_slots", label=f"Werftplätze ({count} Werften)", data={"planets": planets})


@register
class ApiShipyardParser(Parser):
    """The shipyard (``/shipyard``): ``catalog`` of ships with costs and ship data.

    The response also holds the submitter's planets with their shipyards (``planets[].yards``:
    slots, occupied, available), which become a ``shipyard_slots`` record. Resources and credits
    are ignored; the build orders themselves are not in the response (only on the text page).
    """

    key = "api_shipyard"
    label = "Werft (JSON aus der Spiel-API, inoffiziell)"
    version = 2

    def recognize(self, text: str) -> float:
        data = load(text)
        if data is None or not _dicts(data.get("catalog")):
            return 0.0
        first = _dicts(data["catalog"])[0]
        return 0.99 if "id" in first and ("werften" in first or "kampfdaten" in first) else 0.3

    def parse(self, text: str) -> ParseResult:
        result = ParseResult(warnings=[UNOFFICIAL])
        data = load(text) or {}
        entries = [e for e in _dicts(data.get("catalog")) if isinstance(e.get("id"), str) and e.get("name")]
        skipped = len(_dicts(data.get("catalog"))) - len(entries)
        if skipped:
            result.warnings.append(f"{skipped} Einträge ohne id oder Namen übersprungen.")
        for entry in entries:
            result.records.append(_ship_record(entry))
        if not entries:
            result.warnings.append("Kein Schiff im JSON gefunden.")
        yards = _yards_record(data)
        if yards is not None:
            result.records.append(yards)
        return result


# --------------------------------------------------------------------------- ranking


def _points(value) -> int | None:
    number = _number(value)
    return None if number is None else round(number)


def _change(value) -> int | None:
    """Places gained since the previous ranking (negative: lost); None for a new entry."""
    number = _number(value)
    return number if isinstance(number, int) else None


def _snapshot_time(value) -> str:
    """ISO time of the ranking ("2026-12-22T17:00:00.012Z"), to the second; "" if missing."""
    if not isinstance(value, str) or not value:
        return ""
    try:
        moment = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return ""
    return moment.replace(microsecond=0).isoformat() if moment.tzinfo else ""


def _player_record(category_key: str, entries: list[dict]) -> ParsedRecord | None:
    category, points_key, column = RANKING_CATEGORIES[category_key]
    players = []
    warnings: list[str] = []
    for entry in entries:
        name = entry.get("username")
        if not isinstance(name, str) or not name:
            continue
        alliance = entry.get("alliance") if isinstance(entry.get("alliance"), dict) else {}
        role = str(alliance.get("role") or "").lower()
        player = {
            "rank": _number(entry.get("rank")),
            "rank_change": _change(entry.get("rankChange")),
            "name": name,
            "tag": str(alliance.get("tag") or ""),
            "alliance_rank": role if role in {"hp", "hc"} else "",
            "points": _points(entry.get(points_key)),
        }
        game_id = entry.get("playerId")
        if type(game_id) is int and game_id > 0:
            player["game_id"] = game_id
        if entry.get("isCurrentPlayer") is True:
            player["is_self"] = True
        players.append(player)
    if len(players) < len(entries):
        warnings.append(f"{len(entries) - len(players)} Einträge ohne Spielernamen übersprungen.")
    if not players:
        return None
    return ParsedRecord(
        kind="player_ranking",
        label=f"Rangliste Spieler, {column} ({len(players)})",
        data={"category": category, "column": column, "players": players, "complete": True},
        warnings=warnings,
    )


def _alliance_record(entries: list[dict]) -> ParsedRecord | None:
    alliances = []
    for entry in entries:
        tag = entry.get("tag")
        if not isinstance(tag, str) or not tag:
            continue
        alliances.append(
            {
                "rank": _number(entry.get("rank")),
                "rank_change": _change(entry.get("rankChange")),
                "tag": tag,
                "name": str(entry.get("name") or ""),
                "members": _number(entry.get("memberCount")),
                "points": _points(entry.get("totalPoints")),
                "avg_points": _points(entry.get("averagePoints")),
            }
        )
    if not alliances:
        return None
    return ParsedRecord(
        kind="alliance_ranking",
        label=f"Rangliste Allianzen ({len(alliances)})",
        data={"category": "total", "column": "Gesamtpunkte", "alliances": alliances},
    )


@register
class ApiRankingParser(Parser):
    key = "api_ranking"
    label = "Rangliste (JSON aus der Spiel-API, inoffiziell)"
    version = 3  # 3: player id of the game; 2: rank change and the time the ranking was computed (2026-12-22)

    def recognize(self, text: str) -> float:
        data = load(text)
        if data is None:
            return 0.0
        return (
            0.99
            if isinstance(data.get("playerRankings"), dict) or isinstance(data.get("allianceRankings"), dict)
            else 0.0
        )

    def parse(self, text: str) -> ParseResult:
        result = ParseResult(warnings=[UNOFFICIAL])
        data = load(text) or {}
        players = data.get("playerRankings") if isinstance(data.get("playerRankings"), dict) else {}
        for category_key in RANKING_CATEGORIES:
            record = _player_record(category_key, _dicts(players.get(category_key)))
            if record:
                result.records.append(record)
        unknown = sorted(set(players) - set(RANKING_CATEGORIES))
        if unknown:
            result.warnings.append("Unbekannte Wertungen übersprungen: " + ", ".join(unknown))
        # the alliance handler only keeps the total ranking; the others carry the same totals
        alliances = data.get("allianceRankings") if isinstance(data.get("allianceRankings"), dict) else {}
        record = _alliance_record(_dicts(alliances.get("total")))
        if record:
            result.records.append(record)
        # since 2026-12-22 the game computes the ranking twice a day; "snapshotAt" is that time
        ranked_at = _snapshot_time(data.get("snapshotAt"))
        if ranked_at:
            for record in result.records:
                record.data["ranked_at"] = ranked_at
        if not result.records:
            result.warnings.append("Keine Rangliste im JSON gefunden.")
        return result


# --------------------------------------------------------------------------- galaxies and systems

# "body_type" as the solar system page names it (checked against text copies of the same
# positions). The scans' "bodyName" differs for some ("Gasplanet", "Asteroid") and only fills
# types missing here.
BODY_TYPES = {
    "rocky": "Gesteinsplanet",
    "ice": "Eisplanet",
    "gas": "Gasriese",
    "asteroid": "Asteroidenfeld",
    "empty": "Nichts",
    "electric_storm": "Elektrosturm",
    "space_distortion": "Raumverzerrung",
    "ion_storm": "Ionensturm",
    "gravitational_anomaly": "Gravitative Anomalie",
}
NEBULAE = {"yellow": "Gelber Nebel", "green": "Grüner Nebel", "red": "Roter Nebel", "blue": "Blauer Nebel"}


def _nebula(value) -> list[str]:
    if not isinstance(value, str) or value in ("", "none"):
        return []
    return [NEBULAE.get(value, f"Nebel ({value})")]


@register
class ApiGalaxiesParser(Parser):
    key = "api_galaxies"
    label = "Galaxienliste (JSON aus der Spiel-API, inoffiziell)"
    version = 1

    def recognize(self, text: str) -> float:
        data = load(text)
        if data is None or not _dicts(data.get("galaxies")):
            return 0.0
        return 0.99 if "galaxy_number" in _dicts(data["galaxies"])[0] else 0.0

    def parse(self, text: str) -> ParseResult:
        result = ParseResult(warnings=[UNOFFICIAL])
        galaxies = []
        for entry in _dicts((load(text) or {}).get("galaxies")):
            number = _number(entry.get("galaxy_number"))
            if not isinstance(number, int):
                continue
            galaxies.append(
                {
                    "number": number,
                    "kind": str(entry.get("galaxy_type") or ""),
                    "unlocked": entry["is_unlocked"] if isinstance(entry.get("is_unlocked"), bool) else None,
                    "system_count": _number(entry.get("system_count")),
                    "stargate_count": _number(entry.get("stargate_count")),
                }
            )
        if galaxies:
            result.records.append(
                ParsedRecord(kind="galaxy_list", label=f"Galaxienliste ({len(galaxies)})", data={"galaxies": galaxies})
            )
        else:
            result.warnings.append("Keine Galaxie im JSON gefunden.")
        return result


@register
class ApiSystemsParser(Parser):
    """All systems of one galaxy (``galaxy`` and ``systems``), like the galaxy map page."""

    key = "api_systems"
    label = "Galaxiekarte (JSON aus der Spiel-API, inoffiziell)"
    version = 1

    def recognize(self, text: str) -> float:
        data = load(text)
        if data is None or not isinstance(data.get("galaxy"), dict) or not _dicts(data.get("systems")):
            return 0.0
        return 0.99 if "system_number" in _dicts(data["systems"])[0] else 0.0

    def parse(self, text: str) -> ParseResult:
        result = ParseResult(warnings=[UNOFFICIAL])
        data = load(text) or {}
        galaxy = _number(data["galaxy"].get("galaxy_number")) if isinstance(data.get("galaxy"), dict) else None
        if not isinstance(galaxy, int):
            result.warnings.append("Keine Galaxienummer gefunden.")
            return result
        systems = []
        for entry in _dicts(data.get("systems")):
            number = _number(entry.get("system_number"))
            if not isinstance(number, int):
                continue
            # "unknown"/invisible only means the submitter has not discovered the system
            if entry.get("system_type") == "stargate":
                status, label = "stargate", "Sternentor"
            elif entry.get("is_visible") is True or entry.get("system_type") not in (None, "unknown"):
                status, label = "discovered", "Entdeckt"
            else:
                status, label = "unknown", "Unbekannt"
            systems.append(
                {
                    "system": number,
                    "status": status,
                    "label": label,
                    "features": _nebula(entry.get("nebula_type")),
                    "own_planets": _number(entry.get("own_planet_count")) or 0,
                }
            )
        if systems:
            result.records.append(
                ParsedRecord(
                    kind="galaxy_map",
                    label=f"Galaxiekarte {galaxy} ({len(systems)} Systeme)",
                    data={"galaxy": galaxy, "systems": systems},
                )
            )
        return result


def _round(value, digits=2):
    number = _number(value)
    return None if number is None else round(float(number), digits)


def geo_scan_record(galaxy: int, system: int, position: int, findings, completed) -> ParsedRecord | None:
    """A ``geo_scan`` record from the game's survey findings (system view or fleet report)."""
    if not isinstance(findings, dict) or not isinstance(completed, str):
        return None
    try:
        reported_at = datetime.fromisoformat(completed.replace("Z", "+00:00"))
    except ValueError:
        return None
    # the report shows seconds: the same scan pasted as text must be recognized as duplicate
    reported_at = reported_at.replace(microsecond=0)
    props = findings.get("properties") if isinstance(findings.get("properties"), dict) else {}
    specials, extra = [], {}
    for feature in _dicts(props.get("features")):
        label = str(feature.get("label") or feature.get("id") or "")
        if feature.get("id") == "natural_spring" and _number(props.get("naturalSpringWaterPerHour")) is not None:
            label += f" ({_de(_number(props['naturalSpringWaterPerHour']))} / h)"
        if label:
            specials.append(label)
    if props.get("naturalSpringExhausted"):
        extra["Quelle erschöpft"] = "ja"
    if _number(props.get("indigenousWaterPerHour")) is not None:
        extra["Einheimisches Wasser pro Stunde"] = _number(props["indigenousWaterPerHour"])
    ice = _number(findings.get("iceDeposit"))
    coords = f"{galaxy}:{system}:{position}"
    data = {
        "galaxy": galaxy,
        "system": system,
        "position": position,
        "reported_at": reported_at.isoformat(),
        "extra": extra,
        "planet_type": str(findings.get("bodyName") or ""),
        "life_conditions": _round(findings.get("habitability")),
        "ice_amount": None if ice is None else int(ice),
        "iron_density": _round(props.get("ironDensity")),
        "chem_density": _round(props.get("chemicalDensity")),
        "ice_density": _round(props.get("iceDensity")),
        "gravity": _round(props.get("gravity")),
        "has_moon": props["hasMoon"] if isinstance(props.get("hasMoon"), bool) else None,
        "specials": ", ".join(specials),
    }
    return ParsedRecord(kind="geo_scan", label=f"Geoscan {coords}", data=data)


@register
class ApiSystemParser(Parser):
    """One solar system (``positions``) with occupation and the geo scans known to the submitter."""

    key = "api_system"
    label = "Sonnensystem mit Geoscans (JSON aus der Spiel-API, inoffiziell)"
    version = 2

    def recognize(self, text: str) -> float:
        data = load(text)
        if data is None or "galaxy_number" not in data or "system_number" not in data:
            return 0.0
        if _dicts(data.get("positions")):
            return 0.99
        # a stargate has no positions: "positions": []
        return 0.95 if data.get("system_type") == "stargate" and data.get("positions") == [] else 0.0

    def parse(self, text: str) -> ParseResult:
        result = ParseResult(warnings=[UNOFFICIAL])
        data = load(text) or {}
        galaxy, system = _number(data.get("galaxy_number")), _number(data.get("system_number"))
        if not isinstance(galaxy, int) or not isinstance(system, int):
            result.warnings.append("Keine Systemkoordinaten gefunden.")
            return result
        positions = sorted(
            (p for p in _dicts(data.get("positions")) if isinstance(_number(p.get("position")), int)),
            key=lambda p: p["position"],
        )
        body_names = dict(BODY_TYPES)
        for position in positions:
            findings = position.get("geology_scan_findings")
            if isinstance(findings, dict) and findings.get("bodyType") and findings.get("bodyName"):
                body_names.setdefault(findings["bodyType"], findings["bodyName"])

        warnings: list[str] = []
        planets = []
        for position in positions:
            body = position.get("body_type")
            planet_type = body_names.get(body, "") if isinstance(body, str) else ""
            if body and not planet_type:
                warnings.append(f"Unbekannter Himmelskörpertyp „{body}“ auf Position {position['position']}.")
            owner = position.get("owner_name") if position.get("occupied") and position.get("owner_name") else ""
            role = str(position.get("owner_alliance_role") or "").lower()
            if position.get("is_homeworld"):
                object_type = "Heimatplanet"
            elif owner:
                object_type = "Kolonie"
            else:
                object_type = ""
            planets.append(
                {
                    "position": position["position"],
                    "planet_type": planet_type,
                    "object_type": object_type,
                    "owner": owner,
                    "alliance_tag": str(position.get("owner_alliance_tag") or "") if owner else "",
                    "alliance_rank": (role if role in {"hp", "hc"} else "") if owner else None,
                    "planet_name": str(position.get("planet_name") or "") if owner else "",
                    "points": _number(position.get("building_points")) if owner else None,
                }
            )
        record = {
            "galaxy": galaxy,
            "system": system,
            "center": "",
            "kind": "stargate" if data.get("system_type") == "stargate" else "",
            "position_count": len(positions) or None,
            "features": _nebula(data.get("nebula_type")),
            "planets": planets,
        }
        result.records.append(
            ParsedRecord(kind="galaxy_system", label=f"System {galaxy}:{system}", data=record, warnings=warnings)
        )
        for position in positions:
            scan = geo_scan_record(
                galaxy,
                system,
                position["position"],
                position.get("geology_scan_findings"),
                position.get("geology_scan_completed_at"),
            )
            if scan:
                result.records.append(scan)
        return result
