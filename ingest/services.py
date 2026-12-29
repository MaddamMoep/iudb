from __future__ import annotations

import logging
from dataclasses import dataclass, field

from django.db import transaction
from django.utils import timezone

from .handlers import STATUS_LABELS, Outcome, get_handler, get_unchanged_check, needs_refresh
from .models import Paste, normalize_text, text_hash
from .parsers.base import detect, get_parser
from .parsers.planet_status import status_record

log = logging.getLogger(__name__)


# Outcomes that mean a handler wrote something.
CHANGED = {"created", "updated"}
# More unchanged records than this are stored as one line with their number.
UNCHANGED_LINES = 10


@dataclass
class SubmitResult:
    paste: Paste
    already_known: bool = False
    counts: dict[str, int] = field(default_factory=dict)
    source: str = ""  # e.g. the uploaded file name, for the result page
    changed: bool = False  # a known text that, processed again, restored or updated records


def submit(text: str, user, source: str = "", live: bool = False, entered_by=None) -> SubmitResult:
    """Store and parse a new text. An identical text is not stored twice.

    A known text is processed again instead: handlers are idempotent, so this only restores
    what is missing, e.g. scans deleted since, or records whose handler did not exist yet.

    ``live=True`` is for the userscript, which sends what the game shows right now, the same
    response on every visit of a page. A known text is then not processed again, but stored as a
    new observation if a refresh check asks for it (``handlers.refreshes``). A paste by hand may
    be an old copy, so it never counts as a new observation.

    ``entered_by`` is the admin who pastes it for ``user``."""
    normalized = normalize_text(text)
    existing = Paste.objects.filter(sha256=text_hash(normalized)).order_by("pk").first()
    if existing is not None and not (live and _refresh_due(existing)):
        if not live:
            process(existing)
        changed = any(entry.get("status") in CHANGED for entry in existing.result or [])
        return SubmitResult(
            paste=existing, already_known=True, counts=_count(existing.result), source=source, changed=changed
        )
    paste = Paste.objects.create(raw_text=normalized, submitted_by=user, entered_by=entered_by)
    process(paste)
    return SubmitResult(paste=paste, counts=_count(paste.result), source=source)


def _refresh_due(paste: Paste) -> bool:
    """Whether the known text, seen again now, should be stored as a new observation."""
    parser = get_parser(paste.parser_key) if paste.parser_key else None
    if parser is None:
        return False
    try:
        return any(needs_refresh(record) for record in parser.parse(paste.raw_text).records)
    except Exception:  # a text the parser fails on brings no new data
        log.exception("Prüfung auf Aktualisierung fehlgeschlagen für Paste %s", paste.pk)
        return False


def process(paste: Paste, parser_key: str | None = None) -> Paste:
    """Parse a text (again). Also used by ``reparse`` after parser changes."""
    parser = get_parser(parser_key) if parser_key else detect(paste.raw_text)
    paste.processed_at = timezone.now()
    if parser is None:
        paste.parser_key, paste.parser_version = "", 0
        paste.status = Paste.Status.UNRECOGNIZED
        paste.message = "Text nicht erkannt. Ein Admin kann ihn später erneut auswerten."
        paste.record_count, paste.result = 0, []
        paste.save()
        return paste

    paste.parser_key, paste.parser_version = parser.key, parser.version
    try:
        parsed = parser.parse(paste.raw_text)
    except Exception as exc:  # parser error: the text is kept
        log.exception("Parser %s fehlgeschlagen für Paste %s", parser.key, paste.pk)
        paste.status, paste.message = Paste.Status.ERROR, f"Parserfehler: {exc}"[:500]
        paste.record_count, paste.result = 0, []
        paste.save()
        return paste

    records = list(parsed.records)
    main_count = len(records)
    if parser.key != "planet_status":
        # The sidebar of almost every page shows the active planet's resources and production.
        sidebar = status_record(paste.raw_text)
        if sidebar is not None:
            records.append(sidebar)

    results = []
    errors = 0
    for record, outcome in zip(records, _store(records, paste), strict=True):
        if outcome.status == "error":
            errors += 1
        results.append(
            {
                "label": record.label,
                "status": outcome.status,
                "status_label": STATUS_LABELS.get(outcome.status, outcome.status),
                "message": outcome.message,
                "warnings": record.warnings,
                "url": outcome.url,
            }
        )

    paste.result = summarize(results)
    paste.record_count = len(results)
    if not main_count:
        paste.status = Paste.Status.PARTIAL
        paste.message = " ".join(parsed.warnings) or "Erkannt, aber keine Datensätze gefunden."
    elif errors:
        paste.status = Paste.Status.PARTIAL if errors < len(results) else Paste.Status.ERROR
        paste.message = f"{errors} von {len(results)} Datensätzen fehlerhaft."
    else:
        paste.status = Paste.Status.OK
        paste.message = " ".join(parsed.warnings)[:500]
    paste.save()
    return paste


def _store(records: list, paste: Paste) -> list[Outcome]:
    """Hand the records to their handlers; one outcome per record.

    Records that already match the database are found all at once, for kinds with an unchanged
    check. Processing the others may change what the matching ones refer to, so those are
    checked again afterwards."""
    outcomes = _unchanged(records, paste, confirm=False)
    matching = [index for index, outcome in enumerate(outcomes) if outcome is not None]
    for index, record in enumerate(records):
        if outcomes[index] is None:
            outcomes[index] = _handle(record, paste)
    confirmed = _unchanged([records[index] for index in matching], paste, confirm=True)
    for index, outcome in zip(matching, confirmed, strict=True):
        outcomes[index] = outcome or _handle(records[index], paste)
    return outcomes


def _unchanged(records: list, paste: Paste, confirm: bool) -> list[Outcome | None]:
    outcomes: list[Outcome | None] = [None] * len(records)
    for kind in dict.fromkeys(record.kind for record in records):
        check = get_unchanged_check(kind)
        if check is None:
            continue
        indexes = [index for index, record in enumerate(records) if record.kind == kind]
        try:
            found = check([records[index] for index in indexes], paste, confirm)
        except Exception:  # only a shortcut: the handler decides
            log.exception("Vorabvergleich %s fehlgeschlagen", kind)
            continue
        for index, outcome in zip(indexes, found, strict=True):
            outcomes[index] = outcome
    return outcomes


def _handle(record, paste: Paste) -> Outcome:
    handler = get_handler(record.kind)
    if handler is None:
        return Outcome("skipped", f"Kein Handler für {record.kind}")
    try:
        with transaction.atomic():
            return handler(record, paste)
    except Exception as exc:
        log.exception("Handler %s fehlgeschlagen", record.kind)
        return Outcome("error", str(exc)[:200])


def summarize(results: list[dict]) -> list[dict]:
    """The result to store: many unchanged records become one last line with their ``count``.

    The game's research and building lists have hundreds of them in every text; one line each
    took more space than the texts. Everything with a message or a warning keeps its own line."""
    plain = [e for e in results if e["status"] == "unchanged" and not e["message"] and not e["warnings"]]
    if len(plain) <= UNCHANGED_LINES:
        return results
    line = {**plain[0], "label": f"{len(plain)} Einträge ohne Änderung", "url": "", "count": len(plain)}
    dropped = {id(entry) for entry in plain}
    return [entry for entry in results if id(entry) not in dropped] + [line]


def _count(result: list) -> dict[str, int]:
    counts: dict[str, int] = {}
    for entry in result or []:
        label = entry.get("status_label", entry.get("status"))
        counts[label] = counts.get(label, 0) + entry.get("count", 1)
    return counts
