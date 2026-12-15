"""Alliance treasury ("Allianzen" → "Allianzkasse").

Layout (as of 2026-12-14)::

    Aktueller Kassenstand
    18.000,00001 Credits
    ...
    Allianzsteuer
    Aktualisieren
    Steuermodell
    Einkommenssteuer
    Steuersatz
    1 %
    Intervall
    Wöchentlich
    Meine Steuerabrechnung
    Steuermodell
    ...
    Beginn der Steuerperiode
    07.12.26, 20:35
    Nächste Abrechnung
    14.12.26, 20:35
    Bisher erfasstes Einkommen
    14.816,925385 Credits
    Meine Steuerhistorie
    14.12.26, 20:35
    Einkommenssteuer
    Bezahlt
    147,804306 Credits
    Fällig: 147,804306 Credits
    Transaktionshistorie
    Einzahlung
    SpielerA
    11.12.26, 02:01
    +0,000001
    Stand: 18.000,00001

The tax history is empty ("Noch keine Steuerabrechnungen vorhanden.") until the first
settlement; each settlement starts with its date (as of 2026-12-15).

Amounts have up to six decimals and always use the German format, so they are read as
``Decimal`` and passed on as strings. Transactions are listed newest first; each one carries the
balance after it, which lets the parser check that the list has no gaps.
"""

from __future__ import annotations

import re
from decimal import Decimal
from itertools import pairwise

from .base import ParsedRecord, Parser, ParseResult, register
from .util import DATETIME_RE, clean_lines, parse_datetime, parse_money, parse_percent

AMOUNT_RE = re.compile(r"^[+\-−]\s*\d[\d.]*(?:,\d+)?$")
BALANCE_RE = re.compile(r"^Stand\s*:?\s*(?P<value>.+)$", re.IGNORECASE)
DUE_RE = re.compile(r"^Fällig\s*:?\s*(?P<value>.+)$", re.IGNORECASE)
CREDITS_RE = re.compile(r"^[+\-−]?\s*\d[\d.]*(?:,\d+)?\s*Credits$", re.IGNORECASE)
SKIP_LINES = {"aktualisieren", "↻ aktualisieren"}
NO_TAX_HISTORY = "noch keine steuerabrechnungen vorhanden."

ALLIANCE_TAX_LABELS = {"steuermodell": "model", "steuersatz": "rate", "intervall": "interval"}
OWN_TAX_LABELS = {
    **ALLIANCE_TAX_LABELS,
    "beginn der steuerperiode": "period_start",
    "nächste abrechnung": "next_settlement",
    "bisher erfasstes einkommen": "income",
}


def _index(lines: list[str], heading: str, start: int = 0) -> int | None:
    for index in range(start, len(lines)):
        if lines[index].lower() == heading:
            return index
    return None


def _money(text: str) -> str | None:
    value = parse_money(text)
    return None if value is None else _plain(value)


def _plain(value: Decimal) -> str:
    """Decimal as plain string without exponent or trailing zeros: '18000.00001'."""
    text = format(value, "f")
    return text.rstrip("0").rstrip(".") if "." in text else text


def _pairs(lines: list[str], labels: dict[str, str], extra: dict) -> dict:
    """Read a block of label/value line pairs. Unknown labels go into ``extra``."""
    values: dict = {}
    rest = [line for line in lines if line.lower() not in SKIP_LINES]
    for label, value in zip(rest[::2], rest[1::2], strict=False):
        key = labels.get(label.lower())
        if key is None:
            extra[label] = value
        elif key == "rate":
            values[key] = parse_percent(value)
        elif key == "income":
            values[key] = _money(value)
        elif key in ("period_start", "next_settlement"):
            moment = parse_datetime(value)
            values[key] = moment.isoformat() if moment else None
        else:
            values[key] = value
    return values


def _transactions(lines: list[str]) -> list[dict]:
    """Each transaction: kind, member (may be missing), time, signed amount, "Stand: …"."""
    transactions = []
    for index, line in enumerate(lines):
        match = BALANCE_RE.match(line)
        if not match or index < 3 or not AMOUNT_RE.match(lines[index - 1]):
            continue
        if not DATETIME_RE.fullmatch(lines[index - 2]):
            continue
        moment = parse_datetime(lines[index - 2])
        head = lines[max(index - 4, 0) : index - 2]
        # Without a member name the line before the kind is the previous "Stand:" line.
        if len(head) == 2 and not BALANCE_RE.match(head[0]):
            kind, member = head
        else:
            kind, member = head[-1], ""
        transactions.append(
            {
                "kind": kind,
                "member": member,
                "at": moment.isoformat() if moment else None,
                "amount": _money(lines[index - 1]),
                "balance": _money(match.group("value")),
            }
        )
    return transactions


