"""Transport report ("Nachrichten" → "Flottenberichte" → "Transportbericht").

Layout (as of 2026-12-09)::

    Transportbericht: 3-42-3
    Flottenkommando · 9.12.2026, 02:06:24
    Fracht vollständig übergeben
    Mission
    Eingehend
    Absender
    SpielerA
    Empfänger
    SpielerB
    Startkoordinaten
    3-94-3
    Zielkoordinaten
    3-42-3
    Transportierte Fracht
    Rohstoff	Übergeben	Verfallen	Rückfracht
    Chemische Elemente	1.000	0	0
"""

from __future__ import annotations

import re

from .base import ParsedRecord, Parser, ParseResult, register
from .util import clean_lines, parse_coords, parse_datetime, parse_int

TITLE_RE = re.compile(r"^Transportbericht:\s*(.+)$")
# A ship transfer report has no "Rückfracht" column.
CARGO_RE = re.compile(r"^(?P<name>\D.*?)\s+(?P<delivered>[\d.,]+)\s+(?P<expired>[\d.,]+)(?:\s+(?P<returned>[\d.,]+))?$")
FIELDS = {
    "Mission": "mission",
    "Absender": "sender",
    "Empfänger": "receiver",
    "Startkoordinaten": "start",
    "Zielkoordinaten": "target",
}


@register
class TransportReportParser(Parser):
    key = "transport_report"
    label = "Transportbericht"
    version = 1

    def recognize(self, text: str) -> float:
        if re.search(r"^\s*Transportbericht:", text, re.MULTILINE) and "Transportierte Fracht" in text:
            return 0.9
        return 0.0

    def parse(self, text: str) -> ParseResult:
        result = ParseResult()
        report = read_report(clean_lines(text), TITLE_RE, "Transportierte Fracht")
        if report is None:
            return result
        data, warnings, lines = report
        data["cargo"] = read_cargo(lines[2:])  # skip the heading and the table header
        if not check_report(data, warnings, result, "Transportbericht"):
            return result
        if not data["cargo"]:
            warnings.append("Keine Fracht gefunden.")
        label = f"Transport {data['sender']} → {data['receiver']} ({data['sent_at']:%d.%m. %H:%M})"
        result.records.append(ParsedRecord(kind="transport", label=label, data=data, warnings=warnings))
        return result


def read_report(lines: list[str], title_re: re.Pattern, body_heading: str):
    """Header fields of a fleet report up to ``body_heading``.

    Returns ``(data, warnings, rest)`` with ``rest`` starting at the heading, or None without a title.
    """
    start = next((i for i, line in enumerate(lines) if title_re.match(line)), None)
    if start is None:
        return None
    data: dict = {"sent_at": None, "status": "", "cargo": []}
    index = start + 1
    if index < len(lines) and parse_datetime(lines[index]):
        data["sent_at"] = parse_datetime(lines[index])
        index += 1
    if index < len(lines) and lines[index] not in FIELDS:
        data["status"] = lines[index][:100]
        index += 1
    while index < len(lines) and lines[index] != body_heading:
        key = FIELDS.get(lines[index])
        if key and index + 1 < len(lines):
            data[key] = lines[index + 1][:100]
            index += 2
        else:
            index += 1
    for key in ("start", "target"):
        coords = parse_coords(data.get(key, ""))
        data[key] = list(coords) if coords else None
    return data, [], lines[index:]


def read_cargo(lines: list[str]) -> list[dict]:
    """Cargo rows "Name  Übergeben  Verfallen  [Rückfracht]" until the first other line."""
    cargo = []
    for line in lines:
        match = CARGO_RE.match(line)
        if not match:
            break
        cargo.append(
            {
                "resource": match.group("name"),
                "delivered": parse_int(match.group("delivered")) or 0,
                "expired": parse_int(match.group("expired")) or 0,
                "returned": parse_int(match.group("returned") or "0") or 0,
            }
        )
    return cargo


def check_report(data: dict, warnings: list[str], result: ParseResult, name: str) -> bool:
    """False (with a warning on the result) if a key field of the report is missing."""
    missing = [label for label, key in FIELDS.items() if key != "mission" and not data.get(key)]
    if data["sent_at"] is None:
        missing.append("Zeit")
    if missing:
        warnings.append("Nicht erkannt: " + ", ".join(missing))
        result.warnings.append(f"{name} unvollständig: " + ", ".join(missing))
        return False
    return True
