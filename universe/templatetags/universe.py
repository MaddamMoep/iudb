from django import template
from django.utils.html import format_html

from core.templatetags.iudb import de_number

register = template.Library()

DIP_LABELS = {"own": "eigene", "ally": "Bündnis", "nap": "NAP", "war": "Krieg", "": ""}


@register.filter
def dip_label(status):
    """Short German label for a diplomacy key."""
    return DIP_LABELS.get(status or "", "")


@register.filter
def rank_change(change):
    """Places gained (▲ 2) or lost (▼ 1) since the previous ranking; nothing when unchanged or unknown."""
    if not change:
        return ""
    if change > 0:
        return format_html('<small class="rank-up" title="{} Plätze aufgestiegen">▲{}</small>', change, change)
    return format_html('<small class="rank-down" title="{} Plätze abgestiegen">▼{}</small>', -change, -change)


@register.filter
def gain(points):
    """Points gained or lost: +1.234, −5, 0; a dash when unknown."""
    if not points:
        return de_number(points)
    return ("+" if points > 0 else "−") + de_number(abs(points))


@register.filter
def silence(duration):
    """A time without a gain in points: "36 h", from two days on "4 Tage"."""
    if duration is None:
        return ""
    return f"{duration.days} Tage" if duration.days >= 2 else f"{int(duration.total_seconds() // 3600)} h"


@register.filter
def nebula_effects(color):
    """What a nebula of this colour does ("" if unknown), for tooltips."""
    from universe.models import NEBULA_EFFECTS

    return NEBULA_EFFECTS.get(color, "")