def _tax_history(lines: list[str]) -> tuple[list[dict], list[str]]:
    """Settlements from "Meine Steuerhistorie", newest first as on the page.

    Each one: date, tax model, status ("Bezahlt"), amount in credits, "Fällig: … Credits".
    Lines that fit none of these go into the entry's ``extra``; lines before the first date are
    returned as unknown.
    """
    entries: list[dict] = []
    unknown: list[str] = []
    for line in lines:
        if line.lower() == NO_TAX_HISTORY:
            continue
        if DATETIME_RE.fullmatch(line):
            moment = parse_datetime(line)
            entries.append(
                {
                    "at": moment.isoformat() if moment else None,
                    "model": "",
                    "status": "",
                    "amount": None,
                    "due": None,
                    "extra": [],
                }
            )
            continue
        if not entries:
            unknown.append(line)
            continue
        entry = entries[-1]
        due = DUE_RE.match(line)
        if due:
            entry["due"] = _money(due.group("value"))
        elif CREDITS_RE.match(line) and entry["amount"] is None:
            entry["amount"] = _money(line)
        elif not entry["model"]:
            entry["model"] = line
        elif not entry["status"]:
            entry["status"] = line
        else:
            entry["extra"].append(line)
    return entries, unknown


def _check_chain(balance: str | None, transactions: list[dict]) -> list[str]:
    """Each balance must be the previous one plus the amount; the newest equals the treasury."""
    warnings = []
    if balance is not None and transactions and transactions[0]["balance"] != balance:
        warnings.append("Der Kassenstand passt nicht zur neuesten Buchung.")
    for newer, older in pairwise(transactions):
        if None in (newer["amount"], newer["balance"], older["balance"]):
            continue
        if Decimal(older["balance"]) + Decimal(newer["amount"]) != Decimal(newer["balance"]):
            warnings.append(
                f"Zwischen den Buchungen vom {older['at'][:16]} und {newer['at'][:16]} fehlt etwas "
                "oder die Stände passen nicht zusammen."
            )
            break
    return warnings


@register
class AllianceTreasuryParser(Parser):
    key = "alliance_treasury"
    label = "Allianzkasse"
    version = 2

    def recognize(self, text: str) -> float:
        if re.search(r"^\s*Aktueller Kassenstand\s*$", text, re.MULTILINE) and "Transaktionshistorie" in text:
            return 0.9
        return 0.0

    def parse(self, text: str) -> ParseResult:
        lines = clean_lines(text)
        result = ParseResult()
        start = _index(lines, "aktueller kassenstand")
        if start is None or start + 1 >= len(lines):
            return result

        warnings: list[str] = []
        extra: dict = {}
        balance = _money(lines[start + 1])
        if balance is None:
            warnings.append("Kassenstand nicht lesbar.")

        tax_at = _index(lines, "allianzsteuer", start)
        own_at = _index(lines, "meine steuerabrechnung", start)
        history_at = _index(lines, "meine steuerhistorie", start)
        transactions_at = _index(lines, "transaktionshistorie", start)

        tax = {}
        if tax_at is not None:
            tax = _pairs(lines[tax_at + 1 : own_at or history_at or transactions_at], ALLIANCE_TAX_LABELS, extra)
        own_tax = None
        if own_at is not None:
            own_tax = _pairs(lines[own_at + 1 : history_at or transactions_at], OWN_TAX_LABELS, extra)
        tax_history: list[dict] = []
        if history_at is not None:
            tax_history, unknown = _tax_history(lines[history_at + 1 : transactions_at])
            if unknown:
                extra["Steuerhistorie"] = unknown
                warnings.append("Unbekannte Zeilen in der Steuerhistorie; der Text bleibt gespeichert.")
            if any(entry["amount"] is None or entry["extra"] for entry in tax_history):
                warnings.append("Eine Steuerabrechnung ist nicht vollständig lesbar.")
        transactions = _transactions(lines[transactions_at + 1 :]) if transactions_at is not None else []
        warnings.extend(_check_chain(balance, transactions))

        result.records.append(
            ParsedRecord(
                kind="alliance_treasury",
                label=f"Allianzkasse ({len(transactions)} Buchungen)",
                data={
                    "balance": balance,
                    "tax": tax,
                    "own_tax": own_tax,
                    "tax_history": tax_history,
                    "transactions": transactions,
                    "extra": extra,
                },
                warnings=warnings,
            )
        )
        return result
