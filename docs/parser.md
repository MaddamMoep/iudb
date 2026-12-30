# Parsers

A parser recognizes a specific game page in pasted text and turns it into records.

## What happens on paste

1. The text is stored as a `Paste` (raw, with a hash; texts of 8 KB or more compressed, later
   only the differences to a similar text; read them through `Paste.raw_text`). An identical text is not stored twice (exception: system
   views from the userscript, see below); pasting it again processes
   the stored paste again. Handlers are idempotent, so this only restores what is missing, e.g.
   scans deleted since or records whose handler did not exist yet.
2. Every parser scores the text with `recognize()` (0 to 1). The highest score wins.
3. `parse()` returns `ParsedRecord` objects with a `kind`, e.g. `geo_scan` or `tech_item`.
4. For each `kind`, a **handler** in the responsible app stores the record
   (`scans/handlers.py`, `techtree/handlers.py`). Result: created, updated, unchanged or
   duplicate.
   Texts with hundreds of records that rarely change (`tech_item`) have an **unchanged check**
   as well (`@unchanged_check`, `techtree/unchanged.py`): it compares all records with the
   database at once, and only the others reach the handler. It must agree with the handler;
   `tests/test_unchanged_items.py` compares both.
5. In addition, the sidebar block "PLANETENSTATUS" that almost every game page contains is
   read by `planet_status` and stored as the resources and production of the submitter's
   active planet (`economy/handlers.py`). A page without a parser of its own is recognized as
   `planet_status` (very low score). After a change to this parser, run `reparse --all`:
   `--outdated` only compares the version of each paste's main parser.
6. If nothing matches, the text is kept with status "unrecognized".

## Existing parsers

