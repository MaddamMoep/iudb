"""Helpers for reading numbers, coordinates and timestamps from copied game text."""

from __future__ import annotations

import re
from datetime import datetime
from decimal import Decimal, InvalidOperation
from zoneinfo import ZoneInfo

from django.conf import settings

COORDS_RE = re.compile(r"\[?\b(\d{1,2})\s*[:\-]\s*(\d{1,4})\s*[:\-]\s*(\d{1,2})\b\]?")
DATETIME_RE = re.compile(r"\b(\d{1,2})\.(\d{1,2})\.(\d{2,4})(?:\s*[,/]?\s*|\s+um\s+)(\d{1,2}):(\d{2})(?::(\d{2}))?")
NUMBER_RE = re.compile(r"[-+]?\d[\d.,'\u202f\u00a0 ]*")

# Lines consisting only of info icons and the like that come along when copying.
NOISE_LINES = {"i", "ⓘ", "?", "info", "(i)"}


def clean_lines(text: str) -> list[str]:
    lines = []
    for raw in text.replace("\u00a0", " ").splitlines():
        line = re.sub(r"\s+", " ", raw).strip()
        if not line or line.lower() in NOISE_LINES:
            continue
        lines.append(line)
    return lines


def parse_coords(text: str):
    match = COORDS_RE.search(text or "")
    if not match:
        return None
    return tuple(int(part) for part in match.groups())


def format_coords(galaxy, system, position) -> str:
    return f"{galaxy}:{system}:{position}"


def _number_token(text: str) -> str | None:
    match = NUMBER_RE.search(text or "")
    if not match:
        return None
    return re.sub(r"[\s'\u202f\u00a0]", "", match.group(0)).rstrip(".,")


def parse_int(text: str) -> int | None:
    """'500.000', '500,000', '1 234' -> int. Decimals are truncated."""
    token = _number_token(text)
    if not token:
        return None
    value = parse_float(token)
    return None if value is None else int(value)


def parse_float(text: str) -> float | None:
    """Understands German and English number formats.

    '0,89' / '0.89' -> 0.89; '1.234,5' -> 1234.5; '1,234.5' -> 1234.5;
    '500.000' / '500,000' -> 500000 (a single separator followed by exactly
    three digits is treated as a thousands separator).
    """
    token = _number_token(text)
    if not token:
        return None
    sign = -1 if token.startswith("-") else 1
    token = token.lstrip("+-")
    has_dot, has_comma = "." in token, "," in token
    if has_dot and has_comma:
        decimal = "." if token.rfind(".") > token.rfind(",") else ","
        thousands = "," if decimal == "." else "."
        token = token.replace(thousands, "").replace(decimal, ".")
    elif has_dot or has_comma:
        sep = "." if has_dot else ","
        parts = token.split(sep)
        if len(parts) > 2 or (len(parts[-1]) == 3 and parts[0] not in ("", "0")):
            token = token.replace(sep, "")
        else:
            token = token.replace(sep, ".")
    try:
        return sign * float(token)
    except ValueError:
        return None


def parse_decimal_small(text: str) -> float | None:
    """For small values such as gravity: a single separator is always the decimal point."""
    token = _number_token(text)
    if not token:
        return None
    if token.count(",") + token.count(".") == 1:
        token = token.replace(",", ".")
        try:
            return float(token)
        except ValueError:
            return None
    return parse_float(token)


def parse_percent(text: str) -> float | None:
    """Percentages: a single separator is always the decimal point.

    The game shows up to three decimals, so '159,355 %' is 159.355, not 159355.
    """
    return parse_decimal_small(text)


MONEY_RE = re.compile(r"([-+\u2212]?)\s*(\d[\d.]*(?:,\d+)?)")


def parse_money(text: str) -> Decimal | None:
    """Exact amounts in German format, e.g. credits: '18.000,00001' -> Decimal('18000.00001').

    The dot is always a thousands separator and the comma the decimal point, so '+0,001' is
    0.001 and '+1.000' is 1000. A minus sign may be the Unicode '−'.
    """
    match = MONEY_RE.search(text or "")
    if not match:
        return None
    sign, digits = match.groups()
    try:
        value = Decimal(digits.replace(".", "").replace(",", "."))
    except InvalidOperation:
        return None
    return -value if sign in ("-", "\u2212") else value


def parse_bool(text: str) -> bool | None:
    value = (text or "").strip().lower()
    if not value:
        return None
    if value.startswith(("ja", "yes", "vorhanden", "true", "1")):
        return True
    if value.startswith(("nein", "no", "kein", "false", "0", "-", "–")):
        return False
    return None


def parse_datetime(text: str) -> datetime | None:
    match = DATETIME_RE.search(text or "")
    if not match:
        return None
    day, month, year, hour, minute, second = match.groups()
    year = int(year)
    if year < 100:
        year += 2000
    try:
        naive = datetime(year, int(month), int(day), int(hour), int(minute), int(second or 0))
    except ValueError:
        return None
    return naive.replace(tzinfo=ZoneInfo(settings.TIME_ZONE))


def find_labeled(lines: list[str], label_pattern: str, start: int = 0):
    """Find 'Label: value' or 'Label' with the value on the next line.

    Returns (value, label line index, value line index), otherwise (None, None, None).
    """
    regex = re.compile(rf"^(?:{label_pattern})\s*:?\s*(.*)$", re.IGNORECASE)
    for index in range(start, len(lines)):
        match = regex.match(lines[index])
        if match:
            value = match.group(1).strip()
            if value:
                return value, index, index
            if index + 1 < len(lines):
                return lines[index + 1], index, index + 1
            return "", index, index
    return None, None, None
