"""Fleet overview ("Flotte" → "Einheiten verwalten").

Layout (as of 2026-12-14)::

    Flotte
    Schiffsbestand: Homeworld
    Homeworld
    Aktualisieren
    Schiffe gesamt
    3
    Auf dem Planeten
    3
    Besatzung gesamt
    45
    Aktive Flotten
    2 Flugaufträge
    Geosondierung
    Hinflug
    3-42-3
    →
    3-17-2
    Restflugzeit
    03:42:52
    1 × Scout
    Besatzung: 5
    Treibstoffrest: 60 Chemie
    Flotte zurückrufen
    Homeworld (3-42-3) – Eigener Planet
    3 Schiffe · 45 Besatzung
    −
    Lurch (Systemtransporter Klasse 2)
    Lurch (Systemtransporter Klasse 2)
    Auf dem Planeten
    Besatzung: 30
    Anzahl
    2
    Flotte zusammenstellen
    Stand: 09:03:59 · Automatische Aktualisierung

The page shows the ships of one planet (ships in flight are not counted there) and the
member's active flights. Times are relative ("Restflugzeit") to the clock time "Stand"; the
handler turns them into an arrival time. Only the copy with an own planet and two outgoing geo
surveys is known so far.
"""

from __future__ import annotations

import re

from .base import ParsedRecord, Parser, ParseResult, register
from .planet_status import parse_status
from .util import clean_lines, parse_coords, parse_int

HEADER_RE = re.compile(r"^Schiffsbestand\s*:\s*(?P<name>.+)$", re.IGNORECASE)
PLANET_RE = re.compile(r"^(?P<name>.+?)\s*\((?P<coords>\d+-\d+-\d+)\)\s*[–—-]\s*(?P<kind>.+)$")
SHIPS_RE = re.compile(r"^(?P<count>\d[\d.]*)\s*[×x]\s*(?P<name>.+)$")
CREW_RE = re.compile(r"^Besatzung\s*:\s*(?P<value>[\d.]+)$", re.IGNORECASE)
FUEL_RE = re.compile(r"^Treibstoffrest\s*:\s*(?P<value>.+)$", re.IGNORECASE)
TIME_RE = re.compile(r"^(?:(?P<days>\d+)\s*d\s*)?(?P<h>\d+):(?P<m>\d{2}):(?P<s>\d{2})$")
STAND_RE = re.compile(r"^Stand\s*:\s*(?P<time>\d{1,2}:\d{2}(?::\d{2})?)", re.IGNORECASE)
ARROW = "→"
TOTAL_LABELS = {"schiffe gesamt": "ships", "auf dem planeten": "on_planet", "besatzung gesamt": "crew"}


def _coords(text: str) -> list[int] | None:
    coords = parse_coords(text)
    return list(coords) if coords else None


def _seconds(text: str) -> int | None:
    match = TIME_RE.match(text.strip())
    if not match:
        return None
    days = int(match.group("days") or 0)
    return ((days * 24 + int(match.group("h"))) * 60 + int(match.group("m"))) * 60 + int(match.group("s"))


def _missions(lines: list[str], warnings: list[str]) -> list[dict]:
    """Flights: [mission, direction, origin, "→", target, "Restflugzeit", time, ships …]."""
    arrows = [i for i, line in enumerate(lines) if line == ARROW and i >= 3 and i + 1 < len(lines)]
    missions = []
    for number, i in enumerate(arrows):
        end = arrows[number + 1] - 3 if number + 1 < len(arrows) else len(lines)
        origin, target = _coords(lines[i - 1]), _coords(lines[i + 1])
        if origin is None or target is None:
            warnings.append(f"Flugauftrag ohne lesbare Koordinaten: {lines[i - 1]} → {lines[i + 1]}")
            continue
        mission = {
            "mission": lines[i - 3],
            "direction": lines[i - 2],
            "origin": origin,
            "target": target,
            "remaining_seconds": None,
            "ships": [],
            "crew": None,
            "fuel": "",
        }
        for j in range(i + 2, end):
            line = lines[j]
            if line.lower() == "restflugzeit" and j + 1 < end:
                mission["remaining_seconds"] = _seconds(lines[j + 1])
            elif match := SHIPS_RE.match(line):
                mission["ships"].append({"name": match.group("name").strip(), "count": parse_int(match.group("count"))})
            elif match := CREW_RE.match(line):
                mission["crew"] = parse_int(match.group("value"))
            elif match := FUEL_RE.match(line):
                mission["fuel"] = match.group("value").strip()
        if mission["remaining_seconds"] is None:
            warnings.append(f"Restflugzeit fehlt: {mission['mission']} nach {lines[i + 1]}")
        missions.append(mission)
    return missions


