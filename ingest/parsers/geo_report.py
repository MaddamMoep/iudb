"""Geological survey report (geo scan, "Geologischer Sondierungsbericht").

In the game: Nachrichten → Flottenberichte → "Geologischer Sondierungsbericht: 3-42-3".
Supports the format introduced on 2026-12-07 (with densities, gravity, moon and special
properties). The older format is deliberately no longer supported. A copy that starts below the
heading is recognised by its line "Koordinaten: 3-42-3".

The developer plans shareable survey reports. If they come with their own format (link or
structured text), that format gets its own parser that yields the same ``geo_scan`` records.

The parser is deliberately tolerant: it looks for known labels line by line, whether the
value is on the same line ("Eisendichte: 94%") or on the next one. Unknown "label: value"
lines go into ``extra`` so new fields are not lost.
"""

from __future__ import annotations

import re

from .base import ParsedRecord, Parser, ParseResult, register
from .util import (
    clean_lines,
    find_labeled,
    format_coords,
    parse_bool,
    parse_datetime,
    parse_decimal_small,
    parse_int,
    parse_percent,
)

HEADER_RE = re.compile(
    r"Geologische[rn]?\s+Sondierungsbericht\s*(?:von|für|:)?\s*:?\s*"
    r"\[?(\d{1,2})\s*[:\-]\s*(\d{1,4})\s*[:\-]\s*(\d{1,2})\]?",
    re.IGNORECASE,
)

# A report copied without its heading still has its coordinates ("Koordinaten: 2-9-8") and densities.
COORDS_LINE_RE = re.compile(
    r"^[ \t]*Koordinaten[ \t]*:[ \t]*\[?(\d{1,2})[ \t]*[:\-][ \t]*(\d{1,4})[ \t]*[:\-][ \t]*(\d{1,2})\]?[ \t]*$",
    re.IGNORECASE | re.MULTILINE,
)
BODY_LABELS = ("Himmelskörper", "Eisendichte", "Chemiedichte", "Planeteneigenschaften")

# End of a report, in case page navigation was copied after it.
STOP_RE = re.compile(r"^(?:←\s*)?Zur(?:ück zur)? Übersicht|^Antworten$|^Löschen$|^Weiterleiten$", re.IGNORECASE)
# Start of the page frame (logo, sidebar, planet status). When several open reports are copied
# in a row, the frame follows each report and is glued to its last line without a line break:
# "Planetarer RingiIceUniverse Pinguin-Logo".
PAGE_FRAME_RE = re.compile(r"IceUniverse\s+Pinguin-Logo|^\s*◈\s*KOMMANDOZENTRALE", re.IGNORECASE | re.MULTILINE)

# (field, label regex, converter)
FIELDS = [
    ("planet_type", r"Himmelskörper|Planetentyp", str),
    ("object_type", r"Objekttyp", str),
    ("life_conditions", r"Lebensbedingungen", parse_percent),
    ("ice_amount", r"Natürliches\s+Eisvorkommen|Eisvorkommen", parse_int),
    ("iron_density", r"Eisendichte|Eisengehalt", parse_percent),
    ("chem_density", r"Chemiedichte|Chemievorkommen", parse_percent),
    ("ice_density", r"Eisdichte", parse_percent),
    ("gravity", r"Gravitation", parse_decimal_small),
    ("has_moon", r"Mond\s+vorhanden|Mond", parse_bool),
    ("specials", r"Besonderheiten|Besondere\s+Eigenschaften", str),
]
DATE_LABELS = r"Zeitstempel|Datum|Zeitpunkt|Erstellt|Sondiert\s+am|Empfangen"
KNOWN_LABEL_RE = re.compile(
    r"^(?:" + "|".join(pattern for _, pattern, _ in FIELDS) + "|" + DATE_LABELS + r")\b",
    re.IGNORECASE,
)
IGNORED_EXTRA = {"absender", "von", "an", "betreff", "koordinaten"}
# In the game every value is preceded by an info icon that gets copied as "i ".
INFO_PREFIX_RE = re.compile(r"^(?:i|ⓘ|ℹ️?)\s+")
EXTRA_RE = re.compile(r"^([A-Za-zÄÖÜäöüß][\wÄÖÜäöüß .\-/()]{1,40}?)\s*:\s*(.+)$")


PROPERTY_FIELDS = ("iron_density", "chem_density", "ice_density", "gravity", "has_moon")
# "Goldi": property name with the info icon glued to it
TRAILING_INFO_RE = re.compile(r"(?<=[a-zäöüß])i$")
SPECIALS_NONE_RE = re.compile(r"besonderen?\s+Eigenschaft", re.IGNORECASE)
# An open tooltip gets copied too: name, info icon and description run together
# ("AsteroidengürteliEin Asteroidengürtel ermöglicht ..."), followed by a footer line.
GLUED_TOOLTIP_RE = re.compile(r"^(.+?[a-zäöüß])i(?=[A-ZÄÖÜ])")
TOOLTIP_FOOTER_RE = re.compile(r"^Aktuelle Balancingwerte\b", re.IGNORECASE)


