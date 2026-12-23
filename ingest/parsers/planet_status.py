"""Planet status in the sidebar of almost every game page ("PLANETENSTATUS").

Layout (as of 2026-12-10)::

    AKTIVER PLANET
    [3:42:3] Homeworld
    PLANETENSTATUS
    ⛓️ Eisen(+330/h)
    7214
    👥 Bevölkerung(0/h)
    2250
    Frei: 100 / Gesamt: 2250 / Maximal: 2250
    😊 Zufriedenheit(+0,10/h)
    100,00 %
    🧊 Eis0,7% Eisabbau(−0,8/h)
    176
    🔬 Forschungspunkte
    487,31 FP/h
    LAGER
    ⛓️ Eisen ∞
    🧊💧 Eis/Wasser 5.000
    BUNKER
    ⛓️ Eisen 500

Since about 2026-12-11 the game shows a compact layout: name, rate and amount on lines of
their own, the population as "280 / 3250 / 3250" over "Frei / Gesamt / Maximal", and no
"AKTIVER PLANET" line any more::

    PLANETENSTATUS
    ⛓️ Eisen
    (+590/h)
    10674
    👥 Bevölkerung
    (0/h)
    280 / 3250 / 3250
    Frei / Gesamt / Maximal
    🧊 Eis
    98,68% Eisdichte
    (−2,1/h)
    2885

Other places that name the active planet (as of 2026-12-21):

- the desktop sidebar without the coordinates line: "AKTIVER PLANET", "2 eigene Planeten", "◈",
  "Heimatwelt" or "Kolonie", then the planet name;
- the start page in both layouts: "PLANETENÜBERSICHT", "Planet", "[3:42:3] Homeworld";
- the start page lists the own planets with work in progress under "AUSBAUSTATUS" as
  "3-42-3 · Homeworld" (only those, not all of them).

Without coordinates the record carries the name of the active planet or the planet name a page
shows ("Wirtschaftsübersicht von Homeworld"), plus the own planets of "AUSBAUSTATUS", and the
handler finds the planet among the member's known ones.

The block belongs to the active planet of the member who copied the page. ``ingest.services``
adds this record to every paste that contains the block; on its own (a page without a parser
of its own) the parser has a very low score.
"""

from __future__ import annotations

import re

from .base import ParsedRecord, Parser, ParseResult, register
from .util import clean_lines, parse_coords, parse_float, parse_int, parse_percent

RATE_RE = re.compile(r"^(?P<head>.*?)\((?P<rate>[^()]*)/h\)$")
RATE_ONLY_RE = re.compile(r"^\((?P<rate>[^()]*)/h\)$")
LETTER_RE = re.compile(r"[A-Za-zÄÖÜäöüß]")
PAGE_PLANET_RE = re.compile(r"^Wirtschaftsübersicht von (?P<name>.+)$")
PLANET_KINDS = ("Heimatwelt", "Kolonie")
OWN_PLANET_RE = re.compile(r"^(\d+)-(\d+)-(\d+) · (.+)$")
BUILD_STATUS_END = frozenset({"SCHIFFSBAU", "FORSCHUNGSSTATUS", "PLANETENÜBERSICHT", "PLANETENSTATUS"})
# The name ends with a non-space character, so it cannot compete with "\s+" for spaces (no ReDoS).
STORE_RE = re.compile(
    r"^[^A-Za-zÄÖÜäöüß]*(?P<name>[A-Za-zÄÖÜäöüß](?:[\wÄÖÜäöüß/ .]*[\wÄÖÜäöüß/.])?)\s+(?P<value>∞|[\d.,]+)$"
)
# "Frei: 100 / Gesamt: 2250 / Maximal: 2250" or, compact, "280 / 3250 / 3250"
POPULATION_RE = re.compile(
    r"^(?:Frei:\s*)?([\d.]+)\s*/\s*(?:Gesamt:\s*)?([\d.]+)\s*/\s*(?:Maximal:\s*)?([\d.]+)$", re.IGNORECASE
)
NUMBER_CHARS = frozenset("0123456789.,")


