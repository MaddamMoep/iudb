from datetime import timedelta
from urllib.parse import urlencode

from django import forms
from django.db.models import F, Q
from django.utils import timezone

from core.models import SiteSettings
from core.templatetags.iudb import de_amount
from universe.models import Reservation
from universe.visibility import visible

from .models import Planet, ScanClaim
from .properties import PropertyIndex
from .rating import ICE_PREFIX, score_expression

SORTS = {
    "coords": ["galaxy", "system", "position"],
    "life": [F("latest_geoscan__life_conditions").desc(nulls_last=True)],
    "score": [F("score").desc(nulls_last=True)],
    "iron": [F("latest_geoscan__iron_density").desc(nulls_last=True)],
    "chem": [F("latest_geoscan__chem_density").desc(nulls_last=True)],
    "icedens": [F("latest_geoscan__ice_density").desc(nulls_last=True)],
    "gravity": [F("latest_geoscan__gravity").asc(nulls_last=True)],
    "age": [F("latest_geoscan__reported_at").desc()],
}


# Minimum filters on the latest scan: form field -> GeoScan field.
MINIMUMS = {
    "min_iron": "iron_density",
    "min_chem": "chem_density",
    "min_icedens": "ice_density",
}

# Filters shown in a row under the column headings of the scan table, in column order; an empty
# list leaves a column without filter. The other fields stay in the filter panel above the table.
COLUMN_FILTERS = [
    [],
    ["planet_type"],
    ["min_life"],
    ["rating"],
    ["min_score"],
    ["min_iron"],
    ["min_chem"],
    ["min_icedens"],
    ["grav_from", "grav_to"],
    ["moon"],
    ["special"],
    ["occupancy"],
    ["max_age"],
]
PLACEHOLDERS = {
    "min_life": "ab %",
    "min_score": "ab",
    "min_iron": "ab %",
    "min_chem": "ab %",
    "min_icedens": "ab %",
    "grav_from": "von",
    "grav_to": "bis",
    "special": "enthält",
    "max_age": "Tage",
}


VISIBLE_CHOICES = [("", "egal"), ("me", "für mich sichtbar"), ("alliance", "für die Allianz sichtbar")]

# Fields with tick lists: several values each, shown as fold-out lists in the filter panel.
PROPERTY_FILTERS = ("must", "without")


