"""Personal costs: neutral tech tree values with a member's bonuses and penalties applied.

A member's government comes from the newest of two sources: their ruler info page
(``MemberGovernment``) or their building JSON (``CostFactor.government``). Which buildings a
government makes cheaper or faster, and by how much, is a game fact: it is learned from the
building JSON of any member with that government, so a member only needs to paste the ruler
info to get their own costs.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from datetime import datetime

from .models import CostFactor, Government, MemberGovernment

DURATION_PART = re.compile(r"(\d+(?:[.,]\d+)?)\s*(tage|tag|stunden|stunde|std|minuten|minute|min)\b", re.IGNORECASE)
UNIT_HOURS = {"tag": 24, "tage": 24, "std": 1, "stunde": 1, "stunden": 1}


@dataclass
class MemberGovernmentInfo:
    key: str
    name: str
    observed_at: datetime
    source: str  # "Herrscherinfo" or "Gebäude-JSON"


def government_name(key: str) -> str:
    if not key:
        return "unbekannt"
    government = Government.objects.filter(key=key).first()
    return government.name if government else key.replace("_", " ").capitalize()


def duration_hours(text: str) -> float | None:
    """'3 Std.' -> 3, '5 Std. 24 Min.' -> 5.4, '5 Minuten' -> 0.083, '3.6 Std.' -> 3.6"""
    parts = DURATION_PART.findall(text or "")
    if not parts:
        return None
    return sum(float(value.replace(",", ".")) * UNIT_HOURS.get(unit.lower(), 1 / 60) for value, unit in parts)


def apply_factor(amount: int, factor: float) -> int:
    """The game rounds half up (1.250 Stahl × 0.85 = 1.063)."""
    return int(math.floor(amount * factor + 0.5))


def member_government(user) -> MemberGovernmentInfo | None:
    """The member's current government: the newer of ruler info and building JSON."""
    if user is None or not user.is_authenticated:
        return None
    candidates = []
    mark = MemberGovernment.objects.filter(user=user).select_related("government").first()
    if mark is not None:
        candidates.append(
            MemberGovernmentInfo(mark.government.key, mark.government.name, mark.observed_at, "Herrscherinfo")
        )
    row = CostFactor.objects.filter(user=user).exclude(government="").order_by("-observed_at").first()
    if row is not None:
        candidates.append(MemberGovernmentInfo(row.government, "", row.observed_at, "Gebäude-JSON"))
    if not candidates:
        return None
    info = max(candidates, key=lambda c: c.observed_at)
    info.name = info.name or government_name(info.key)
    return info


def government_factors(key: str, item_ids=None) -> dict[int, CostFactor]:
    """Non-neutral factors of a government by item id, from the newest building JSON of any member."""
    rows = CostFactor.objects.filter(government=key).select_related("item")
    if item_ids is not None:
        rows = rows.filter(item_id__in=item_ids)
    newest: dict[int, CostFactor] = {}
    for row in rows.order_by("observed_at"):
        newest[row.item_id] = row
    return {item_id: row for item_id, row in newest.items() if not row.is_neutral}


def factors_for(user, item_ids=None) -> dict[int, CostFactor]:
    """The member's non-neutral factors by item id, for their current government."""
    info = member_government(user)
    return government_factors(info.key, item_ids) if info else {}


def government_known(key: str) -> bool:
    """Whether a building JSON of a member with this government is stored (factors learned)."""
    return CostFactor.objects.filter(government=key).exists()