def _find_percent(text: str) -> tuple[int, str] | None:
    """The first "<number> %" in ``text`` as (start index, number), e.g. "Eis0,7% Eisabbau" -> (3, "0,7").

    A linear scan instead of a regex search, which backtracks polynomially on long digit runs.
    """
    pos = text.find("%")
    while pos != -1:
        end = pos
        while end > 0 and text[end - 1].isspace():
            end -= 1
        start = end
        while start > 0 and text[start - 1] in NUMBER_CHARS:
            start -= 1
        if start < end:
            return start, text[start:end]
        pos = text.find("%", pos + 1)
    return None


GERMAN_NUMBER_RE = re.compile(r"[+-]?\d[\d.]*,\d+")


def _number(text: str) -> float | None:
    """A rate or FP value of the sidebar. The page writes German numbers, so a comma is always
    the decimal sign: "+5,643/h" is 5.643, not 5643 as ``parse_float`` reads three digits."""
    text = text.replace("−", "-").replace("–", "-")
    match = GERMAN_NUMBER_RE.search(text)
    if match:
        return float(match.group().replace(".", "").replace(",", "."))
    return parse_float(text)


def _index(lines: list[str], label: str, start: int = 0) -> int | None:
    for index in range(start, len(lines)):
        if lines[index] == label:
            return index
    return None


def _coords_and_name(line: str) -> tuple[tuple[int, int, int], str] | None:
    """ "[3:42:3] Homeworld" -> ((3, 42, 3), "Homeworld")."""
    coords = parse_coords(line) if line.startswith("[") and "]" in line else None
    return (coords, line.split("]", 1)[1].strip()[:100]) if coords else None


def _active_planet(lines: list[str]) -> tuple[tuple[int, int, int] | None, str]:
    """Coordinates (if shown) and name of the active planet, from the sidebar or the start page."""
    active = _index(lines, "AKTIVER PLANET")
    if active is not None and active + 1 < len(lines) and (found := _coords_and_name(lines[active + 1])):
        return found
    overview = _index(lines, "PLANETENÜBERSICHT")
    if overview is not None:
        for line in lines[overview + 1 : overview + 4]:
            if found := _coords_and_name(line):
                return found
    if active is not None:
        block = lines[active + 1 : active + 7]
        for index, line in enumerate(block[:-1]):
            if line in PLANET_KINDS:
                return None, block[index + 1][:100]
    return None, ""


def _own_planets(lines: list[str]) -> list[dict]:
    """The planets listed under "AUSBAUSTATUS" as "3-42-3 · Homeworld"."""
    start = _index(lines, "AUSBAUSTATUS")
    if start is None:
        return []
    planets = []
    for line in lines[start + 1 : start + 300]:
        if line in BUILD_STATUS_END:
            break
        if match := OWN_PLANET_RE.match(line):
            galaxy, system, position = (int(part) for part in match.groups()[:3])
            planets.append({"galaxy": galaxy, "system": system, "position": position, "name": match[4][:100]})
    return planets


def _store_resource(data: dict, head: str, rate: float | None, rest: list[str]) -> None:
    """Store one resource line: ``head`` like "Eis 98,68% Eisdichte", ``rest`` the amount line
    and the line after it."""
    head = re.sub(r"^[^A-Za-zÄÖÜäöüß]+", "", head)
    percent = _find_percent(head)
    name = (head[: percent[0]] if percent else head).strip()  # "Eis0,7% Eisabbau" -> "Eis"
    value = rest[0] if rest else ""
    if name == "Zufriedenheit":
        found = _find_percent(value)
        data["satisfaction"] = parse_percent(found[1]) if found else None
        data["satisfaction_per_hour"] = rate
        return
    entry = {"amount": parse_int(value), "per_hour": rate}
    if name == "Bevölkerung":
        population = next((m for line in rest if (m := POPULATION_RE.search(line))), None)
        if population:
            free, total, maximum = (parse_int(part) for part in population.groups())
            data["population"] = {"free": free, "total": total, "max": maximum}
            if POPULATION_RE.search(value):  # compact: the amount line is the population triple
                entry["amount"] = total
    if percent:
        entry["percent"] = parse_percent(percent[1])
    data["resources"][name] = entry


