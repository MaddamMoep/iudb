"""Galaxy pages (menu "Galaxie – Universum erkunden").

Two pages, two parsers:

Galaxy map ("Galaxiekarte", one galaxy, as of 2026-12-09)::

    ← Zurück zur Galaxieübersicht
    Galaxie 3
    Sonnensystem suchen
    3-1
    · Unbekannt
    3-84
    ✧ Entdeckt
    Gelber Nebel
    3-102
    ✦ Sternentor
    3-42
    ✧ Entdeckt
    🏠 1 eigener Planet

"Unbekannt" only means the submitting player has not discovered the system yet, so it never
overrides what other members already saw.

Solar system ("Sonnensystem g-s")::

    Sonnensystem 3-42
    Zentralstern
    STELLARES SYSTEM
    System 3-42
    10 Himmelskörperpositionen
    Planet / Planetentyp / Objekttyp / Name / Allianztag / Planetenname / Punkte / Aktionen
    3
    Gesteinsplanet
    Heimatplanet
    SpielerM
    [TAG]
    Homeworld
    1.066
    Flotte versenden

"Zentralstern" is a caption; the central object follows it ("STELLARES SYSTEM"). A system in a
nebula names it after the positions line, followed by a description of its effects (as of
2026-12-15)::

    10 Himmelskörperpositionen
    Grüner Nebel
    Auswirkungen des Nebels
    Planetengenerierung – aktuelles Balancing
    Eisdichte: 0 % bis +50 %
    ...
    Planet

The nebula goes into ``features`` like on the galaxy map; the effects are not stored.

Each position is a number line followed by six cells; free positions show "Unbesetzt" and "—".
Since 2026-12-10 the position cell may carry the number of own ships stationed there (an extra
number line after the position), and the alliance cell may carry the rank as "(HC)" after the tag.
Action links ("Flotte versenden", "Geosondierung") follow the cells and are skipped. A stargate
system shows "✦ Sternentor" instead of the planet table.

Some browsers copy the table cells without line breaks (as of 2026-12-11)::

    PlanetPlanetentypObjekttypNameAllianztagPlanetennamePunkteAktionen
    7
    1
    GesteinsplanetHeimatplanet
    SpielerM
    [TAG]
    (HC)Homeworld1.756
    Flotte versenden
    8
    Gesteinsplanet—Unbesetzt———

``_split_compact`` turns such rows back into one cell per line before they are read.
"""

from __future__ import annotations

import re

from .base import ParsedRecord, Parser, ParseResult, register
from .util import clean_lines, parse_int

SYSTEM_LINE_RE = re.compile(r"^(\d{1,2})-(\d{1,4})$")
MAP_GALAXY_RE = re.compile(r"^Galaxie (\d{1,2})$")
OWN_PLANETS_RE = re.compile(r"^\W*(\d+) eigene[rn]? Planet", re.IGNORECASE)
SYSTEM_HEAD_RE = re.compile(r"^Sonnensystem (\d{1,2})-(\d{1,4})$")
# the line under the central object; a copy that starts below the heading still has it
INNER_HEAD_RE = re.compile(r"^System (\d{1,2})-(\d{1,4})$")
NEBULA_RE = re.compile(r"^\w+ Nebel$")
CENTER_LABEL = "zentralstern"
POSITIONS_RE = re.compile(r"^(\d{1,3}) Himmelskörperpositionen$", re.IGNORECASE)
TAG_RE = re.compile(r"^\[([^\]]{1,20})\]$")
RANK_RE = re.compile(r"^\(([A-Za-z]{1,4})\)$")
SHIPS_RE = re.compile(r"^\d{1,6}$")
COMPACT_HEADER_RE = re.compile(r"^Planet\s*Planetentyp.*Aktionen$", re.IGNORECASE)
CAMEL_RE = re.compile(r"(?<=[a-zäöüß])(?=[A-ZÄÖÜ])")
LEAD_TAG_RE = re.compile(r"^(\[[^\]]{1,20}\]|\([A-Za-z]{1,4}\))\s*(.+)$")
TRAILING_POINTS_RE = re.compile(r"^(.*[^\d.,])(\d{1,3}(?:\.\d{3})+|\d{1,3})$")
ACTIONS = {"flotte versenden", "geosondierung"}
DASHES = {"—", "–", "-", "‒", ""}
FREE = "unbesetzt"
LEGEND = {"eigener planet", "fremder planet", "geosondiert"}
MAP_STATUS = {"unbekannt": "unknown", "entdeckt": "discovered", "sternentor": "stargate"}


def _strip_symbol(line: str) -> str:
    """'✧ Entdeckt' -> 'Entdeckt'."""
    return re.sub(r"^[^\w\[]+", "", line).strip()


def _split_dashes(line: str) -> list[str]:
    """'Gesteinsplanet—Unbesetzt———' -> ['Gesteinsplanet', '—', 'Unbesetzt', '—', '—', '—']."""
    return [part.strip() for part in re.split(r"(—)", line) if part.strip()]


