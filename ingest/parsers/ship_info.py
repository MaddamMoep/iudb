"""Ship details in the shipyard (menu "Werft – Schiffe konstruieren", one ship opened).

The same ship data as the shipyard JSON (``api_shipyard``), for members who copy the page
instead of using the developer tools. The record has the same shape, so both sources fill the
same tech item and the same tables on its page.

Members may also copy only the opened panel (selected by hand, copy of 2026-12-22): then the
text starts with the ship name and has no "Zurück zur Schiffsübersicht"; it still ends with
"Katalogwerte ohne individuelle Baukosten- und Bauzeitboni.".

As of 2026-12-13 (only the Scout seen so far)::

    ←Zurück zur Schiffsübersicht
    Scout
    Scout
    Schon die alten Hasen wussten, ...
    Forschung abgeschlossen
    Baukosten
    Eisen100
    Stahl250
    Besatzung5
    Bauzeit
    01:24:00
    Voraussetzungen
    Forschungen
    Scout
    Werften
    Kleine orbitale Werft
    Kleine planetare Werft
    Technische Daten
    Geschwindigkeit sol450
    Waffenklassekinetisch
    ...
    Katalogwerte ohne individuelle Baukosten- und Bauzeitboni.

Labels and values run together ("Geschwindigkeit sol450"). Numbers are split off the end of
the line; text values only for the labels in ``TEXT_LABELS``. Since 2026-12-18 copies also
come with label and value on separate lines ("Eisen", "30.000"; "Ladekapazitaet klasse 1",
"10.000"); a label line followed by a bare value line is read as one pair. A label is turned into the key
the JSON uses ("Verbrauch chemische elemente" -> ``verbrauch_chemische_elemente``) and named
like there ("Verbrauch Chemie"). Unknown lines are kept as they are. The build orders of the
same page come as a second record (see ``shipyard``).
"""

from __future__ import annotations

import re

from .api_json import SHIP_SECTIONS, _de, _duration, _hms_hours, _key_label
from .base import ParsedRecord, Parser, ParseResult, register
from .shipyard import parse_orders
from .tech_common import parse_names
from .util import parse_int

START_RE = re.compile(r"^\W*Zurück zur Schiffsübersicht\s*$", re.IGNORECASE)
END_RE = re.compile(r"^(?:Katalogwerte\b|Schiff bauen$)", re.IGNORECASE)
PANEL_END = "Katalogwerte ohne individuelle Baukosten- und Bauzeitboni."
# label and number run together: "Geschwindigkeit gal1.800", "Geologisches Scannen1,5"
NUMBER_RE = re.compile(r"^(.*?[^\d.,\s-])\s*(-?\d[\d.]*(?:,\d+)?)$")
# a value on its own line: "30.000", "1,5"
BARE_NUMBER_RE = re.compile(r"^-?\d[\d.]*(?:,\d+)?$")
# labels with a text value: "Waffenklassekinetisch", "Unterhaltn / a"
TEXT_LABELS = ("Waffenklasse", "Unterhalt")
# player-specific status lines
STATUS_RE = re.compile(r"^(?:Forschung abgeschlossen|Erforscht|Nicht erforscht|Forschung fehlt)\b", re.IGNORECASE)

# headings of the page -> group key of the JSON (its titles come from ``SHIP_SECTIONS``)
TABLE_HEADINGS = {
    "technische daten": "daten",
    "zivile daten": "zivile_daten",
    "ladekapazität": "zivile_daten",
    "kampfdaten": "kampfdaten",
    "effektivität": "effektivitaet",
    "spionagefähigkeiten": "spionagefaehigkeiten",
}
SECTIONS = {
    "baukosten": "costs",
    "bauzeit": "duration",
    "voraussetzungen": "requires",
    "vorgesehene aktionen": "actions",
    "besonderheiten": "specials",
    **TABLE_HEADINGS,
}
REQUIRE_GROUPS = {"forschungen": "research", "werften": "shipyard", "gebäude": "building", "gebaeude": "building"}
UMLAUTS = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss"})


def _number(text: str):
    """'1.800' -> 1800, '1,5' -> 1.5."""
    if "," in text:
        try:
            return float(text.replace(".", "").replace(",", "."))
        except ValueError:
            return None
    return parse_int(text)


def split_value(line: str) -> tuple[str, object]:
    """'Geschwindigkeit sol450' -> ('Geschwindigkeit sol', 450); 'Transport' -> ('Transport', None)."""
    for label in TEXT_LABELS:
        if line.startswith(label) and len(line) > len(label):
            return label, line[len(label) :].strip()
    match = NUMBER_RE.match(line)
    if match:
        value = _number(match.group(2))
        if value is not None:
            return match.group(1).strip(), value
    return line, None


def entries(lines: list[str]) -> list[tuple[str, object]]:
    """Label/value pairs of a section, run together or on two lines; value None for other lines.

    ['Eisen', '30.000', 'Stahl250', 'Waffenklasse', 'keine'] ->
    [('Eisen', 30000), ('Stahl', 250), ('Waffenklasse', 'keine')]
    """
    pairs: list[tuple[str, object]] = []
    index = 0
    while index < len(lines):
        line = lines[index]
        following = lines[index + 1] if index + 1 < len(lines) else None
        if following is not None and not BARE_NUMBER_RE.match(line):
            if BARE_NUMBER_RE.match(following) and _number(following) is not None:
                pairs.append((line, _number(following)))
                index += 2
                continue
            if line in TEXT_LABELS:
                pairs.append((line, following))
                index += 2
                continue
        pairs.append(split_value(line))
        index += 1
    return pairs


