"""Detail view of one planet (click on a planet, e.g. in the solar system view).

Layout (as of 2026-12-16, own planet)::

    Homeworld
    Darstellung von 3-42-3
    Koordinaten: 3-42-3
    Typ: Gesteinsplanet
    Besetzungsstatus: Besetzt
    🏠 Dein Planet
    Besitzer: SpielerM
    [TAG]
    HC
    🔬 Geologische Untersuchung
    Status: Erkundet
    Lebensbedingungen: i 100 %
    Chemische Elemente: Kein begrenztes Vorkommen
    Detailansicht schließen

The first line is the planet's name. Only the view of an own planet has been seen so far; a free
planet presumably says "Besetzungsstatus: Unbesetzt" (as the system view does) and has no owner
block. The geological part is kept in the record but not stored: it is a summary, not a scan.
"""

from __future__ import annotations

import re

from .base import ParsedRecord, Parser, ParseResult, register
from .util import clean_lines, parse_coords, parse_percent

VIEW_RE = re.compile(r"^Darstellung von\s+(?P<coords>\d{1,2}\s*[:\-]\s*\d{1,4}\s*[:\-]\s*\d{1,2})$", re.IGNORECASE)
LABEL_RE = re.compile(r"^(?P<label>[A-Za-zÄÖÜäöüß][\wÄÖÜäöüß .\-]*?)\s*:\s*(?P<value>.*)$")
TAG_RE = re.compile(r"^\[([^\]]{1,20})\]$")
RANK_RE = re.compile(r"^\(?(HP|HC)\)?$", re.IGNORECASE)
OWN_RE = re.compile(r"\bDein Planet$", re.IGNORECASE)
CLOSE = "detailansicht schließen"
OCCUPIED = "besetzt"
FREE = "unbesetzt"


def _key(label: str) -> str:
    return re.sub(r"[^a-z0-9äöüß]+", "_", label.lower()).strip("_")


@register
class PlanetDetailParser(Parser):
    key = "planet_detail"
    label = "Planeten-Detailansicht"
    version = 1

    def recognize(self, text: str) -> float:
        lines = clean_lines(text)
        if not any(VIEW_RE.match(line) for line in lines[:10]):
            return 0.0
        score = 0.6
        lowered = {line.lower() for line in lines}
        if CLOSE in lowered:
            score += 0.2
        if any(line.lower().startswith("besetzungsstatus:") for line in lines):
            score += 0.15
        return score

    def parse(self, text: str) -> ParseResult:
        lines = clean_lines(text)
        result = ParseResult()
        start = next((i for i, line in enumerate(lines) if VIEW_RE.match(line)), None)
        if start is None:
            result.warnings.append("Keine Planeten-Detailansicht gefunden.")
            return result
        coords = parse_coords(VIEW_RE.match(lines[start]).group("coords"))
        galaxy, system, position = coords
        warnings = []
        data = {
            "galaxy": galaxy,
            "system": system,
            "position": position,
            "planet_name": lines[start - 1][:100] if start > 0 else "",
            "planet_type": "",
            "occupied": None,  # None: the page said neither "Besetzt" nor "Unbesetzt"
            "own": False,
            "owner": "",
            "alliance_tag": "",
            "alliance_rank": None,  # None: no rank shown, the stored one stays
            "geo": {},
            "extra": {},
        }
        section = ""
        index = start + 1
        while index < len(lines):
            line = lines[index]
            index += 1
            if line.lower() == CLOSE:
                break
            if OWN_RE.search(line):
                data["own"] = True
                continue
            match = LABEL_RE.match(line)
            if not match:
                if "geolog" in line.lower():
                    section = "geo"
                elif line:
                    data["extra"].setdefault("lines", []).append(line)
                continue
            label, value = match.group("label").strip(), match.group("value").strip()
            key = _key(label)
            if key == "koordinaten":
                if parse_coords(value) != coords:
                    warnings.append(f"Koordinaten {value} passen nicht zur Überschrift.")
            elif key == "typ":
                data["planet_type"] = value[:50]
            elif key == "besetzungsstatus":
                status = value.lower()
                data["occupied"] = True if status == OCCUPIED else False if status == FREE else None
                if data["occupied"] is None:
                    warnings.append(f"Unbekannter Besetzungsstatus „{value}“.")
            elif key == "besitzer":
                data["owner"] = value[:50]
                # tag and rank follow on lines of their own
                if index < len(lines) and (tag := TAG_RE.match(lines[index])):
                    data["alliance_tag"] = tag.group(1)
                    index += 1
                    if index < len(lines) and (rank := RANK_RE.match(lines[index])):
                        data["alliance_rank"] = rank.group(1).lower()
                        index += 1
            elif section == "geo" and key == "lebensbedingungen":
                data["geo"]["life_conditions"] = parse_percent(value)
            elif section == "geo":
                data["geo"][key] = value
            else:
                data["extra"][key] = value

        if data["owner"] and data["occupied"] is False:
            warnings.append("Besitzer angegeben, aber als unbesetzt markiert.")
            data["occupied"] = None
        if data["occupied"] and not data["owner"]:
            warnings.append("Besetzt, aber kein Besitzer gefunden.")
            data["occupied"] = None
        if data["occupied"] is False:
            data["planet_name"] = ""  # the heading of a free planet is not a chosen name
        result.records.append(
            ParsedRecord(
                kind="planet_detail",
                label=f"Planet {galaxy}:{system}:{position}" + (f" ({data['owner']})" if data["owner"] else ""),
                data=data,
                warnings=warnings,
            )
        )
        return result