def _parse_specials(lines: list[str], start: int) -> tuple[str, set[int]]:
    """Special properties after the last measurement, e.g.::

        Natürliche Quellei
        Wenig Rohstoffei
        Natürliche Quelle: i 15 / h

    -> "Natürliche Quelle (15 / h), Wenig Rohstoffe". A "name: value" line only counts as a
    detail if the name was listed as a property before; otherwise it goes into extra.
    """
    names: list[tuple[int, str]] = []
    details: list[tuple[int, str, str]] = []
    for index in range(start, len(lines)):
        line = lines[index]
        if SPECIALS_NONE_RE.search(line) or TOOLTIP_FOOTER_RE.match(line):
            continue
        glued = GLUED_TOOLTIP_RE.match(line)
        if glued:
            names.append((index, glued.group(1).strip()))
            continue
        match = re.match(r"^(.+?)\s*:\s*(.+)$", line)
        if match:
            details.append((index, match.group(1).strip(), INFO_PREFIX_RE.sub("", match.group(2)).strip()))
        else:
            names.append((index, TRAILING_INFO_RE.sub("", line).strip()))
    parts = {name: name for _, name in names}
    used = {index for index, _ in names}
    for index, name, value in details:
        if name in parts:
            parts[name] = f"{name} ({value})"
            used.add(index)
    return ", ".join(parts.values()), used


def _split_blocks(text: str):
    """Split the text at every report heading, or at the coordinates of reports copied without
    one. Returns (coordinates, block text)."""
    matches = list(HEADER_RE.finditer(text)) or list(COORDS_LINE_RE.finditer(text))
    for index, match in enumerate(matches):
        end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        coords = tuple(int(part) for part in match.groups())
        yield coords, text[match.end() : end]


def _parse_block(coords, block: str) -> ParsedRecord | None:
    frame = PAGE_FRAME_RE.search(block)
    if frame:
        block = block[: frame.start()]
    lines = clean_lines(block)
    for index, line in enumerate(lines):
        if STOP_RE.search(line):
            lines = lines[:index]
            break

    data: dict = {}
    used_lines: set[int] = set()
    last_property_index = None
    for field_name, pattern, convert in FIELDS:
        raw, line_index, value_index = find_labeled(lines, rf"(?:{pattern})\b")
        if raw is None:
            continue
        if value_index != line_index and KNOWN_LABEL_RE.match(raw):
            continue  # label without value; the next line is already the next field
        used_lines.update((line_index, value_index))
        value = convert(INFO_PREFIX_RE.sub("", raw))
        if value is not None and value != "":
            data[field_name] = value
        if field_name in PROPERTY_FIELDS:
            last_property_index = max(value_index, last_property_index or 0)

    if last_property_index is not None and "specials" not in data:
        specials, special_lines = _parse_specials(lines, last_property_index + 1)
        if specials:
            data["specials"] = specials
            used_lines.update(special_lines)

    # "Keine weiteren besonderen Eigenschaften." means there are none: store nothing, like the API
    if SPECIALS_NONE_RE.search(data.get("specials", "")):
        del data["specials"]
    for index, line in enumerate(lines):
        if SPECIALS_NONE_RE.search(line) or TOOLTIP_FOOTER_RE.match(line):
            used_lines.add(index)

    if not data:
        return None  # heading only, e.g. from the message list

    raw_date, date_index, date_value_index = find_labeled(lines, rf"(?:{DATE_LABELS})\b")
    reported_at = parse_datetime(raw_date) if raw_date else None
    if reported_at is None:
        reported_at = parse_datetime("\n".join(lines))
    else:
        used_lines.update((date_index, date_value_index))

    extra = {}
    for index, line in enumerate(lines):
        if index in used_lines or KNOWN_LABEL_RE.match(line):
            continue
        match = EXTRA_RE.match(line)
        if match and not parse_datetime(line) and match.group(1).strip().lower() not in IGNORED_EXTRA:
            extra[match.group(1).strip()] = match.group(2).strip()

    galaxy, system, position = coords
    record_data = {
        "galaxy": galaxy,
        "system": system,
        "position": position,
        "reported_at": reported_at.isoformat() if reported_at else None,
        "extra": extra,
        **data,
    }
    warnings = []
    if reported_at is None:
        warnings.append("Kein Berichtsdatum gefunden, verwende den Zeitpunkt des Einfügens.")
    if "life_conditions" not in data and data.get("planet_type", "").lower() not in ("eisplanet", "eis"):
        warnings.append("Lebensbedingungen fehlen.")
    return ParsedRecord(
        kind="geo_scan",
        label=f"Geoscan {format_coords(*coords)}",
        data=record_data,
        warnings=warnings,
    )


@register
class GeoReportParser(Parser):
    key = "geo_report"
    label = "Geologischer Sondierungsbericht"
    version = 7  # 7: reports copied without their heading

    def recognize(self, text: str) -> float:
        if not HEADER_RE.search(text):
            complete = all(label in text for label in BODY_LABELS)
            return 0.8 if complete and COORDS_LINE_RE.search(text) else 0.0
        hits = sum(1 for _, pattern, _ in FIELDS if re.search(pattern, text, re.IGNORECASE))
        return 0.9 if hits else 0.5

    def parse(self, text: str) -> ParseResult:
        result = ParseResult()
        seen = set()
        for coords, block in _split_blocks(text):
            record = _parse_block(coords, block)
            if record is None:
                continue
            key = (coords, record.data["reported_at"])
            if key in seen:
                continue
            seen.add(key)
            result.records.append(record)
        if not result.records:
            result.warnings.append(
                "Nur Berichtsüberschriften gefunden. Bitte den geöffneten Bericht kopieren, "
                "nicht nur die Nachrichtenliste."
            )
        return result
