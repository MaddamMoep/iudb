"""Buildings (page "Gebäude").

An entry starts with the name followed by "👁 Ausblenden" (or "↩ Einblenden" for hidden
buildings). Several buildings in one text are recognized individually; the category comes
from the section headers ("⛏️ Ressourcenproduktion / 5 / ▲").

Two variants (as of 2026-12-09):

* **List view** (whole page, Ctrl+A): owned count/level, build limit, build time, workers,
  production, upkeep, costs, description. **No requirements.**
* **Detail** (entry expanded): additionally base costs, base build time, level table, points,
  research and building requirements.

Stored requirements are only replaced when the text contains requirements
(``requires_known``). Player-specific lines such as "Es fehlt:" or "Bauplätze belegt" are
dropped; "Vorhanden"/"Stufe" is only used to mark the building as owned for the submitting
member. The page counts the active planet only, so 0 removes no mark: a member with several
planets would otherwise lose the buildings of their other planets (copy of a colony,
2026-12-19). The building JSON (``globalCount``, all planets) still removes marks.
"""

from __future__ import annotations

import re

from .base import ParsedRecord, Parser, ParseResult, register
from .tech_common import parse_cost_line, parse_names, split_sections, strip_symbols
from .util import parse_int

START_RE = re.compile(r"^\W*(?:Ausblenden|Einblenden)\s*$", re.IGNORECASE)
# lines about the player's status; they belong to no section
STATUS_RE = re.compile(r"^(?:🔒|⏳)|^Bauauftrag angenommen", re.IGNORECASE)
LIMIT_RE = re.compile(r"Baulimit:\s*\d+\s*/\s*(\d+)\s*pro\s*(\w+)", re.IGNORECASE)
LABELS = {
    "vorhanden": "owned",
    "stufe": "level",
    "nächste": "next",
    "produktion": "production",
    "bringt": "brings",
    "forschungsbonus": "research_bonus",
    "sichtweite": "vision",
    "wohnplätze": "housing",
    "betriebskosten": "upkeep",
    "verbrauch": "consumption",
    "verbrauch bei volllast": "consumption",
    "zufriedenheit": "happiness",
    "kosten": "costs_now",
    "beschreibung": "description",
    "grundkosten": "base_costs",
    "aktuelle baukosten": "current_costs",
    "grundbauzeit": "base_duration",
    "aktuelle bauzeit": "current_duration",
    "fertige ausbaustufe": "done_level",
    "nächster ausbau": "next_build",
    "ausbauvorschau": "preview",
    "ausbaustufen": "levels",
    "punkte": "points",
    "forschungsvoraussetzungen": "requires_research",
    "gebäudevoraussetzungen": "requires_building",
    "es fehlt": "missing",
}
EFFECT_SECTIONS = [
    ("production", ""),
    ("brings", "Bringt: "),
    ("research_bonus", ""),
    ("vision", "Sichtweite: "),
    ("housing", "Wohnplätze: "),
    ("upkeep", "Betriebskosten: "),
    ("consumption", "Verbrauch: "),
    ("happiness", "Zufriedenheit: "),
]


def _raw_lines(text: str) -> list[str]:
    # keep tabs (level table), otherwise like clean_lines
    lines = []
    for raw in text.replace(" ", " ").splitlines():
        line = raw.strip()
        if line and line.lower() not in ("i", "ⓘ"):
            lines.append(line)
    return lines


def _category_headers(lines: list[str]) -> dict[int, str]:
    """Line index -> category for section headers of the form name / count / ▲ or ▼."""
    headers = {}
    for index in range(len(lines) - 2):
        if lines[index + 1].isdigit() and lines[index + 2] in ("▲", "▼"):
            headers[index] = strip_symbols(lines[index])
    return headers


def _parse_levels(lines: list[str]) -> list[dict]:
    if not lines:
        return []
    header = re.split(r"\t+|\s{2,}", lines[0])
    rows = []
    for line in lines[1:]:
        cells = re.split(r"\t+|\s{2,}", line)
        if not cells or not cells[0].isdigit():
            break
        row = {}
        for column, cell in zip(header, cells, strict=False):
            value = parse_int(cell)
            row[column] = value if value is not None else cell
        rows.append(row)
    return rows


def _clean(values: list[str]) -> list[str]:
    return [strip_symbols(v) for v in values if strip_symbols(v) not in ("", "–", "-")]


