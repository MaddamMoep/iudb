"""Economy page copied without the sidebar: credits of all planets, then the active planet.

Layout (as of 2026-12-29)::

    💰 Gesamtwirtschaft
    Globaler Creditkontostand
    28.852,51 Cr
    Nettoertrag aller Planeten pro Stunde
    +41,07 Cr/h
    PLANET	STEUERSATZ	EINNAHMEN/H	SOZIALKOSTEN/H	NETTO/H
    Homeworld	20 %	+54,52	−6,56	+47,96
    Colony	5 %	–	–	0
    Stündliche Prognose der Planetenwirtschaft. …
    🏗️ Gebäudeübersicht
    …
    ⛓️ Eisen
    12.862
    +514/h
    …
    🪐 Planetenwerte
    Planetentyp
    Steinklumpen
    …

The resources belong to the active planet, which the page names only in its heading
"Wirtschaftsübersicht von …" (missing in such a copy). "Planetenwerte" is not taken over: the game
API gives it with the start values. The parser gives the same ``planet_status``
record as the sidebar. A copy with the sidebar "PLANETENSTATUS" is left to ``planet_status``,
which knows more (storage, population, research points).
"""

from __future__ import annotations

import re

from .base import ParsedRecord, Parser, ParseResult, register
from .planet_status import PAGE_PLANET_RE, _number, parse_status
from .util import clean_lines, parse_int, parse_percent

TITLE = "Gesamtwirtschaft"
BALANCE = "Globaler Creditkontostand"
NET = "Nettoertrag aller Planeten pro Stunde"
TABLE_HEAD_RE = re.compile(r"^PLANET\s+STEUERSATZ\b", re.IGNORECASE)
RATE_RE = re.compile(r"^[+\-−–]?[\d.,]+/h$")
ICON_RE = re.compile(r"^[^A-Za-zÄÖÜäöüß]+")


def _after(lines: list[str], label: str) -> str:
    """The line below ``label``, "" if there is none."""
    return next((lines[i + 1] for i, line in enumerate(lines[:-1]) if line == label), "")


def _credit_rows(text: str) -> list[dict]:
    """The table of all planets; its cells are separated by tabs."""
    rows = []
    in_table = False
    for line in text.splitlines():
        if TABLE_HEAD_RE.match(line.strip()):
            in_table = True
            continue
        if not in_table or not line.strip():
            continue
        cells = [cell.strip() for cell in line.split("\t")]
        if len(cells) < 5:
            break
        welfare = _number(cells[3])
        rows.append(
            {
                "name": cells[0][:100],
                "tax_percent": parse_percent(cells[1]),
                "gross_per_hour": _number(cells[2]),
                "welfare_per_hour": None if welfare is None else abs(welfare),  # a cost, as in the game API
                "per_hour": _number(cells[4]),
            }
        )
    return rows


@register
class EconomyPageParser(Parser):
    key = "economy_page"
    label = "Gesamtwirtschaft"
    version = 1

    def recognize(self, text: str) -> float:
        if TITLE not in text or BALANCE not in text or parse_status(text):
            return 0.0
        return 0.8

    def parse(self, text: str) -> ParseResult:
        lines = clean_lines(text)
        data: dict = {"resources": {}, "storage": {}, "bunker": {}}
        for index in range(len(lines) - 2):
            if RATE_RE.match(lines[index + 2]) and (amount := parse_int(lines[index + 1])) is not None:
                name = ICON_RE.sub("", lines[index])
                if name:
                    data["resources"][name] = {"amount": amount, "per_hour": _number(lines[index + 2])}
        data["resources"]["Credits"] = {
            "amount": parse_int(_after(lines, BALANCE)),
            "per_hour": None,
            "player_per_hour": _number(_after(lines, NET)),
        }
        rows = _credit_rows(text)
        data["planet_credits"] = rows
        title = next((m for line in lines if (m := PAGE_PLANET_RE.match(line))), None)
        if title:
            data["page_planet_name"] = title.group("name").strip()[:100]
        elif len(rows) == 1:
            data["page_planet_name"] = rows[0]["name"]
        warnings = []
        if "page_planet_name" not in data:
            warnings.append(
                "Die Kopie nennt den aktiven Planeten nicht. Bitte die ganze Seite kopieren (Strg+A), "
                "dann ordnet iudb die Rohstoffe zu."
            )
        record = ParsedRecord(kind="planet_status", label="Gesamtwirtschaft", data=data, warnings=warnings)
        return ParseResult(records=[record])
