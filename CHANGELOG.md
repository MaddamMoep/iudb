# Changelog

All notable changes to iudb. The format follows [Keep a Changelog](https://keepachangelog.com/),
versions follow [Semantic Versioning](https://semver.org/). Before 1.0 a minor version (0.x.0) may
contain changes that need attention when updating; the release notes say so.

How to update: [docs/hosting.md, "Updates"](docs/hosting.md#updates).

## [Unreleased]

### Added

- **Forgotten passwords:** an admin creates a link to reset a member's password on the member's
  edit page and sends it to the member. The link is shown once, works once and for 24 hours; a new
  link replaces an older one. Setting the new password ends the member's other sessions and lifts a
  login lockout. Both steps are logged. HP and HC cannot create such links, and neither can an
  admin acting for a member; links for superusers need a superuser. Needs a migration.

- **Joint defense:** the new page "Abwehr" (from "Anflüge" and "Schiffe der Mitglieder"): a member
  enters an expected attack, or a drill to try it out, with planet, arrival, attacker and note. The
  others promise ships from their planets, and iudb shows who has to leave by when and who is
  already on the way. The start page reminds everyone and names the member's own latest departure.
  An incoming fleet can be taken over with one click. New MCP tool `defense_plans`. Combat values
  are not known yet, so iudb does not say whether the defense is enough.
- **Attack plans:** the new page "Angriffspläne" (from "Abwehr" and "Schiffe der Mitglieder"): a member
  plans an attack on a planet in one or more waves, each with its own arrival. The others promise ships
  per wave, and iudb shows between which times each has to leave so that all arrive within the plan's
  window (15 minutes by default), and marks flights that miss it. The page also shows what is known of
  the target: owner, age of the data, who has it in sight, which telescope would help if nobody has, and
  other planets of the owner and the alliance nearby. The start page names the member's own latest
  departure. All members see the plans, guests never. iudb only plans and does not judge the strength.
- **Build plans:** the new page "Ausbaupläne" (from "Planer"). A member collects several goals in an
  order, e.g. a research, then "3 × building Y on 3:42:3" or a storage of level 5. iudb adds the missing
  prerequisites, leaves out what is there or under construction, and sums costs, research points and
  build time, next to stock and production of all planets. Goals are ticked off by the pasted pages or by
  hand. A plan marked "Neustart" starts from nothing. Only the member, HC, HP and admins see a plan.
- **Team goals:** the new page "Teamziele" (from "Planer"). Admins, HP and HC set a goal for all members or
  for a number of them ("2 members with a shipyard"), with a date. Members take one on or are assigned;
  everyone sees who is how far, and the start page lists the member's own open goals. The page shows
  which resources are missing, for admins, HP and HC for all members together.
- **Order what is missing:** a build plan and the team goals open a new order with the missing
  resources filled in.
- **Userscript in the member list:** the new column "Script" shows who uses the userscript and in
  which version; outdated versions are highlighted, the tooltip names the last delivery. The script
  reports its version from 1.7.0 on, older ones appear as "≤ 1.6.1". Members should update it.
- **Rating "herausragend"** above "sehr gut", for the much better planets expected in the chaos
  galaxies: from 500 points, adjustable in the settings. The filter "sehr gut" is now "sehr gut+"
  and includes it. If you raised the threshold for "sehr gut" to 500 or more, raise the new one too.

### Fixed

- **Tech tree keeps the newest values:** processing an older text again (`reparse`) no longer
  overwrites costs, durations, requirements and other values from a newer text; it only fills gaps.
- **Costs of buildings with levels** (storages, bunkers, Kolonisationszentrum) are those of level 1.
  The game's building list names the costs of the next level on the planet it was loaded for, so the
  stored costs changed with every list. The table "Ausbaustufen" still has all levels. After the
  update run `manage.py reparse --outdated` once.
- **`reparse` with SQLite** no longer fails with "database is locked" when a member saves something
  while more than 200 texts are processed.

## [0.5.0] - 2026-12-29

### Updating from 0.4.0

- Migrations run on start as usual. One shortens the stored results of all texts, another takes
  over the new default points for special properties where the old defaults were unchanged. Make a
  backup first (`manage.py backup`).
- Then run these once, in this order:
  1. `manage.py reparse --outdated`: many parsers have a new version. This links players to their
     id in the game, so renamed players keep their score history, and fills the alliances' score
     history from stored rankings.
  2. `manage.py reparse --parser api_system` and `manage.py reparse --parser alliance_treasury`:
     correct known homeworlds and count treasury payouts for the member who got the credits.
  3. `manage.py reparse`: reads texts that were not recognized so far.
- `manage.py cleanup` now also repacks the pasted texts: it stores each one as its differences to a
  similar earlier text (about 10× smaller again). The first run takes about a minute per 8,000
  texts. The admin search no longer looks into the texts. Before going back to an older version,
  run `manage.py migrate ingest 0003`, which restores the full texts.
- With SQLite, run `VACUUM` once after that first run to shrink the file (docs/operations.md,
  "Data growth").
- `IUDB_BACKUP_KEEP` now counts days: every backup run writes a file of its own.
- Members with the userscript should update it (version 1.6.1) from the paste page.

### Added

- **Incoming fleets:** the new page "Anflüge" (from "Schiffe der Mitglieder") lists fleets of other
  players on their way to the members' planets, with arrival, origin, the owner of that planet,
  mission and diplomacy, and the warning time of each planet. Fleets from outside the own and
  allied alliances show on the start page, with a link to who can help in time. The data come
  with the userscript; the game names no ships. New MCP tool `incoming_fleets`. No hostile fleet has
  been seen yet, so that part is untested with real data.
- **Ships in the build queue:** "Bauschleifen der Mitglieder", the planet page and the MCP tool
  `member_constructions` show the ship orders of each planet: how many are left, when the next one
  is done and when all are (waiting ships estimated with the same build time).
- **Scan list:** two tick lists "Muss" and "Ohne" filter by special properties: only planets that
  have all ticked ones, or none of them (e.g. Gold, but no Instabiler Kern). The lists come from the
  stored scans and include the nebulae. They work with saved filters, the CSV export and the MCP
  tool `search_scans`.
- **Flight times:** the new page "Wer kann bis wann dort sein?" (from "Schiffe der Mitglieder") computes for a
  target planet how long the members' ships need, when they arrive if they start now and when they
  must leave for a wanted arrival. Direct flights within a galaxy only.
- **Systems to refresh:** the new page "Auffrischen" under Universum lists the systems in a member's
  (or the alliance's) visibility range whose system view is old or missing, oldest first, and who
  else sees them. The start page shows how many there are.
- **Visibility range:** iudb computes which systems the members see in the game, from their planets
  and active Sternwarten, telescopes and control centers. New filter "Sichtweite" (for me, for the
  alliance) in the scan list, the list without geo scan and the player list, a map colouring, the
  range per planet on "Planeten der Mitglieder", and who sees a system on its page. The MCP tools
  `search_scans` and `unscanned_planets` take `visible`, `solar_system` names `visible_to`.
- **Enemies and friends:** admins, HP and HC can mark a single player as Feind or Freund with a note,
  apart from the diplomacy of the alliance. The mark shows in the player list, on system, player and
  alliance pages and in the MCP tools `find_player` and `solar_system`. The player list counts the
  players per mark and diplomacy status and filters by them with one click.
- **Acting for a member:** admins can use iudb as another member for an hour ("als … handeln" in
  the member list), e.g. to paste pages or to create and confirm orders for someone who is away.
  The audit log names both, and the member sees a note on the start page. The member's password,
  access tokens and connected assistants stay closed (docs/operations.md, "Acting for a member").
- **Deliveries on their way:** the new page "Unterwegs" under Bestellungen lists the members'
  transports and ship transfers that have not arrived yet, with cargo, receiver and arrival. Open
  orders show what is on its way to them. The cargo comes from the userscript (`/fleet/flights`);
  a flight only counts as a delivery once its transport report arrives.
- **Player activity:** iudb estimates from the rankings whether a player still plays (active,
  quiet, probably inactive). The player list shows it and can filter and sort by it, the player
  and alliance pages add the gain of the last 24 and 72 hours. `find_player` and the members in `get_alliance` show it with the gain
  of the last 24 and 72 hours, `find_player` also the score history, and the new MCP tool
  `inactive_players` lists players without a gain by region, alliance and diplomacy. The limits
  are `IUDB_ACTIVITY_ACTIVE_HOURS` and `IUDB_ACTIVITY_INACTIVE_HOURS`; see docs/operations.md.
- **Renamed players** are recognised by their id in the game (ranking JSON) and keep their planets
  and score history.
- **Homeworlds:** when a system view shows a scanned planet as a new player's homeworld, its values
  change to those of every homeworld (100 %, 1 g, moon). The old scan stays in the list, and a new
  scan replaces the values.
- **Offers:** the provider (or an admin, HP or HC) can name the recipient of an offer when the
  member did not claim it, also after the offer was marked as given away.
- **System views:** a system opened in the game with the userscript counts as up to date again even
  if nothing changed, once its stored view is older than 6 hours. Userscript 1.5.0.
- **Build queues and buildings per planet:** the new page "Bauschleifen der Mitglieder" shows build
  slots, buildings in construction and when slots free up; "Gebäude der Mitglieder" and the planet
  page show the buildings per planet. MCP tools `member_constructions` and `member_buildings`.
- **Claiming surveys:** members mark a planet they are going to survey, so two do not fly to the same
  one. Surveys on their way show as well, with the time of the result.
- **Transport calculator:** how many transporters an amount needs, from the cargo capacities of the
  known ships and the space each resource takes.
- **Rating:** special properties and gravity count by the effects the game describes, with new
  default thresholds for "sehr gut" and "mittel" (325 / 225); see docs/rating.md.
- **Transfer rankings:** bookings of the alliance treasury count, and admins set on "Schiffe im
  Ranking" how each ship type counts.
- **Rankings:** the change since the previous ranking, and a score history for alliances.
- **Economy:** credits per planet with tax and welfare; the credit balance counts once per member.
- **Planet page:** start and current densities from the game API of an own planet.
- **Tech tree:** required buildings that another building can stand in for ("oder").
- **MCP tools** `solar_system`, `transfer_ranking` and `alliance_treasury`.
- **Monitoring:** the footer and `iudb_info` name the commit, and `/metrics` reports when the
  userscript last delivered a page.
- **Switching databases:** `manage.py copy_database` moves an installation from SQLite to
  PostgreSQL (or any other way round) and compares every field afterwards. New are also
  `docker/backup_postgres.sh` for daily dumps and the optional `compose.postgres-exporter.yaml`
  for database metrics; see docs/operations.md.

### Fixed

- **Geo scans:** a report copied without its heading is read from its line "Koordinaten: …"
  (parser version 7).
- **Userscript:** pages of a player other than the owner of the access token are refused instead of
  being stored for the wrong member (script 1.6.1).
- **Economy page:** a copy without the sidebar is recognised. Its resources are only stored if the
  copy names the active planet or the member has a single one.
- **Orders:** a transport between a member's own planets no longer counts as a delivery on their
  own order.
- **Rankings** are processed 4 to 10 times faster.
- **Research and building lists** from the game are processed 8 to 20 times faster when little
  has changed. This also avoids "database is locked" errors when several members send pages at once.
- **Rankings:** a text copy of a ranking that is already stored no longer adds a second entry to
  the score history.
- **Offers:** a claim made after the transport or ship transfer report was pasted never got the
  report, so a ship in it did not count in the rankings. It is now linked when the claim is made,
  if the report is newer than the offer.
- **Transfer rankings:** a payout of the alliance treasury ("SpielerB → SpielerA") counted for
  a name "SpielerB → SpielerA" instead of the member who got the credits. It now belongs to the
  receiver (SpielerA); the one who paid it out only confirmed it. The treasury list still shows
  both names. Payouts from the game API are named the same way (`api_treasury` version 2). The
  totals per member on the treasury page and in the MCP tool `alliance_treasury` follow the same rule.
- **Ship transfer reports:** a failed hand-over ("Schiffsübergabe nicht möglich – Rückflug",
  e.g. to a foreign planet) was stored as "teilweise erkannt: Empfänger fehlt". It is now
  recognised as failed with its reason and books nothing (parser version 2).
- **Solar systems:** a copy that starts below the heading "Sonnensystem 2-86" (at "Zentralstern"
  or only at "System 2-86") was not recognised. It is now read from the "System" line; without
  the central object in the copy, the stored one stays (parser version 5).
- **Ships:** a copy of only the opened ship panel in the shipyard (without "Zurück zur
  Schiffsübersicht") was not recognised. It is now read like the whole page (parser version 3).

## [0.4.0] - 2026-12-22

### Updating from 0.3.0

- Migrations run on start as usual (absences, access tokens, OAuth, shipyard orders and slots,
  ship transfers, new settings, research points per planet).
- Run `manage.py reparse --outdated` once: several parsers have a new version (planet status,
  buildings, research dialog, ship, ranking and some JSON responses of the game). Then run
  `manage.py reparse` without options: it re-processes texts not recognized so far, such as
  JSON of the alliance pages pasted before this version.
- Check the new settings: "Bookmarklet … erlauben" and "Userscript … erlauben" are on by
  default, "MCP-Zugang … erlauben" and "KI-Assistenten dürfen auch schreiben" are off. The
  MCP server needs iudb on a public HTTPS address for connectors such as claude.ai.
- Optional limits in `.env`: `IUDB_CAPTURE_PER_MINUTE`, `IUDB_MCP_PER_MINUTE`,
  `IUDB_OAUTH_REFRESH_DAYS` (see `.env.example`).

### Added

- **Absences:** members enter "abwesend vom … bis …" with an optional note; admins, HP and HC
  also for others. New page "Abwesenheiten" under Mitglieder and a column in the member list.
  Guests do not see them.
- **Bookmarklet "An iudb senden":** sends the open game page to iudb with one click instead of
  copying and pasting; a small iudb window shows the result. Instructions for PC, Android and
  iOS on the paste page. Tested with the real game on the desktop and in Chrome for Android.
- **Userscript (passive capture):** in the member's own game tab it forwards what the game
  loads anyway when the member opens a view: research, buildings, shipyard, ranking, galaxies,
  solar systems, planet status, fleet with flights and fleet reports. No own requests to the
  game, no clicks. Personal access tokens in the profile (shown once, revocable, logged).
  Tampermonkey or Violentmonkey on the PC; on phones Firefox for Android with Violentmonkey or
  the Safari app "Userscripts" (untested).
- **Userscript, alliance and ruler** (script 1.2.0): also the member list, diplomacy, the
  alliance treasury with transactions and taxes, government and genetics. Ranks and diplomacy
  are taken over only from admins, HP and HC, as with pasted pages. An entry of the treasury
  sent by the userscript and pasted from the page is stored once.
- **Geo scans from fleet reports:** a geological survey in the fleet reports the userscript
  forwards becomes a geo scan; opening the list of reports is enough. The same scan from the
  text report, the system view or the fleet report is stored once.
- **MCP server for AI assistants** (`/mcp`, see docs/mcp.md): members ask iudb from an AI
  assistant (tested with Claude Code and claude.ai) with their own rights: geo scans, planets,
  unscanned planets, players, alliances, absences, orders, offers, economy, members' ships and
  the tech tree path. Connect
  with a personal token or through OAuth (iudb is its own authorization server, with a consent
  page and the connected assistants in the profile). Off by default.
- **MCP write tools:** with the second setting, an assistant may paste a game page, reserve and
  release planets, book a delivery on an order and claim from an offer, in the member's name and
  logged like on the pages. Off by default; never for guests.
- **Ship transfer reports** ("Schiffsübergabebericht"): pasted like a transport report, stored
  once with the ships and the unloaded resources, and booked on ship claims and ship orders. In
  the transfer rankings a ship counts with its build costs, but only when it settled an order or
  a claim.
- **Transports:** what a transport carried and nothing booked yet can be assigned to an open
  order of the receiver by hand under "Letzte Transporte".
- **Shipyard:** the build orders of the shipyard page and the shipyard slots from the shipyard
  JSON, listed under "Schiffe der Mitglieder".
- **Solar systems:** a stargate from the game API (no positions) is recognized.

### Changed

- **Resources on the phone:** a new colony is now known from the galaxy (system view or planet
  detail view with the member as owner) and from the fleet overview, not only from a desktop
  copy with the full sidebar. A Wirtschaft page of a planet iudb does not know yet says what to
  paste.
- **Resources:** the start page names the active planet with coordinates ("PLANETENÜBERSICHT"),
  also on the phone, so a copy of it is stored for the right colony. The desktop sidebar that
  shows only "Heimatwelt" or "Kolonie" and the name is matched by that name.
- **Economy overview:** a member with several planets is shown as one summary row (sums, oldest
  snapshot, FP/h); the ▸ button opens the planet rows. Without JavaScript all rows stay visible.
- **Transfer rankings:** transports between a member's own planets are left out; they stay in
  the list of recent transports.
- **Transports:** a report fills the receiver's open orders at the target planet oldest first,
  also with several open orders there. The requester may delete deliveries a report booked on
  their order.
- **Paste page:** after submitting, the empty form is shown again with the results, so the next
  page can be pasted right away.
- **Player list:** players with equal points are sorted by rank, names without regard to case.

### Fixed

- **Buildings page:** "Vorhanden: 0" no longer removes a building from the member's owned items
  (the page counts the active planet only). Marks lost that way come back with the next building
  JSON or a copy of the buildings page of the planet that has them.
- **Offers list:** each open offer has an "annehmen" button that jumps to the claim form.
- **Shipyard copy:** label and value on separate lines (copy of 2026-12-18) are read again, so
  costs, crew and ship tables are no longer lost.
- **PostgreSQL:** transport reports failed when locking claims and deliveries.
- **Research points:** the game API gives the rate of one planet; a colony without research no
  longer sets the member's rate to 0. The rates of all planets are summed.
- **Ship names:** a ship transfer from the game API no longer renames the ship of the same
  transfer pasted as text, when the tech tree knows the ship only as prototype research.
- **Ranking:** the bookmarklet's copy (column headers in capitals) is recognized.
- **Tech tree history:** text pages and the game API no longer undo each other on every paste
  (defense unlocks in the research dialog, "Planet mit Mond" of the Mondbergwerk).

## [0.3.0] - 2026-12-18

### Updating from 0.2.0

- No migrations.
- Run `manage.py reparse --all` once. It reads the game's compact sidebar in all pastes since
  about 2026-12-11, recognises planet detail views pasted before this version, and updates the
  parsers with a new version (geo reports, buildings, solar system JSON).

### Added

- **Tech tree:** ships from the shipyard: the JSON of the game's `/shipyard` response or a text
  copy of an opened ship gives costs, build time, crew, research requirements, shipyards,
  actions and the value tables, shown on the tech item page.
- **Geo scans:** page "Noch nicht gescannt" (link above the scan list) lists the known planets
  that can be geo-scanned but have no scan yet, with filters on galaxy, system range, planet
  type and occupancy, plus owner, reservation, survey on its way and the age of the system view.
- **Universe:** orange nebulae get their own colour.
- **Transfers:** a balance ranking (sent minus received, in points and per resource) next to
  the rankings of senders and receivers.
- **Economy overview:** sort by member, any resource (production per hour), research points or
  "Stand" (a second click reverses the order). The "Stand" is coloured by age: green up to two
  days, yellow up to four, red after that.
- **Pasting:** a hint on the paste and result page while iudb knows none of the member's
  planets, since the sidebar of the game no longer names it.
- **Pasting:** the detail view of a planet is recognised; it updates the planet type, owner,
  alliance, HP/HC rank and planet name like a row of the system view.

### Changed

- **Geo scans:** the ice amount column, filter and CSV field are gone; the game removed
  "Natürliches Eisvorkommen" from geo reports. Older scans keep the value on the planet page.

### Fixed

- **Geo reports:** several reports copied in a row no longer take the page frame glued to their
  last line for special properties; an open tooltip in the special properties no longer hides
  the property; "Keine weiteren besonderen Eigenschaften." is no longer stored as a special.
- **Solar system JSON:** every body type gets its name (asteroids, gas giants, empty positions,
  storms, ion storms, gravitational anomalies) instead of a warning.
- **Buildings:** the Sternwarte effect reads "Sichtweite: +4 Systeme in jede Richtung …" instead
  of two separate effects.
- **Resources and production:** the game shows the sidebar in a compact layout since about
  2026-12-11 (name, rate and amount on separate lines, no active planet). iudb read only one
  resource from it and dropped the rest. The planet is now taken from the page ("Wirtschafts-
  übersicht von …") or, for a member with a single known planet, from that planet.

## [0.2.0] - 2026-12-16

### Updating from 0.1.0

- Migrations run on start as usual.
- Add `manage.py repeat_orders` to the daily cron job (see docs/operations.md), otherwise
  recurring orders are not created.
- Run `manage.py reparse --parser galaxy_system` once to fill in the central objects of the
  solar systems.

### Added

- **Universe:** map colouring "Scanfortschritt": per system, how many of the free planets that
  can be geo-scanned have a scan. Planet types in nebula systems are marked with the nebula's
  colour in the system view and the geo scan list.
- **Geo scans:** filters on iron, chemistry and ice density, ice amount and a gravity range; the
  filters of the table columns sit in a row under the column headings.
- **Members:** play styles Chemie-Buddler, Eisen-Buddler, Eis-Wasser-Buddler, Monarch and Wandler.
- **Offers** ("Angebote", next to the orders): members offer resources or ships; others claim
  part of it for one of their planets, the provider marks claims as sent.
- **Recurring orders:** an order can repeat every few days with the same lines. **Needs a
  daily cron job** `manage.py repeat_orders` (see docs/operations.md); add it to the existing
  backup and cleanup job.
- **Transfer ranking:** the transfer page ranks senders and receivers by points (amount ×
  weight of the resource); admins set the weights in the settings.
- Pasted transport reports mark matching offer claims as sent (same provider, receiver and
  target planet, full quantity) before the rest is booked on an order.

### Changed

- **Orders and offers:** energy can be ordered and offered; it can be transported in the game.
- **Order and offer forms:** resources sit in a compact grid; ships are chosen from a list,
  one row per ship, and "+ weiteres Schiff" adds rows. Resources that only old parser versions
  left behind no longer appear.
- **Pasting:** a text that was pasted before is processed again instead of only being reported
  as known. This restores deleted scans and records whose handler did not exist yet.

### Fixed

- **Solar system page:** the central object was stored as "Zentralstern" (the caption) instead
  of the object itself; the nebula of a system is now read from the page. A migration clears
  the stored caption; after updating, run `manage.py reparse --parser galaxy_system` to fill in
  the central objects, also for systems with a newer API view (which names none).

## [0.1.0] - 2026-12-15

First release. IceUniverse is in alpha, so expect parsers to change with the game; iudb stores
every pasted text raw and can parse it again after an update (`manage.py reparse --outdated`).

### Added

- **Members:** registration by invite link only, roles admin / member / guest (read-only), in-game
  ranks HP / HC / Mitglied from the alliance page with member management for HP and HC, login
  lockout after failed attempts, audit log, play style in the profile, overviews of the
  members' planets and buildings.
- **Pasting:** recognises the game pages on its own and stores the raw text first. Supported:
  geological survey reports, research and building pages, galaxy maps and solar systems,
  rankings, diplomacy, alliance members and treasury, government, Genetik, fleet overview,
  transport reports, the planet status sidebar and JSON exports from the game API.
- **Geo scans:** list with filters, sorting, score and rating tier (configurable), history per
  planet, CSV export, saved filters, colonisable gravity range per member, highscore of
  submitted scans and system views.
- **Tech tree:** items with costs, requirements and unlocks, as a list and as a graph, change
  history after game updates, owned research and buildings per member, path planner with total
  costs and research duration.
- **Universe:** galaxy overview by age of the last view or as a political map, statistics per
  galaxy and alliance, system pages, player and alliance lists, diplomacy, ownership history,
  reservations of free planets.
- **Orders and economy:** orders of resources and ships with partial deliveries, stock and
  production per planet, transfer statistics from transport reports, alliance treasury with tax
  statements.
- **Fleet:** members' ships per planet and active flights.
- **Operations:** Docker image for amd64 and arm64 on `ghcr.io/n4cer/iudb`, SQLite (default),
  PostgreSQL or MariaDB/MySQL, `manage.py backup` and `cleanup` with retention periods,
  compressed storage of large texts, health check, optional Prometheus metrics and logfmt audit
  lines, layout for phones.
- **Documentation:** hosting guide for first-time operators, installation, operations, parsers.

[Unreleased]: https://github.com/n4cer/iudb/compare/v0.5.0...HEAD
[0.5.0]: https://github.com/n4cer/iudb/releases/tag/v0.5.0
[0.4.0]: https://github.com/n4cer/iudb/releases/tag/v0.4.0
[0.3.0]: https://github.com/n4cer/iudb/releases/tag/v0.3.0
[0.2.0]: https://github.com/n4cer/iudb/releases/tag/v0.2.0
[0.1.0]: https://github.com/n4cer/iudb/releases/tag/v0.1.0