| Key | File | Recognizes | Status |
|---|---|---|---|
| `geo_report` | `ingest/parsers/geo_report.py` | message "Geologischer Sondierungsbericht: 3-42-3" (opened) | format since 2026-12-07, verified with a real report from 2026-12-09; percentages are read with a decimal comma even with three decimals (`159,355 %`, since version 4); "Keine weiteren besonderen Eigenschaften." gives no specials and an open tooltip (property name glued to its description, footer "Aktuelle Balancingwerte …") gives the name only (version 5); a copy without the heading is read from its line "Koordinaten: 2-19-8" when the labels of a report are there (real copy from 2026-12-24, version 7); the older format is deliberately dropped |
| `research_info` | `ingest/parsers/research_info.py` | Forschung → click on a technology (dialog with "· EVO n"), including prototypes | verified with real copies from 2026-12-09; status lines ("Forschung abgeschlossen") and "Keine Angaben hinterlegt." are not read as names (v2) |
| `research_overview` | `ingest/parsers/research_overview.py` | research overview (cards "category / EVO n / name / status") | verified with a real copy from 2026-12-09 |
| `building_info` | `ingest/parsers/building_info.py` | buildings page: full list and/or expanded entries | verified with real copies from 2026-12-09; "Sichtweite" as an effect of its own (version 4) |
| `alliance_members` | `ingest/parsers/alliance_members.py` | Allianzen → Übersicht ("MEINE ALLIANZ", "Mitglieder (n)" with name/rank pairs; the HP/HC view adds an "Interne Bemerkung" block per member, which is skipped) | verified with real copies from 2026-12-09 (member view) and 2026-12-14 (HC view) |
| `galaxy_map` | `ingest/parsers/galaxy.py` | Galaxie → one galaxy ("Galaxiekarte", "Galaxie n", lines "g-s" with status) | verified with a real copy from 2026-12-09 |
| `galaxy_system` | `ingest/parsers/galaxy.py` | Galaxie → one solar system ("Sonnensystem g-s", planet table or "✦ Sternentor") | verified with real copies from 2026-12-09; ship count and "(HC)" rank cells from 2026-12-10; cells copied without line breaks from 2026-12-11; nebula and central object from 2026-12-15 (version 4); a copy that starts below the heading ("Zentralstern" / object / "System 2-86", or only "System 2-1") is read from the "System g-s" line together with "… Himmelskörperpositionen"; without a central object the stored one stays (version 5, real copies of 2026-12-12 and 2026-12-22) |
| `highscore` | `ingest/parsers/highscore.py` | Rangliste, players or alliances (tab-separated table starting with "Rang") | verified with real copies from 2026-12-09; the bookmarklet's `innerText` has the headers in capitals ("RANG	SPIELER", 2026-12-22), matched without regard to case. Since 2026-12-22 the rank cell carries the change since the previous ranking ("🥉↑ +1", "4↓ −1", "5–"); stored as `rank_change` (positive = places gained, version 4). The page does not name the time of the ranking: a copy with the same points (±1 for rounding) as a ranking stored less than 12 hours before counts as that ranking |
| `diplomacy` | `ingest/parsers/diplomacy.py` | Allianzen → Diplomatie ("Bestehende Beziehungen") | verified with a real copy from 2026-12-09 |
| `planet_status` | `ingest/parsers/planet_status.py` | sidebar "PLANETENSTATUS" of almost every page (active planet, stock and production per hour, storage, bunker) | verified with real copies from 2026-12-09 and 2026-12-10; compact layout without the active planet from 2026-12-16 (version 3); active planet from the start page ("PLANETENÜBERSICHT", "AUSBAUSTATUS") on PC and phone and from the desktop sidebar without coordinates line ("Heimatwelt"/"Kolonie" + name), copies from 2026-12-20 and 2026-12-21 (version 4); added to every paste; rates are German numbers, a comma is always the decimal sign ("+5,643/h" is 5.643, version 5). The credits' amount is the player's balance, the rate the planet's own net |
| `economy_page` | `ingest/parsers/economy_page.py` | Wirtschaft, copied without the sidebar ("💰 Gesamtwirtschaft", "Globaler Creditkontostand", table of all planets, resources of the active planet) | verified with a real copy from 2026-12-29; gives a `planet_status` record (resources, rates, credits with tax and welfare of the planet). The page names the active planet only in "Wirtschaftsübersicht von …"; without it and with several planets the record is skipped. A copy with the sidebar "PLANETENSTATUS" is left to `planet_status` |
| `transport_report` | `ingest/parsers/transport_report.py` | message "Transportbericht: 3-42-3" (opened) with sender, receiver, coordinates and cargo | verified with a real report from 2026-12-09 |
| `alliance_treasury` | `ingest/parsers/alliance_treasury.py` | Allianzen → Allianzkasse ("Aktueller Kassenstand", tax settings, own tax statement, "Transaktionshistorie") | verified with real copies from 2026-12-14 (no tax history yet) and 2026-12-15 (first settlement in "Meine Steuerhistorie": date, model, status, amount, "Fällig: …"; transactions of kind "Allianzsteuer"); tax history parsed since version 2. Payouts (real copy from 2026-12-18) show "who paid out → who got it" ("SpielerB → SpielerA"); the booking belongs to the receiver. |
| `ship_transfer_report` | `ingest/parsers/ship_transfer_report.py` | message "Schiffsübergabebericht: 3-94-3" (opened) with sender, receiver, coordinates, "Entladung am Zielplaneten" (resources without "Rückfracht") and "Schiffe und Besatzung" (type, count, crew) | verified with a real report from 2026-12-20 (one colony ship, outgoing); gives a `transport` record with a `ships` list, warns if the count in "Schiffe: n" differs from the rows. A failed hand-over ("Schiffsübergabe nicht möglich – Rückflug", reason on the next line, no receiver; real report from 2026-12-22) gives a record with `failed` and `failure_reason` that the handler skips: nothing is booked (version 2) |
| `government` | `ingest/parsers/government.py` | Herrscherinfo → Staatsform ("Gewählte Staatsform: …", cards with effects) | verified with a real copy from 2026-12-14 |
| `genetics` | `ingest/parsers/genetics.py` | Herrscherinfo → Genetik ("Zulässige Kolonisationsgravitation: 0,5 g – 2 g", genetic points, trait cards) | verified with a real copy from 2026-12-14 (no trait acquired yet, so how the page marks an acquired trait is unknown) |
| `fleet_overview` | `ingest/parsers/fleet_overview.py` | Flotte → Einheiten verwalten ("Schiffsbestand: …", "Aktive Flotten", planet blocks with ships) | verified with a real copy from 2026-12-14 (own planet, transporters, two outgoing geo surveys); other missions, return flights and foreign planets not seen yet |
| `planet_detail` | `ingest/parsers/planet_detail.py` | detail view of one planet ("Darstellung von 3-42-3", "Besetzungsstatus", owner block, "Detailansicht schließen") | verified with a real copy from 2026-12-16 (own planet); free and foreign planets not seen yet |
| `ship_info` | `ingest/parsers/ship_info.py` | Werft → one ship opened ("←Zurück zur Schiffsübersicht", "Baukosten", "Technische Daten", "Kampfdaten", …) | verified with real copies from 2026-12-13 (Scout) and 2026-12-18 (KIS-01, build queue above); gives the same record as `api_shipyard` (labels turned into the JSON keys, `ship_tables`, shipyards by game id), checked against the JSON of the same ship; label and value run together ("Geschwindigkeit gal1.800") or stand on two lines ("Eisen", "30.000"), both are read (version 2); only the opened panel copied (no back link, ends with "Katalogwerte ohne individuelle Baukosten- und Bauzeitboni."), verified with a copy of the Lurch from 2026-12-22 (version 3); unknown lines are kept |
| `shipyard` | `ingest/parsers/shipyard.py` | Werft → Schiffe konstruieren, block "Bauaufträge" ("1 im Bau · 0 wartend", "Auftrag #21", Bestellt/Fertig/Im Bau/Wartend, "Schiff 1" with the time left "1 T 23:57:50") | verified with real copies from 2026-12-13 (no orders) and 2026-12-18 (one KIS-01 in production); waiting ships and members with several planets not seen yet. The page alone is `shipyard`; with an opened ship `ship_info` wins and adds the same `ship_orders` record. Handler in `fleet`: one `ShipyardSnapshot` per member replaces all their orders; times left count from the paste time (the page has no clock time) |
| `api_research` | `ingest/parsers/api_json.py` | JSON of the game API `/research` (object with a `research` list) | **unofficial**, verified with a real response from 2026-12-10 |
| `api_buildings` | `ingest/parsers/api_json.py` | JSON of the game API `/buildings?planetId=…` (object with a `buildings` list) | **unofficial**, verified with a real response from 2026-12-10. Since 2026-12-22 a required building may have stand-ins (`voraussetzungen.gebaeude_alternativen`, e.g. "grosses Stahlwerk" for "kleines Stahlwerk"): stored as `Requirement.alternatives`; the path planner and "baubar" count the requirement as met when a stand-in is owned. The game lists a stand-in under `ermoeglicht` too; that unlock is dropped, it is no requirement (version 4) |
| `api_ranking` | `ingest/parsers/api_json.py` | JSON of the game API `/ranking/overview` (`playerRankings`, `allianceRankings`) | **unofficial**, verified with a real response from 2026-12-10. Since 2026-12-22 each entry has `rankChange` (null for new players) and the response names when the game computed the ranking (`snapshotAt`, twice a day at 06:00 and 18:00); that time is stored instead of the paste time (version 2). The player id (`playerId`, stable across the responses of 2026-12-11 and 2026-12-22) is stored as `Player.game_id`; the handler matches players by it, renames them and merges a row kept under the other name (version 3) |
| `api_galaxies` | `ingest/parsers/api_json.py` | JSON of the game API galaxy list (`galaxies` with `galaxy_number`) | **unofficial**, verified with a real response from 2026-12-10 |
| `api_systems` | `ingest/parsers/api_json.py` | JSON of the game API systems of one galaxy (`galaxy`, `systems`) | **unofficial**, verified with a real response from 2026-12-10 |
| `api_system` | `ingest/parsers/api_json.py` | JSON of the game API solar system (`galaxy_number`, `system_number`, `positions`) | **unofficial**, verified with real responses from 2026-12-10, 2026-12-14 and 2026-12-16; a stargate comes with `"positions": []` and is stored as a stargate system without planets (2026-12-21) |
| `api_planet` | `ingest/parsers/api_player.py` | JSON of the game API `/planet?planetId=…` (`planet` with `galaxy_number`, `hourlyRates`) | **unofficial**, verified with a real response from 2026-12-21; gives the same `planet_status` record as the sidebar text (resources, rates, storage with ice and water shared as "Eis/Wasser", bunker, population free/total/max). Exception: `hourlyRates.research_points` is the rate of this planet (0 on a planet without research), not the player's rate of the sidebar; it is stored as `fp_planet_per_hour` and summed over the planets (version 2). Since the game update of 2026-12-22 it also carries iron, chemical and ice density and life conditions (start and current value), gravity and moon; they go into `geology` and show on the planet page under "Laut Planetenstatus" (version 3, real response from 2026-12-22). Credits: balance and `hourlyRates.credits` belong to the player; the planet's own net, tax income, welfare cost and tax rate come from `creditEconomy` (since 2026-12-22) or `taxSettings`; the net is stored as the rate per hour like on the text pages, the player's rate as `player_per_hour` (version 4) |
| `api_fleet` | `ingest/parsers/api_player.py` | JSON of the game API `/fleet` (`ships` with `ship_data`) | **unofficial**, verified with a real response from 2026-12-21; all of the member's ships, grouped per planet as a `fleet_overview` record without flights; ships in flight have no location and are skipped. The list is complete (`complete`): planets of the member missing from it are emptied. Ships carry their game id; the handler takes the German name from the tech tree. Since version 3 (response of 2026-12-23) the record lists `scan_capable` per ship type (also ships in flight) from `carrierCapabilities.geologicalScan`; the handler stores it on the ship's tech item (`TechItem.can_scan`, newest page wins), so ships from text pages are marked too. Version 4 lists `cargo_capacity` per ship type from `capacity` (types with any hold); the handler keeps it on the tech item (`attributes["fleet_cargo"]`, newest wins, the "Ladekapazität" of a ship page has precedence) and creates a placeholder for a ship the tech tree does not know, such as the Weihnachtsschlitten |
| `api_flights` | `ingest/parsers/api_player.py` | JSON of the game API `/fleet/flights` (`flights` with `flightId`) | **unofficial**, verified with a real response from 2026-12-21; a `fleet_overview` record with flights only, absolute arrival times (`arrival_at`); a returning or recalled flight goes from its target back to its origin. The list is complete (`flights_complete`): it replaces all of the member's flights. Version 3: `cargo` per flight (what it carries now; empty when flying back). Version 2 (responses of 2026-12-23): `arrival_at` is the end of the current status (scan, unloading, return), `scan_seconds` from `scanDurationSeconds`, `recall` from `recallCommunication` with the game client's German reason |
| `api_fleet_reports` | `ingest/parsers/api_player.py` | JSON of the game API `/messages/fleet-reports?page=…` (`reports` with `mission`, `report`) | **unofficial**, verified with a real response from 2026-12-21; one `transport` record per transport (`mission` "transport") and ship transfer ("transfer", with `ships`), like the text reports: the time is `created_at` in local time to the second, so a report pasted as text and sent as JSON is the same transfer (checked against the text fixture of 2026-12-20). One `geo_scan` per geological survey ("geological_scan", `findings` as in the system view; time `created_at` to the second). A survey report without findings is skipped with a warning listing its fields (possibly a failed survey). Returns and colonization are skipped (version 2). A report whose `failureReason` is set (null in every report so far) adds a warning with its value (version 3) |
| `api_shipyard` | `ingest/parsers/api_json.py` | JSON of the game API `/shipyard` (object with a `catalog` list) | **unofficial**, verified with real responses from 2026-12-16 (no shipyard) and 2026-12-18 (one busy shipyard); version 2 also gives the submitter's shipyards per planet (`planets[].yards`: slots, occupied, available) as a `shipyard_slots` record. Handler in `fleet`: one `YardSnapshot` per member replaces all their shipyards, separate from the orders of the text page; shown as "Werftplätze" on "Schiffe der Mitglieder" |
| `api_alliance_members` | `ingest/parsers/api_alliance.py` | JSON of the game API `/alliances/me` (`alliance`, `members` with `username`, `role`) | **unofficial**, verified with a real response from 2026-12-22; the same `alliance_members` record as the member page (roles `hp`, `hc`, `member`; an unknown role leaves the list incomplete). Internal remarks (`internal_note`) are not taken over |
| `api_diplomacy` | `ingest/parsers/api_alliance.py` | JSON of the game API `/alliances/diplomacy` (`alliance`, `relations`, `offers`) | **unofficial**, verified with a real response from 2026-12-22; the same `diplomacy` record as the text page, `started_at` in local time to the minute like "Seit …"; the list is complete. Open offers are not taken over |
| `api_treasury` | `ingest/parsers/api_alliance.py` | JSON of the game API `/alliances/treasury` (`balance`), `/alliances/treasury/history` (`transactions`), `/alliances/tax` (`current`) and `/alliances/tax/personal` (`period`, `history`) | **unofficial**, verified with real responses from 2026-12-22; each part gives an `alliance_treasury` record marked `partial`. Transactions have the kind, member, time (local, to the minute) and amounts of the text page, so an entry pasted and sent is stored once. Codes become the page's words (`tax` Allianzsteuer, `deposit` Einzahlung, `income` Einkommenssteuer, `weekly` Wöchentlich, `paid` Bezahlt; `zero_due` is shown as "Nichts fällig"); unknown codes stay as they are, with a warning. The handler fills what a part lacks from the previous snapshot: balance and alliance tax from anyone's, the own tax statement only from the same member's. A booking with `recipient` gets the member text "actor → recipient" like the page; with a negative amount and an unknown code it becomes "Auszahlung", with a warning (version 2; no real payout seen yet) |
| `api_government` | `ingest/parsers/api_alliance.py` | JSON of the game API `/government` (`governmentType`, `availableGovernments`) | **unofficial**, verified with a real response from 2026-12-22; a `government` record with the member's choice only. The governments' effects come from the text page "Staatsform" |
| `api_genetics` | `ingest/parsers/api_alliance.py` | JSON of the game API `/genetics` (`state.gravityRange`, `traits`) | **unofficial**, verified with a real response from 2026-12-22; the same `genetics` record as the text page (gravity range, genetic points, traits with cost, research and required traits) |
| `api_construction_status` | `ingest/parsers/api_player.py` | JSON of the game API `/planet/construction-status` (`planets` with `maxConstructionSlots`, `totals.shipsBuilding`), loaded with the home world overview | **unofficial**, verified with a real response from 2026-12-23; a `construction_status` record: per own planet its game id, name, coordinates, build slots and the buildings in construction (game id, name, level, start and end in local time, cancellable, refund on cancelling). Ships (responses of 2026-12-28 and 2026-12-29, version 3) come as one entry per ship with order, yard, status `building` or `waiting`; finished ones are no longer listed. They are grouped per order (`ordered`, `done`, `running` ends, `waiting`, `unit_seconds`) and kept in `MemberPlanet.queue_ships`; `techtree/ship_queue.py` computes the end of the waiting ones. Handler in `techtree`: one `MemberPlanet` per member and game id, its `Construction` rows replaced only by a newer response; each order's id (version 2) tells which orders are new since the previous response (`first_seen_at`); shown on "Bauschleifen der Mitglieder" (`/techtree/mitglieder/bau/`) and the planet page |
| `api_planet_buildings` | `ingest/parsers/api_player.py` | JSON of the game API `/planet-buildings?planetId=…` (`buildings` with `building_id`, `completes_at`), loaded with the buildings page | **unofficial**, verified with a real response from 2026-12-23 (200 units of 36 buildings); a `planet_buildings` record per building with finished, active, in-construction count and the highest level. The response does not name its planet: the userscript endpoint stores it wrapped with the URL (`{"iudb_capture": {"url": …}, "response": "<text>"}`, the response kept as received), and the parser reads `planetId` from it. A plain paste gives only a warning. Handler in `techtree`: `PlanetBuilding` rows of the `MemberPlanet`, replaced only by a newer response; name and coordinates come with the construction status |
| `api_planet_movements` | `ingest/parsers/api_player.py` | JSON of the game API `/fleet/planet-movements?planetId=…` (`movements`, `warningMinutes`), loaded with the fleet page | **unofficial**, verified with real responses from 2026-12-23 (own flights) and 2026-12-25 (fleets of alliance members). Own flights are only counted (they come from `/fleet/flights`); a foreign fleet has origin, target, mission, arrival and `diplomacy`, but no player and no ships (version 2). Only `diplomacy` "own" has been seen; other codes are kept, unknown fields add a warning. Handler in `fleet`: one `PlanetWatch` per member and planet (warning time, Flottenscanner) whose `ForeignFleet` rows are replaced only by a newer response; shown on "Anflüge" (`/flotte/anfluege/`). Wrapped with the URL like `api_planet_buildings` |

