import math
from statistics import mean

from django.core.management.base import BaseCommand

from core.models import SiteSettings
from scans.models import GeoScan, Planet
from scans.rating import is_ice_source, score_info, tier_for_points

BAR_WIDTH = 40
TIER_LABELS = {"outstanding": "herausragend", "very-good": "sehr gut", "medium": "mittel", "weak": "schwach"}


def percentile(sorted_values: list[float], share: float) -> float:
    """Linear interpolation between the closest ranks; ``share`` from 0 to 1."""
    if len(sorted_values) == 1:
        return sorted_values[0]
    position = share * (len(sorted_values) - 1)
    low = math.floor(position)
    high = min(low + 1, len(sorted_values) - 1)
    return sorted_values[low] + (sorted_values[high] - sorted_values[low]) * (position - low)


def fmt(value: float) -> str:
    return f"{value:.0f}"


class Command(BaseCommand):
    help = (
        "Verteilung der Geoscan-Punkte anzeigen, um die Schwellen für die Bewertung "
        "(„herausragend“, „sehr gut“, „mittel“) unter Einstellungen festzulegen."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--all-scans", action="store_true", help="Alle Scans statt nur des aktuellen Scans je Planet"
        )
        parser.add_argument("--galaxy", type=int, help="Nur diese Galaxie")
        parser.add_argument("--step", type=int, default=25, help="Breite der Stufen im Histogramm (Standard 25)")

    def handle(self, *args, **options):
        site = SiteSettings.load()
        if options["all_scans"]:
            scans = GeoScan.objects.surveyed().select_related("planet")
            if options["galaxy"] is not None:
                scans = scans.filter(planet__galaxy=options["galaxy"])
            scope = "alle Scans"
        else:
            planets = Planet.objects.filter(latest_geoscan__isnull=False).select_related("latest_geoscan")
            if options["galaxy"] is not None:
                planets = planets.filter(galaxy=options["galaxy"])
            scans = [planet.latest_geoscan for planet in planets]
            scope = "aktueller Scan je Planet"
        if options["galaxy"] is not None:
            scope += f", Galaxie {options['galaxy']}"

        values, ice, without = [], 0, 0
        for scan in scans:
            if is_ice_source(scan):
                ice += 1
                continue
            points = score_info(scan, site).value
            if points is None:
                without += 1
            else:
                values.append(points)
        values.sort()

        out = self.stdout.write
        out(f"Geoscans ({scope}): {len(values)} mit Punkten, {ice} Eisquellen, {without} ohne Messwerte")
        if not values:
            out("Keine Punkte vorhanden.")
            return

        out("")
        out(
            f"Minimum {fmt(values[0])} · Median {fmt(percentile(values, 0.5))} · "
            f"Mittelwert {fmt(mean(values))} · Maximum {fmt(values[-1])}"
        )
        out(
            "Perzentile: "
            + " · ".join(f"{share} % {fmt(percentile(values, share / 100))}" for share in (10, 25, 50, 75, 90))
        )

        out("")
        out("Verteilung:")
        step = max(options["step"], 1)
        buckets: dict[int, int] = {}
        for value in values:
            start = math.floor(value / step) * step
            buckets[start] = buckets.get(start, 0) + 1
        largest = max(buckets.values())
        width = max(len(f"{start}–{start + step - 1}") for start in buckets)
        for start in range(min(buckets), max(buckets) + step, step):
            count = buckets.get(start, 0)
            bar = "█" * math.ceil(count / largest * BAR_WIDTH) if count else ""
            out(f"  {f'{start}–{start + step - 1}':>{width}}  {bar} {count}")

        out("")
        out(
            f"Bewertung mit den aktuellen Schwellen (herausragend ab {site.rating_outstanding_points}, "
            f"sehr gut ab {site.rating_very_good_points}, mittel ab {site.rating_medium_points}):"
        )
        tiers = {key: 0 for key in TIER_LABELS}
        for value in values:
            tiers[tier_for_points(value, site)[0]] += 1
        for key, label in TIER_LABELS.items():
            out(f"  {label:<12} {tiers[key]:>5}  ({tiers[key] / len(values):.0%})")

        out("")
        out(
            f"Zum Vergleich: die besten 20 % haben ab {fmt(percentile(values, 0.8))} Punkte, "
            f"die besten 50 % ab {fmt(percentile(values, 0.5))}."
        )
