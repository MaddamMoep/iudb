"""Ruler info, tab "Staatsform" ("Herrscherinfo" → "Staatsform & Genetik").

Layout (as of 2026-12-14)::

    Herrscherinfo
    Regierung und Entwicklung deines Imperiums
    HERRSCHER
    SpielerM
    SPIELRUNDE
    Runde 1
    STAATSFORM
    Demokratie
    Staatsform
    Genetik
    Gewählte Staatsform: Demokratie
    ⚖
    Demokratie
    Wissenschaft und technologischer Fortschritt.
    +15 % Forschungspunkte pro Stunde
    −10 % Bauzeit für Forschungsgebäude
    −15 % Baukosten für Forschungsgebäude
    ✓ Gewählte Staatsform
    ◆
    Diktatur
    Zentralisierte Wirtschaft und Produktion.
    +10 % Rohstoffproduktion
    Nicht gewählt

The page lists every government with its effects (a game catalogue, the same for everyone) and
marks the one the member who copied it has chosen. The ruler's name is not passed on.
"""

from __future__ import annotations

import re

from .base import ParsedRecord, Parser, ParseResult, register
from .util import clean_lines

CHOSEN_RE = re.compile(r"^Gewählte Staatsform\s*:\s*(?P<name>.+)$", re.IGNORECASE)
STATUS_CHOSEN = "gewählte staatsform"
STATUS_OTHER = "nicht gewählt"
LETTER_RE = re.compile(r"[A-Za-zÄÖÜäöüß]")
UMLAUTS = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss"})


def government_key(name: str) -> str:
    """'Demokratie' -> 'demokratie', the key the game API uses (``governmentType``)."""
    return re.sub(r"[^a-z0-9]+", "_", name.strip().lower().translate(UMLAUTS)).strip("_")


def _status(line: str) -> str | None:
    letter = LETTER_RE.search(line)  # status lines may start with a mark ("✓ Gewählte Staatsform")
    if letter is None:
        return None
    text = line[letter.start() :].strip().lower()
    if text == STATUS_CHOSEN:
        return "chosen"
    if text == STATUS_OTHER:
        return "other"
    return None


def _blocks(lines: list[str]) -> list[dict]:
    """Government cards: [icon,] name, summary, effects …, status line."""
    governments, current = [], []
    for line in lines:
        status = _status(line)
        if status is None:
            if LETTER_RE.search(line):  # icon lines ("⚖", "◆") carry no letters
                current.append(line)
            continue
        if current:
            name, *rest = current
            governments.append(
                {
                    "key": government_key(name),
                    "name": name,
                    "summary": rest[0] if rest else "",
                    "effects": rest[1:],
                    "chosen": status == "chosen",
                }
            )
        current = []
    return governments


@register
class GovernmentParser(Parser):
    key = "government"
    label = "Herrscherinfo (Staatsform)"
    version = 1

    def recognize(self, text: str) -> float:
        if re.search(r"^\s*Gewählte Staatsform\s*:", text, re.MULTILINE | re.IGNORECASE):
            return 0.9
        return 0.0

    def parse(self, text: str) -> ParseResult:
        lines = clean_lines(text)
        result = ParseResult()
        start = next((i for i, line in enumerate(lines) if CHOSEN_RE.match(line)), None)
        if start is None:
            return result
        chosen_name = CHOSEN_RE.match(lines[start]).group("name").strip()
        governments = _blocks(lines[start + 1 :])
        warnings = []
        marked = [g["name"] for g in governments if g["chosen"]]
        if not governments:
            warnings.append("Keine Staatsformen gefunden.")
        elif marked != [chosen_name]:
            warnings.append(f"Gewählte Staatsform „{chosen_name}“ passt nicht zur Markierung in der Liste.")
        data = {"chosen": government_key(chosen_name), "chosen_name": chosen_name, "governments": governments}
        result.records.append(
            ParsedRecord(kind="government", label=f"Staatsform {chosen_name}", data=data, warnings=warnings)
        )
        return result
