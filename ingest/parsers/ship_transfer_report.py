"""Ship transfer report ("Nachrichten" → "Flottenberichte" → "Schiffsübergabebericht").

Layout (as of 2026-12-20)::

    Schiffsübergabebericht: 3-94-3
    Flottenkommando · 20.12.2026, 17:07:21
    Schiffe erfolgreich übergeben
    Mission
    Ausgehend
    Absender
    SpielerB
    Empfänger
    SpielerA
    Startkoordinaten
    3-42-3
    Zielkoordinaten
    3-94-3
    Entladung am Zielplaneten
    Rohstoff	Übergeben	Verfallen
    Bevölkerung	85	0
    Schiffe und Besatzung
    Schiffe: 1 · Besatzung: 50
    Schiffstyp	Anzahl	Besatzung
    KIS-01 (Systemkolonieschiff)	1	50

The record has the kind of a transport report plus a ``ships`` list, so both are stored and
matched the same way. The report does not tell a lasting hand-over from a loan.

A failed hand-over (as of 2026-12-22) names no receiver and has a reason instead::

    Schiffsübergabe nicht möglich – Rückflug
    Die Übergabe an einen fremden Planeten ist nicht erlaubt.

It gives a record with ``failed`` and ``failure_reason``; the handler books nothing for it.
"""

from __future__ import annotations

import re

from .base import ParsedRecord, Parser, ParseResult, register
from .transport_report import FIELDS as FIELDS_AFTER_STATUS
from .transport_report import check_report, read_cargo, read_report
from .util import clean_lines, parse_int

TITLE_RE = re.compile(r"^Schiffsübergabebericht:\s*(.+)$")
CARGO_HEADING = "Entladung am Zielplaneten"
SHIPS_HEADING = "Schiffe und Besatzung"
SUMMARY_RE = re.compile(r"^Schiffe:\s*(?P<ships>[\d.]+)\s*·\s*Besatzung:\s*(?P<crew>[\d.]+)$")
SHIP_RE = re.compile(r"^(?P<name>.+?)\s+(?P<count>[\d.]+)\s+(?P<crew>[\d.]+)$")
# Status line of a hand-over that did not happen ("Schiffsübergabe nicht möglich – Rückflug"). "Rückflug"
# alone is no sign: transporters may also fly back after a hand-over that worked.
FAILED_RE = re.compile(r"nicht möglich|fehlgeschlagen|gescheitert", re.IGNORECASE)


@register
class ShipTransferReportParser(Parser):
    key = "ship_transfer_report"
    label = "Schiffsübergabebericht"
    version = 2  # 2: failed hand-overs

    def recognize(self, text: str) -> float:
        if re.search(r"^\s*Schiffsübergabebericht:", text, re.MULTILINE) and SHIPS_HEADING in text:
            return 0.9
        return 0.0

    def parse(self, text: str) -> ParseResult:
        result = ParseResult()
        lines = clean_lines(text)
        # Without unloaded resources the cargo block may be missing: then the ships come first.
        heading = CARGO_HEADING if CARGO_HEADING in lines else SHIPS_HEADING
        report = read_report(lines, TITLE_RE, heading)
        if report is None:
            return result
        data, warnings, rest = report
        if heading == CARGO_HEADING:
            data["cargo"] = read_cargo(rest[2:])  # skip the heading and the table header
        data["ships"], expected = read_ships(rest)
        if FAILED_RE.search(data["status"]):
            return _failed(data, lines, result)
        if not check_report(data, warnings, result, "Schiffsübergabebericht"):
            return result
        if not data["ships"]:
            warnings.append("Keine Schiffe gefunden.")
        elif expected is not None and expected != sum(ship["count"] for ship in data["ships"]):
            warnings.append(f"Laut Bericht {expected} Schiffe, gefunden {sum(s['count'] for s in data['ships'])}.")
        label = f"Schiffsübergabe {data['sender']} → {data['receiver']} ({data['sent_at']:%d.%m. %H:%M})"
        result.records.append(ParsedRecord(kind="transport", label=label, data=data, warnings=warnings))
        return result


def _failed(data: dict, lines: list[str], result: ParseResult) -> ParseResult:
    """A hand-over that did not happen: kept with its reason, nothing to book."""
    status_index = lines.index(data["status"]) if data["status"] in lines else -1
    reason = lines[status_index + 1] if 0 <= status_index < len(lines) - 1 else ""
    data.update(failed=True, failure_reason="" if reason in FIELDS_AFTER_STATUS else reason[:200])
    data.setdefault("receiver", "")
    if not data.get("sender") or data["sent_at"] is None:
        result.warnings.append("Schiffsübergabebericht unvollständig: Absender oder Zeit fehlt")
        return result
    label = f"Schiffsübergabe {data['sender']} gescheitert ({data['sent_at']:%d.%m. %H:%M})"
    result.records.append(ParsedRecord(kind="transport", label=label, data=data))
    return result


def read_ships(lines: list[str]) -> tuple[list[dict], int | None]:
    """Ship rows after "Schiffe und Besatzung" and the number of ships the summary line names."""
    if SHIPS_HEADING not in lines:
        return [], None
    index = lines.index(SHIPS_HEADING) + 1
    expected = None
    if index < len(lines) and (summary := SUMMARY_RE.match(lines[index])):
        expected = parse_int(summary.group("ships"))
        index += 1
    if index < len(lines) and lines[index].startswith("Schiffstyp"):
        index += 1
    ships = []
    for line in lines[index:]:
        match = SHIP_RE.match(line)
        if not match:
            break
        ships.append(
            {
                "name": match.group("name")[:150],
                "count": parse_int(match.group("count")) or 0,
                "crew": parse_int(match.group("crew")) or 0,
            }
        )
    return ships, expected
