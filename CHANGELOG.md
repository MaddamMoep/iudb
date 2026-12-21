# Changelog

All notable changes to iudb. The format follows [Keep a Changelog](https://keepachangelog.com/),
versions follow [Semantic Versioning](https://semver.org/). Before 1.0 a minor version (0.x.0) may
contain changes that need attention when updating; the release notes say so.

How to update: [docs/hosting.md, "Updates"](docs/hosting.md#updates).

## [Unreleased]

### Added

- Member absences: members enter "abwesend vom … bis …" with an optional note; admins, HP and
  HC also for others. New page "Abwesenheiten" under Mitglieder and a column in the member
  list. Guests do not see them. Needs a migration.

- Bookmarklet "An iudb senden": sends the open game page to iudb with one click instead of
  copying and pasting; a small iudb window shows the result. Instructions for PC, Android and
  iOS on the paste page. Can be switched off in the settings. Needs a migration.

- Ship transfer reports ("Schiffsübergabebericht"): pasted like a transport report, stored once
  with the ships and the unloaded resources, and booked on ship claims and ship orders. In the
  transfer rankings a ship counts with its build costs, but only when it settled an order or a
  claim; other hand-overs are only listed. Needs a migration.
- Transport and ship transfer reports also link a matching claim that was already marked as
  sent by hand, and a delivery the sender booked by hand on a matching order, so a ship in it
  counts in the rankings and the goods are not booked twice.

### Changed

- Resources on the phone: a new colony is now known from the galaxy (system view or planet
  detail view with the member as owner) and from the fleet overview, not only from a desktop
  copy with the full sidebar. A Wirtschaft page of a planet iudb does not know yet says what to
  paste.
- Resources: the start page names the active planet with coordinates ("PLANETENÜBERSICHT"),
  also on the phone, so a copy of it is stored for the right colony. The desktop sidebar that
  shows only "Heimatwelt" or "Kolonie" and the name is matched by that name. The own planets
  under "AUSBAUSTATUS" help to find the planet by name and show that a member has several
  (parser version 4).
- Economy overview: a member with several planets is shown as one summary row (sums, oldest
  snapshot, FP/h); the ▸ button opens the planet rows. Without JavaScript all rows stay visible.

### Fixed

- Buildings page: "Vorhanden: 0" no longer removes a building from the member's owned items.
  The page counts the active planet only, so a copy from a colony removed the buildings of the
  home planet (parser version 5). Marks lost that way come back with the next building JSON or
  a copy of the buildings page of the planet that has them.
- Offers list: members could not find how to claim an offer. Each open offer now has an
  "annehmen" button that jumps to the claim form, and the items link to the offer instead of the
  tech tree.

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

[Unreleased]: https://github.com/n4cer/iudb/compare/v0.3.0...HEAD
[0.3.0]: https://github.com/n4cer/iudb/releases/tag/v0.3.0
[0.2.0]: https://github.com/n4cer/iudb/releases/tag/v0.2.0
[0.1.0]: https://github.com/n4cer/iudb/releases/tag/v0.1.0