def _split_compact(lines: list[str]) -> list[str]:
    """Put each cell of a table copied without line breaks on its own line."""
    out: list[str] = []
    expected = 1
    index = 0
    while index < len(lines):
        line = lines[index]
        if line.lower() in LEGEND or line != str(expected):
            out.append(line)
            index += 1
            continue
        out.append(line)
        index += 1
        while index < len(lines) and SHIPS_RE.match(lines[index]):
            out.append(lines[index])  # own ships stationed there
            index += 1
        if index >= len(lines):
            break
        # planet type and object type: "GesteinsplanetHeimatplanet" or "Eisplanet—Unbesetzt———"
        first = _split_dashes(lines[index])
        index += 1
        cells = CAMEL_RE.split(first[0]) + first[1:] if first else []
        if len(cells) < 3 or cells[2].lower() != FREE:
            # occupied: the owner stands alone, then tag, rank, planet name and points run together
            if len(cells) < 3 and index < len(lines):
                cells.append(lines[index])
                index += 1
            rest: list[str] = []
            while index < len(lines):
                line = lines[index]
                if line.lower() in ACTIONS or line.lower() in LEGEND or line == str(expected + 1):
                    break
                rest.extend(_split_dashes(line))
                index += 1
            parts: list[str] = []
            for part in rest:
                while match := LEAD_TAG_RE.match(part):
                    parts.append(match.group(1))
                    part = match.group(2)
                parts.append(part)
            if parts and parts[-1] not in DASHES and not re.fullmatch(r"[\d.,]+", parts[-1]):
                match = TRAILING_POINTS_RE.match(parts[-1])
                if match:
                    parts[-1:] = [match.group(1).strip(), match.group(2)]
            cells += parts
        out.extend(cells)
        expected += 1
    return out


def _cell(value: str) -> str:
    return "" if value.strip() in DASHES else value.strip()


@register
class GalaxyMapParser(Parser):
    key = "galaxy_map"
    label = "Galaxiekarte"
    version = 1

    def recognize(self, text: str) -> float:
        if "Galaxiekarte" not in text or not re.search(r"^\s*Galaxie \d+\s*$", text, re.MULTILINE):
            return 0.0
        systems = re.findall(r"^\s*\d{1,2}-\d{1,4}\s*$", text, re.MULTILINE)
        return 0.9 if len(systems) >= 3 else 0.0

    def parse(self, text: str) -> ParseResult:
        lines = clean_lines(text)
        result = ParseResult()
        galaxy = None
        start = 0
        for index, line in enumerate(lines):
            match = MAP_GALAXY_RE.match(line)
            if match:
                galaxy, start = int(match.group(1)), index + 1
                break
        if galaxy is None:
            result.warnings.append("Keine Galaxienummer gefunden.")
            return result

        systems: list[dict] = []
        warnings: list[str] = []
        current = None
        for line in lines[start:]:
            match = SYSTEM_LINE_RE.match(line)
            if match:
                if int(match.group(1)) != galaxy:
                    warnings.append(f"System {line} gehört nicht zu Galaxie {galaxy}; ignoriert.")
                    current = None
                    continue
                current = {"system": int(match.group(2)), "status": "", "label": "", "features": [], "own_planets": 0}
                systems.append(current)
                continue
            if current is None:
                continue
            if not current["label"]:
                label = _strip_symbol(line)
                current["label"] = label
                current["status"] = MAP_STATUS.get(label.lower(), "other")
                continue
            own = OWN_PLANETS_RE.match(line)
            if own:
                current["own_planets"] = int(own.group(1))
            else:
                current["features"].append(_strip_symbol(line))

        for system in systems:
            if system["status"] == "other":
                warnings.append(f"Unbekannter Systemstatus „{system['label']}“ bei {galaxy}-{system['system']}.")
        if systems:
            result.records.append(
                ParsedRecord(
                    kind="galaxy_map",
                    label=f"Galaxiekarte {galaxy} ({len(systems)} Systeme)",
                    data={"galaxy": galaxy, "systems": systems},
                    warnings=warnings,
                )
            )
        return result


def _find(lines: list[str], pattern: re.Pattern) -> tuple[int, tuple[int, int]] | None:
    """Index and (galaxy, system) of the first line matching ``pattern``."""
    for index, line in enumerate(lines):
        match = pattern.match(line)
        if match:
            return index, (int(match.group(1)), int(match.group(2)))
    return None