What to copy (in-game menu names are German):

- **Bookmarklet "An iudb senden"** (Einfügen → "Mit einem Klick aus dem Spiel senden"): instead
  of copying, open the page in the game and click the bookmark. It sends `document.body.innerText`,
  which the parsers read like a manual copy. An iudb popup shows the result. Admins can turn it
  off in the settings ("Bookmarklet … erlauben"); the game URL there decides which origin the
  popup accepts text from.

- **Userscript (passive capture)** (Profil → "Userscript und Zugangsschlüssel"): a userscript
  served by iudb (`/einfuegen/iudb.user.js`) runs in the member's game tab, wraps `fetch` and
  forwards the GET responses of `/research`, `/buildings`, `/shipyard`, `/ranking/overview`,
  `/galaxies`, `/galaxy/systems`, `/galaxy/system`, `/planet`, `/fleet`, `/fleet/flights`,
  `/messages/fleet-reports`, `/alliances/me`, `/alliances/diplomacy`, `/alliances/treasury`,
  `/alliances/treasury/history`, `/alliances/tax`, `/alliances/tax/personal`, `/government`,
  `/genetics`, `/planet/construction-status`, `/planet-buildings` and `/fleet/planet-movements`
  as soon as the member opens those views (`/planet` comes with almost every page). The last two
  do not name their planet, so the endpoint stores them together with their URL (`WITH_URL`).
  It sends no request to the game of its own, clicks nothing, and forwards nothing else (private
  messages, notepad, account and the alliance's messages and applications stay in the game;
  design rule 8). The responses go to
  `POST /einfuegen/erfassen/` with a personal access token (`Authorization: Bearer iudb_…`) and
  are stored and parsed by the `api_*` parsers like a pasted response. A response already
  stored is not processed again, with one exception: a system view unchanged since the last visit
  is stored as a new observation once the stored view is older than 6 hours
  (`SYSTEM_REFRESH_AFTER` in `universe/handlers.py`, registered with `@refreshes(kind)`), so the
  overview shows which systems were looked at recently. The script itself skips a URL whose body has not changed and
  sends each URL at most once per `SCRIPT_MIN_INTERVAL` (10 minutes), since the game reloads
  `/research` in the background about every 30 seconds with a slightly different body.
  Paths in `SCRIPT_INSTANT_PATHS` (fleet reports, single system) are not reloaded in the
  background: a changed body is sent at once, so a finished survey arrives on the next visit.
  Paths in `SCRIPT_REPEAT_PATHS` (single system) are sent again unchanged after the interval.
  **Player check:** the token names the member, not who is logged in to the game.
  The responses in `PLAYER_PATHS` name the logged-in player (`playerId`); the script remembers the
  id and sends it with the other pages, which wait `SCRIPT_PLAYER_WAIT` seconds for it. iudb
  compares it with the `Player.game_id` of the member's name (from the API ranking,
  `@player_check` in `universe/handlers.py`) and refuses pages of another player without storing
  them, except the pages that are the same for everyone (`SHARED_PATHS`). The badge then shows
  "anderer Spieler", and the audit log gets `capture.other_player` at most once per hour. If the id
  of the member's name is unknown, everything is accepted as before.
  A badge in the bottom left of the game shows the state; tapping it pauses. Admins can turn it
  off in the settings ("Userscript … erlauben"); the game URL there decides the `@match` hosts
  and the API host (`api.<game host>`). The game sets no Content Security Policy (checked
  2026-12-21), so the page hook can be injected; the client loads everything with `fetch`.
  Change `SCRIPT_VERSION` in `ingest/capture.py` whenever the script changes, so userscript
  managers offer the update. The script sends its version with every page (since 1.7.0); the
  member list shows it per member and highlights versions other than the current one.

