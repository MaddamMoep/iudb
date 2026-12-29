"""Connects parser results to the domain apps.

A parser returns ``ParsedRecord`` objects with a ``kind``. The domain apps (scans,
techtree) register a handler for their ``kind`` that stores the record. This way
``ingest`` knows no domain models and new modules plug in easily.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass


@dataclass
class Outcome:
    status: str  # created / updated / unchanged / duplicate / skipped / error
    message: str = ""
    url: str = ""


STATUS_LABELS = {
    "created": "neu",
    "updated": "aktualisiert",
    "unchanged": "unverändert",
    "duplicate": "schon vorhanden",
    "skipped": "übersprungen",
    "error": "Fehler",
}

_HANDLERS: dict[str, Callable] = {}
_REFRESH_CHECKS: dict[str, Callable] = {}
_UNCHANGED_CHECKS: dict[str, Callable] = {}
_PLAYER_CHECKS: list[Callable] = []


def handles(kind: str):
    def decorator(func):
        _HANDLERS[kind] = func
        return func

    return decorator


def get_handler(kind: str):
    return _HANDLERS.get(kind)


def refreshes(kind: str):
    """Register a check ``(record) -> bool``: is the stored observation old enough that an
    unchanged text seen again should count as a new one? Only asked for passive capture."""

    def decorator(func):
        _REFRESH_CHECKS[kind] = func
        return func

    return decorator


def needs_refresh(record) -> bool:
    check = _REFRESH_CHECKS.get(record.kind)
    return check is not None and check(record)


def player_check(func):
    """Register a check ``(user, game_id) -> str``: the name of the player with this game id if it
    is certainly not the member's own account in the game, else "". Unknown ids give ""."""
    _PLAYER_CHECKS.append(func)
    return func


def other_player(user, game_id: int) -> str:
    return next((name for check in _PLAYER_CHECKS if (name := check(user, game_id))), "")


def unchanged_check(kind: str):
    """Register a check ``(records, paste, confirm) -> list[Outcome | None]`` for texts with many
    records of a kind: an outcome for each record that already matches the database, None for the
    others, which then go through the handler. It must give the same result as the handler. With
    ``confirm`` it also stores that the matching ones were seen again."""

    def decorator(func):
        _UNCHANGED_CHECKS[kind] = func
        return func

    return decorator


def get_unchanged_check(kind: str):
    return _UNCHANGED_CHECKS.get(kind)