class ScanFilterForm(forms.Form):
    galaxy = forms.IntegerField(label="Galaxie", required=False, min_value=0)
    system_from = forms.IntegerField(label="System von", required=False, min_value=0)
    system_to = forms.IntegerField(label="bis", required=False, min_value=0)
    planet_type = forms.ChoiceField(label="Planetentyp", required=False)
    min_life = forms.IntegerField(label="Lebensbed. ab %", required=False, min_value=0)
    rating = forms.ChoiceField(
        label="Bewertung",
        required=False,
        choices=[
            ("", "alle"),
            ("outstanding", "herausragend"),
            ("very-good", "sehr gut+"),
            ("medium", "mittel+"),
            ("weak", "schwach"),
            ("ice", "Eisquelle"),
        ],
    )
    min_score = forms.IntegerField(label="Punkte ab", required=False)
    min_iron = forms.IntegerField(label="Eisendichte ab %", required=False, min_value=0)
    min_chem = forms.IntegerField(label="Chemiedichte ab %", required=False, min_value=0)
    min_icedens = forms.IntegerField(label="Eisdichte ab %", required=False, min_value=0)
    grav_from = forms.DecimalField(label="Gravitation von", required=False, min_value=0, decimal_places=2)
    grav_to = forms.DecimalField(label="Gravitation bis", required=False, min_value=0, decimal_places=2)
    special = forms.CharField(label="Besonderheit", required=False, max_length=50)
    must = forms.MultipleChoiceField(
        label="Muss",
        required=False,
        widget=forms.CheckboxSelectMultiple,
        help_text="Nur Planeten, die alle angehakten Besonderheiten haben.",
    )
    without = forms.MultipleChoiceField(
        label="Ohne",
        required=False,
        widget=forms.CheckboxSelectMultiple,
        help_text="Planeten mit einer der angehakten Besonderheiten ausblenden.",
    )
    moon = forms.ChoiceField(label="Mond", required=False, choices=[("", "egal"), ("1", "ja"), ("0", "nein")])
    max_age = forms.IntegerField(label="Max. Alter (Tage)", required=False, min_value=1)
    occupancy = forms.ChoiceField(
        label="Besiedlung",
        required=False,
        choices=[
            ("", "egal"),
            ("free", "nicht besiedelt"),
            ("unreserved", "frei, nicht reserviert"),
            ("taken", "besiedelt"),
        ],
    )
    visible = forms.ChoiceField(label="Sichtweite", required=False, choices=VISIBLE_CHOICES)
    fits_me = forms.BooleanField(label="für mich besiedelbar", required=False)
    sort = forms.ChoiceField(
        required=False,
        choices=[(key, key) for key in SORTS],
        widget=forms.HiddenInput,
    )

    def __init__(self, data=None, *args, user=None, **kwargs):
        if data is not None and data.get("sort") and data.get("sort") not in SORTS:
            # links and saved presets may still sort by a column that is gone ("ice")
            data = data.copy()
            data.pop("sort")
        super().__init__(data, *args, **kwargs)
        self.user = user
        if user is None or not user.is_authenticated:
            self.fields["fits_me"].disabled = True
        else:
            low, high = user.gravity_range
            self.fields["fits_me"].widget.attrs["title"] = (
                f"Gravitation {de_amount(low, 2)} g bis {de_amount(high, 2)} g (Profil)"
            )
        types = (
            Planet.objects.exclude(planet_type="")
            .order_by("planet_type")
            .values_list("planet_type", flat=True)
            .distinct()
        )
        self.fields["planet_type"].choices = [("", "alle")] + [(t, t) for t in types]
        self.properties = PropertyIndex()
        for name in PROPERTY_FILTERS:
            # a link or a saved filter may name a property that no scan has any more
            chosen = self[name].value() or []
            known = self.properties.names()
            self.fields[name].choices = [(n, n) for n in [*known, *(c for c in chosen if c not in known)]]
        for name in (name for names in COLUMN_FILTERS for name in names):
            attrs = self.fields[name].widget.attrs
            attrs.update({"form": "scan-filter", "aria-label": self.fields[name].label})
            if name in PLACEHOLDERS:
                attrs["placeholder"] = PLACEHOLDERS[name]
        for name in ("grav_from", "grav_to"):
            self.fields[name].widget.attrs["step"] = "0.01"

    def column_filters(self):
        """Bound fields per table column, for the filter row of the scan table."""
        return [[self[name] for name in names] for names in COLUMN_FILTERS]

    def panel_fields(self):
        elsewhere = {name for names in COLUMN_FILTERS for name in names} | set(PROPERTY_FILTERS)
        return [field for field in self.visible_fields() if field.name not in elsewhere]

    def property_fields(self):
        """The tick lists "Muss" and "Ohne"."""
        return [self[name] for name in PROPERTY_FILTERS]

    def filter(self, queryset):
        site = SiteSettings.load()
        queryset = queryset.annotate(score=score_expression(site, prefix="latest_geoscan__"))
        if not self.is_valid():
            return queryset.order_by(*SORTS["life"], "galaxy", "system", "position")
        data = self.cleaned_data
        if data["galaxy"] is not None:
            queryset = queryset.filter(galaxy=data["galaxy"])
        if data["system_from"] is not None:
            queryset = queryset.filter(system__gte=data["system_from"])
        if data["system_to"] is not None:
            queryset = queryset.filter(system__lte=data["system_to"])
        if data["planet_type"]:
            queryset = queryset.filter(planet_type=data["planet_type"])
        if data["min_life"] is not None:
            queryset = queryset.filter(latest_geoscan__life_conditions__gte=data["min_life"])
        if data["rating"]:
            queryset = self._filter_rating(queryset, data["rating"], site)
        if data["min_score"] is not None:
            queryset = queryset.filter(score__gte=data["min_score"])
        for name, lookup in MINIMUMS.items():
            if data[name] is not None:
                queryset = queryset.filter(**{f"latest_geoscan__{lookup}__gte": data[name]})
        if data["grav_from"] is not None or data["grav_to"] is not None:
            low, high = (float(v) if v is not None else None for v in (data["grav_from"], data["grav_to"]))
            queryset = self._filter_gravity(queryset, low, high)
        if data["special"]:
            queryset = queryset.filter(latest_geoscan__specials__icontains=data["special"].strip())
        for name in data["must"]:
            queryset = queryset.filter(self.properties.condition(name))
        for name in data["without"]:
            queryset = queryset.exclude(self.properties.condition(name))
        if data["moon"] in ("0", "1"):
            queryset = queryset.filter(latest_geoscan__has_moon=data["moon"] == "1")
        if data["max_age"]:
            since = timezone.now() - timedelta(days=data["max_age"])
            queryset = queryset.filter(latest_geoscan__reported_at__gte=since)
        queryset = self._filter_occupancy(queryset, data["occupancy"])
        if data["visible"]:
            queryset = queryset.filter(visible(data["visible"], self.user))
        if data["fits_me"] and self.user is not None and self.user.is_authenticated:
            queryset = self._filter_gravity(queryset, *self.user.gravity_range)
        order = SORTS.get(data.get("sort") or "life", SORTS["life"])
        return queryset.order_by(*order, "galaxy", "system", "position")

    @staticmethod
    def _filter_rating(queryset, rating, site):
        """Same rules as ``scans.rating.rate`` on the latest scan (needs the ``score`` annotation)."""
        life = "latest_geoscan__life_conditions"
        no_life = Q(**{f"{life}__isnull": True}) | Q(**{life: 0})
        ice = Q(latest_geoscan__planet_type__istartswith=ICE_PREFIX) & no_life
        if rating == "ice":
            return queryset.filter(ice)
        queryset = queryset.exclude(ice)
        if rating == "outstanding":
            return queryset.filter(score__gte=site.rating_outstanding_points)
        if rating == "very-good":
            return queryset.filter(score__gte=site.rating_very_good_points)
        if rating == "medium":
            return queryset.filter(score__gte=site.rating_medium_points)
        if rating == "weak":
            return queryset.filter(score__lt=site.rating_medium_points)
        return queryset

    @staticmethod
    def _filter_gravity(queryset, low, high):
        """Planets whose latest scan has a gravity inside the range; unknown gravity is left out."""
        if low is None and high is None:
            return queryset
        queryset = queryset.filter(latest_geoscan__gravity__isnull=False)
        if low is not None:
            queryset = queryset.filter(latest_geoscan__gravity__gte=low)
        if high is not None:
            queryset = queryset.filter(latest_geoscan__gravity__lte=high)
        return queryset

    @staticmethod
    def _filter_occupancy(queryset, occupancy):
        """Owners come from the universe app (galaxy views); unknown planets count as not colonised."""
        if occupancy in {"free", "unreserved"}:
            queryset = queryset.filter(occupation__owner__isnull=True)
        if occupancy == "unreserved":
            queryset = queryset.exclude(pk__in=Reservation.objects.active().values("planet_id"))
        if occupancy == "taken":
            queryset = queryset.filter(occupation__owner__isnull=False)
        return queryset