def _parse_building(name: str, category: str, lines: list[str]) -> ParsedRecord:
    lines = [line for line in lines if not STATUS_RE.match(line)]
    _, sections = split_sections(lines, LABELS)

    attributes: dict = {}
    owned = None
    current_level = None
    level_text = " ".join(sections.get("level", []) or sections.get("done_level", []))
    level_match = re.search(r"(\d+)\s*/\s*(\d+)", level_text)
    if level_match:
        current_level = int(level_match.group(1))
        attributes["max_level"] = int(level_match.group(2))
        owned = current_level > 0 or None
    if sections.get("owned"):
        count = parse_int(sections["owned"][0])
        if count is not None:
            owned = count > 0 or None
    limit = LIMIT_RE.search(" ".join(lines))
    if limit:
        attributes["limit"] = int(limit.group(1))
        attributes["limit_scope"] = limit.group(2)
    points = parse_int(" ".join(sections.get("points", [])[:1]))
    if points is not None:
        attributes["points"] = points
    workers = next((line for line in lines if line.startswith("👥")), None)
    if workers and parse_int(workers) is not None:
        attributes["workers"] = parse_int(workers)
    levels = _parse_levels(sections.get("levels", []))
    if levels:
        attributes["levels"] = levels

    # Base costs and base duration (only in the expanded detail) are neutral. "Kosten" and the
    # time in the list are the submitter's own values for the next unit or level: they contain
    # bonuses and penalties (e.g. government) and some grow with every unit (labs). Useless for
    # level buildings from level 1 on; otherwise they only count as "observed" (costs_tentative).
    # The base costs of a level building are those of the next level; the table has level 1.
    costs = parse_cost_line(" ".join(sections.get("base_costs", [])))
    if levels and levels[0].get("Stufe") == 1:
        first_level = {name: levels[0].get(name) for name in costs}
        costs = {name: amount for name, amount in first_level.items() if isinstance(amount, int) and amount}
    duration = " ".join(sections.get("base_duration", [])[:1])
    costs_tentative = False
    if not costs and not current_level:
        costs = parse_cost_line(" ".join(sections.get("costs_now", [])))
        costs_tentative = bool(costs)
    if not duration and not current_level:
        duration = strip_symbols(next((line for line in lines if line.startswith("⏱")), ""))
    if not costs and any(v.lower() == "kostenlos" for v in sections.get("costs_now", [])):
        attributes["free"] = True

    effects = []
    for section, prefix in EFFECT_SECTIONS:
        effects += [f"{prefix}{value}" for value in _clean(sections.get(section, []))]

    requires_known = "requires_research" in sections or "requires_building" in sections
    requires = []
    for line in sections.get("requires_research", []):
        requires += parse_names(line, "research")
    for line in sections.get("requires_building", []):
        requires += parse_names(line, "building")

    data = {
        "kind": "building",
        "name": name,
        "category": category,
        "description": "\n".join(sections.get("description", [])),
        "fp": None,
        "costs": costs,
        "costs_tentative": costs_tentative,
        "duration": duration,
        "requires": requires,
        "requires_known": requires_known,
        "enables": [],
        "effects": effects,
        "attributes": attributes,
        "owned": owned,
    }
    warnings = []
    if current_level and not costs:
        warnings.append("Kosten nur für die nächste Stufe sichtbar. Für die Grundkosten den Eintrag aufklappen.")
    elif not costs and not attributes.get("free"):
        warnings.append("Keine Baukosten gefunden.")
    elif costs_tentative:
        warnings.append(
            "Kosten aus der Liste beobachtet: Sie enthalten deine Boni/Mali und können mit der Anzahl steigen. "
            "Für die neutralen Grundkosten den Eintrag aufklappen."
        )
    return ParsedRecord(kind="tech_item", label=f"Gebäude {name}", data=data, warnings=warnings)


@register
class BuildingInfoParser(Parser):
    key = "building_info"
    label = "Gebäude (Liste oder aufgeklappt)"
    # 3: list costs always observed (they contain personal bonuses); 4: "Sichtweite" effect;
    # 5: "Vorhanden: 0" removes no owned mark (the page counts the active planet only);
    # 6: base costs of level 1 for buildings with levels
    version = 6

    def recognize(self, text: str) -> float:
        starts = len(re.findall(r"^\W*(?:Ausblenden|Einblenden)\s*$", text, re.MULTILINE))
        if not starts:
            return 0.0
        hits = sum(bool(re.search(p, text, re.MULTILINE)) for p in (r"^Kosten\s*$", r"^Beschreibung\s*$"))
        return 0.85 if hits == 2 else 0.2

    def parse(self, text: str) -> ParseResult:
        lines = _raw_lines(text)
        headers = _category_headers(lines)
        starts = [i for i, line in enumerate(lines) if i > 0 and START_RE.match(line)]
        result = ParseResult()
        for n, start in enumerate(starts):
            end = starts[n + 1] - 1 if n + 1 < len(starts) else len(lines)
            # category: last section header before the entry; it does not belong to the previous block
            category = next((headers[i] for i in sorted(headers, reverse=True) if i < start), "")
            block_end = min([i for i in headers if start < i < end] + [end])
            block = lines[start + 1 : block_end]
            if not any(strip_symbols(line).lower() in ("grundkosten", "kosten") for line in block):
                continue  # entry without details
            result.records.append(_parse_building(strip_symbols(lines[start - 1]), category, block))
        if not result.records:
            result.warnings.append("Kein Gebäude mit Details gefunden.")
        return result
