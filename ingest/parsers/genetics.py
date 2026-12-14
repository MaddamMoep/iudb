"""Ruler info, tab "Genetik" ("Herrscherinfo" → "Staatsform & Genetik").

Layout (as of 2026-12-14)::

    Genetik
    ERHALTEN
    0 GP
    VERBRAUCHT
    0 GP
    VERFÜGBAR
    0 GP
    Zulässige Kolonisationsgravitation: 0,5 g – 2 g
    Genetikpunkte erhältst du durch Forschung. …
    🧬
    Dont jump around
    Senkt die zulässige Mindestgravitation für Kolonisationen auf 0 g.
    Kosten: 2 GP
    Forschung erforderlich: Genetik
    🧬
    Ich bin Platt V2.0
    Erhöht die zulässige Maximalgravitation für Kolonisationen auf 12 g.
    Kosten: 5 GP
    Voraussetzung: Da bin ich platt
    Forschung erforderlich: Genetik V2

The range line already includes the traits the member has acquired, so it is what counts.
The traits are a game catalogue (the same for everyone). The ruler's name is not passed on.
"""

from __future__ import annotations

import re

from .base import ParsedRecord, Parser, ParseResult, register
from .util import clean_lines, parse_decimal_small, parse_int

RANGE_LABEL = "zulässige kolonisationsgravitation"
RANGE_RE = re.compile(
    r"^Zulässige Kolonisationsgravitation\s*:\s*(?P<low>[\d.,]+)\s*g\s*[–—-]\s*(?P<high>[\d.,]+)\s*g",
    re.IGNORECASE,
)
POINTS_LABELS = {"erhalten": "points_received", "verbraucht": "points_spent", "verfügbar": "points_available"}
TRAIT_MARK = "🧬"
TRAIT_FIELDS = {
    "kosten": "cost",
    "voraussetzung": "requires",
    "forschung erforderlich": "research",
}
LABELED_RE = re.compile(r"^(?P<label>[^:]+?)\s*:\s*(?P<value>.+)$")


def _points(lines: list[str], end: int) -> dict:
    """'ERHALTEN' / '0 GP' pairs before the range line."""
    points = {}
    for i in range(end):
        key = POINTS_LABELS.get(lines[i].lower())
        if key and i + 1 < end and lines[i + 1].upper().endswith("GP"):
            points[key] = parse_int(lines[i + 1])
    return points


def _traits(lines: list[str]) -> list[dict]:
    """Trait cards, each starting with the DNA icon: name, effect, labelled lines."""
    traits, current = [], None
    for line in lines:
        if line == TRAIT_MARK:
            current = {"name": "", "effect": "", "cost": None, "requires": "", "research": "", "extra": {}}
            traits.append(current)
            continue
        if current is None:
            continue
        match = LABELED_RE.match(line)
        field = TRAIT_FIELDS.get(match.group("label").lower()) if match else None
        if field == "cost":
            current["cost"] = parse_int(match.group("value"))
        elif field:
            current[field] = match.group("value").strip()
        elif not current["name"]:
            current["name"] = line
        elif not current["effect"]:
            current["effect"] = line
        elif match:
            current["extra"][match.group("label")] = match.group("value").strip()
        else:
            current["extra"].setdefault("text", []).append(line)
    return [t for t in traits if t["name"]]


@register
class GeneticsParser(Parser):
    key = "genetics"
    label = "Herrscherinfo (Genetik)"
    version = 1

    def recognize(self, text: str) -> float:
        if re.search(r"^\s*Zulässige Kolonisationsgravitation\s*:", text, re.MULTILINE | re.IGNORECASE):
            return 0.9
        return 0.0

    def parse(self, text: str) -> ParseResult:
        lines = clean_lines(text)
        result = ParseResult()
        start = next((i for i, line in enumerate(lines) if line.lower().startswith(RANGE_LABEL)), None)
        if start is None:
            return result
        warnings = []
        match = RANGE_RE.match(lines[start])
        low = parse_decimal_small(match.group("low")) if match else None
        high = parse_decimal_small(match.group("high")) if match else None
        if low is None or high is None or low > high:
            warnings.append(f"Gravitationsbereich nicht lesbar: „{lines[start]}“")
            low = high = None
        data = {
            "gravity_min": low,
            "gravity_max": high,
            **_points(lines, start),
            "traits": _traits(lines[start + 1 :]),
        }
        if low is not None:
            label = f"Genetik: Gravitation {_de(low)} g bis {_de(high)} g"
        else:
            label = "Genetik"
        result.records.append(ParsedRecord(kind="genetics", label=label, data=data, warnings=warnings))
        return result


def _de(value: float) -> str:
    return f"{value:g}".replace(".", ",")