- **Geo scan:** Nachrichten → Flottenberichte → open the report → Ctrl+A, Ctrl+C. The page
  navigation may be included. With the userscript, opening the list of fleet reports is enough.
  The same scan may arrive as text, from the system view and from the fleet reports; times
  within two seconds count as the same report.
- **Research:** Forschung → click a technology so the detail dialog is open → copy.
- **Research overview:** Forschung → enable "Abgeschlossene Forschungen anzeigen" → copy.
  Creates missing technologies with their category and marks completed ones as owned for you.
- **Buildings:** Gebäude → copy the whole page (preferably with "Ausgeblendete anzeigen"). This
  yields category, costs, build time, workers, build limit and effects, and marks what you
  already own. **Requirements and base costs** only appear in the expanded entry: click the
  building and copy again. A later list copy does not delete that information.

Notes on building costs from the list: they are the submitter's own costs for the next unit or
the next level, with personal bonuses and penalties (e.g. government: Demokratie makes research
buildings 15 % cheaper and 10 % faster) and the increase per unit built (labs). For level
buildings from level 1 on they are ignored. Otherwise they only count as "observed" (since
parser version 3 also for buildings not owned yet) and never overwrite costs that are already
known. The tech tree stores neutral values: "Grundkosten" and "Grundbauzeit" from the expanded
entry, or the base values of the building JSON.