@register
class SolarSystemParser(Parser):
    key = "galaxy_system"
    label = "Sonnensystem"
    version = 5  # 5: copies that start below the heading ("System 2-86")

    def recognize(self, text: str) -> float:
        if re.search(r"^\s*Sonnensystem \d{1,2}-\d{1,4}\s*$", text, re.MULTILINE):
            return 0.9
        inner = re.search(r"^\s*System \d{1,2}-\d{1,4}\s*$", text, re.MULTILINE)
        positions = re.search(r"^\s*\d{1,3} Himmelskörperpositionen\s*$", text, re.MULTILINE | re.IGNORECASE)
        return 0.8 if inner and positions else 0.0

    def parse(self, text: str) -> ParseResult:
        lines = clean_lines(text)
        result = ParseResult()
        head = _find(lines, SYSTEM_HEAD_RE)
        if head is not None:
            galaxy, system = head[1]
            rest = lines[head[0] + 1 :]
            # skip the "Weiter ›" navigation; the next line names the central object
            while rest and rest[0].lower().strip(" ›»>") in {"weiter", ""}:
                rest = rest[1:]
            center = rest[0] if rest else ""
            if center.lower() == CENTER_LABEL and len(rest) > 1:
                center = rest[1]  # "Zentralstern" is the caption, the object follows: "STELLARES SYSTEM"
        else:
            # copied from below the heading: "Zentralstern" / object / "System 2-86", or only the last
            head = _find(lines, INNER_HEAD_RE)
            if head is None:
                return result
            index, (galaxy, system) = head
            rest = lines[index + 1 :]
            above = lines[max(index - 2, 0) : index]
            center = above[1] if len(above) == 2 and above[0].lower() == CENTER_LABEL else ""
        data = {
            "galaxy": galaxy,
            "system": system,
            "center": center,
            "kind": "",
            "position_count": None,
            "features": [],
            "planets": [],
        }
        warnings: list[str] = []
        label = f"System {galaxy}:{system}"

        if any(_strip_symbol(line).lower() == "sternentor" for line in rest[:3]):
            data["kind"] = "stargate"
            result.records.append(ParsedRecord(kind="galaxy_system", label=f"{label} (Sternentor)", data=data))
            return result

        table_start = None
        for index, line in enumerate(rest):
            match = POSITIONS_RE.match(line)
            if match:
                data["position_count"] = int(match.group(1))
            if NEBULA_RE.match(line) and line not in data["features"]:
                data["features"].append(line)
            if line.lower() == "aktionen":
                table_start = index + 1
                break
            if COMPACT_HEADER_RE.match(line):
                table_start = index + 1
                rest = rest[:table_start] + _split_compact(rest[table_start:])
                break
        if table_start is None:
            warnings.append("Planetentabelle nicht gefunden.")
            result.records.append(ParsedRecord(kind="galaxy_system", label=label, data=data, warnings=warnings))
            return result

        data["planets"] = self._read_rows(rest[table_start:], data["position_count"], warnings)
        if data["position_count"] and len(data["planets"]) != data["position_count"]:
            warnings.append(
                f"{len(data['planets'])} von {data['position_count']} Positionen gefunden; "
                "die Kopie ist wohl unvollständig."
            )
        owned = sum(1 for planet in data["planets"] if planet["owner"])
        result.records.append(
            ParsedRecord(
                kind="galaxy_system",
                label=f"{label} ({owned} besiedelt)",
                data=data,
                warnings=warnings,
            )
        )
        return result

    @staticmethod
    def _read_rows(lines: list[str], count: int | None, warnings: list[str]) -> list[dict]:
        planets = []
        expected = 1
        index = 0
        limit = count or 99
        while index < len(lines) and expected <= limit:
            line = lines[index]
            if line.lower() in LEGEND:
                break
            if line != str(expected):
                index += 1  # action links and the like
                continue
            # the position cell may carry the number of own ships stationed there ("8" then "1")
            skip = 1
            while index + skip < len(lines) and SHIPS_RE.match(lines[index + skip]):
                skip += 1
            cells = lines[index + skip : index + skip + 8]
            if len(cells) < 4:
                warnings.append(f"Position {expected} unvollständig.")
                break
            planet_type, object_type, owner = cells[0], cells[1], cells[2]
            pos = 3
            tag = ""
            rank = None
            if pos < len(cells) and (TAG_RE.match(cells[pos]) or cells[pos] in DASHES):
                tag_match = TAG_RE.match(cells[pos])
                tag = tag_match.group(1) if tag_match else ""
                pos += 1
                rank_match = RANK_RE.match(cells[pos]) if pos < len(cells) else None
                if rank_match:
                    rank = rank_match.group(1).lower()
                    pos += 1
            planet_name = _cell(cells[pos]) if pos < len(cells) else ""
            pos += 1
            points = None
            if pos < len(cells) and (cells[pos] in DASHES or re.fullmatch(r"[\d.,]+", cells[pos])):
                points = parse_int(cells[pos]) if cells[pos] not in DASHES else None
                pos += 1
            is_free = owner.lower() == FREE or owner in DASHES
            planets.append(
                {
                    "position": expected,
                    "planet_type": _cell(planet_type),
                    "object_type": _cell(object_type),
                    "owner": "" if is_free else owner,
                    "alliance_tag": "" if is_free else tag,
                    # None: the page shows no rank, so the stored one stays
                    "alliance_rank": rank if rank in {"hp", "hc"} and not is_free and tag else None,
                    "planet_name": "" if is_free else planet_name,
                    "points": None if is_free else points,
                }
            )
            index += skip + pos
            expected += 1
        return planets