def game_key(label: str) -> str:
    """'Verbrauch chemische elemente' -> 'verbrauch_chemische_elemente', as the JSON names it."""
    text = re.sub(r"[()]", " ", label.lower().translate(UMLAUTS))
    return re.sub(r"[^a-z0-9]+", "_", text).strip("_")


def _table_value(value):
    """Like the JSON import: whole numbers stay numbers, others become "1,5"."""
    if isinstance(value, float) and value.is_integer():
        return int(value)
    return _de(value) if isinstance(value, float) else value


def _sections(lines: list[str]) -> tuple[list[str], dict[str, list[str]]]:
    head: list[str] = []
    sections: dict[str, list[str]] = {}
    current = None
    for line in lines:
        key = SECTIONS.get(line.rstrip(":").strip().lower())
        if key:
            current = key
            sections.setdefault(current, [])
        elif current is None:
            head.append(line)
        else:
            sections[current].append(line)
    return head, sections


def _ship_block(lines: list[str]) -> list[str] | None:
    """Lines from the ship name to the end of the details.

    Without the back link (only the panel copied) the block starts at the first line.
    """
    start = next((index for index, line in enumerate(lines) if START_RE.match(line)), None)
    if start is None:
        if PANEL_END not in lines:
            return None
        start = -1
    block = []
    for line in lines[start + 1 :]:
        if END_RE.match(line):
            break
        block.append(line)
    return block


def _lines(text: str) -> list[str]:
    return [line.strip() for line in text.replace(" ", " ").splitlines() if line.strip()]


@register
class ShipInfoParser(Parser):
    key = "ship_info"
    label = "Schiff (Werft, aufgeklappt)"
    version = 3

    def recognize(self, text: str) -> float:
        if "Zurück zur Schiffsübersicht" not in text:
            # only the opened panel: ends with the catalogue note, has costs and data
            panel = PANEL_END in text and re.search(r"^\s*Baukosten\s*$", text, re.MULTILINE)
            return 0.8 if panel and re.search(r"^\s*Technische Daten\s*$", text, re.MULTILINE) else 0.0
        return 0.9 if re.search(r"^\s*(?:Technische Daten|Baukosten)\s*$", text, re.MULTILINE) else 0.3

    def parse(self, text: str) -> ParseResult:
        result = ParseResult()
        block = _ship_block(_lines(text))
        if not block:
            result.warnings.append("Keine Schiffsdetails gefunden. Bitte ein Schiff in der Werft aufklappen.")
            return result

        head, sections = _sections(block)
        head = [line for line in head if not STATUS_RE.match(line)]
        if not head:
            result.warnings.append("Kein Schiffsname gefunden.")
            return result
        name = head[0]
        rest = head[1:]
        if rest and rest[0] == name:  # the name is shown twice (title and picture)
            rest = rest[1:]
        description = "\n".join(rest)

        warnings: list[str] = []
        attributes: dict = {}
        costs: dict[str, int] = {}
        for label, value in entries(sections.get("costs", [])):
            if label.lower() == "besatzung":
                attributes["crew"] = value
            elif isinstance(value, int):
                costs[label] = value
            else:
                warnings.append(f"Unbekannte Kostenzeile „{label}“.")
        hours = next((h for h in map(_hms_hours, sections.get("duration", [])) if h is not None), None)

        requires: list[dict] = []
        shipyards: list[str] = []
        group = None
        for line in sections.get("requires", []):
            if line.lower() in REQUIRE_GROUPS:
                group = REQUIRE_GROUPS[line.lower()]
            elif group == "shipyard":
                # alternatives (any one of them builds the ship), so not requirements; stored by
                # game id like the JSON, the detail page looks the building up
                shipyards.append(game_key(line))
            elif group:
                requires += parse_names(line, group)

        tables = {}
        for group_key, title in SHIP_SECTIONS.items():  # same order and titles as the JSON import
            rows = []
            for label, value in entries(sections.get(group_key, [])):
                if value is None:
                    rows.append([label, ""])  # unknown line: keep it
                else:
                    rows.append([_key_label(game_key(label)), _table_value(value)])
            if rows:
                tables[title] = rows

        attributes["shipyards"] = shipyards
        attributes["actions"] = sections.get("actions", [])
        attributes["specials"] = sections.get("specials", [])
        attributes["ship_tables"] = tables

        if not costs:
            warnings.append("Keine Baukosten gefunden.")
        data = {
            "kind": "ship",
            "name": name,
            "category": "",
            "description": description,
            "fp": None,
            "costs": costs,
            "duration": _duration(hours),
            "requires": requires,
            "requires_known": "requires" in sections,
            "enables": [],
            "effects": [],
            "attributes": attributes,
            "owned": None,
        }
        result.records.append(ParsedRecord(kind="tech_item", label=f"Schiff {name}", data=data, warnings=warnings))
        orders = parse_orders(text)  # the build orders above the ship list
        if orders is not None:
            result.records.append(orders)
        return result