- **Alliance members:** Allianzen → Übersicht → copy. Applies the in-game ranks (HP/HC/Mitglied)
  to matching iudb accounts. Only pastes by an admin, HP or HC are applied; HP/HC can only set
  ranks below their own (an HC cannot appoint HCs). The result lists players without an iudb
  account. An older paste never overrides a newer rank (later paste or manual change).

- **Transport report:** Nachrichten → Flottenberichte → open the "Transportbericht" → copy.
  Stores the transfer once, even if sender and receiver both paste it. The delivered resources
  are booked as deliveries by the sender on the receiver's open orders at the target planet,
  oldest order first (each up to its open quantity, once per transport). What is left can be
  assigned to an open order by hand on the page "Transfers" (sender, receiver, admins, HP, HC).
- **Ship transfer report:** Nachrichten → Flottenberichte → open the "Schiffsübergabebericht" →
  copy. Stored like a transport (once, with the unloaded resources) plus the ships. Ships of a
  known type are booked on the receiver's ship claims and ship orders like resources. A ship
  type the tech tree does not know yet is linked on `reparse`, but booking runs only once per
  report. In the transfer rankings a ship counts only if it settled an order or a claim, and
  then with its build costs (`techtree.Cost`) or the values admins set on "Schiffe im Ranking"
  (`logistics.ShipValue`: own values per resource, or "zählt nicht"; the tech tree is not
  changed).

