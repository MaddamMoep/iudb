# Geo scan rating

Every geo scan gets a score (Punkte) and a tier (Bewertung) derived from it. Both are shown in
the scan list, on the planet page and in the CSV export. The rules are also explained on the
scan list ("So wird bewertet").

## Score (Punkte)

Modelled on the rating of the old iwdb:

```
Punkte = Eisendichte + Chemiedichte + Eisdichte / 2 + Lebensbedingungen / 4
       + points for a moon
       + points for each configured special property found in "Besonderheiten"
       - points per genetics point needed for the gravity
```

- Missing values count as 0. A scan without any density or life conditions has no score.
- Moon, special and genetics points are set under **Einstellungen**. One special per line as
  `Name = Punkte`; the name is searched in the special properties text, ignoring case for ASCII
  letters (on SQLite, umlauts must match in case, so write the name as the game does). A special
  with 0 points is listed for completeness and has no effect.
- Gravity: 0.5 g to 2 g is neutral. Outside that range the score loses "Abzug je Genetikpunkt"
  (default 10) for each genetics point the planet needs: below 0.5 g −20, above 2 g up to 5 g −70,
  above 5 g −120. Above 12 g no colony is possible; it counts −120 and the planet page says
  "nicht besiedelbar". 0 turns the gravity off.
- The weights of the densities and life conditions are fixed in `scans/rating.py` (`WEIGHTS`).
- The iwdb divided the sum by cost and duration modifiers of the planet. IceUniverse reports
  have no such values, so there is no divisor.
- The scan list can be sorted by score and filtered with "Punkte ab". The tooltip of a score
  and the planet page show how it is made up.

## Homeworlds

When a new player joins, the game turns a planet into their homeworld and replaces its values: 100 %
for all densities and life conditions, 1 g and a moon. If a system view shows a planet as
"Heimatplanet" and its latest geo scan is older and differs, iudb adds an entry with these values
(`scans/homeworld.py`, `GeoScan.homeworld_default`). It is marked as such, counts for no member, and
its special properties are unknown. The old scan is kept; a scan made later takes over again.

## Default values and where they come from

The game describes the effects of special properties and gravity in the info texts of the geo
survey (endpoint `/game-help/geology`, read 2026-12-23). It adds: "Aktuelle Balancingwerte.
Maßgeblich für diesen Planeten sind die gescannten Werte." The defaults translate these effects
into points:

| Special property | Effect in the game | Points |
|---|---|---|
| Asteroidengürtel | up to 25 asteroid mines, 160 iron per mine and hour | +40 |
| Gold | one gold mine, tax income ×1.5 | +30 |
| Mond | allows moon buildings | +25 (setting "Punkte für einen Mond") |
| Ureinwohner | +200 population and housing, water 10–40/h, +500 ice and water storage | +10 |
| Natürliche Quelle | water 5–50/h, may run dry | +5 |
| Alte Ruinen | +10 percentage points artifact chance | 0 |
| Wenig Rohstoffe | iron, chemical and ice density ×0.7 | 0: already in the scanned densities |
| Toxisch | building cost and time ×1.2, tax income ×0.5 | −30 |
| Radioaktiv | as toxic, habitability ×0.25 (already in the life conditions) | −30 |
| Planetarer Ring | research factor 0.5 | −50 |
| Instabiler Kern | research factor 0.5 | −50 |

Toxic and radioactive planets are also generated with 30–60 % more chemicals, which the scanned
chemical density shows already.

Gravity: without genetics everyone can colonize 0.5 g to 2 g. The "Genetik" tab of the ruler info
(read 2026-12-23) sells traits for genetics points (GP), which only come from research
(Human-Genom-Projekt 5, Genetik 10, Genetik V2 10):

| Gravity | Trait | GP |
|---|---|---|
| below 0.5 g | "Dont jump around" (minimum 0 g), research Genetik | 2 |
| above 2 g to 5 g | "Da bin ich platt" (maximum 5 g), research Genetik | 7 |
| above 5 g to 12 g | also "Ich bin Platt V2.0" (maximum 12 g), research Genetik V2 | 7 + 5 = 12 |
| above 12 g | not colonizable | – |

The steps are fixed in `scans/rating.py` (`GENETICS_STEPS`). The geology help also says each g
above 1 g costs 20 % population growth (at most 90 %); that does not count, because the range
everyone can colonize is treated as neutral. Migration `core` 0013 replaced the first gravity
rule (−20 per g above 1 g, from 0012) with this one. A member's own range in the profile only
drives the filter "für mich besiedelbar"; the score is the same for everyone.

Nebulae do not count. Their effect on planet generation (blue: habitability +100 %, green: ice
density 0 to +50 % and toxic, yellow: radioactive) is in the scanned values already; their combat
effects (scanner warning time, shields off) are planned in the game and do not change a planet's
value. The scan list shows the nebula colour on the planet type, the planet page names it; both
list the effects (`universe.models.NEBULA_EFFECTS`).

When an existing installation migrates (`core` 0012), the special points are replaced by these
defaults only if they were still the old defaults (`Gold = 30`, `Natürliche Quelle = 5`,
`Wenig Rohstoffe = -25`); values an admin changed stay.

## Tier (Bewertung)

| Tier | Rule |
|---|---|
| Eisquelle | planet type starts with "Eis" and the life conditions are empty or 0, whatever the score |
| herausragend | score ≥ "Bewertung „herausragend“ ab Punkten" (default 500) |
| sehr gut | score ≥ "Bewertung „sehr gut“ ab Punkten" (default 325) |
| mittel | score ≥ "Bewertung „mittel“ ab Punkten" (default 225) |
| schwach | below that |
| – | no scan, or a scan without measurements |

The "Bewertung" filter uses the same rules ("mittel+" and "sehr gut+"
include the better tiers). Life conditions
still have their own column and filter ("Lebensbed. ab %").

## Choosing the thresholds

The defaults 325 / 225 come from the production data of 2026-12-23 (368 scans, median 277): they
make about a quarter "sehr gut", half "mittel" and a quarter "schwach". The first defaults
(250 / 150) made 63 % "sehr gut" once there were enough real scans.

"herausragend" (2026-12-30) is meant for the chaos galaxies, where much better planets are
expected. None had been scanned yet, so 500 is a provisional value above the normal galaxies: of
666 scanned planets one reached it (a gas planet with 517), the best rock planet had 437. Check
it with `rating_stats --galaxy <n>` once there are scans from a chaos galaxy.

`rating_stats` shows how the scores of the stored scans are distributed (minimum, median,
percentiles, a histogram) and how many scans each tier gets with the current thresholds:

```bash
python manage.py rating_stats                 # latest scan per planet
python manage.py rating_stats --galaxy 3      # one galaxy only
python manage.py rating_stats --all-scans     # every scan, including older ones
python manage.py rating_stats --step 50       # wider histogram steps
```

With Docker, prefix it with `docker compose exec web`. Ice sources are counted separately and
are not part of the distribution.

## Implementation note

The score is computed twice: in Python for display (`score_parts`) and as a database
expression for sorting and filtering (`score_expression`). Both must stay in step; a test
checks that they agree.