def _planets(lines: list[str]) -> list[dict]:
    """Planet blocks with their ships: [name, name, status, "Besatzung: n", "Anzahl", count]."""
    planets, current = [], None
    for index, line in enumerate(lines):
        if match := PLANET_RE.match(line):
            current = {
                "name": match.group("name").strip(),
                "coords": _coords(match.group("coords")),
                "kind": match.group("kind").strip(),
                "ships": [],
            }
            planets.append(current)
        elif line.lower() == "anzahl" and current is not None and index >= 3 and index + 1 < len(lines):
            crew = CREW_RE.match(lines[index - 1])
            current["ships"].append(
                {
                    "name": lines[index - 3],
                    "status": lines[index - 2],
                    "crew": parse_int(crew.group("value")) if crew else None,
                    "count": parse_int(lines[index + 1]),
                }
            )
    return planets


@register
class FleetOverviewParser(Parser):
    key = "fleet_overview"
    label = "Flottenübersicht"
    version = 1

    def recognize(self, text: str) -> float:
        has_header = re.search(r"^\s*Schiffsbestand\s*:", text, re.MULTILINE | re.IGNORECASE)
        if has_header and ("Aktive Flotten" in text or "Schiffe gesamt" in text):
            return 0.9
        return 0.0

    def parse(self, text: str) -> ParseResult:
        lines = clean_lines(text)
        result = ParseResult()
        start = next((i for i, line in enumerate(lines) if HEADER_RE.match(line)), None)
        if start is None:
            return result
        warnings: list[str] = []
        body = lines[start:]
        totals = {}
        for index, line in enumerate(body[:-1]):
            key = TOTAL_LABELS.get(line.lower())
            if key and key not in totals:
                totals[key] = parse_int(body[index + 1])
        flights_at = next((i for i, line in enumerate(body) if line.lower() == "aktive flotten"), None)
        first_planet = next((i for i, line in enumerate(body) if PLANET_RE.match(line)), len(body))
        missions = _missions(body[flights_at + 1 : first_planet], warnings) if flights_at is not None else []
        planets = _planets(body[first_planet:])
        stand = next((m.group("time") for line in body if (m := STAND_RE.match(line))), "")

        # the planet the page shows: from the sidebar, otherwise the block with that name
        name = HEADER_RE.match(lines[start]).group("name").strip()
        status = parse_status(text) or {}
        coords = [status["galaxy"], status["system"], status["position"]] if "galaxy" in status else None
        if coords is None or status.get("planet_name") != name:
            coords = next((p["coords"] for p in planets if p["name"] == name), coords)
        if coords is None:
            warnings.append("Koordinaten des Planeten nicht gefunden; Schiffsbestand nicht zuzuordnen.")
        if not stand:
            warnings.append("Uhrzeit „Stand“ fehlt; Ankunftszeiten werden ab dem Einfügen gerechnet.")
        on_planet = sum(s["count"] or 0 for p in planets if p["coords"] == coords for s in p["ships"])
        if totals.get("on_planet") is not None and coords and on_planet != totals["on_planet"]:
            warnings.append(f"Schiffe auf dem Planeten: {totals['on_planet']} laut Seite, {on_planet} gelesen.")

        data = {
            "planet_name": name,
            "coords": coords,
            "totals": totals,
            "planets": planets,
            "missions": missions,
            "stand": stand,
        }
        label = f"Flotte {name}" + (f" {':'.join(map(str, coords))}" if coords else "")
        result.records.append(ParsedRecord(kind="fleet_overview", label=label, data=data, warnings=warnings))
        return result