Transport and ship transfer reports also take claims that were already marked as sent by hand
but have no report yet: they get the report and its time. In the same way, deliveries the sender
booked by hand on the receiver's orders at the target planet get the report (also on an order
they already completed); only what is left is booked as a new delivery.
- **Alliance treasury:** Allianzen → Allianzkasse → copy. Stores the balance, the alliance tax
  (model, rate, interval) and the submitter's own tax statement (period, next settlement, income
  recorded so far). Each transaction is stored once, however many members paste the page; ten
  equal deposits in the same minute stay apart through the balance after each. Amounts are read
  exactly (up to six decimals). The parser checks that the balances form a gap-free chain and
  warns otherwise.
  In the transfer rankings each booking with a member counts as Credits (same weight): a
  positive one (deposit, alliance tax) as sent by the member, a negative one (payout) as
  received. The alliance is not a row of its own.
- **Government:** Herrscherinfo → Staatsform → copy. Stores the game's governments with their
  effects (`techtree.Government`) and the submitter's chosen one (`techtree.MemberGovernment`,
  only replaced by a newer paste; the ruler's name is dropped). A member's current government
  is the newer of this page and their building JSON (`governmentType`). Which buildings a
  government changes, and by how much, is learned from the building JSON of any member with that
  government; the detail page and the path planner apply it ("Für dich"). The page
  `/techtree/staatsformen/` lists governments, learned factors and members.
- **Genetics:** Herrscherinfo → Genetik → copy. The line "Zulässige Kolonisationsgravitation"
  already includes acquired traits; it becomes the submitter's gravity range in the profile
  (`User.gravity_min`/`gravity_max`) unless the profile was changed by hand later
  (`gravity_updated_at`). Empty profile fields mean the game default 0.5 g to 2 g. The trait
  catalogue is parsed but only kept in the paste for now.
- **Fleet:** Flotte → Einheiten verwalten → copy, once per planet with ships. Stores the ships
  on the shown planet (`fleet.FleetSnapshot`, replaced only by a newer copy of that planet;
  ships in flight are not counted by the game) and the member's active flights
  (`fleet.Flight`). The remaining flight time is counted from the clock time "Stand" at the
  bottom of the page (on the day of the paste). Geo surveys on their way show a 🔭 mark with
  member and arrival time in the system view, the scan list and on the planet page until the
  scout arrives, so nobody sends a second one. "Schiffe der Mitglieder" (`/flotte/`) lists
  ships per member, the active flights and the open build orders; like economy data it is
  hidden from guests unless the site settings allow it.
- **Shipyard build orders:** Werft → Schiffe konstruieren, copy the whole page (with or
  without an opened ship). Replaces the member's build orders (`fleet.ShipOrder`); the end of
  production is counted from the paste time, so paste soon after copying. Orders whose ships
  are all finished and none waiting drop off "Schiffe der Mitglieder".
- **Planet detail:** click a planet (e.g. in the solar system view) so its detail view is open
  → copy. Stores the planet type, owner, alliance with HP/HC rank and the planet name, like one
  row of the system view; the points stay as they are (the view shows none). An unknown
  "Besetzungsstatus" leaves the owner unchanged. The geological summary (status, life
  conditions) is kept in the paste but not stored; it does not replace a geo scan.
