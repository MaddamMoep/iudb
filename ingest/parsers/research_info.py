"""Research detail dialog (page "Forschung", click on a technology).

Layout (as of 2026-12-09)::

    Wo finde ich die besten Pornoseiten?
    Unifragen · EVO 1
    📖 Beschreibung
    …
    🔬 Forschungskosten
    forschungspunkte: 9.600
    🔒 Voraussetzungen
    forschungen:
    ✓ Was mache ich heute Abend?
    gebaeude:
    ✓ universitaet
    ⚡ Auswirkungen
    bevoelkerungswachstum prozent: -5
    🚀 Freischaltungen
    forschungen: exterrestrisches Siedeln, semiintelligente KI Technik
    ◉ Forschung läuft
    Zuerst erforscht von: Cryon
    Am: 28.11.2026
    Um: 14:23 Uhr
    Schließen

Buildings in the requirements appear with their internal name ("universitaet"). The tech
tree maps them to the building "Universität" via the slug.
"""

from __future__ import annotations

import re

from .base import ParsedRecord, Parser, ParseResult, register
from .tech_common import is_none_text, parse_grouped_names, split_sections, strip_symbols
from .util import clean_lines, parse_int

EVO_RE = re.compile(r"^(?P<category>.+?)\s*·\s*EVO\s*(?P<evo>\d+)\s*$", re.IGNORECASE)
LABELS = {
    "beschreibung": "description",
    "forschungskosten": "costs",
    "voraussetzungen": "requires",
    "auswirkungen": "effects",
    "freischaltungen": "enables",
}
# from here on only the dialog's status/footer follows
END_RE = re.compile(
    r"^(?:(?:Andere )?Forschung (?:läuft|abgeschlossen)|Abgeschlossen|Erforschbar|Erforschen|Erforscht|"
    r"Nicht erforschbar|Zuerst erforscht von|Schließen)\b",
    re.IGNORECASE,
)


def _first_researched(lines: list[str]) -> str:
    text = " ".join(lines)
    who = re.search(r"Zuerst erforscht von:\s*(.+?)(?=\s+Am:|$)", text)
    when = re.search(r"Am:\s*([\d.]+)(?:\s+Um:\s*([\d:]+))?", text)
    if not who or who.group(1).strip().lower().startswith("noch niemand"):
        return ""
    result = who.group(1).strip()
    if when:
        result += f", {when.group(1)}" + (f" {when.group(2)}" if when.group(2) else "")
    return result


def _parse_dialog(name: str, category: str, evo: int, lines: list[str]) -> ParsedRecord | None:
    end = next((i for i, line in enumerate(lines) if END_RE.match(strip_symbols(line))), len(lines))
    _, sections = split_sections(lines[:end], LABELS)
    if "costs" not in sections and "requires" not in sections:
        return None  # just a card from the overview, not an opened detail dialog

    fp = None
    costs: dict[str, int] = {}
    for line in sections.get("costs", []):
        match = re.match(r"^\s*([^:]+?)\s*:\s*(.+)$", strip_symbols(line))
        if not match:
            continue
        amount = parse_int(match.group(2))
        if amount is None:
            continue
        if match.group(1).lower() in ("forschungspunkte", "fp"):
            fp = amount
        else:
            costs[match.group(1)] = amount

    description = "\n".join(sections.get("description", []))
    if description.strip().lower() in ("beschreibung folgt.", "beschreibung folgt"):
        description = ""
    attributes = {"evo": evo}
    first = _first_researched(lines[end:])
    if first:
        attributes["first_researched"] = first

    data = {
        "kind": "research",
        "name": name,
        "category": category,
        "description": description,
        "fp": fp,
        "costs": costs,
        "duration": "",
        "requires": parse_grouped_names(sections.get("requires", [])),
        "enables": parse_grouped_names(sections.get("enables", [])),
        "effects": [strip_symbols(line) for line in sections.get("effects", []) if not is_none_text(line)],
        "attributes": attributes,
    }
    warnings = [] if fp is not None or costs else ["Keine Forschungskosten gefunden."]
    return ParsedRecord(kind="tech_item", label=f"Forschung {name}", data=data, warnings=warnings)


@register
class ResearchInfoParser(Parser):
    key = "research_info"
    label = "Forschung (Detailfenster)"
    version = 3

    def recognize(self, text: str) -> float:
        has_evo = re.search(r"·\s*EVO\s*\d+", text)
        has_costs = re.search(r"Forschungskosten", text)
        if has_evo and has_costs:
            return 0.9
        return 0.3 if has_evo and re.search(r"Voraussetzungen", text) else 0.0

    def parse(self, text: str) -> ParseResult:
        lines = clean_lines(text)
        starts = [i for i, line in enumerate(lines) if i > 0 and EVO_RE.match(line)]
        result = ParseResult()
        for n, start in enumerate(starts):
            end = starts[n + 1] - 1 if n + 1 < len(starts) else len(lines)
            match = EVO_RE.match(lines[start])
            record = _parse_dialog(
                name=strip_symbols(lines[start - 1]),
                category=match.group("category").strip(),
                evo=int(match.group("evo")),
                lines=lines[start + 1 : end],
            )
            if record:
                result.records.append(record)
        if not result.records:
            result.warnings.append("Kein geöffnetes Forschungsfenster gefunden. Bitte eine Forschung anklicken.")
        return result