def preset_query(params) -> str:
    """Normalized query string of the filter fields in ``params`` (a QueryDict): known fields
    only, without empty values and paging, in form order. Used to save and to compare presets."""
    pairs = []
    for name in ScanFilterForm.base_fields:
        if name in PROPERTY_FILTERS:
            values = sorted({value.strip() for value in params.getlist(name)})
        else:
            values = [(params.get(name) or "").strip()]
        pairs += [(name, value) for value in values if value]
    return urlencode(pairs)


class PresetForm(forms.Form):
    name = forms.CharField(label="Name", max_length=50)
    is_default = forms.BooleanField(label="als Standard", required=False)


class UnscannedFilterForm(forms.Form):
    """Filters of the list of known planets without a geo scan."""

    galaxy = forms.IntegerField(label="Galaxie", required=False, min_value=0)
    system_from = forms.IntegerField(label="System von", required=False, min_value=0)
    system_to = forms.IntegerField(label="bis", required=False, min_value=0)
    planet_type = forms.ChoiceField(label="Planetentyp", required=False)
    occupancy = forms.ChoiceField(
        label="Besiedlung", required=False, choices=ScanFilterForm.base_fields["occupancy"].choices
    )
    visible = forms.ChoiceField(label="Sichtweite", required=False, choices=VISIBLE_CHOICES)
    claim = forms.ChoiceField(
        label="Übernahme",
        required=False,
        choices=[("", "alle"), ("free", "nur freie"), ("mine", "nur meine")],
    )

    def __init__(self, *args, types=(), user=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user
        self.fields["planet_type"].choices = [("", "alle")] + [(t, t) for t in sorted(types)]

    def filter(self, queryset):
        if self.is_valid():
            data = self.cleaned_data
            if data["galaxy"] is not None:
                queryset = queryset.filter(galaxy=data["galaxy"])
            if data["system_from"] is not None:
                queryset = queryset.filter(system__gte=data["system_from"])
            if data["system_to"] is not None:
                queryset = queryset.filter(system__lte=data["system_to"])
            if data["planet_type"]:
                queryset = queryset.filter(planet_type=data["planet_type"])
            queryset = ScanFilterForm._filter_occupancy(queryset, data["occupancy"])
            if data["visible"]:
                queryset = queryset.filter(visible(data["visible"], self.user))
            if data["claim"]:
                claimed = ScanClaim.objects.active()
                if data["claim"] == "free":
                    queryset = queryset.exclude(pk__in=claimed.values("planet"))
                elif self.user is not None:
                    queryset = queryset.filter(pk__in=claimed.filter(user=self.user).values("planet"))
        return queryset.order_by("galaxy", "system", "position")
