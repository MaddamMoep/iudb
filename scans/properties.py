"""Special properties ("Besonderheiten") of the latest geo scans, as a list to filter by.

A scan stores them as one text, e.g. "Natürliche Quelle (15 / h), Gold". The names are read from
what is stored, so new properties of the game show up by themselves. Matching happens here and
the query only compares whole texts, which works the same on every database and never takes a
name for a part of another one. The nebula of the solar system counts as a property, too.
"""

from __future__ import annotations

import re

from django.db.models import Exists, OuterRef, Q

from core.templatetags.iudb import specials_text
from universe.models import SolarSystem, nebula_of

from .models import Planet

# a comma inside brackets belongs to a value: "Natürliche Quelle (7,5 / h)"
SEPARATOR_RE = re.compile(r",(?![^()]*\))")
VALUE_RE = re.compile(r"\s*\([^()]*\)\s*$")


def property_names(specials: str) -> list[str]:
    """Names without values: "Natürliche Quelle (15 / h), Gold" -> ["Natürliche Quelle", "Gold"]."""
    names = (VALUE_RE.sub("", part).strip() for part in SEPARATOR_RE.split(specials_text(specials)))
    return [name for name in names if name]


class PropertyIndex:
    """Which stored texts contain which property. Names are compared without regard to case."""

    def __init__(self):
        self.properties: dict[str, str] = {}  # casefolded name -> name
        self.nebulae: dict[str, str] = {}
        self._specials: dict[str, set[str]] = {}  # casefolded name -> texts of GeoScan.specials
        self._features: dict[str, set[str]] = {}  # casefolded name -> texts of SolarSystem.feature
        texts = Planet.objects.exclude(latest_geoscan__specials="").filter(latest_geoscan__isnull=False)
        for text in texts.order_by().values_list("latest_geoscan__specials", flat=True).distinct():
            for name in property_names(text):
                self.properties.setdefault(name.casefold(), name)
                self._specials.setdefault(name.casefold(), set()).add(text)
        features = SolarSystem.objects.exclude(feature="").order_by()
        for text in features.values_list("feature", flat=True).distinct():
            if nebula := nebula_of(text):
                self.nebulae.setdefault(nebula[0].casefold(), nebula[0])
                self._features.setdefault(nebula[0].casefold(), set()).add(text)

    def __contains__(self, name: str) -> bool:
        return name.casefold() in self.properties or name.casefold() in self.nebulae

    def names(self) -> list[str]:
        return sorted(self.properties.values(), key=str.casefold) + sorted(self.nebulae.values(), key=str.casefold)

    def condition(self, name: str) -> Q:
        """Planets that have the property; an unknown one matches no planet."""
        key = name.casefold()
        condition = Q(latest_geoscan__specials__in=self._specials.get(key, ()))
        if key in self._features:
            systems = SolarSystem.objects.filter(
                galaxy=OuterRef("galaxy"), system=OuterRef("system"), feature__in=self._features[key]
            )
            condition |= Q(Exists(systems))
        return condition