def parse_status(text: str) -> dict | None:
    """The planet status block as a dict, or None if the text has none."""
    lines = clean_lines(text)
    start = _index(lines, "PLANETENSTATUS")
    if start is None:
        return None
    data: dict = {"resources": {}, "storage": {}, "bunker": {}}
    coords, name = _active_planet(lines)
    own = _own_planets(lines)
    if coords is None and name:
        # The start page names the active planet; "AUSBAUSTATUS" may give its coordinates.
        matches = [planet for planet in own if planet["name"].lower() == name.lower()]
        if len(matches) == 1:
            coords = (matches[0]["galaxy"], matches[0]["system"], matches[0]["position"])
    if coords:
        data["galaxy"], data["system"], data["position"] = coords
        data["planet_name"] = name
    elif name:
        data["active_planet_name"] = name
    else:
        page = next((m for line in lines if (m := PAGE_PLANET_RE.match(line))), None)
        if page:
            data["page_planet_name"] = page.group("name").strip()[:100]
    if own:
        data["own_planets"] = own

    storage_at = _index(lines, "LAGER", start)
    end = storage_at if storage_at is not None else min(len(lines), start + 60)
    index = start + 1
    while index < end:
        line = lines[index]
        following = lines[index + 1] if index + 1 < len(lines) else ""
        if line.endswith("Forschungspunkte"):
            data["fp_per_hour"] = _number(following)
            index += 2
            continue
        match = RATE_RE.match(line)
        if match and LETTER_RE.search(match.group("head")):
            # "⛓️ Eisen(+330/h)" with the amount on the next line
            head, rate, rest, step = match.group("head"), match.group("rate"), lines[index + 1 : index + 3], 2
        else:
            # compact: "⛓️ Eisen", maybe "98,68% Eisdichte", then "(+590/h)" and the amount
            rate_at = index + 1
            if rate_at < end and not RATE_ONLY_RE.match(lines[rate_at]) and _find_percent(lines[rate_at]):
                rate_at += 1  # "98,68% Eisdichte"
            if rate_at >= end or not RATE_ONLY_RE.match(lines[rate_at]) or not LETTER_RE.search(line):
                index += 1
                continue
            head = " ".join(lines[index:rate_at])  # "Eis 98,68% Eisdichte"
            rate = RATE_ONLY_RE.match(lines[rate_at]).group("rate")
            rest, step = lines[rate_at + 1 : rate_at + 3], rate_at - index + 2
        _store_resource(data, head, _number(rate), rest)
        index += step

    if storage_at is not None:
        target = data["storage"]
        for line in lines[storage_at + 1 : storage_at + 30]:
            if line == "BUNKER":
                target = data["bunker"]
                continue
            match = STORE_RE.match(line)
            if not match:
                break
            value = match.group("value")
            target[match.group("name").strip()] = None if value == "∞" else parse_int(value)
    if not data["resources"]:
        return None
    return data


def status_record(text: str) -> ParsedRecord | None:
    data = parse_status(text)
    if data is None:
        return None
    warnings = []
    if not {"galaxy", "active_planet_name", "page_planet_name"} & data.keys():
        warnings.append("Aktiver Planet nicht auf der Seite; Zuordnung über die bekannten Planeten.")
    coords = f"{data['galaxy']}:{data['system']}:{data['position']}" if "galaxy" in data else "?"
    return ParsedRecord(kind="planet_status", label=f"Planetenstatus {coords}", data=data, warnings=warnings)


@register
class PlanetStatusParser(Parser):
    key = "planet_status"
    label = "Planetenstatus"
    version = 5  # 5: "+5,643/h" with three decimals read as 5.643

    def recognize(self, text: str) -> float:
        # Only for pages without a parser of their own; every other parser scores higher.
        return 0.05 if "PLANETENSTATUS" in text and parse_status(text) else 0.0

    def parse(self, text: str) -> ParseResult:
        record = status_record(text)
        return ParseResult(records=[record] if record else [])
