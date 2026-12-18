"""Build orders of the shipyard (menu "Werft – Schiffe konstruieren").

Layout (as of 2026-12-18, one order of one ship)::

    Werft
    Schiffe konstruieren und Produktionskapazitäten verwalten
    Aktualisieren
    Aktiver Planet
    Homeworld
    Werftplätze
    1
    Credits
    19.232,68
    Bauaufträge
    1 im Bau · 0 wartend
    KIS-01 (Systemkolonieschiff)
    Homeworld · Kleine planetare Werft
    Auftrag #21
    Abbruch
    ×
    Bestellt
    1
    Fertig
    0
    Im Bau
    1
    Wartend
    0
    Schiff 1
    1 T 23:57:50
    Kleine planetare Werft
    Die Produktion läuft automatisch weiter, auch wenn du nicht angemeldet bist.
    Schiffbau
    ...

Without orders the block reads "Keine offenen Schiffbauaufträge.". Times are relative to the
moment of copying (the page has no clock time); the handler counts from the paste time. Only
orders of one ship on a member with one planet are known so far: how waiting ships and several
planets look is a guess, unknown lines are ignored.

The page with an opened ship (``ship_info``) contains the same block; that parser adds the
record from ``orders_record``.
"""

from __future__ import annotations

import re

from .base import ParsedRecord, Parser, ParseResult, register
from .util import clean_lines, parse_int

PAGE_MARK = "Schiffe konstruieren und Produktionskapazitäten verwalten"
START_RE = re.compile(r"^Bauaufträge$", re.IGNORECASE)
END_RE = re.compile(r"^(?:Die Produktion läuft\b|Schiffbau$|Schiff bauen$)", re.IGNORECASE)
SUMMARY_RE = re.compile(r"^(?P<running>\d+)\s+im Bau\s*·\s*(?P<waiting>\d+)\s+wartend$", re.IGNORECASE)
ORDER_RE = re.compile(r"^Auftrag\s*#\s*(?P<number>\d+)$", re.IGNORECASE)
SHIP_RE = re.compile(r"^Schiff\s+(?P<index>\d+)$", re.IGNORECASE)
# "1 T 23:57:50", "23:57:50"
TIME_RE = re.compile(r"^(?:(?P<days>\d+)\s*(?:T|Tage?|d)\.?\s*)?(?P<h>\d+):(?P<m>\d{2}):(?P<s>\d{2})$", re.IGNORECASE)
EMPTY_RE = re.compile(r"^Keine offenen Schiffbauaufträge", re.IGNORECASE)
COUNT_LABELS = {"bestellt": "ordered", "fertig": "done", "im bau": "in_progress", "wartend": "waiting"}


def remaining_seconds(text: str) -> int | None:
    """'1 T 23:57:50' -> 172670."""
    match = TIME_RE.match(text.strip())
    if not match:
        return None
    days = int(match.group("days") or 0)
    return ((days * 24 + int(match.group("h"))) * 60 + int(match.group("m"))) * 60 + int(match.group("s"))


def _block(lines: list[str]) -> list[str] | None:
    start = next((i for i, line in enumerate(lines) if START_RE.match(line)), None)
    if start is None:
        return None
    block = []
    for line in lines[start + 1 :]:
        if END_RE.match(line):
            break
        block.append(line)
    return block


def _active_planet(lines: list[str]) -> str:
    """The planet in the shipyard head ("Aktiver Planet"), not the sidebar's "AKTIVER PLANET"."""
    for index, line in enumerate(lines[:-1]):
        if line == "Aktiver Planet" and lines[index + 1] != "Werftplätze":
            return lines[index + 1]
    return ""


def _order(number: int, ship: str, place: str, lines: list[str], warnings: list[str]) -> dict:
    planet, _, shipyard = place.partition("·")
    order = {
        "number": number,
        "ship": ship,
        "planet": planet.strip(),
        "shipyard": shipyard.strip(),
        "ships": [],
    }
    index = 0
    while index < len(lines):
        line = lines[index]
        following = lines[index + 1] if index + 1 < len(lines) else ""
        key = COUNT_LABELS.get(line.lower())
        ship_match = SHIP_RE.match(line)
        if key and re.fullmatch(r"\d[\d.]*", following):
            order[key] = parse_int(following)
            index += 2
            continue
        if ship_match:
            seconds = remaining_seconds(following)
            entry = {"index": int(ship_match.group("index")), "remaining_seconds": seconds}
            if seconds is None and following:
                entry["status"] = following
            order["ships"].append(entry)
            index += 2
            continue
        index += 1
    for key in COUNT_LABELS.values():
        order.setdefault(key, None)
    if order["ordered"] is None:
        warnings.append(f"Auftrag #{number}: Stückzahl nicht gefunden.")
    return order


def parse_orders(text: str) -> ParsedRecord | None:
    """The build orders of a shipyard page, or None when the page has no "Bauaufträge" block."""
    lines = clean_lines(text)
    block = _block(lines)
    if block is None:
        return None
    warnings: list[str] = []
    summary = next((SUMMARY_RE.match(line) for line in block if SUMMARY_RE.match(line)), None)
    starts = [i for i, line in enumerate(block) if ORDER_RE.match(line)]
    orders = []
    for position, start in enumerate(starts):
        if start < 2:
            warnings.append(f"„{block[start]}“ ohne Schiffsnamen übersprungen.")
            continue
        end = starts[position + 1] - 2 if position + 1 < len(starts) else len(block)
        number = int(ORDER_RE.match(block[start]).group("number"))
        orders.append(_order(number, block[start - 2], block[start - 1], block[start + 1 : end], warnings))

    running = int(summary.group("running")) if summary else None
    waiting = int(summary.group("waiting")) if summary else None
    if not orders and not any(EMPTY_RE.match(line) for line in block) and (running or waiting):
        warnings.append("Bauaufträge angekündigt, aber keiner erkannt.")
    data = {
        "active_planet": _active_planet(lines),
        "running": running,
        "waiting": waiting,
        "orders": orders,
    }
    label = f"Bauaufträge Werft ({len(orders)})"
    return ParsedRecord(kind="ship_orders", label=label, data=data, warnings=warnings)


@register
class ShipyardParser(Parser):
    """The shipyard without an opened ship; with one, ``ship_info`` wins and adds the orders."""

    key = "shipyard"
    label = "Werft (Bauaufträge)"
    version = 1

    def recognize(self, text: str) -> float:
        if PAGE_MARK not in text:
            return 0.0
        return 0.8 if re.search(r"^\s*Bauaufträge\s*$", text, re.MULTILINE) else 0.3

    def parse(self, text: str) -> ParseResult:
        result = ParseResult()
        record = parse_orders(text)
        if record is None:
            result.warnings.append("Keine Bauaufträge gefunden. Bitte die ganze Werftseite kopieren.")
        else:
            result.records.append(record)
        return result
