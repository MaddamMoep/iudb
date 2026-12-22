"""Ranking pages ("Rangliste", players and alliances).

The table is copied with tabs between the cells (as of 2026-12-09)::

    118 Spieler
    Rang	Spieler	Allianz	Gesamtpunkte
    🥇	Spieler001	[ALC]HP	4.456
    5	Spieler005	–	2.096

    15 Allianzen
    Rang	Allianz	Mitglieder	Gesamtpunkte	Ø Punkte
    🥇	[ALA] Allianz A	45	42.142	936

The points column header names the category ("Gesamtpunkte", buildings, research). The
alliance cell of a player carries the alliance rank right after the tag ("[ALC]HP").

The page writes the column headers in capitals by CSS. A Ctrl+A copy keeps their spelling
("Rang	Spieler"); ``innerText``, which the bookmarklet sends, has the capitals ("RANG	SPIELER",
2026-12-22). Headers are matched without regard to case and stored in the usual spelling.

The game marks the submitter's own row with a "Du" badge that is copied glued to the name
("22	SpielerMDu	[TAG]	1.695"). If exactly one name ends in "Du", the badge is removed and
the row is marked with ``is_self``. With several such names it is unclear which one is the
badge, so all names are kept as they are and a warning is added.
"""

from __future__ import annotations

import re

from .base import ParsedRecord, Parser, ParseResult, register
from .util import parse_int

MEDALS = {"🥇": 1, "🥈": 2, "🥉": 3}
PLAYER_ALLIANCE_RE = re.compile(r"^\[(?P<tag>[^\]]{1,20})\](?P<rank>[A-Za-z]{0,4})$")
ALLIANCE_RE = re.compile(r"^\[(?P<tag>[^\]]{1,20})\]\s*(?P<name>.*)$")
COUNT_RE = re.compile(r"^(\d+)\s+(Spieler|Allianzen)$")
HEADER_RE = re.compile(r"^Rang\t", re.IGNORECASE | re.MULTILINE)
SELF_MARKER = "Du"


def category_of(header: str) -> str:
    lowered = header.lower()
    if "gesamt" in lowered:
        return "total"
    if "geb" in lowered:
        return "building"
    if "forsch" in lowered:
        return "research"
    return "other"


def _header_cell(cell: str) -> str:
    """A column header in the usual spelling: "GESAMTPUNKTE" -> "Gesamtpunkte", "Ø PUNKTE" -> "Ø Punkte"."""
    cell = cell.strip()
    return cell.title() if cell.isupper() else cell


def _rank(cell: str) -> int | None:
    cell = cell.strip()
    return MEDALS.get(cell) or parse_int(cell)


@register
class HighscoreParser(Parser):
    key = "highscore"
    label = "Rangliste"
    version = 3

    def recognize(self, text: str) -> float:
        if "Rangliste" in text and HEADER_RE.search(text):
            return 0.9
        return 0.0

    def parse(self, text: str) -> ParseResult:
        result = ParseResult()
        raw = [line.replace(" ", " ").rstrip() for line in text.splitlines()]
        header_index = next((i for i, line in enumerate(raw) if HEADER_RE.match(line)), None)
        if header_index is None:
            return result
        header = [_header_cell(cell) for cell in raw[header_index].split("	")]
        if len(header) < 4:
            result.warnings.append("Unbekannte Tabellenspalten: " + ", ".join(header))
            return result
        expected = None
        for line in raw[:header_index]:
            match = COUNT_RE.match(line.strip())
            if match:
                expected = int(match.group(1))
        rows = _table_rows(raw[header_index + 1 :], len(header))
        category = category_of(header[3])  # the points column in both tables
        if header[1] == "Spieler":
            record = _player_record(header, rows, category, expected)
        elif header[1] == "Allianz":
            record = _alliance_record(header, rows, category, expected)
        else:
            record = None
            result.warnings.append("Unbekannte Tabellenspalten: " + ", ".join(header))
        if record is not None:
            result.records.append(record)
        return result


def _table_rows(lines: list[str], width: int) -> list[list[str]]:
    rows = []
    for line in lines:
        cells = [cell.strip() for cell in line.split("	")]
        if len(cells) != width:
            if rows:
                break  # end of the table
            continue
        rows.append(cells)
    return rows


def _player_record(header, rows, category, expected) -> ParsedRecord | None:
    players = []
    warnings: list[str] = []
    for cells in rows:
        tag = rank = ""
        match = PLAYER_ALLIANCE_RE.match(cells[2])
        if match:
            tag, rank = match.group("tag"), (match.group("rank") or "").lower()
        elif cells[2] not in {"–", "—", "-", ""}:
            warnings.append(f"Allianzangabe „{cells[2]}“ bei {cells[1]} nicht verstanden.")
        players.append(
            {
                "rank": _rank(cells[0]),
                "name": cells[1],
                "tag": tag,
                "alliance_rank": rank if rank in {"hp", "hc"} else "",
                "points": parse_int(cells[3]),
            }
        )
    if not players:
        return None
    _strip_self_marker(players, warnings)
    complete = expected is None or expected == len(players)
    if not complete:
        warnings.append(f"{len(players)} von {expected} Spielern gefunden; die Kopie ist wohl unvollständig.")
    return ParsedRecord(
        kind="player_ranking",
        label=f"Rangliste Spieler ({len(players)})",
        data={"category": category, "column": header[3], "players": players, "complete": complete},
        warnings=warnings,
    )


def _strip_self_marker(players: list[dict], warnings: list[str]) -> None:
    """Remove the "Du" badge from the submitter's own row (see the module docstring)."""
    marked = [p for p in players if p["name"].endswith(SELF_MARKER) and len(p["name"]) > len(SELF_MARKER)]
    if len(marked) == 1:
        marked[0]["name"] = marked[0]["name"][: -len(SELF_MARKER)]
        marked[0]["is_self"] = True
    elif len(marked) > 1:
        names = ", ".join(p["name"] for p in marked)
        warnings.append(
            f"Mehrere Namen enden auf „{SELF_MARKER}“ ({names}); die eigene Markierung wurde nicht entfernt."
        )


def _alliance_record(header, rows, category, expected) -> ParsedRecord | None:
    alliances = []
    warnings: list[str] = []
    for cells in rows:
        match = ALLIANCE_RE.match(cells[1])
        if not match:
            warnings.append(f"Allianz „{cells[1]}“ nicht verstanden.")
            continue
        values = dict(zip(header, cells, strict=False))
        alliances.append(
            {
                "rank": _rank(cells[0]),
                "tag": match.group("tag"),
                "name": match.group("name").strip(),
                "members": parse_int(values.get("Mitglieder", "")),
                "points": parse_int(cells[3]),
                "avg_points": parse_int(values.get("Ø Punkte", "")),
            }
        )
    if not alliances:
        return None
    if expected is not None and expected != len(alliances):
        warnings.append(f"{len(alliances)} von {expected} Allianzen gefunden.")
    return ParsedRecord(
        kind="alliance_ranking",
        label=f"Rangliste Allianzen ({len(alliances)})",
        data={"category": category, "column": header[3], "alliances": alliances},
        warnings=warnings,
    )
