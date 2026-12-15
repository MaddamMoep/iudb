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

The block belongs to the active planet of the member who copied the page. ``ingest.services``
adds this record to every paste that contains the block; on its own (a page without a parser
of its own) the parser has a very low score.
"""

from __future__ import annotations

import re

from .base import ParsedRecord, Parser, ParseResult, register
from .util import clean_lines, parse_coords, parse_float, parse_int, parse_percent

RATE_RE = re.compile(r"^(?P<head>.*?)\((?P<rate>[^()]*)/h\)$")
# The name ends with a non-space character, so it cannot compete with "\s+" for spaces (no ReDoS).
STORE_RE = re.compile(
    r"^[^A-Za-zÄÖÜäöüß]*(?P<name>[A-Za-zÄÖÜäöüß](?:[\wÄÖÜäöüß/ .]*[\wÄÖÜäöüß/.])?)\s+(?P<value>∞|[\d.,]+)$"
)
POPULATION_RE = re.compile(r"Frei:\s*([\d.,]+)\s*/\s*Gesamt:\s*([\d.,]+)\s*/\s*Maximal:\s*([\d.,]+)", re.IGNORECASE)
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


def _number(text: str) -> float | None:
    return parse_float(text.replace("−", "-").replace("–", "-"))


def _index(lines: list[str], label: str, start: int = 0) -> int | None:
    for index in range(start, len(lines)):
        if lines[index] == label:
            return index
    return None


def parse_status(text: str) -> dict | None:
    """The planet status block as a dict, or None if the text has none."""
    lines = clean_lines(text)
    start = _index(lines, "PLANETENSTATUS")
    if start is None:
        return None
    data: dict = {"resources": {}, "storage": {}, "bunker": {}}
    active = _index(lines, "AKTIVER PLANET")
    if active is not None and active + 1 < len(lines):
        coords = parse_coords(lines[active + 1])
        if coords and lines[active + 1].startswith("["):
            data["galaxy"], data["system"], data["position"] = coords
            data["planet_name"] = lines[active + 1].split("]", 1)[1].strip()[:100]

    storage_at = _index(lines, "LAGER", start)
    end = storage_at if storage_at is not None else min(len(lines), start + 40)
    index = start + 1
    while index < end:
        line = lines[index]
        following = lines[index + 1] if index + 1 < len(lines) else ""
        match = RATE_RE.match(line)
        if line.endswith("Forschungspunkte"):
            data["fp_per_hour"] = _number(following)
            index += 2
            continue
        if not match:
            index += 1
            continue
        head = re.sub(r"^[^A-Za-zÄÖÜäöüß]+", "", match.group("head"))
        percent = _find_percent(head)
        name = (head[: percent[0]] if percent else head).strip()  # "Eis0,7% Eisabbau" -> "Eis"
        rate = _number(match.group("rate"))
        if name == "Zufriedenheit":
            percent = _find_percent(following)
            data["satisfaction"] = parse_percent(percent[1]) if percent else None
            data["satisfaction_per_hour"] = rate
        else:
            data["resources"][name] = {"amount": parse_int(following), "per_hour": rate}
            if name == "Bevölkerung" and index + 2 < len(lines):
                population = POPULATION_RE.search(lines[index + 2])
                if population:
                    free, total, maximum = (parse_int(part) for part in population.groups())
                    data["population"] = {"free": free, "total": total, "max": maximum}
            if percent:
                data["resources"][name]["percent"] = parse_percent(percent[1])
        index += 2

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
    if "galaxy" not in data:
        warnings.append("Aktiver Planet nicht erkannt.")
    coords = f"{data['galaxy']}:{data['system']}:{data['position']}" if "galaxy" in data else "?"
    return ParsedRecord(kind="planet_status", label=f"Planetenstatus {coords}", data=data, warnings=warnings)


@register
class PlanetStatusParser(Parser):
    key = "planet_status"
    label = "Planetenstatus"
    version = 2

    def recognize(self, text: str) -> float:
        # Only for pages without a parser of their own; every other parser scores higher.
        return 0.05 if "PLANETENSTATUS" in text and parse_status(text) else 0.0

    def parse(self, text: str) -> ParseResult:
        record = status_record(text)
        return ParseResult(records=[record] if record else [])
