"""Shared helpers for the tech tree parsers (research, buildings)."""

from __future__ import annotations

import re

from .util import parse_int

# Emojis and symbols before section headings ("📖 Beschreibung", "✓ Internet", "· Nächste:")
LEADING_SYMBOLS_RE = re.compile(r"^[^\w(+\-–−]+")  # −: real minus sign (upkeep)
LEVEL_RE = re.compile(r"\s*\((?:Stufe|Level|Lvl\.?)\s*(\d+)\)|\s+(?:Stufe|Level)\s*(\d+)$", re.IGNORECASE)
COST_RE = re.compile(r"([A-Za-zÄÖÜäöüß][A-Za-zÄÖÜäöüß0-9 .\-]*?)\s*:\s*(\d[\d.]*(?:,\d+)?)")
NONE_WORDS = {"keine", "-", "–", "nichts"}
# placeholder texts for an empty section ("Keine Angaben hinterlegt.", "Keine Voraussetzungen")
NONE_TEXT_RE = re.compile(r"^(?:keine|nichts)\b", re.IGNORECASE)

# groups in "Voraussetzungen"/"Freischaltungen" -> item kind
GROUP_KINDS = {
    "forschungen": "research",
    "forschung": "research",
    "gebaeude": "building",
    "gebäude": "building",
    "schiffe": "ship",
    "prototypen": "ship",
    "verteidigung": "defense",
    "verteidigungsanlagen": "defense",  # "verteidigungsanlagen: sdi atomraketen", like the API group
}


def strip_symbols(line: str) -> str:
    return LEADING_SYMBOLS_RE.sub("", line).strip()


def is_none_text(text: str) -> bool:
    """True for texts that stand for an empty section, e.g. "Keine Angaben hinterlegt."."""
    return bool(NONE_TEXT_RE.match(strip_symbols(text)))


def parse_cost_line(text: str) -> dict[str, int]:
    """'Eisen: 2.000 · Stahl: 600', also glued together as 'Eisen: 2.000Stahl: 600'."""
    costs: dict[str, int] = {}
    for match in COST_RE.finditer(text):
        amount = parse_int(match.group(2))
        name = match.group(1).strip()
        if amount is not None and name:
            costs[name] = costs.get(name, 0) + amount
    return costs


def parse_names(text: str, kind: str | None = None) -> list[dict]:
    """'Bunkerbau' or 'exterrestrisches Siedeln, semiintelligente KI Technik' -> entries."""
    items = []
    for part in re.split(r"[,;]", text):  # no split at "und": it is often part of a name
        name = strip_symbols(part)
        if not name or name.lower() in NONE_WORDS or is_none_text(name):
            continue
        level = None
        match = LEVEL_RE.search(name)
        if match:
            level = int(match.group(1) or match.group(2))
            name = LEVEL_RE.sub("", name).strip()
        items.append({"name": name, "level": level, "kind": kind})
    return items


def parse_grouped_names(lines: list[str]) -> list[dict]:
    """List with groups like 'forschungen:' / 'gebaeude:'; entries one per line or after the colon."""
    items: list[dict] = []
    kind = None
    for raw in lines:
        line = strip_symbols(raw)
        match = re.match(r"^([A-Za-zÄÖÜäöüß]+)\s*:\s*(.*)$", line)
        if match and match.group(1).lower() in GROUP_KINDS:
            kind = GROUP_KINDS[match.group(1).lower()]
            if match.group(2):
                items.extend(parse_names(match.group(2), kind))
            continue
        items.extend(parse_names(line, kind))
    return items


def split_sections(lines: list[str], labels: dict[str, str]) -> tuple[list[str], dict[str, list[str]]]:
    """Split lines at headings. ``labels``: normalized heading -> section key.

    Returns (lines before the first heading, {section: lines}).
    """
    head: list[str] = []
    sections: dict[str, list[str]] = {}
    current = None
    for line in lines:
        key = labels.get(strip_symbols(line).rstrip(":").strip().lower())
        if key:
            current = key
            sections.setdefault(current, [])
            continue
        if current is None:
            head.append(line)
        else:
            sections[current].append(line)
    return head, sections