- **Resources and production:** nothing extra to do; every copied page carries the sidebar of
  the planet that was active while copying. To update a colony, switch to it in the game and
  copy any page. Since about 2026-12-11 the sidebar no longer names the active planet. iudb
  then takes the planet a page names ("Wirtschaftsübersicht von …", i.e. Planetenverwaltung →
  Wirtschaft) among the member's known planets; a member with exactly one known planet (or
  only the home planet from the profile) needs nothing else. Members with several planets copy
  the Wirtschaft page of each colony. That page names the planet but shows no coordinates, so
  it cannot introduce a new colony. A planet is known from: a paste with the full sidebar
  (desktop layout, "AKTIVER PLANET [3:42:3] Homeworld"), the fleet overview (planets with
  ships), the galaxy (system view or planet detail view with the member as owner, matched by
  username), or the home planet in the profile. On the phone a new colony therefore needs one
  paste of its system in the galaxy (or its detail view), then its Wirtschaft page.

- **Galaxy map:** Galaxie → choose a galaxy → copy. Records every system of the galaxy, marks
  discovered systems, stargates and features such as nebulae. "Unbekannt" only means the
  submitter has not discovered the system yet; it never undoes a discovery by someone else.
- **Solar system:** Galaxie → open a system → copy. Stores planet type, object type, owner,
  alliance tag, planet name and points per position. Owners become players, tags become
  alliances. A changed owner is recorded as "besiedelt", "Besitzer gewechselt" or "verlassen",
  and active reservations of a planet that is now colonised end automatically. The central
  object is the line after the caption "Zentralstern" ("STELLARES SYSTEM"; before parser
  version 4 the caption itself was stored). A system in a nebula names it after the positions
  line ("Grüner Nebel"); it becomes the system's feature like on the galaxy map. The effects
  text that follows is not stored. A system view without a nebula keeps the map's feature.
- **Ranking:** Rangliste → Spieler or Allianzen → copy. Player ranking: rank, points, alliance
  and HP/HC per player, plus a points history. The category (Gesamt, Gebäude, Forschung) comes
  from the points column; only the total ranking sets rank and alliance. The game marks the
  own row with a "Du" badge that is copied glued to the name ("SpielerMDu"); the parser removes
  it if exactly one name ends in "Du" (since parser version 2). Alliance ranking: name, members
  and points (total only).
- **Diplomacy:** Allianzen → Diplomatie → copy. Sets NAP and war per alliance. Only pastes by an
  admin, HP or HC are applied. When the counters show the list is complete, NAPs and wars that
  are no longer listed are reset to neutral; a manually set Bündnis stays.

The game shows no date on these pages, so the time of pasting counts as the time of
observation. A paste never overrides data seen later (e.g. on `reparse`).

Geo reports: special properties (e.g. "Gold", "Natürliche Quelle: 15 / h") are combined into
"Natürliche Quelle (15 / h), Gold"; the scan list can filter on them
(`scans/properties.py` reads the names from this text).

Not yet supported: messages other than geo, transport and ship transfer reports (stored as
"unrecognized" so they can be parsed later).

Research requirements name buildings only by their internal name (e.g. `universitaet`). They are
mapped to the building "Universität" via the slug as soon as its page is pasted.

## JSON from the game API (unofficial)

The game front end loads its data as JSON from `api.iceuniverse.de`. The API is undocumented,
and whether players may use it is **not confirmed** (as of 2026-12-10). iudb therefore never
calls it and never accepts cookies or tokens: a member copies a response from the browser's
developer tools (F12 → Netzwerk → request → Antwort) and pastes it like any page, or saves it
as a file and uploads it on the same page ("Oder JSON-Dateien hochladen", up to 10 files at
once, each a UTF-8 JSON object within `IUDB_MAX_PASTE_CHARS`). Every file becomes its own
`Paste`, exactly as if it had been pasted. Supported:

- **`/research`:** all research with category, EVO, FP and resource costs, effects,
  requirements and unlocks. `status: completed` marks the research as owned for the submitter.
  `firstResearcher` (other players) is dropped.
- **`/buildings?planetId=…`:** all buildings with neutral base costs and build time
  (`costDetails.baseCosts` and `baseBuildTimeHours`, falling back to `kosten` and `dauer`;
  `costs` and `buildTimeHours` are the submitter's effective values and are used only as
  "observed" costs when nothing else is there), workers, points, build limit, production
  and upkeep, level table (`levels`, increase per level; for these buildings `baseCosts` are those of
  the next level on the loaded planet, so costs, time, workers and points come from level 1 since
  parser version 5), requirements and unlocks. Requirements
  the tech tree cannot model (`gebaeude_gruppe`, `weitere_komplexe_voraussetzungen`) and the
  developers' source notes are stored as notes. Since parser version 3 the submitter's
  government factors (`governmentType`, `governmentCostFactor`, `governmentTimeFactor`) are
  stored per building as personal cost factors (`techtree.CostFactor`, only replaced by a newer
  paste); the detail page and the path planner apply them for members with that government (see
  "Government" above). Planet features
  (`featureCostFactor`) and the increase per unit (`countAdjustedCosts`) are not applied.
  `effectiveCosts` and other planet values are ignored; `globalCount` > 0 marks the building as owned for the submitter, and since parser
  version 2 the count itself is stored (`OwnedTech.count`, all planets together; a count is
  only replaced by one from a newer paste). The response does not name the planet, so buildings
  cannot be assigned to a planet. The API has no building categories; those from the pasted
  buildings page are kept.
