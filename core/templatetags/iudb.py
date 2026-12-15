from decimal import Decimal, InvalidOperation

from django import template
from django.utils import timezone

from core.models import SiteSettings
from ingest.parsers.base import get_parser

register = template.Library()


@register.filter
def age_class(dt):
    """CSS class by report age: fresh / medium / old (as in the old iwdb)."""
    if not dt:
        return "age-unknown"
    settings_obj = SiteSettings.load()
    days = (timezone.now() - dt).total_seconds() / 86400
    if days <= settings_obj.scan_fresh_days:
        return "age-fresh"
    if days >= settings_obj.scan_old_days:
        return "age-old"
    return "age-medium"


@register.filter
def de_number(value, decimals=0):
    """Number in German format: 1.234.567 or 0,89."""
    if value is None or value == "":
        return "–"
    try:
        decimals = int(decimals)
        text = f"{float(value):,.{decimals}f}"
    except (TypeError, ValueError):
        return value
    return text.replace(",", "\u2009").replace(".", ",").replace("\u2009", ".")


@register.filter
def de_amount(value, max_decimals=6):
    """Exact amount in German format with only the decimals it needs: 18.000,00001 or 1.000."""
    if value is None or value == "":
        return "–"
    try:
        number = Decimal(str(value)).quantize(Decimal(1).scaleb(-int(max_decimals)))
    except (InvalidOperation, TypeError, ValueError):
        return value
    text = f"{number:,f}"
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text.replace(",", "\u2009").replace(".", ",").replace("\u2009", ".")


@register.filter
def hours_text(hours):
    """Duration in hours as German text: "3 Tage 4 Std.", "5 Std. 20 Min.", "45 Min."."""
    if hours is None:
        return "–"
    minutes = max(round(float(hours) * 60), 1)
    days, rest = divmod(minutes, 24 * 60)
    hrs, mins = divmod(rest, 60)
    if days:
        return f"{days} {'Tag' if days == 1 else 'Tage'}" + (f" {hrs} Std." if hrs else "")
    if hrs:
        return f"{hrs} Std." + (f" {mins} Min." if mins else "")
    return f"{mins} Min."


@register.simple_tag(takes_context=True)
def query_with(context, **kwargs):
    """Keep the current GET parameters and replace some of them (for sort links)."""
    params = context["request"].GET.copy()
    for key, value in kwargs.items():
        if value is None or value == "":
            params.pop(key, None)
        else:
            params[key] = value
    return params.urlencode()


KIND_ICONS = {"research": "🔬", "building": "🏗️", "ship": "🚀", "defense": "🛡️", "other": "◆"}


@register.filter
def kind_icon(kind):
    """Symbol for a tech item kind."""
    return KIND_ICONS.get(kind, "◆")


API_SUFFIX = " (JSON aus der Spiel-API, inoffiziell)"


@register.filter
def parser_label(key):
    """German name of the parser behind a paste, shortened for lists ("Forschung · API")."""
    parser = get_parser(key) if key else None
    if parser is None:
        return key or "nicht erkannt"
    return parser.label.replace(API_SUFFIX, " · API")


@register.filter
def specials_text(specials):
    """Special properties of a geo scan; the game's "nothing special" sentence becomes empty."""
    text = (specials or "").strip()
    return "" if text.casefold().startswith("keine weiteren besonderen") else text