- **`/shipyard`:** the ship catalogue as tech items of kind "Schiff": resource costs, build time
  (`dauer`, also "2 Tage 00:00:00"), crew (`kosten.bevoelkerung`, shown as "Besatzung", not a
  cost), research requirements, the shipyards that can build the ship (`werften`, alternatives,
  so stored as attribute `shipyards` and not as requirements), actions, specials and the value
  groups `daten`, `zivile_daten`, `kampfdaten`, `effektivitaet` and `spionagefaehigkeiten` as
  tables on the detail page. The catalogue values look neutral (round numbers although the
  sample's government changes ship costs); this is assumed, not confirmed. `unlocked` only says
  the research is done and sets no "owned" mark. The submitter's planets, resources, credits and
  build queues (`planets`, `yards`) are ignored.
- **`/ranking/overview`:** player rankings for total, buildings and research, and the alliance
  total ranking. Points are rounded to whole numbers. `isCurrentPlayer` marks the own row.
- **Galaxy list (`galaxies`):** type (`normal`, `chaos`), unlocked, number of systems and
  stargates per galaxy, stored as `universe.Galaxy`. The universe overview uses the number of
  systems as grid size and lists locked galaxies below the grids.
- **Systems of a galaxy (`galaxy`, `systems`):** like the galaxy map page (`galaxy_map`
  records). Visible systems count as discovered, `stargate` as stargate, `nebula_type` becomes
  the feature ("Gelber Nebel"). Invisible systems only mean the submitter has not discovered
  them.
- **Solar system (`positions`):** like the solar system page (`galaxy_system` records) with
  planet type, owner, alliance tag and HP/HC, planet name and building points. Body types get
  the names of the solar system page: `rocky` → Gesteinsplanet, `ice` → Eisplanet, `gas` →
  Gasriese, `asteroid` → Asteroidenfeld, `empty` → Nichts, `electric_storm` → Elektrosturm,
  `space_distortion` → Raumverzerrung, `ion_storm` → Ionensturm, `gravitational_anomaly` →
  Gravitative Anomalie (checked against text copies of the same positions, 2026-12-14/16).
  The scans' `bodyName` ("Gasplanet", "Asteroid") only names types missing there;
  others are left empty with a warning. Occupied positions are "Heimatplanet"
  or "Kolonie". The response also contains the submitter's **geo scan results**
  (`geology_scan_findings`); each becomes a `geo_scan` record with the values of the text
  report. The scan time is cut to seconds, so a scan pasted before as a text report counts as
  duplicate. The API names no central object; a known one is kept.

Items reference each other by **game id** (`kolonie_felsige_planeten`), which often differs from
the name. `TechItem.game_id` stores it. Ids resolved within the same response get their display
name; others become a placeholder named after the id (`kolonie felsige planeten`), which is
renamed or merged into the named item once the research or buildings JSON arrives. The game
uses some ids as aliases (`beste_pornoseiten` vs. `wo_finde_ich_die_besten_pornoseiten`); a
matching name of the same kind wins. Some names exist as research and as building
("Biosphären"); the second item gets the kind as slug suffix (`biosphaeren-building`).

Items last updated from the API carry `attributes.api_import`, and the detail page says the
values are unofficial. A later pasted page clears the mark. Every paste result carries a German
warning that the values are unconfirmed.

Order does not matter, but research first gives nicer intermediate names. The buildings
response is about 340 KB and fits the default `IUDB_MAX_PASTE_CHARS` (500,000); raise it if the
catalogue grows. A paste of the research and buildings JSON takes a few seconds (about 400 items).

## When the game changes a format

1. Put a real copy of the new page into `tests/fixtures/` as a fixture (anonymized, see the
   README there).
2. Write a test that checks the expected values and adapt the parser until it passes. Keep old
   fixtures so old reports keep working.
3. Bump `version` in the parser.
4. After deploying the update: `python manage.py reparse --outdated`.

New, unknown fields in a geo scan automatically go into `extra` and are shown on the planet page.
That way a format change is noticed without losing data.

## Adding a new parser

```python
# ingest/parsers/my_parser.py
from .base import ParsedRecord, Parser, ParseResult, register


@register
class MyParser(Parser):
    key = "my_parser"
    label = "Meine Seite"  # shown to users, so German
    version = 1

    def recognize(self, text):
        return 0.9 if "Eindeutige Überschrift" in text else 0.0

    def parse(self, text):
        return ParseResult(records=[ParsedRecord(kind="my_kind", label="…", data={...})])
```

Then add the module to `MODULES` in `ingest/parsers/__init__.py` and register a handler with
`@handles("my_kind")` in the domain app (example: `scans/handlers.py`). The handler returns an
`Outcome` and must be idempotent, because `reparse` calls it again.
