# Plan

Ideas, user feedback and open topics for iudb. One section per topic. When a topic is done,
note the commit or PR and move it to "Done"; drop it if it is rejected (with a short reason).

Status values: `idea` (not yet evaluated), `open` (agreed, not started), `in progress`,
`blocked`, `done`, `rejected`.

## Milestones

Draft (2026-12-18). Versions until IceUniverse leaves its alpha; until then every release is a
GitHub pre-release. Topic names refer to the sections under "Open". A milestone is released when
its topics are done; topics may move if the game changes or a copy is missing. Game changes
that break a parser are fixed at any time and released as a patch version (0.x.y).

### 0.3.0: Fixes and small improvements

Released 2026-12-18 as v0.3.0: planet detail view, compact sidebar (planet
found without coordinates), orange nebula, hint on the paste page when no planet is known,
Sternwarte effect, sorting and age colours in the economy overview, net balance in the transfer
ranking. Also on `main`: the page "Noch nicht gescannt" (pull request #7).

### 0.4.0: Members and everyday use

Released 2026-12-22 as v0.4.0:

- Member absences (done)
- Send a game page to iudb with one click (done; tested with the real game on the desktop and
  in Chrome for Android on 2026-12-22)
- Passive capture while playing (done; tested with the real game in Chrome and Tampermonkey)
- MCP server: ask iudb from an AI assistant (done: read-only tools, OAuth and write tools; works
  in Claude Code and claude.ai)
- Better use on mobile devices (done; tried on Android, not every page)

Moved out of 0.4.0 on 2026-12-22, open until someone can test or the data exists:

- Phones: iOS (Safari, bookmarklet and the app "Userscripts"), Firefox for Android, the
  userscript on any phone; checklist in `docs/mobile.md`.
- MCP clients other than Claude Code and claude.ai (Claude Desktop, the Claude apps, ChatGPT).
- Record failed scans: needs a failed survey; the fleet reports now warn with its fields once
  the userscript sees one.

### 0.5.0: Complete the game data

Prepared 2026-12-29 as v0.5.0:

- Import JSON from the game API: the responses the game loads are read (done, new ones as they come)
- Economy and logistics: incoming deliveries (done)
- Calculators: transporters for an amount (done)
- Alliance treasury and ship values in the transfer ranking (done)
- Claim planets for a geo survey (done)
- Taken from 0.6.0: visibility range, property filter "Muss" and "Ohne" (both done)
- Added: systems to refresh, player activity, enemies and friends, acting for a member, flight times,
  incoming fleets (done)

### 0.6.0: Rating and defense

- Review the geo scan rating: check the weights in the game, write the rules down
- Joint defense against a visible attack: joining in, combat values
- Calculators: ship class effectiveness, once the values of a warship are known
- Wars and war statistics, first part: war overview from diplomacy and rankings

### 1.0.0: End of the alpha

Released when IceUniverse leaves its alpha (or iudb is stable enough to call it so):

- All parsers checked against copies of the release version of the game; outdated formats of
  the alpha removed where nothing stored depends on them
- Upgrade path from every 0.x release tested; docs (hosting, operations, parsers) up to date
- First release that is not marked as pre-release

### After 1.0 or when the game offers it

These depend on features the game does not have yet; they get a version once it does:

- Military features (fleets, combat, espionage)
- Raids and raid statistics (needs raid or combat reports from the game)
- Wars and war statistics, second part: battles, raids and losses per war
- Fetch reports through official share links
- Sitter orders without logins (only if the game allows sitting)
- Reset at round end (only if the game gets rounds)

## Open

### Review the geo scan rating

- **Status:** in progress (game values adopted 2026-12-23; tier thresholds still to check)
- **Source:** maintainer, 2026-12-09
- **Area:** `scans` (`scans/rating.py`, `scans/filters.py`, `SiteSettings`)

Goal: check whether the rating fits the game. Decide which values should lead to which rating,
then write the rules down (in `docs/` and as help text on the scan pages).

Done (2026-12-09), described in [docs/rating.md](docs/rating.md):

- New score ("Punkte") modelled on the iwdb (see below): densities + life conditions / 4 + moon +
  special properties. Moon and special points are site settings. Sortable, filterable
  ("Punkte ab"), in the CSV export, with a breakdown on the planet page and in the tooltip.
- The tier ("sehr gut" / "mittel" / "schwach") is derived from the score with point thresholds
  (defaults 250 / 150, site settings) instead of life conditions; at first it was based on life
  conditions only, which contradicted the score (e.g. 292 points but "schwach").
  "Eisquelle" stays a separate mark for ice planets without life conditions.
- The tier filter follows `rate()`; new filter "schwach".
- Explanation box "So wird bewertet" on the scan list.
- `manage.py rating_stats` shows the score distribution to choose the thresholds.

Done (2026-12-23), from the game's geology help (`/game-help/geology`), see docs/rating.md:

- Special points follow the effects the game describes: Asteroidengürtel +40, Gold +30,
  Ureinwohner +10, Natürliche Quelle +5, Toxisch and Radioaktiv −30, Planetarer Ring and
  Instabiler Kern −50; Alte Ruinen and Wenig Rohstoffe 0 (the latter is in the densities already).
  Migration `core` 0012 takes them over where the old defaults were unchanged.
- Gravity counts by the genetics it needs ("Genetik" tab): 0.5 g to 2 g is neutral, otherwise
  −10 points per genetics point (below 0.5 g −20, up to 5 g −70, up to 12 g −120; above 12 g
  "nicht besiedelbar"). Points per GP are a setting. (The first version, −20 per g above 1 g,
  was replaced the same day after maintainer feedback.)
- Nebulae give no points (their generation effects are in the scanned values), but the scan list
  and the planet page show them with their effects.
- The weights stay (iron and chemicals full, ice density half, life conditions a quarter): the
  game names no values to compare them with. The natural ice amount (`ice_amount`) is gone from
  the game (2026-12); older scans keep the value on the planet page.

Still open:

- Done 2026-12-23: tier thresholds 325 / 225 instead of 250 / 150, set in production and as new
  defaults. `rating_stats` on 368 production scans (median 277, 25 % at 224, 75 % at 320) gave
  63 % "sehr gut" with the old values; now 22 % / 52 % / 25 %. Check again when the game or
  the rating changes.
- Done 2026-12-30: new tier "herausragend" from 500 points for the chaos galaxies (maintainer).
  Provisional: check the threshold with `rating_stats --galaxy <n>` once chaos planets are scanned.
- Does one score fit all uses, or are separate ratings needed (settlement vs. resources)?

Reference: rating of the old iwdb (`rating()` in `includes/function.php`, identical in the
local archive r281 and in GitHub Olias/iwdb):

```
Rohstoffe = Eisengehalt + Chemievorkommen + Eisdichte / 2 + Lebensbedingungen / 4
Teiler    = Gebäudekosten × Gebäudedauer × Schiffskosten × Schiffsdauer   (0 → 1)
Rating    = Rohstoffe / Teiler + Besonderheiten
```

Specials: Asteroidengürtel +40, Gold +30, roter Nebel +30, Mond +25, gelber/grüner/violetter
Nebel +15, blauer Nebel +10, Ureinwohner +5, mystische Quelle +5, instabiler Kern −50,
planetarer Ring −50. The number was coloured by life conditions only: red < 75 %, yellow
75–95 %, green ≥ 95 %. IceUniverse reports have no cost or duration modifiers, so iudb has no
divisor.

### Import JSON from the game API

- **Status:** in progress (research, buildings, ranking, galaxy list, systems, solar system with
  geo scans and file upload done, 2026-12-10; shipyard catalogue done, 2026-12-16)
- **Source:** user, 2026-12-10, based on observations of the game front end
- **Area:** `ingest/parsers/api_json.py`, `techtree` (`TechItem.game_id`)

Members paste or upload JSON responses of `api.iceuniverse.de` (`/research`,
`/buildings?planetId=…`, `/ranking/overview`, galaxy list, systems of a galaxy, solar system)
copied from the browser's developer tools. iudb never calls the API and
accepts no cookies. See `docs/parser.md`.

Open:

- **Permission:** whether using the API is allowed is not confirmed. Ask the operator. If it is
  not allowed, remove the parsers (stored pastes stay and are shown as unrecognized after
  `reparse`).
- The level of detail may change at any time (alpha); the parsers are tolerant, but expect to
  bump their versions.
- Not yet: `/planet`, `/planets`.
- Shipyard (`api_shipyard`, 2026-12-16): the first sample only has five civil ships and no
  shipyard of its own (`yards` empty). Open: are `kosten`/`dauer` neutral values? Only
  Kommunismus has ship bonuses (−10 % Schiffsbauzeit, −5 % Schiffsbaukosten, see the
  government page); Demokratie (the first sample) and Diktatur (a second JSON) have none, and
  both show the same costs and build times for all five ships. The text copy of an opened ship
  (`ship_info`) shows the same numbers and says "Katalogwerte ohne individuelle Baukosten- und
  Bauzeitboni.". A JSON from a Kommunismus member would settle it. Also open: personal ship
  costs per government on the detail page.
- Shipyard build queue (2026-12-18, a second Demokratie sample with KIS-01 in production): the
  JSON only has the capacity per shipyard (`yards`: `planetId`, `yardType`, `slots`,
  `occupied`, `available`), no orders. The orders are only on the text page above the ship list
  ("Bauaufträge 1 im Bau · 0 wartend"; per order the ship, "planet · shipyard", "Auftrag #21",
  Bestellt/Fertig/Im Bau/Wartend and the time left per ship, "1 T 23:57:50"). Parsed since
  2026-12-18 (`shipyard`, and `ship_info` version 2 with an opened ship; shown on "Schiffe der
  Mitglieder"). Open: how waiting ships and orders on other planets look (assumed: the page
  lists the orders of all planets, so a newer page replaces all orders of the member; check
  with a member who has several planets; a copy of 2026-12-19 with two planets only had a
  shipyard on the home planet, so it does not settle this). The shipyard slots of the JSON (`yards`) are stored
  and shown as "Werftplätze" since 2026-12-18 (`api_shipyard` version 2); the JSON names the
  planet by id and name only, so the slots are not linked to coordinates.
- Solar system JSON: the text label for colonies other than the home world is assumed to be
  "Kolonie". The text view of a system with a colony shows "Kolonie" (2026-12-19); the JSON
  with a colony is not seen yet.
- Done 2026-12-13: summary page "Techtree-Änderungen" (`/techtree/aenderungen/`) lists the
  `TechItemRevision` entries grouped by pasted text, newest first, with readable lines
  (costs per resource, added/removed requirements); texts that only created items are hidden
  unless `?neu=1`.
- Text pastes of a name that exists as research and building ("Biosphären") now go to the item
  of the matching kind, but an older database may already have mixed them into one item.
  Checked on production 2026-12-15: no mixed items ("Biosphären" and "Terraforming
  Lebensbedingungen" exist once per kind, no item has revisions from pastes of the other
  kind), so no repair command is needed.

### Better use on mobile devices

- **Status:** done on Android (implemented 2026-12-11, bookmarklet tested in Chrome for Android
  2026-12-22); iOS, Firefox for Android and the userscript on phones untested
- **Source:** user, 2026-12-11
- **Area:** `core` (base layout, `app.css`, `app.js`), templates of all apps

Members should be able to use iudb comfortably on a phone. Described in
[docs/mobile.md](docs/mobile.md) with a test checklist.

Done (2026-12-11):

- Top navigation collapses into a "☰ Menü" button below 768 px; the user menu opens inline.
- All tables scroll horizontally with a sticky first column on small screens.
- Filter forms (scan list, players, tech tree) fold into a "Filter" panel on phones, open when a
  filter is active.
- Tech tree map: pinch zoom with two fingers, smaller minimap, full-width info box; the small map
  on a tech page lets vertical swipes scroll the page.
- Paste page: button "Aus Zwischenablage einfügen", phone instructions in the help text,
  auto-correction and capitalisation turned off.
- Larger touch targets on touch screens (inline buttons such as verlängern, freigeben, löschen;
  chips, subnav, zoom buttons).
- Fixed 2026-12-13 after a user report: the entries of the inline user menu could not be tapped,
  because Pico's full-screen close overlay of the open dropdown covered them.

Still open:

- Test on real devices (paste on Android and iOS, file upload, pinch zoom) with the checklist.
  Since 2026-12-22 the checklist in `docs/mobile.md` also covers the bookmarklet and the
  userscript on phones, so one round of tests closes the phone points of all three topics.
- Cards instead of tables for the widest lists, if horizontal scrolling turns out to be
  unpleasant in practice.

### Send a game page to iudb with one click

- **Status:** done (2026-12-20); tested with the real game on the desktop and in Chrome for
  Android (2026-12-22); iOS and Firefox for Android untested
- **Source:** member suggestion on Discord, 2026-12-16, modelled on a tool of their former guild
- **Area:** `ingest` (new upload endpoint), `accounts` (personal token), `docs/`

Original idea: run the game in an iframe inside iudb, parse pages such as the galaxy view
automatically while playing, and click through sitter orders next to the game in one window.
The old iwdb had nothing like this (copy & paste and XML links only; sitter logins opened the
game in a new tab).

Findings (2026-12-17, throwaway prototype outside the repo):

- **Game in an iframe does not work.** The game does not forbid framing (no `X-Frame-Options`,
  no frame-busting code), but its login is a cookie that browsers do not send in an embedded
  cross-site frame: the game in the iframe is logged out on every load. Only the game could
  change that (`SameSite=None; Secure`), and Safari and Firefox would still block it in part.
- **iudb cannot read the game page anyway** (same-origin policy), so automatic parsing from an
  iudb page is impossible without a browser extension or the game's help.
- **A bookmarklet "An iudb senden" works.** Clicked on a game page in a normal tab, it posts
  `document.body.innerText` and the page URL to iudb in a new tab. The game's CSP did not block
  it; the existing parsers recognised the text. It is the same as Ctrl+A, Ctrl+C, Ctrl+V in one
  click, triggered by the member, so it fits design rule 8.

Done (2026-12-20), built differently from the plan above: no personal token. The bookmarklet
opens an iudb popup (`/einfuegen/senden/`) and hands it the page text by `postMessage` once the
popup reports ready. The popup accepts messages only from the window that opened it and only
from the game's origins (the game URL in the settings, with and without "www."), and submits
the text itself with its CSRF token. The session cookie stays `SameSite=Lax` (a top-level popup
gets it); the popup answers with `Cross-Origin-Opener-Policy: unsafe-none`, since Django's
default would cut it off from the game tab, and shows a hint instead of the login page, whose
redirect would do the same. Can be switched off in the settings. Tested end to end in Chrome
with a stand-in game page on another origin; the fork of Frighty91 (2026-12-18) was reviewed
and not taken over: it set the session cookie to `SameSite=None` and exempted its endpoint from
CSRF, so any website could submit texts in a logged-in member's name.

Open:

- Tested 2026-12-22 in Chrome for Android: a start page and a geo report arrived and were
  recognized; logged out, the popup shows the hint. Still open: Firefox for Android and iOS
  Safari. On the phone the sidebar names no active planet, so with several planets the planet
  status of a page other than the start page cannot be assigned (known, see `planet_status`).
- Done 2026-12-22: 17 game pages sent with the bookmarklet from the real game (geo report,
  research overview and detail, buildings, shipyard, fleet, galaxy map and system, ranking,
  alliance members, diplomacy, government, genetics, treasury, transport and ship transfer
  report). All were recognized except the ranking: `innerText` has its column headers in
  capitals by CSS ("RANG	SPIELER"); fixed (`highscore` version 3, fixture
  `highscore_players_innertext_2026-12-22.txt`). `innerText` also holds the entries of the planet
  selector ("[3:42:3] Homeworld"), which gives the sidebar the coordinates of the active planet,
  and the userscript badge ("● iudb 5"), which no parser minds. The list of galaxies (Galaxie
  without a galaxy chosen) has no text parser; the userscript sends it as `api_galaxies`.
- Fixed 2026-12-22, found on the way: text pages and the game API undid each other's values in
  the tech tree history on every paste. The research dialog's group "verteidigungsanlagen:" was
  not known (the unlock became "verteidigungsanlagen: sdi atomraketen"; `research_info` version
  3), and a building page's "pro Planet" overwrote the API's "Planet mit Mond" (Mondbergwerk); a
  plain "Planet" from a page no longer replaces a more specific scope.

Sending the visited views automatically: see "Passive capture while playing" (userscript, done
2026-12-21).

### Passive capture while playing

- **Status:** done (2026-12-21); open points below
- **Source:** maintainer, 2026-12-20, follow-up of "Send a game page to iudb with one click"
- **Area:** `ingest` (`capture.py`, `templates/ingest/iudb.user.js`), `accounts` (`ApiToken`,
  profile), `core` (setting), `docs/`

A userscript (Tampermonkey/Violentmonkey on the desktop; Firefox for Android or the Safari app
"Userscripts" on phones; not Chrome for Android) that runs in the member's own game tab and
sends what the member opens anyway, without a click. Design rule 8 was relaxed for it on
2026-12-21 by the maintainer, without asking the game developer first: passive capture of what
a member's own game tab loads or shows is allowed; own requests to the game, clicks and
navigation stay out.

Done (2026-12-21):

- CSP checked: neither `iceuniverse.de` (landing page, `/game`, `/login`, the client bundle) nor
  `api.iceuniverse.de` sends a Content Security Policy. The client calls the global `fetch`
  everywhere (no `XMLHttpRequest`), so wrapping `window.fetch` from an injected page script
  sees every response; the hook registers its `then` before the page's own, so the body is
  cloned before the page reads it.
- iudb serves the script at `/einfuegen/iudb.user.js` with its own address and the game hosts
  filled in. Only GET responses of `/research`, `/buildings`, `/shipyard`,
  `/ranking/overview`, `/galaxies`, `/galaxy/systems` and `/galaxy/system` are forwarded (the
  endpoints with an `api_*` parser); the server checks the path again.
- Personal access tokens in the profile (shown once, hashed, at most five, revocable, logged);
  the endpoint `POST /einfuegen/erfassen/` needs one as bearer token, has no CSRF check and
  ignores the session. Rate limit per token (`IUDB_CAPTURE_PER_MINUTE`), setting
  "Userscript … erlauben", known texts are not processed again.
- Status badge in the game (count, pause, token prompt); stops after 401/403. Tested in Chrome
  with a stand-in game page and the real rendered script (GM functions stubbed).
- Tested with the real game in Chrome and Tampermonkey: research, buildings, shipyard,
  ranking, galaxies, system list and a system view arrive and parse; the hook is in place
  before the game's first request. Fixed on the way: messages are accepted by origin, since
  Tampermonkey's sandbox wraps `window` (`event.source` never matched); each URL is sent at most
  every 10 minutes, since the game reloads `/research` about every 30 seconds.
- Unrecognized texts in production checked (2026-12-21): a stargate system from the game API
  (`"positions": []`, sent by the userscript on every visit) is now recognized. Left as they are:
  a geo report without its heading (no date, so it would duplicate the full report already
  stored), the geo section of a planet view without coordinates, a cut-off building overview, a
  fragment of "Aktive Flotten" with one of four flights (storing it would drop the other flights)
  and a copy of an iudb page.
- Fixed (2026-12-21): ships named by game id took the name of a ship placeholder ("gorgol 9")
  when the tech tree knew the ship only as prototype research with the same game id, so a
  transfer from the text report and from the JSON renamed each other's ship on every load.
  `TechItem.find_ship` now takes the German name of the prototype and looks the ship up by name,
  like the text pages.
- Geo surveys from the fleet reports become geo scans (2026-12-21, `api_fleet_reports` version
  2): opening the list of fleet reports is enough, no report needs to be pasted. The geo scan
  handler treats scans of a planet within two seconds as the same report, since text, system
  view and fleet report may differ by a second. Survey reports without findings are skipped
  with a warning listing their fields, to learn the format of a failed survey.
- Fleet reports and single systems are sent again at once when their body changed (2026-12-23,
  script 1.4.0, `SCRIPT_INSTANT_PATHS`). A member reported that geo surveys did not arrive: in
  production they did, but a survey that ended within 10 minutes of the last send waited for
  the next visit after the limit, which looked like a failure.
- An unchanged system counts as seen again when its stored view is older than 6 hours (2026-12-28,
  script 1.5.0, `SCRIPT_REPEAT_PATHS`, `@refreshes` in `ingest/handlers.py`), so the overview shows
  which systems are up to date. Only for the userscript: a paste by hand may be an old copy.
- Personal pages are only stored if the player logged in to the game is the member the token
  belongs to (2026-12-29, script 1.6.0); see `docs/parser.md`.
- Planet status (`/planet`), fleet (`/fleet`, `/fleet/flights`) and fleet reports
  (`/messages/fleet-reports`, transports and ship transfers) added (2026-12-21, script 1.1.0;
  parsers in `ingest/parsers/api_player.py`). Private messages have other paths and stay out.
- Alliance and ruler added (2026-12-22, script 1.2.0; parsers in
  `ingest/parsers/api_alliance.py`): member list (`/alliances/me`), diplomacy, the four parts of
  the treasury (balance, transactions, alliance tax, own tax statement) and government and
  genetics. Paths seen in the real game on 2026-12-22 and left out on purpose: `/alliances` (all
  alliances with tag, founder and member count; the ranking already gives them),
  `/alliances/messages`, `/alliances/applications`, `/alliances/invitations`, `/messages/inbox`,
  `/notepad`, `/me`, `/announcements`, `/onboarding/*`, `/game/access-status`,
  `/operation/status`, `/christmas-event/*`, `/hidden-buildings`. Candidates for later, see
  "More from the game API" below: `/planet-buildings`, `/planet/construction-status`,
  `/fleet/planet-movements`.

Open:

- Limits of the player check: text pages pasted by hand are not checked, and a tab left open after
  a change of login may send pages without `playerId` under its earlier player.
- Try it on phones: Violentmonkey (Firefox for Android) and the Safari app "Userscripts".
- Test the new paths with the real game after the update (fleet reports page 2+, a colony,
  a partly delivered transport: `deliveryStatus` values other than `fully_delivered` are shown
  as they come).
- No fallback to `innerText` for pages without JSON yet (the bookmarklet covers those).
- Check the alliance paths with an HP and a member without rights (`/alliances/treasury`
  answered with `"role":"hc"`; other roles may get less) and with a withdrawal in the treasury
  (only `tax` and `deposit` seen so far; a negative booking with `recipient` is taken as
  "Auszahlung" with a warning that names its code, so add the code to `TRANSACTION_KINDS`).
- Watch for a CSP or a client change that stops the hook. Since 2026-12-23 iudb notes the time of
  the last delivered page per token (`ApiToken.last_capture_at`, also for known texts) and reports
  it as `iudb_last_capture_timestamp_seconds` and `iudb_userscripts_active`; my-observability
  alerts when nothing arrived for a day. Since 2026-12-29 the script (1.7.0) also reports its
  version (`ApiToken.script_version`), shown in the member list.
- Optional: ask the game developer whether the game would rather offer something official
  (export or share links, an API key per player); that would replace the script (see "Fetch
  reports through official share links").

### More from the game API

- **Status:** done (construction status and buildings per planet 2026-12-23, ships in the queue
  and foreign fleets 2026-12-29); a hostile fleet has not been seen yet
- **Source:** network requests of the real game, 2026-12-22
- **Area:** `ingest/parsers/api_player.py`, `techtree` or `economy`, `fleet`

Responses the game loads that iudb does not read yet:

- `/planet-buildings?planetId=…`: every building on one planet, one entry per built unit
  (`building_id`, `level`, `completed`, `is_active`, start and end), about 65 KB for a home
  planet. Would give the buildings per planet; today `OwnedTech` counts them per member. The
  response does not name the planet; only the URL has its id, and `/planets` or
  `/planet/construction-status` map the id to name and coordinates.
- `/planet/construction-status`: the build queues of all own planets (buildings and ships with
  start, end and costs) with planet id, name and coordinates.
- `/fleet/planet-movements?planetId=…`: fleets moving towards an own planet, also foreign ones,
  with the warning time of the planet's scanners. Could warn the alliance of incoming fleets.

Done 2026-12-23 (responses captured in the game, nothing sent): the userscript (1.3.0) forwards
all three. `/planet/construction-status` → page "Bauschleifen der Mitglieder" (slots, running and
waiting buildings, when slots free up), the planet page and the MCP tool `member_constructions`.
`/planet-buildings` → buildings per planet on "Gebäude der Mitglieder", the planet page and
`member_buildings`; the response names its planet only in the URL, so the endpoint stores it
wrapped with the URL. `/fleet/planet-movements` is only counted: the sample had only own flights.

Done 2026-12-29:

- Ships in the construction status: one entry per ship, finished ones drop out; grouped per order
  on "Bauschleifen", the planet page and in `member_constructions`. The end of waiting ships is
  computed from the build time of one ship.
- Foreign fleets in `/fleet/planet-movements`: page "Anflüge" (`/flotte/anfluege/`), a note on the
  start page for fleets from outside the own and allied alliances, MCP tool `incoming_fleets`.

Open: every foreign fleet so far (86 entries) came from the own alliance. The codes of a hostile
fleet are unknown; unknown ones are shown as they are, and new fields add a warning to the text.

### New fields from the game update of 2026-12-22

- **Status:** done (2026-12-23)
- **Source:** comparison of the userscript captures before and after the update, 2026-12-22
- **Area:** `ingest/parsers/api_json.py`, `api_player.py`, `scans`, `universe`, `fleet`

The update came on 2026-12-22 between 11:34 and 19:36 UTC. All parsers still work; the
responses only gained fields that iudb ignores so far:

- `/planet`: `iron_density_*` and `chemical_density_*` (initial and current), `gravity`,
  `has_moon`, `rawProductionPreview`, `satisfactionProductionPreview`. Done 2026-12-22:
  densities, life conditions, gravity and moon are stored with the planet status
  (`PlanetStatus.geology`, parser version 3) and shown on the planet page; the start values
  equal the geo scan. Done 2026-12-23: `creditEconomy` (tax rate, tax income, welfare
  cost, net per planet) is stored with the credits; the rate per hour is now the planet's net
  like on the text pages, the player's rate is kept as `player_per_hour`. The balance belongs
  to the player and counted once per planet in the economy overview and the MCP tool `economy`;
  it counts once per member now. The sidebar parser read "+5,643/h" as 5643 (fixed).
  `creditOverview` (all planets at once) is not used: it names planets only by id and name.
- `/galaxy/system`: `geology_scan_findings` now hold `properties` (iron, chemical and ice
  density, gravity, moon, natural spring, `features` such as "Asteroidengürtel"), plus
  `habitability` and `scanDurationSeconds`. Checked 2026-12-23: nothing to do. `api_json.py`
  already read this structure; the earlier capture only had no scanned position. System 2-105
  after the update (four scans, one from after the update, two with "Planetarer Ring") and 50
  older scans give exactly the values of the text reports. Only `scanDurationSeconds` is not
  stored.
- `/ranking/overview`: `rankChange` per player and alliance, `snapshotAt`,
  `previousSnapshotAt`, `nextSnapshotAt`. Done 2026-12-23: the change is stored for players,
  alliances and the score history and shown as ▲/▼ next to the rank; the ranking time
  (`snapshotAt`) replaces the paste time. The text page shows the change too ("4↓ −1" in
  the rank cell), which the text parser read wrongly as rank before; fixed in `highscore`
  version 4.
- `/messages/fleet-reports`: `outboundCargoReceipt` (delivered, discarded, remaining per
  resource, recipient) and `failureReason`. Checked 2026-12-23: not new. Only ship transfer
  reports carry the receipt, and `api_player.py` has read it as the transfer's cargo since
  0f2fc69 (e.g. the transfer of 2026-12-22: 153 ice, 153 water, 567 energy, 963 energy
  discarded). The comparison only showed it because the morning capture had no transfer.
  `failureReason` was null in all 11 reports that have it (9 transfers, 2 colonizations);
  since 2026-12-23 a report where it is set adds a warning with its value
  (`api_fleet_reports` version 3), so the format of a failed mission becomes known.
  The text form of a failed ship transfer is known since 2026-12-22 ("Schiffsübergabe nicht
  möglich – Rückflug", the reason on the next line, no "Empfänger"): `ship_transfer_report`
  version 2 marks it as failed and the transport handler books nothing. Open: a JSON report
  with `failureReason` set still gives a normal transfer record; once its format is known it
  should get `failed` as well.
- `/fleet`: `carrierCapabilities` per ship (`compatibleShips`, `pools`, `singleUse`,
  `geologicalScan`). Done 2026-12-23: `geologicalScan` is stored on the ship type
  (`TechItem.can_scan`, `api_fleet` version 3; first per ship stock in version 2, which missed
  ships in flight and ships from text pages) and marked 🔭 on "Schiffe der Mitglieder", on the
  ship's page and in `member_ships`. In 30 production captures only the scout could scan; `compatibleShips` and
  `pools` were always empty (left out until they carry something).
- `/fleet/flights`: `recallCommunication` (whether a recall is allowed, and why not). Done
  2026-12-23 (`api_flights` version 2): stored as `Flight.recall` with the game client's text for
  the reason ("Auf dem Startplaneten fehlt die große Kommunikationsanlage.", also "Startplanet
  steht nicht mehr zur Verfügung" and "Anlage nicht betriebsfähig"); the tech tree agrees: the
  large communication facility "ermöglicht Kommunikation mit eignen Flotten". Only outbound
  flights carry it. `scanDurationSeconds` (900 for every survey so far) is stored as
  `Flight.scan_seconds`; an outbound survey shows when its result comes (arrival + duration).
  The flight statuses `scanning`, `unloading` and `recalled` were shown in English before and
  ended at the arrival; they are "Sondiert", "Entlädt" and "Zurückgerufen" now and end with
  the scan, the unloading or the return. A scanning scout still counts as a survey on its way.
- `/buildings`: `voraussetzungen.gebaeude_alternativen` (a required building another one can
  stand in for, e.g. "grosses Stahlwerk" for "kleines Stahlwerk"; four buildings so far). Done
  2026-12-23: stored as `Requirement.alternatives`, shown as "oder" on the tech item page; the
  path planner and "baubar" count a requirement as met when a stand-in is owned
  (`api_buildings` version 4). The game also lists a stand-in under `ermoeglicht`, which made
  it a second hard requirement (the small research lab needed both steel works); such unlocks
  are dropped now.

**Features from the old iwdb.** The topics below come from a comparison with the old iwdb (local archive r281 and the newer
GitHub version Olias/iwdb, 2012) on 2026-12-11. Marks: *(GitHub)* only in the GitHub version,
*(removed in GitHub)* in r281 but removed later, reason unknown. Topics that depend on game
features IceUniverse does not have yet are `blocked` until the game offers them.

### Fetch reports through official share links

- **Status:** blocked (the game does not offer share links yet)
- **Source:** user, 2026-12-11; iwdb `s_geoxml`, `s_sbxml`, `s_kbxml` *(GitHub)*
- **Area:** `ingest`

The iwdb fetched geo, ship and battle reports through XML links the game provided. Cryon plans
shareable survey reports for IceUniverse. A link the game offers for sharing is a wanted,
supported feature, so a member may paste such a link and iudb fetches the report once. This
may later apply to other report types too.

- Design rule 8 in `AGENTS.md` allows this since 2026-12-11 (what the game allows is not
  blocked); still no scraping, bots or game logins.
- Store the fetched content as a `Paste` like any other text, so `reparse` works.
- The parser must produce the same `geo_scan` records as the text parser.

### Record failed scans

- **Status:** blocked (no failed survey seen yet)
- **Source:** iwdb `s_fehlscan` *(GitHub)*
- **Area:** `ingest/parsers`, `scans`

Store failed surveys so members see that a planet was tried and when. Needs a fixture of a
failed survey in IceUniverse.

2026-12-21: no failed survey among the stored texts in production. The userscript now forwards
the fleet reports; a survey report without findings shows up as a warning with its fields on
the paste (`api_fleet_reports`), which gives the format once a survey fails.

### Military features

- **Status:** blocked (depends on fleets and combat in IceUniverse)
- **Source:** iwdb `schiffe`, `s_schiffsuebersicht`, `s_*_flotten`, `angriffe`, `kbp`,
  `m_raidview`, `s_scan`, `s_gebaeudescan`
- **Area:** new app

- Fleet overview of the alliance: ships per member and planet from the fleet page are done
  (see "Fleet overview" in Done); the ship catalogue from the shipyard JSON or a text copy of an
  opened ship is in the tech tree (2026-12-16); the shipyard build orders are
  on "Schiffe der Mitglieder" too (2026-12-18, see "Import JSON from the game API"); warships and foreign
  fleets are still open.
- Own and foreign fleet movements *(GitHub)*.
- Coordinate attacks: list incoming attacks on members, a member takes over the defense and
  releases it again *(GitHub)*.
- Battle reports and raid statistics: see "Raids and raid statistics" and "Wars and war
  statistics".
- Espionage scans: ships and buildings of foreign planets.

### Economy and logistics

- **Status:** done (incoming deliveries 2026-12-29); possible next steps below
- **Source:** iwdb `m_ress`, `s_production`, `s_resskolo`, `m_bestellung*`, `m_handel_*`,
  `m_lieferung`, `m_kasse`, `m_transferliste`
- **Area:** `economy`, `logistics`

Done: orders (also recurring), offers ("Angebote", the trade ads; transport reports mark
claims as sent; the provider can name the recipient, also after the report), production and resources, transfers with a weighted ranking, alliance
treasury, ship transfers (see below and Done), incoming deliveries:

- Incoming deliveries *(GitHub)*: done (2026-12-29). `/fleet/flights` names the cargo
  (`api_flights` version 3, `Flight.cargo`). Page "Unterwegs" under Bestellungen lists transports
  and ship transfers on their way (`logistics/incoming.py`), with the open orders they bring
  something for; orders show the amount under way. Same visibility as the flights on "Schiffe
  der Mitglieder". Flights are only shown, never booked; the transport report does that. Open: a
  text copy of the fleet page with a transport (its cargo is shown as unknown), a real ship
  transfer in flight, and a hint on the start page for the receiver.
- Ship transfers ("Schiffsübergabebericht"): done (2026-12-20) with the first real copy. The
  report is a message of its own ("Schiffe erfolgreich übergeben", ships with crew, plus the
  resources unloaded at the target, e.g. Bevölkerung); it does not tell a lasting hand-over from
  a loan. It is stored as a `Transfer` with `TransferShip` rows and booked on ship claims and
  ship orders like a transport. In the rankings a ship counts with its build costs only when it
  settled an order or a claim (the proposed rule below); unknown costs count 0. Values per
  ship can be set on "Schiffe im Ranking" (done 2026-12-23, see "Ship values in the transfer
  ranking"). Notes from
  the planning:
  - **Value in points:** a ship counts with its build costs times the resource weights of the
    ranking (e.g. Crux: 1.200 Stahl, 500 Chemie, … each × its weight). Costs are only known for
    some ships (the shipyard catalogue has the civil ones; most others are placeholders); a ship
    without known costs counts 0 until its costs are pasted, or gets a fixed value in the
    settings. Self-reported ship deliveries (order deliveries, claims marked as sent) stay out
    of the rankings; only what a report from the game confirms counts (maintainer, 2026-12-18).
  - **Fleets passed around:** later the game will let members hand over attack fleets, e.g. one
    fleet passed from member to member. That must not inflate the rankings. The balance is
    already immune (A → B → C → A sums to zero for everyone); the rankings of senders and
    receivers are not. Proposed rule: a ship transfer counts in the rankings only when it
    settles something, i.e. is booked on an open order or an offer claim (as transport reports
    are matched today); other hand-overs are listed but not ranked. Fallback: a ranking factor
    per ship or ship class in the settings (default: build costs), so warships can be set to 0.
    Check first whether the game's report tells a lasting hand-over from a loan for a mission,
    or uses a report type of its own; decide with the first real copy.

### Joint defense against a visible attack

- **Status:** in progress (flight times the page "Anflüge", attacks and drills
  with promised ships done 2026-12-29; combat values wait for warships)
- **Source:** maintainer, 2026-12-29
- **Area:** `fleet`, later the military app; builds on "Coordinate attacks" (see "Military features")

A member sees an attack coming. iudb works out who can help in time and with what, and the
members agree on it in one place.

Sketch:

- **Attack:** target planet, arrival time, attacker and ships as far as the scanner shows them;
  from `/fleet/planet-movements` or entered by hand.
- **Who arrives in time:** for each member planet with suitable ships the flight time to the
  target and the latest departure ("spätestens los um 18:42"), soonest deadline first. Too late
  is shown as such. The slowest ship decides, so also which ships to leave behind.
- **Joining in:** members promise ships ("ich schicke 20 X, Ankunft 19:55"); the page adds up
  what is promised and what is on its way (`/fleet/flights`), so nobody helps twice or not at all.
- **Is it enough:** attack and defense values of both sides, first as plain sums by weapon class
  and armor, later a battle estimate.
- **Alternatives:** if the defense does not hold: send ships and resources away in time.

What is known (2026-12-29):

- Flight time: done, `fleet/flight_time.py` computes it from the ships' speeds. Derived from 285
  member flights; since 2026-12-30 exact (see below). Not confirmed: flights through a stargate and to
  another galaxy.
- `/fleet/planet-movements` has the warning time of the planet: 60 minutes without a scanner
  building. Known civil flights within one system take over two hours. Per the maintainer this
  is only the start: the fleet scanner building warns much earlier, and later ships are faster.
  So compute with the warning time and the speeds of the actual buildings and ships.
- The shipyard JSON has the fields for combat values (`kampfdaten`, `effektivitaet`), but only
  civil ships so far.

- A foreign fleet names mission, origin and target planet, arrival and diplomacy ("own" for the
  own alliance), but neither player nor ships. The owner follows from the origin planet.
- Warning times seen: 60 minutes, 120 with one Flottenscanner, and 30 on some planets (reason unknown).

Open: whether a hostile fleet shows more or less (ships, mission); whether a fleet can defend
the planet of another member and how it is sent (station, hand over); the battle rules; how fast
members see an alarm (iudb has no notifications yet, and the data only arrive while the
attacked member has the game open).

Done 2026-12-29, first step: page "Wer kann bis wann dort sein?" (`/flotte/flugzeiten/`, from "Schiffe
der Mitglieder") lists the members' ships with flight time, arrival when starting now and the latest
departure for a wanted arrival. It works without any attack data, also for deliveries. The first
warship in a member's fleet, "Lionheart (Korvette)", has no known speed yet: open its page in the shipyard.

Done 2026-12-29, second step: page "Abwehr" (`/flotte/abwehr/`, `fleet/defense.py`). A member enters
an attack or a drill (`Attack`), by hand or from an incoming fleet; members promise ships per planet
and type (`Pledge`), at most what iudb knows to be there and only if it arrives in time. The page
sorts by latest departure, adds the promises up and marks those already flying (`/fleet/flights`).
Drills make it testable without an attack.

Done 2026-12-30: the closed formula for flights between systems, from a member's
spreadsheet of the old game. With `s` systems and `p` positions difference the seconds are
`15,000,000 · (p + 5 · s · max(s, 3) / ln(s + 2)) ** 0.25 / speed_gal`. Rounded up, it gives exactly
the time of all 13 flights between systems in `tests/test_flight_time.py` and replaced the fitted curve
in `fleet/flight_time.py`. From the same source, not built in because there is no flight to check them:

- To another galaxy (`g` galaxies difference): `p + 100 · s · max(s, 3) / ln(s + 2) + 3000 · g² / ln(g + 50)`
  in the brackets.
- Through a stargate: the flight to the gate, 10 minutes, and the flight from the exit gate.
- "Lionheart": sol 350, gal 4000. The speeds of Scout, Systrans, Lurch, Crux and KIS-01 in the
  spreadsheet equal those of the game.

### Plan an attack together

- **Status:** steps 1 and 2 done (page "Angriffspläne", 2026-12-30); strength is blocked until there
  are warships, espionage and combat reports
- **Source:** alliance member, 2026-12-30, with a spreadsheet for flight times and bombers
- **Area:** `fleet`; the counterpart of "Joint defense against a visible attack"

Members agree on a target and an arrival time; iudb says who has to start what and when. It only
plans, everyone sends their ships in the game themselves (design rule 8).

1. **Target and timing (done):** the mirror of the page "Abwehr": target, wanted arrival,
   members promise ships per planet, the page lists the latest departures. New: several waves with
   their own arrival (e.g. probes, warships, bombers, transporters for the loot). `Attack` and
   `Pledge` stay as they are; a plan is a `Strike` with `Wave`s and `WavePledge`s and shares the
   functions of `fleet/defense.py`.
2. **Visibility (done):** on the plan, which members have the target and its
   surroundings in sight (`universe/visibility.py`), the age of the system view and geo scan, and
   the other known planets of the target's owner and alliance nearby. If nobody sees the target:
   which member planet would, with which telescope, as a goal for the build planner. What the
   target itself sees is only a lower limit (±5 systems per planet), since its buildings are unknown.
3. **Strength (blocked):** ships needed against the target's fleet and defense, bombers per
   building. The spreadsheet divides fixed damage values by the damage per bomber (old game).

Known (maintainer, 2026-12-30): several members can attack together. In IceWars, as far as remembered,
attacks arriving within 15 minutes of each other were fought as one; not checked in IceUniverse.
So a wave is a time window rather than one moment: the page should show whether all promised ships
arrive within it. The window is a field of each plan, 15 minutes by default. Members aim at its end:
whoever leaves up to one window before the latest departure still arrives with the others.

Open: whether the 15 minutes hold in IceUniverse, and from which arrival they count; what the
target's scanner shows and when; the battle rules; whether plans should be visible only to invited
members (now: all members, guests never); an MCP tool like `defense_plans`.

### Raids and raid statistics

- **Status:** blocked (needs raid or combat reports from the game)
- **Source:** iwdb `m_raidview`, `kbp`; maintainer, 2026-12-18
- **Area:** new app (with the military features), `ingest/parsers`

Members paste their raid and battle reports; iudb stores each report once, however many
members paste it.

- Per raid: attacker, target (player, alliance, planet), time, loot per resource, losses on
  both sides.
- Statistics per member, per target and per alliance over a period: number of raids, loot
  (weighted like the transfer ranking), losses, profit after losses.
- Lists of the most raided targets and of planets that were raided by others (warning for
  members whose planets are hit often).

Open: what the game's reports contain; whether raids exist outside wars.

### Wars and war statistics

- **Status:** in progress (enemy and friend marks and the player overview by diplomacy done
  2026-12-29; the war page waits for a war, the statistics for combat reports)
- **Source:** maintainer, 2026-12-18
- **Area:** `universe` (diplomacy, rankings), later the military app

A page per war, from the diplomacy status "Krieg" (stored with its start date) to its end:

- **Now possible:** opponents (alliance, members, their known planets and the systems they
  sit in, shown on the map), points of both sides over the war from the ranking history,
  members' planets near the enemy.
- **With combat reports:** battles, raids and losses per side, per member and per day; loot
  balance; who fought most.

Done 2026-12-23, groundwork: alliance score history (`AllianceScore`, one entry per pasted
total ranking, kept like the player scores) with a "Punkteverlauf" on the alliance page; older
rankings fill it with `reparse --parser highscore` and `--parser api_ranking`. No alliance was at
war in production yet (17 neutral, 3 NAP), so the war page waits for a real war.

Open: whether a war ends in the game or only the status changes (then the end is the first
paste without "Krieg"); whether several alliances fight together.

Done 2026-12-29: marks "Feind" and "Freund" for single players (`Player.mark`, with note, who and
when; admins, HP and HC, logged as `player.marked`), shown in the player list, on system, player
and alliance pages and over MCP. The player list has links with counts per mark and diplomacy
status, and filters by planets within the visibility range. Not done: marks on the political map.

Ideas from the fork of Frighty91 (page "Krieg", reviewed 2026-12-26; maintainer, 2026-12-26),
to rebuild for the first part:

- **Wars from the diplomacy:** a war record per opposing alliance, started when a pasted
  diplomacy page first shows "Krieg", ended when it no longer does; who declared it can be
  set by admins, HP and HC. Each war gets a label like "[TAG] seit 24.12." for selections.
- **Player overview by diplomacy:** the known players grouped by their alliance's status
  (Krieg, Bündnis, NAP, neutral, without alliance), with their planets, a search and an
  alliance filter, and optionally only planets within the member's visibility range (see
  "Visibility range").
- **Enemy and friend lists:** single players marked as enemy or friend apart from the
  alliance diplomacy (e.g. a raider without alliance, a friendly player of a neutral
  alliance). Names are picked from the known players, not typed; who added a mark and when is
  stored and logged with `AuditEvent.log`. Marks show in the player list and on system pages.
- **Menu badge:** the menu entry shows a red mark while the alliance is at war.
- **War statistics page:** a selection of the wars (or all), with the tables of the second part
  (battles, raids, losses); it stays empty until combat reports exist, so it waits for them.
- **Spy age:** green or yellow by hours since the last espionage report, thresholds in the
  settings; needs espionage reports (see "Military features").

To decide: who may edit the wars (the marks are for admins, HP and HC); whether guests see the war page at all. The fork uses a
permission switch of its own role system; iudb keeps its fixed roles.

### Visibility range

- **Status:** done (2026-12-29); galaxy scanner unchecked
- **Source:** fork github.com/Frighty91/iudb (2026-12-16); maintainer, 2026-12-16
- **Area:** `universe/visibility.py`, `scans` (filters), map, system and player pages, MCP

Which systems the members see in the game, computed from their planets and buildings: ±5 systems
around each planet, plus the reach of its active buildings (Sternwarte 4, orbitales Teleskop 5,
Langstreckenteleskop 9, Tiefenraumteleskop 13, Kontrollzentrum 10; read from the tech tree), within
the galaxy, without wrapping at its edge. The rule matches `is_visible` in the newest galaxy maps
of all five members who sent one (2026-12-29), including one without any such building.

Shown: filter "Sichtweite" (for me / for the alliance) in the scan list, the list without geo scan
and the player list; map colouring "Sichtweite"; "In Sichtweite von …" on the system page; the
range per planet on "Planeten der Mitglieder"; `visible` and `visible_to` over MCP.

Open:

- "orbitaler Galaxienscanner" (looks into neighbouring galaxies): computed from its description,
  no member has built one yet. Compare with a galaxy map once one exists.
- Planets whose buildings are not known count with the base reach only.

### Systems to refresh

- **Status:** done (2026-12-29)
- **Source:** follow-up of the visibility range, 2026-12-29
- **Area:** `universe/refresh.py`, page `/universum/auffrischen/`, start page

A list of the systems in sight whose system view is older than "frisch bis" (site setting, or a
number of days on the page) or missing, so the members refresh them without all opening the same
ones: oldest first or by number, with who else sees each system. iudb only lists them; members open them in the
game themselves.

Open: whether members should claim systems like geo scans, if two often open the same ones.

### MCP server: ask iudb from an AI assistant

- **Status:** done (read-only version and write tools 2026-12-21; milestone 0.4.0); open points below
- **Source:** maintainer, 2026-12-20
- **Area:** new app `mcp` (endpoint, tools), `accounts` (personal access tokens), `docs/mcp.md`

An MCP server (Model Context Protocol) lets a member connect iudb to an AI assistant (Claude,
ChatGPT, IDE agents) and ask in plain language: "Welche freien Planeten mit Gold gibt es in
Galaxie 3 nahe 3:42?", "Was fehlt noch an Bestellung #12?", "Welche Forschung brauche ich für
die Werft 3?". The assistant calls iudb's tools; iudb answers with the member's own rights.

Fits design rule 8: it only reads and writes iudb's own data, never the game.

Possible tools (read-only first):

- Scans and planets: search geo scans with the filters of the scan list (galaxy, system range,
  type, rating, specials, gravity, free/occupied); one planet with scan, owner, reservation and
  history; planets without a geo scan near a position.
- Universe: player or alliance with planets, points and diplomacy status; a solar system.
- Members: members' planets, buildings, ships and flights; absences (members only).
- Logistics: open orders and offers with what is missing; transfer rankings and balance.
- Tech tree: costs and requirements of an item; the path planner ("what do I need for X").
- Write, later and each behind its own permission: submit a pasted page (same handlers as the
  paste page), reserve a planet, add a delivery or a claim. Logged with `AuditEvent`.

How (estimate):

- A stateless MCP endpoint over HTTP ("streamable HTTP" with plain JSON responses), e.g.
  `/mcp/`, as a Django view: JSON-RPC for `initialize`, `tools/list` and `tools/call`. Small
  enough to write by hand; the official `mcp` SDK would bring an ASGI stack next to the WSGI
  app. Tools reuse the querysets and filter forms of the existing views, so no logic is doubled.
- Personal access tokens per member (profile: create, name, revoke; stored hashed, last use
  shown; logged), sent as `Authorization: Bearer`. The same tokens could serve a userscript
  later (see "Passive capture while playing").
- Permissions as on the pages: guests read-only and without economy data unless the setting
  allows it; absences only for members; write tools need `submit`.
- Limits: page size and rate limit per token; answers as compact JSON with German labels.
- Effort: read-only version with tokens and five to eight tools about two to three days
  including tests; each write tool about half a day more. No new database except the tokens.

Done (2026-12-21), read-only version (see `docs/mcp.md`):

- App `mcp`: stateless endpoint `/mcp/` written by hand (JSON-RPC `initialize`, `ping`,
  `tools/list`, `tools/call`; JSON answers, no SSE, no sessions; batches accepted), protocol
  versions 2024-11-05 to 2025-11-25, foreign browser origins refused.
- Auth with the personal access tokens of the userscript (`ApiToken.from_request`); guests get
  no tokens, so only members can connect. Rate limit `IUDB_MCP_PER_MINUTE` (shared helper
  `core/ratelimit.py`, also used by the userscript endpoint). Setting "MCP-Zugang … erlauben",
  off by default; the profile shows the address, client commands and the warning that data
  leaves the alliance.
- OAuth (2026-12-21): iudb is its own authorization server (RFC 9728 and 8414 metadata,
  dynamic client registration, code flow with PKCE, rotating refresh tokens, consent page,
  connected assistants in the profile, cleanup task). Connectors that only know OAuth can now
  connect without a token or `mcp-remote`.
- Eleven tools: `search_scans`, `get_planet`, `unscanned_planets`, `find_player`,
  `get_alliance`, `absences`, `orders`, `offers`, `economy`, `member_ships`, `tech_plan`. They
  reuse the scan filter forms (base querysets moved to `scans/queries.py` and shared with the
  pages) and the path planner; economy and ships follow `can_see_economy` like their pages.

Done (2026-12-21), write tools: `submit_page`, `reserve_planet`, `release_reservation`,
`add_delivery`, `claim_offer`, behind the new setting "KI-Assistenten dürfen auch schreiben"
(off by default) and `can_submit`; hidden from `tools/list` otherwise. They share the services
of the pages: reservation logic moved to `universe/reservations.py`, deliveries and claims to
`logistics/booking.py`. Logged with `AuditEvent` like the pages, marked "(per MCP)". Profile and
consent page say whether the assistant may change something.

Open:

- Test with real clients: Claude Code with a token and the claude.ai connector through OAuth
  work (2026-12-21; the connector needed `/mcp` without a redirect to `/mcp/`). Claude Desktop,
  the Claude apps and ChatGPT still to try.
- Tokens have no scopes: one token serves the userscript and MCP. Add scopes if members want a
  read-only token.
- More tools on demand. Done 2026-12-23: `solar_system`, `transfer_ranking`,
  `alliance_treasury`, `member_buildings`, and `get_alliance` with the score history.
- Which questions members actually ask; adjust tool descriptions if the assistant picks the
  wrong tool.

### Player activity from the score history

- **Status:** done (2026-12-27)
- **Source:** maintainer, 2026-12-27; replaces the rejection of the iwdb module `m_aktivitaet`
  (2026-12-11)
- **Area:** `universe/activity.py`, `mcp`, `techtree` (new orders in the build queue)

Estimate from the rankings whether a player still plays, on the player list, the player and
alliance pages and in the MCP tools `find_player`,
`get_alliance` and `inactive_players`; rules in docs/operations.md, "Player activity". Players are
matched by the game's id since then. `Player.last_seen_at` is not used: it only says when a system
view last showed a planet of the player.

Open: check the limits of 24 and 72 hours against known inactive players.

### Calculators

- **Status:** in progress (transport calculator done 2026-12-23; ship class effectiveness blocked
  until warships with combat values are known)
- **Source:** iwdb `m_frachtkapa`, `m_effektiv`
- **Area:** `logistics` (`calculator.py`, page "Transportrechner")

Number of transporters for an amount of resources, and ship class effectiveness. Needs the
ship values (capacity, classes) from the tech tree pages.

Done (2026-12-23): page "Transportrechner" (`/bestellungen/rechner/`, tab next to Bestellungen
and Angebote; link "Transporter berechnen" on an open order, which fills in its open amounts).
Cargo classes as the game describes them (Systrans and Lurch): Klasse 1 Eisen, Stahl, VV4A,
Chemie; Klasse 2 Eis, Wasser, Energie; population on its own. The capacity per class comes from
`ship_tables["Ladekapazität"]` of the ship item (shipyard JSON or opened ship page); the classes
do not share space. Shown: per ship type the ships needed per class and for everything, and a mix
with the fewest ships (every assignment of classes to types is tried; a type used for several
classes loads them at once, e.g. three KIS-01 instead of two KIS-01 and two Lurch).

Checked in the game's fleet dispatch (2026-12-23, maintainer and a test without sending): credits
cannot be transported. The two classes have separate holds; within a class the resources share
the hold but take different space per unit: Eisen 1, Stahl 2, Chemie 3, VV4A 4 (class 1); Eis 1,
Energie 1, Wasser 2 (class 2). The calculator counts the space (`SPACE` in `calculator.py`); one
Systrans takes 5,000 Eisen or 2,500 Stahl, as the game shows. Population is assumed to take 1
(the dispatch showed no population field).

Done (2026-12-28): ships without a ship page get their capacity from the fleet API (`api_fleet`
version 4, `attributes["fleet_cargo"]`). This adds the Weihnachtsschlitten (gift of the advent
calendar, in no shipyard: 20,000 class 1 and 10,000 class 2), Gorgol 9 and Eisbär. A ship without
any known way to build it is marked in the table and left out of the mix with the fewest ships.

Open:

- Effectiveness of ship classes: the shipyard JSON has `effektivitaet` and `kampfdaten`, but only
  for the civil ships so far.
- Maybe: fuel (`verbrauch_chemische_elemente`) and flight time for a distance (the formula is known
  since 2026-12-29, see "Joint defense against a visible attack"); the members' own ships from the fleet page next to the count needed.

### Build planner for members and the alliance

- **Status:** in progress (steps 1 and 2 done 2026-12-30; step 3 needs more game formulas)
- **Source:** alliance member, 2026-12-30, with a spreadsheet planner of the old game
- **Area:** `planning`, on top of `techtree` (path planner), `economy`, `logistics`

The path planner answers "what do I need for this one item". Wanted is a plan: several goals over
several planets in an order, for one member or the whole team, with research and buildings
depending on each other.

The spreadsheet: one sheet per player with an ordered list of buildings; each row adds the build
time and carries stock, production, population and FP/h forward. A research list per player turns
FP into finish times. The overview sums the stock of all players per day, with roles
(Fleeter, Eisen- and Chemie-Buddler, Wandler, Monarch) and an activity factor for build time and
research. Weak points: prerequisites are not checked, research and buildings are not linked, one
planet per player, a shortage only shows as a negative stock.

Steps, each useful on its own:

1. **Personal plan:** a stored list of goals ("Forschung X", "3 × Gebäude Y auf 3:42:3") that can be
   sorted. iudb adds the missing prerequisites (`techtree/graph.py`), merges those shared by
   several goals, ticks off what later pastes show as done, and sums costs and FP with the
   member's factors. Next to it: stock and production, so what is missing and roughly when it is
   there; building slots per planet (`MemberPlanet.slots`) and the running queue.
2. **Team plan:** goals of the alliance ("jeder hat Z bis …", "zwei Mitglieder mit Werft"), assigned
   to members; matrix of members and goals with progress; resources missing over all plans, with a
   button that creates an order from a shortage. Roles come from the play styles in the profile.
3. **Forecast over time:** simulate the plan step by step like the spreadsheet, but with several
   planets and waiting for resources, slots and research. Shows the finish date per goal and the
   bottleneck, and compares two orders of the same goals.

Done 2026-12-30, step 1: app `planning`, pages under `/ausbauplan/`. Only the goals are stored;
`planning/evaluate.py` computes the rest on every view from the newest data (`planning/holdings.py`).
The amount is the wanted total; for a building with levels it is the level, since the game keeps one
entry per level. Goals can be moved, changed and ticked off by hand; a plan can start from scratch
(neutral costs, no stock). Buildings under construction count as paid. Not included: costs that rise
with the number built (the API gives them only for the next unit: 100 → 200 Eisen for the 11th
Solarplatten), planet features, the running research, and whether resources are on the right planet.
A required building has to stand on the same planet (maintainer, 2026-12-30; `planning/requirements.py`),
except for research and for buildings allowed once per player. A goal without a planet is worked out
for the planet where the least is missing; without buildings per planet (userscript) a building
counts wherever it is. The path planner still counts buildings on any planet.

Done 2026-12-30, step 2: page "Teamziele" (`/ausbauplan/team/`, `planning/team.py`). Admins, HP and HC set
goals for all members or for a number of them, with date and note; members take one on or are assigned
(the select shows the play style). Progress of everyone as a matrix, visible to all members but not to
guests; members without pasted pages can tick a goal off. Each member sees what they lack for their
own goals; admins, HP and HC see it for everyone ("Bedarf aller"). "Fehlendes bestellen" on a plan and
on the team page opens the order form prefilled, nothing is ordered without the member. The need
covers team goals only, not the personal plans, since several plans of a member may be alternatives.

Known: base costs, build times, production, operating costs, maximum counts and requirements come
from the game API; the spreadsheet values compared (mines, steel works, houses, labs, solar)
match the game except one (iron of "kleiner Eisenminenkomplex": 200 there, 370 in the game).
So nothing is imported from the spreadsheet.

Missing for step 3: effect of densities, nebula, genetics and government on production; steel works
as a conversion of iron; falling yield of further labs (thresholds are in the API); costs rising
with the count of a building; population growth and satisfaction. Production is stored as display
text (`TechItem.effects`), so the numbers need fields of their own. `min_level` of requirements is
ignored today because owned marks carry no level; `PlanetBuilding.level` could supply it.

The "Zielplaner" of the Frighty91 fork was not taken over because its formulas are costly to keep
right during the alpha. That holds for step 3 only; steps 1 and 2 use what the game reports.

Decided (maintainer, 2026-12-30): a new start without any planet data must be plannable, as in the
spreadsheet. Personal plans are visible to their owner and from HC upwards (HC, HP; admins as in
`manager_required`), not to other members.

Open: whether HC should set team goals as well (built as proposed: admins, HP and HC); whether surplus
of other members should be set against the shortages.

### Sitter orders without logins

- **Status:** idea
- **Source:** iwdb `sitterauftrag`, `sitterliste`, `dauerauftraege`
- **Area:** new app

Members post tasks for colleagues ("Forschung X starten um …"), one-off or recurring, with a
history of who did what. No game passwords are stored (design rule 8). Only useful if
IceUniverse allows sitting; check the game rules first.

### Pages captured during a sitter login

- **Status:** idea; waits until the game has sitter logins
- **Source:** maintainer, 2026-12-29
- **Area:** `ingest` (`capture.py`), `accounts` (profile), `universe` (`@player_check`)

While a member sits for another one, the userscript sends the other member's pages with the
sitter's token. Today iudb refuses them if the game names the other player (`playerId`), so
nothing is mixed up, but the other member's data gets old meanwhile. Idea: store such pages for
the member they belong to and note who delivered them, if

- that member has an active iudb account, and
- has allowed this sitter in the profile, preferably with an end date. Without it the page is
  refused as today; otherwise any token could store data in someone else's name.

To check first, with the responses of `/planet` and `/research` from a sitter session: whose
`playerId` the game sends, and whether it marks the session as sitting. If it sends the sitter's
own id, the present check does not notice and the data would be mixed. Also read what the game
rules allow while sitting. No game passwords or sitter logins are stored (design rule 8).

### Admins act for another member

- **Status:** done (2026-12-29)
- **Source:** maintainer, 2026-12-29
- **Area:** `accounts/acting.py` (middleware), member list, `AuditEvent`, `Paste`, base layout

An admin switches to a member in iudb and then uses the site as that member: paste pages, create,
confirm and close orders, enter deliveries. Useful for members who are away or need help. Only
inside iudb; it has nothing to do with the login to the game.

- "als … handeln" in the member list, for admins only, and only for active members (not for admins
  or guests). The session stays the admin's; the middleware makes the member `request.user` and
  the admin `request.acting_admin`, so the member's rights apply. Checked on every request.
- A bar on every page with a button to switch back. It ends after an hour and on logout. Input sent
  after the end is not stored, neither for the member nor for the admin.
- `AuditEvent.acting_admin` and `Paste.entered_by` keep who really did it.
- Closed while switched: password, access tokens and OAuth connections of the member, and the
  Django admin. The bookmarklet stays with the admin, since it sends the admin's own game tab.
- The member sees on the start page for seven days that an admin acted for them. Orders and
  deliveries do not show it; only the audit log and the paste page do.

### Reset at round end

- **Status:** idea
- **Source:** iwdb `m_reset` *(removed in GitHub)*
- **Area:** management command

Clear round data (owners, scans, owned marks) while keeping members and settings. Only if
IceUniverse gets rounds.

### Member absences

- **Status:** done (2026-12-20)
- **Source:** fork github.com/Frighty91/iudb (2026-12-17); maintainer, 2026-12-18
- **Area:** `accounts` (new model, member list)

Members enter planned absences ("abwesend vom … bis …") themselves; admins, HP and HC may enter
and delete them for others. The member list shows current and upcoming absences; past ones
drop out. Open: whether others need more than the dates (a note, a sitter), and whether an
absence should show up elsewhere (orders, reservations).

Done (2026-12-20): `accounts.Absence` with dates and an optional note (no sitter: the game has
no sitting). Page "Abwesenheiten" under Mitglieder; column "Abwesend" in the member list ("bis
24.12." while away, "ab 27.12." before). Entries for others are logged with `AuditEvent`.
Guests see no absences, since they show when members are open to attack. Past absences stay in
the database but are not shown. Open: show absences with orders and reservations, if wanted.

## Done

### Password reset links from an admin

- **Status:** done (2026-12-29)
- **Source:** user, 2026-12-29 (a member forgot the password)
- **Area:** `accounts` (`PasswordResetLink`, views `password_reset_create`, `password_reset`)

iudb sends no e-mails, so an admin creates a one-time link on the member's edit page and passes it
on (Discord, in-game message). Like invites only the token hash is stored; the link expires after
24 hours, works once and a new one replaces an older one. Admins only (`admin_required`): taking
over an account is technical administration, not member management; closed while acting for a
member. The new password ends other sessions (Django's session hash) and lifts an axes lockout.

### Property filter "Muss" and "Ohne" in the scan list

- **Status:** done (2026-12-29)
- **Source:** fork github.com/Frighty91/iudb (2026-12-27); maintainer, 2026-12-27
- **Area:** `scans` (`ScanFilterForm` in `scans/filters.py`, scan list, saved filter presets)

The scan list filters properties ("Besonderheiten") with one text field ("enthält"): one word,
no way to require several properties or to leave some out, and no list of what exists.
Production had about ten distinct properties on 2026-12-27 (Gold 87 scans, Wenig Rohstoffe 64,
Planetarer Ring 60, Asteroidengürtel 47, Radioaktiv 36, Instabiler Kern 29, Toxisch 27, Alte
Ruinen 25, Ureinwohner 21, Natürliche Quelle with a rate). Idea:

- Two buttons "Muss" and "Ohne", each opening a tick list of the known properties:
  - **Muss:** only planets that have all ticked properties (e.g. Gold and Planetarer Ring).
  - **Ohne:** hides planets that have any ticked property (e.g. Instabiler Kern, Toxisch,
    Radioaktiv), useful for colony targets.
- The list is built from the stored scans, so new properties of the game show up by themselves.
  A property with a value counts by its name: "Natürliche Quelle (46 / h)" is "Natürliche
  Quelle".
- Optionally the nebula of the solar system as a property too (e.g. "Ohne: roter Nebel").
- Works without JavaScript (checkboxes in a fold-out `<details>`), keeps the other filters and
  the page, and is stored in saved filter presets. The CSV export uses the same filter.
- The old text field stays for free text until the lists cover everything.

Filtering must work on SQLite, PostgreSQL and MariaDB: the properties are stored as text in the
geo scan, so a query per ticked property (`icontains` with AND for "Muss", `exclude` for
"Ohne") is enough. If names can be part of another name, store the properties as a list instead
and match them exactly.

Done (2026-12-29): two fold-out tick lists in the filter panel, also in the CSV export, saved
filters and the MCP tool `search_scans` (`must`, `without`). `scans/properties.py` reads the names
from the stored scans and compares whole texts instead of `icontains`, so "Gold" does not match a
longer name and no list column was needed. The nebula of the solar system is in the lists too.
Homeworlds with the known default values have no known properties, so "Ohne" keeps them.

Related, from the same fork: a hint on hover with what a property does in the game. iudb would
need the game's texts first (from a copy of the game's help or the developer).

### Claim planets for a geo survey

- **Status:** done (2026-12-23)
- **Source:** fork github.com/Frighty91/iudb (page "Offene Scans", 2026-12-19 to 2026-12-21);
  maintainer, 2026-12-23
- **Area:** `scans` (page "Noch nicht gescannt", `unscanned_list`)

The page "Noch nicht gescannt" lists the planets without a geo scan, but nothing stops two
members from surveying the same planet. Idea: a member claims planets there for a survey
("Scan übernehmen"), so others see they are taken:

- A button per planet claims or releases it; one button claims all free planets of a system
  shown in the list.
- A claim expires after a number of days set in the site settings and can be renewed. It ends
  as soon as a geo scan of the planet arrives.
- Columns "übernommen von" and "bis", filters "nur freie" and "nur meine"; the list stays on its
  page and filters after a click (htmx).
- Claims are logged with `AuditEvent.log`.

This is not the existing planet reservation ("bitte nicht besiedeln", `universe`), which is
about colonising; a model of its own in `scans`. The page already shows surveys on their way
from the fleet overview; a claim adds the plan before the probe flies.

To decide before building:

- A limit of claims per member: the fork has one, set in the settings. iudb did not take over
  per-member limits for orders, offers and reservations (third fork review); maybe no limit, or
  only a high one.
- Whether only free planets can be claimed (the fork) or occupied ones too, since a geo survey of
  an occupied planet is still useful.
- Whether an active survey flight counts as a claim on its own.

Decided by the maintainer (2026-12-23): no limit per member; any planet can be claimed, also an
occupied one; a survey flight on its way does not count as a claim, it is only shown.

Done (2026-12-23): `scans.ScanClaim` (planet, member, until, released), `scans/claims.py`. On
"Noch nicht gescannt" the columns "Übernommen von" and "bis" and the buttons "übernehmen",
"verlängern", "freigeben" (own claims, or any as admin, HP or HC) and "System (n)" on the first
row of a system, which claims its free planets that the list shows with its filters. New filter
"Übernahme" (alle / nur freie / nur meine). After a click htmx redraws the table with the same
filters and page and a message above it; without JavaScript the forms redirect back. A claim lasts
`scan_claim_days` (site setting "Übernahme für Sondierung gilt (Tage)", default 3) and ends as soon
as a geo scan of the planet arrives that was reported after the claim was made, so a reparsed
older scan does not end it. Guests see claims but cannot claim. Logged with `AuditEvent`
(`scan_claim.created`, `.extended`, `.released`). The MCP tool `unscanned_planets` names who
claimed a planet and takes `claim=free|mine`.

### Alliance treasury in the transfer ranking

- **Status:** done (2026-12-23)
- **Source:** fork github.com/Frighty91/iudb (2026-12-22); maintainer, 2026-12-22
- **Area:** `logistics` (transfer ranking), reads `economy.TreasuryTransaction`

Credits paid into the alliance treasury are a contribution like a transport, but the ranking
does not see them. Idea: count the bookings iudb already stores from the treasury page
(`TreasuryTransaction`, parser `alliance_treasury`) under Credits in the transfer ranking:
deposits ("Einzahlung") and alliance tax as credits sent by the member, payouts
("Auszahlung") as credits received. The alliance itself is the other side, so these bookings
appear in "Geliefert von", "Erhalten von" and "Bilanz", but not as a transport between two
members. No new parser is needed.

To decide before building:

- Weight: the same weight as Credits, or one of its own ("Allianzkasse (Credits)") that admins
  set, so the treasury can count less than a transport or be switched off (the fork uses one of
  its own).
- Tax: the alliance tax is taken automatically. Count it like a voluntary deposit, count it
  less, or leave it out?
- The member's tax history ("Meine Steuerhistorie") and the bookings may show the same payment;
  it must count once. The fork matches same player and amount within 10 minutes; iudb already
  stores each settlement, so match settlement and booking first.
- Entries without a member have not been seen in a real copy yet (see "Alliance treasury" under
  Done); bookings that name no member are left out.

Done (2026-12-23), decided by the maintainer: the bookings count with the weight of Credits; the
alliance tax counts like a voluntary deposit. A positive booking counts as credits the member
sent, a negative one (payout) as credits received; bookings without a member are
left out. Only the member side appears: the alliance has no row of its own in "Erhalten von" or
"Bilanz". No matching with "Meine Steuerhistorie" is needed: the ranking reads only the stored
bookings (`TreasuryTransaction`, each stored once), not the tax history. The points cell shows
"davon Allianzkasse" in its tooltip. A payout reads "SpielerB → SpielerA" (real copy from
2026-12-18) and counts for the receiver; the one who paid it out only confirmed it.

### Ship values in the transfer ranking

- **Status:** done (2026-12-23)
- **Source:** fork github.com/Frighty91/iudb (2026-12-22); maintainer, 2026-12-22
- **Area:** `logistics` (transfer ranking, site settings)

Today a ship in a settling ship transfer counts with its build costs from the tech tree, each
resource times the ranking weight of that resource; a ship without known costs counts 0 (see
"Economy and logistics"). Idea: a settings page "Schiffe im Ranking" where admins see each ship
with its build costs per resource and may change them for the ranking:

- "Standard" (default): the costs from the tech tree, fields locked; an empty field also means
  the tech tree.
- A value per resource overrides the costs for the ranking only, e.g. for a ship whose costs
  are not known yet or that should count more or less.
- 0 everywhere, or a switch "zählt nicht", leaves the ship out, e.g. warships that are passed
  around as fleets (this replaces the fallback factor per ship class noted under "Economy and
  logistics").

The overrides change only the ranking, never the tech tree. Changes are logged with
`AuditEvent.log`. A tooltip on "davon Schiffe" could show which ships and how many a member's
points contain.

Done (2026-12-23): page "Schiffe im Ranking" (`/bestellungen/transfers/schiffe/`, admins only,
linked from "Transfers"). Each ship type has a mode "Standard (Techtree)", "eigene Werte" or
"zählt nicht" (`logistics.ShipValue`, values per resource in `ShipValueCost`); an empty field
keeps the tech tree cost, 0 drops the resource, "zählt nicht" keeps the entered values for later.
The page shows the points one ship brings with the current weights. Changes are logged with
`AuditEvent` (old → new per ship). The points cell of the rankings has a tooltip "davon Schiffe"
with the ship points and the ships behind them.

### Hint on the paste page when no planet is known

- **Status:** done (2026-12-18)
- **Source:** fork github.com/Frighty91/iudb (2026-12-17); maintainer, 2026-12-18
- **Area:** `ingest` (paste page), `economy`

Since the compact sidebar names no planet, iudb finds it among the member's known planets
(earlier snapshots, home planet in the profile). A member without any known planet gets their
sidebar skipped. Show a hint on the paste page and the result page then: enter the home planet
in the profile (or paste the Wirtschaft page).

Done (2026-12-18): `ingest/_planet_hint.html` on the paste and result page while the member has
no home planet and no stored planet status.

### Sternwarte effect shown in two parts

- **Status:** done (2026-12-18)
- **Source:** found during the fork review, 2026-12-18
- **Area:** `ingest/parsers/building_info.py`

The buildings page lists the Sternwarte effect as a heading "Sichtweite" and the value on the
next line. The parser keeps both as separate effects ("Sichtweite", "+4 Systeme in jede
Richtung …"); it should read "Sichtweite: +4 Systeme in jede Richtung innerhalb derselben
Galaxie", like the other labelled effects. Bump the parser version.

Done (2026-12-18): label "Sichtweite" in the buildings parser (version 4).

### Sorting and age colours in the economy overview

- **Status:** done (2026-12-18)
- **Source:** fork github.com/Frighty91/iudb (2026-12-17); maintainer, 2026-12-18
- **Area:** `economy` (overview)

Sort the overview by member, by any resource (production per hour), by research points or by
"Stand". Colour the "Stand" of each planet by age (e.g. up to 2 days green, up to 4 yellow,
older red) so outdated numbers stand out.

Done (2026-12-18): sorting by member, resource (production per hour), FP/h or "Stand" (oldest
first), reversed by a second click; a flat planet list when not sorted by member. "Stand" is
coloured with the age filter and limits of 2 and 4 days.

### Net balance in the transfer ranking

- **Status:** done (2026-12-18)
- **Source:** fork github.com/Frighty91/iudb (2026-12-17); maintainer, 2026-12-18
- **Area:** `logistics` (transfer page)

Besides "gesendet" and "empfangen", a ranking by balance: points sent minus points received
per member (with the same resource weights), so it shows who gives more than they get.

Done (2026-12-18): section "Bilanz" on the transfer page; transports between one's own planets
cancel out.

Changed (2026-12-19): transports between one's own planets no longer count in any of the three
rankings ("Geliefert von", "Erhalten von", "Bilanz"); they are still listed under "Letzte Transporte".

### Planets without a geo scan

- **Status:** done (2026-12-17)
- **Source:** user, 2026-12-17
- **Area:** `scans` (view `unscanned_list`, `UnscannedFilterForm`)

Page "Noch nicht gescannt" next to the scan list: known planets of a type that offers a geo
survey (`scannable_types`, shared with the map colouring "Scanfortschritt") without any geo
scan, filtered by galaxy, system range, planet type and occupancy. Shows owner, reservation,
surveys on their way and the age of the system view, so members can pick the next targets.

### Ideas from a fork (Frighty91/iudb)

- **Status:** done (2026-12-15, reviews 2026-12-16, 2026-12-17, 2026-12-18, 2026-12-22, 2026-12-26 and 2026-12-27)
- **Source:** fork github.com/Frighty91/iudb, reviewed 2026-12-15 and 2026-12-16; reimplemented,
  not merged
- **Area:** `ingest/parsers/galaxy.py`, `universe` (overview, system page), `scans` (filters,
  list), `accounts` (play styles)

Taken over: the fix for the central object ("Zentralstern" is a caption), the nebula of a
system view, the map colouring "Scanfortschritt", nebula colours on planet types, column
filters with new minimum and gravity filters, and five more play styles (with a new migration
instead of an edited one). Not taken over: rights derived from the in-game rank HP (against
the rule that technical rights never follow the rank alone), renaming logins by HP, and
deleting a stored paste on resubmission (the raw text must stay).

Second review (2026-12-16), taken over: pasting a known text processes it again (restores
deleted scans), offers with claims, recurring orders (daily job instead of a side effect of
opening the order list), transfer ranking (weights in the settings, not in the audit log),
energy as transportable (confirmed by the maintainer), ship transfer reports
("Schiffsübergabebericht", 2026-12-20). Open: visibility range (see "Visibility range"). Not taken over: a parser for a "Planetenübersicht" from a PDF or another tool (not a
game page; it queried the database and filled missing scan values with 0 %), and dropping the
booking of transports on orders. The fork's migrations used SQLite-only SQL.

Third review (2026-12-17), taken over: the compact sidebar layout of the game (the fork read it;
iudb also finds the planet, which the new layout no longer names) and the orange nebula. Not
taken over: configurable roles with permission switches (its migrations would strip members of
their rights, a role with "Rechteverwaltung" could grant itself everything, no rank order when
editing members, deleting raw texts as a permission), the parser history page, per-member
limits for orders, offers and reservations, free-text ranks with colours, HP/HC no longer
closing orders. The maintainer does not need these.

Fourth review (2026-12-18): new ideas noted as open topics (member absences, net balance in the
transfer ranking, sorting and age colours in the economy overview, hint when no planet is
known). Not taken over: a visibility range from Sternwarten with an assumed base of ±5 systems
(stored in the audit log; see "Visibility range"), order series buttons (the existing "nicht
mehr wiederholen" and cancel do the same), pasting on behalf of other members, a reparse button
running in the web process, and features built on the fork's role system (parser history,
configurable profile choices, government entered by hand).

Fifth review (2026-12-22, up to b8dd919): no game change; a copy of only the opened ship panel
showed that `ship_info` needed the back link (fixed, parser version 3). New open topics:
"Alliance treasury in the transfer ranking" and "Ship values in the transfer ranking". Not taken
over for now: the start planner (a simulated restart with game formulas worked out by the fork;
costly to keep right while the game is in alpha) and the open-scans paging fix (iudb has no such
page). On 2026-12-23 the fork's page "Offene Scans" became the open topic "Claim planets for a
geo survey".

Sixth review (2026-12-26, up to 74f9bf5, 180 commits): no game change and no new copies. The
fork reads the building queue from text copies (buildings page "BAUPLATZ 01 … verbleibend",
"AUSBAUSTATUS" on the start page) and the running research from the sidebar; iudb gets
building queues from the game API through the userscript. Ideas for the page "Krieg" went into
"Wars and war statistics". Not taken over: the "Zielplaner" (the start planner grown into a
planner towards any tech tree goal with sounds, notifications, a calendar subscription and PDF;
same reason as before) and the menu redesign (grouped menus, open counts at Angebote and
Bestellungen; the counts are worth a look later).

Seventh review (2026-12-27, up to c533a31, 69 commits): no game change and no new copies. The
fork's buildings parser also reads the level on one line ("Stufe: 1 / 8 · Nächste: 2"); all 21
production copies with a level have it on two lines, as `building_info` reads it. New open
topic: "Property filter "Muss" and "Ohne" in the scan list". Not taken over: a bookmarklet that
clicks the game's menu entries and display switches by itself to send "Gebäude", "Forschung"
and "Heimatwelt" in one click (against rule 8 in `AGENTS.md`: no clicks and no pages the member
did not open; the fork added an exception for it), the further work on the "Zielplaner", and
game rounds with archives (see "Reset at round end"; waits until the game has rounds).

### Hosting guide and first release

- **Status:** done (9a70063, released as v0.1.0 on 2026-12-15)
- **Source:** maintainer, 2026-12-15
- **Area:** `docs/hosting.md`, `CHANGELOG.md`, `.github/workflows/release.yml`, `compose.yaml`

Goal: other alliances can run their own iudb without prior server experience, and install and
update a defined version instead of `main`.

Done (2026-12-15):

- `docs/hosting.md`: what is needed (vServer, domain, DNS, ports, skills), unsuitable hosting,
  a step-by-step setup on Debian/Ubuntu with Docker and Caddy, checklist after the setup,
  updates by release tag, troubleshooting. Linked from the README and `installation.md`; the
  placeholder `<repo-url>` is replaced by the real URL.
- `CHANGELOG.md` with the entry for 0.1.0.
- Workflow `release.yml`: a tag `vX.Y.Z` builds the image for amd64 and arm64 and pushes it to
  `ghcr.io/n4cer/iudb` (`X.Y.Z`, `X.Y`, `latest`). `compose.yaml` uses that image
  (`IUDB_IMAGE_TAG`, default `latest`); `--build` still builds from source.
- The footer shows the running version with a link to its release notes.

Released (2026-12-15): tag `v0.1.0`, GitHub pre-release with notes from the CHANGELOG, image
`ghcr.io/n4cer/iudb:0.1.0` (public, anonymous pull works).

Release routine for later versions: bump `version` in `pyproject.toml`, add a CHANGELOG entry,
wait for green CI, tag `vX.Y.Z`, create the GitHub release.

### Move production to PostgreSQL

- **Status:** postponed (tools done 2026-12-29; production stays on SQLite, check again mid-January 2027)
- **Source:** maintainer, 2026-12-29
- **Area:** `core/copydb.py`, `manage.py copy_database`, `docker/backup_postgres.sh`,
  `compose.postgres-exporter.yaml`, `docs/operations.md`

SQLite allows one writer at a time. On 2026-12-29 two requests in production failed with
"database is locked", one of them a page from the userscript (500). The size (149 MB) is not a
reason to switch.

Rehearsed locally with the compose files: switch, dump, restore and the way back to SQLite; 46,377
rows (synthetic, about the size of production) copied and compared in 29 seconds.

The monitoring side (backup step, exporter scrape, dashboard, runbook) was prepared in the
maintainer's monitoring repository and taken back on 2026-12-29. Before a switch, restore it
there (revert the revert of `f390d9f`) and repeat the rehearsal, as results and texts are stored
differently since.

The rehearsal with a production backup on 2026-12-29 copied everything, but processing was three
times slower than with SQLite: 13,500 single queries for one `api_research` text, 18 seconds.
Fixed by the shortcut for unchanged tech items (`techtree/unchanged.py`, now 18 queries). In a
load test (320 production texts in four processes) SQLite went from 302 s with 98 "database is
locked" errors to 14 s without any; so check first whether the errors in production are gone,
the switch may not be needed.

Open for PostgreSQL: a ranking and a system view processed at the same time can deadlock on
`universe_player` (once in the load test), because they save the players in different order.
Handlers are idempotent, so `ingest/services.py` could try a record again.

### Faster ranking import

- **Status:** done (9bfabc2, deployed 2026-12-29)
- **Source:** load test, 2026-12-29
- **Area:** `universe/handlers.py`

Players and alliances known under the same name are loaded and saved together; new, renamed and
ambiguous ones still go one by one. With production data a new `api_ranking` text takes 58 instead
of 3,765 queries (SQLite 1.3 → 0.3 s, PostgreSQL 4.2 → 0.5 s), with the same result.

### Size of the stored results

- **Status:** done (fed313f, deployed 2026-12-29)
- **Source:** production check, 2026-12-29
- **Area:** `ingest/services.py` (`summarize`), migration `ingest.0003`

66 MB of the 151 MB were `Paste.result`, 63 MB of it 345,000 lines "unverändert" from research and
building lists. More than 10 unchanged records are now one line with their number; the migration
shortens the stored results the same way (66 → 3 MB, 4 s on a copy of the production data). SQLite
reuses the space; `VACUUM` once shrinks the file (152 → 87 MB, done on production) and with it every backup.

### Size of the stored texts

- **Status:** done (e795573, deployed 2026-12-29)
- **Source:** production check, 2026-12-29
- **Area:** `ingest/textdelta.py`, `ingest/cleanup.py` (task `texts`), migration `ingest.0004`

The texts grew by about 10 MB a day, although consecutive lists of a member are nearly equal
(research differs in 6 of 4,800 values, buildings in 1.4 %). The daily `cleanup` now stores each
text as its differences to an earlier one of the same member and page (`TextBase`). Pastes still
arrive in full, and each repacked text is restored and compared first.

Rehearsed on a copy of the production database: file 87 → 24 MB after `VACUUM`, all 8,873 texts
equal, first run 62 s, reading a text 2 ms, way back to migration 0003 also without a difference.

Tried on 8,873 production texts (64 MB): only compressing everything gives 50 MB, differences to
one base per member and page 6.3 MB, trying five bases 6.5 MB. zlib with the base as dictionary
does not help for the long lists, because its window is only 32 KB.

### Data growth and retention

- **Status:** done (5b8e99f, deployed 2026-12-15)
- **Source:** maintainer, 2026-12-11, after checking the production database
- **Area:** `ingest` (`Paste`), `core/cleanup.py`, `manage.py cleanup` / `backup`, `docs/operations.md`

Production check on 2026-12-11 (three days of use): SQLite file 4.4 MB, of which 2.5 MB are raw
texts in `ingest_paste`. Four API exports alone were 1.2 MB (`api_buildings` 330 KB,
`api_research` 200 KB, `api_ranking` 90 KB each); ordinary page copies are 1–3 KB. About
250 KB a day without API exports, up to about 3.6 MB a day if all members paste API exports
daily. History tables grow by a few hundred rows a day (`universe_playerscore` about 475).
There was no retention rule and no backup job for iudb on the server.

Done (2026-12-11):

- Texts of 8 KB or more are stored zlib-compressed (`Paste.text_zlib`, read and written through
  `Paste.raw_text`); migration `ingest.0002` converts existing ones. On a copy of the production
  database: 13 texts compressed to 166 KB, all 281 texts are still recognized by the same
  parser, file 4.4 → 3.0 MB after `VACUUM`. Raw texts are still never deleted.
- `manage.py cleanup` with tasks registered per app (`@cleanup_task` in `<app>/cleanup.py`):
  audit log after 365 days, login logs after 90 days, expired sessions, player scores thinned to
  the day's last value after 30 days. Periods are settings (`IUDB_KEEP_*`, `0` = keep forever).
- `manage.py backup` for SQLite: daily file in `/data/backups`, keeps 14.
- Metrics `iudb_database_bytes` and `iudb_last_backup_timestamp_seconds`.
- Checked 2026-12-13: the daily cron job runs on the server since 2026-12-11 (03:30,
  `backup && cleanup`, log in `~/backup/iudb-cron.log`). Backups of 11, 12 and 13 December exist
  in `/data/backups`; `cleanup` ran without errors and has deleted nothing yet.

Done (2026-12-15), after a second production check (5.4 MB, 552 pastes, of which 2.9 MB raw
texts; about 270 KB a day):

- Off-server copies already exist: the host's nightly `vserver-backup` (systemd timer, 03:39,
  after iudb's own backup) dumps iudb with `sqlite3.backup()` and stores it with borg on the
  Hetzner Storage Box (7 daily, 4 weekly, 6 monthly archives). The run of 2026-12-15 succeeded
  in all steps, `dump_iudb` included. Set up and documented outside this repo
  (`~/my-observability/backup/` on the host).
- `VACUUM` dropped: the free list is empty, the space freed by compression has been reused.
  `VACUUM INTO` on a copy gave 5.49 → 5.37 MB, not worth a downtime.
- `economy_planetstatus` (387 rows, 390 KB, about 1 KB per paste) is thinned by the new cleanup
  task `planet_status` to the day's last snapshot per member and planet after 30 days
  (`IUDB_PLANET_STATUS_FULL_DAYS`); the pages only read the newest snapshot.
- Tech item revisions stay: they are only written when an item changes (801 rows, 92 KB) and
  are shown as the change history.

Later check (no work planned): mid-January 2027, when the first scores and planet status
snapshots are older than 30 days, look in `~/backup/iudb-cron.log` at what `cleanup` deletes and
whether the periods fit.

### Fleet overview: ships of the members and scans on their way

- **Status:** done (2026-12-14)
- **Source:** user, 2026-12-14
- **Area:** `ingest/parsers/fleet_overview.py`, new app `fleet`, marks in `scans` and `universe`

The fleet page ("Flotte → Einheiten verwalten") gives the ships on one planet and the member's
active flights. "Schiffe der Mitglieder" (`/flotte/`, linked from the member list) shows ships
per member (sum over planets, details per planet) and all active flights; hidden from guests
like economy data. Geo surveys on their way mark the target with 🔭 member and arrival time in
the system view, the scan list and the planet page until arrival.

Open:

- Only one copy is known: own home planet, transporters, two outgoing geo surveys. Not seen
  yet: return flights, transports with cargo, attacks, ships stationed at foreign planets, a
  member with several planets. Whether "Aktive Flotten" lists the flights of all planets or of
  the shown planet only is unknown; flights are replaced per origin planet. A copy with the
  colony active (2026-12-19) lists a transport from the home planet to the colony, so the list
  is at least not limited to flights starting at the shown planet. Still open with two flights
  that do not touch the shown planet.
- A survey mark stays until the arrival time, even if the flight is recalled; a newer copy of
  the fleet page removes it.

### Neutral costs and personal bonuses in the tech tree

- **Status:** done (2026-12-14)
- **Source:** user, 2026-12-14
- **Area:** `ingest/parsers/api_json.py` (version 3), `ingest/parsers/building_info.py`
  (version 3), `ingest/parsers/government.py`, `techtree` (`CostFactor`, `Government`,
  `MemberGovernment`, detail page, path planner, `/techtree/staatsformen/`)

Building costs and build times in the game contain the player's bonuses and penalties. The tech
tree stores neutral values only: the building JSON's `baseCosts`/`baseBuildTimeHours` (before,
`costs` was read first, which are the effective values: research buildings were stored 15 %
too cheap for Demokratie), "Grundkosten"/"Grundbauzeit" from the expanded text entry; list costs
are always only "observed". Each member's government factors per building come from their own
building JSON (`CostFactor`). The ruler info page ("Herrscherinfo → Staatsform") adds the
governments with their effects and each member's choice; a member's current government is the
newer of that page and their building JSON. Factors per government are learned from the building
JSON of any member with that government, so the ruler info alone is enough for a member. The
detail page shows "Für dich" and the planner calculates with them (switch "Neutral rechnen").
Research FP are not affected (`/research` matches the catalogue).

Corrected 2026-12-29: for buildings with levels `baseCosts` are the costs of the next level on the
loaded planet (about 1,400 pointless changes in production); the tech tree now stores level 1. And an older
text no longer overwrites newer values (`TechItem.last_confirmed` is the time of the newest text,
`details_at` that of the newest one with neutral costs or requirements); it only fills gaps.

After deployment run `manage.py reparse --outdated` so stored building JSON pastes correct the
costs and fill the factors. Costs that were taken from a list copy of a building not owned at
the time stay as they are until an expanded entry or a building JSON is pasted.

Open:

- Other sources of bonuses (planet features `featureCostFactor`, research, alliance) are not
  applied; planet features would need the planet, which the building JSON does not name.
- The path planner counts level 1 only; the requirements the game sends name no levels.
- The increase per unit built (`countAdjustedCosts`, e.g. Solarplatten) is not modelled.
- Building factors are known only for governments whose members pasted a building JSON (so far
  Demokratie). Effects other than building costs and times (production, ship building, trade
  storage, satisfaction, taxes) are shown as text but not applied. Ship costs are not in the
  tech tree yet.
- The ruler info's "Genetik" tab is not parsed yet.

### Alliance treasury

- **Status:** done (2026-12-14)
- **Source:** iwdb `m_kasse`
- **Area:** `economy` (`TreasurySnapshot`, `TreasuryTransaction`, `/wirtschaft/kasse/`)

Parser `alliance_treasury` for Allianzen → Allianzkasse (copy from 2026-12-14). Stores balance,
alliance tax (Einkommenssteuer, rate, interval) and the submitter's own tax statement per paste;
transactions once each (key over time, kind, member, amount and balance). The page shows the
balance, totals per member, each member's newest tax statement with the expected tax, and the
newest 200 transactions. Since 2026-12-15 (copy with the first settlement, parser version 2) the
tax history ("Meine Steuerhistorie") is parsed: date, model, status, amount and amount due per
settlement; the page shows each member's last settlement. Payouts ("SpielerB → SpielerA",
copy from 2026-12-18) belong to the receiver, also in the totals per member. Open: entries without
a member are parsed but not yet seen in a real copy; how an unpaid settlement looks is unknown.

### Play style in the member list

- **Status:** done (2026-12-13)
- **Source:** iwdb `members` (Solospieler, Fleeter, Buddler, …)
- **Area:** `accounts` (`User.play_style`)

Members choose one play style in the profile; the member list shows it as a coloured badge.
Styles (user, 2026-12-13): Buddler, Fleeter, Forscher, Händler.

### Research duration in the path planner

- **Status:** done (2026-12-13)
- **Source:** iwdb `m_research2` "Prognosen" *(removed in GitHub)*
- **Area:** `techtree` (planner), rate from `economy.PlanetStatus`

The planner shows the research duration (total FP ÷ FP per hour) and the approximate finish
time. The rate is prefilled with the member's FP/h from the planet sidebar ("Forschungspunkte
… FP/h") and can be overridden in the form (`fph`, decimal comma accepted). Building times and
waiting are not included. The sidebar FP/h is the player's global rate (user, 2026-12-13), so
the newest snapshot counts; the economy overview no longer sums it over planets but shows it
once per member, and the alliance total sums the members.

Fixed 2026-12-21: the game API (`/planet`, userscript) gives the FP/h of the active planet only
(0 on a colony without research), not the player's rate, and set the rate to 0 once a colony was
captured. It is now stored apart (`fp_planet_per_hour`); when the newest snapshot of every planet
has it, the sum is the player's rate, otherwise the newest sidebar value counts.

### Member overview: planets and buildings

- **Status:** done (2026-12-13)
- **Source:** iwdb `planeten`, `m_gebaeudeuebersicht` *(GitHub)*
- **Area:** `universe` (`/universum/mitgliederplaneten/`), `techtree` (`/techtree/mitglieder/`)

"Planeten der Mitglieder" lists the known planets of active members from the system views,
matched by in-game name (case-insensitive). "Gebäude der Mitglieder" is a matrix of buildings
and members: the count on all planets together from the building JSON (`globalCount`, parser
`api_buildings` version 2, stored in `OwnedTech.count`), or a tick when only "owned" is known.
Both are linked from the member list.

Decision (user, 2026-12-13): counts per member instead of per planet, because the building
JSON does not name the planet (it is only in the URL). Counts appear after members paste the
building JSON again or an admin runs `manage.py reparse --outdated`. Per planet would only be
possible through the text copy and its planet sidebar; not done.

### Colonizable gravity range in the profile

- **Status:** done (2026-12-13)
- **Source:** iwdb profile ("Welche Gravitation kann ich besiedeln?")
- **Area:** `accounts` (`User.gravity_min`, `gravity_max`), `scans` (filter `fits_me`)

Members enter the gravity range they can colonize in the profile (min and max, each optional,
decimal comma accepted; empty means the game default). The scan list filter "für mich besiedelbar" keeps planets whose latest
scan has a gravity inside that range; planets with unknown gravity are left out. It works in saved filters, using the range of whoever loads it.
Decision (user, 2026-12-13): a plain min/max range entered by hand.
Update 2026-12-14: the game's default for everyone is 0.5 g to 2 g; genetic traits (Herrscherinfo
→ Genetik, bought with genetic points from research) widen it. Empty profile fields now mean that
default, so the filter works for everyone. Pasting the Genetik page sets the range from
"Zulässige Kolonisationsgravitation" unless the profile was edited by hand afterwards.

### Saved filter presets for the scan list

- **Status:** done (2026-12-13)
- **Source:** iwdb `searchdb`, `profile_editpresets`
- **Area:** `scans` (`FilterPreset`, `scans/filters.py`, preset bar on the scan list)

Members save the current filters and sort order under a name (same name overwrites) and load
them as chips above the list. One preset can be the default: it is loaded when the scan list
is opened without filters; "zurücksetzen" (`?alle`) shows everything. Presets are personal
only for now (decision 2026-12-13); guests cannot save. Possible later: share a preset with
the alliance.

### Galaxy and alliance statistics

- **Status:** done (2026-12-13)
- **Source:** iwdb `m_galastats`, `m_allystats`
- **Area:** `universe` (`/universum/statistik/`, subnav "Statistik")

Per galaxy: systems, known systems and systems with a system view (with share of the galaxy),
colonies, players, alliances and geo-scanned planets, plus a total row. Per alliance: players
with colonies, colonies per galaxy, share of all known colonies and share of the summed alliance
points from the alliance ranking; colonies of players without an alliance form their own row.

### Scan highscore

- **Status:** done (2026-12-13)
- **Source:** iwdb `showhighscore`
- **Area:** `scans` (`/sondierungen/highscore/`)

Ranking of members by geo scans, system views (solar system as text or API JSON) and all
recognized pastes, for 7, 30 or 90 days or all time, by paste time. Linked from the scan list.
Only stored pastes count; texts deleted by an admin drop out of the ranking.

### Political map

- **Status:** done (2026-12-13)
- **Source:** iwdb `m_polkarte`
- **Area:** `universe` (overview, `?ansicht=politik`)

The galaxy overview can be coloured by diplomacy instead of age. With several alliances in one
system the most important relation wins: Krieg, then own alliance, Bündnis, NAP; other
colonised systems are grey. The per-galaxy line counts systems per status.

### Production, resources and transfer statistics

- **Status:** done (2026-12-11)
- **Source:** user, 2026-12-11; iwdb `m_ress`, `s_resskolo`, `m_transferliste`
- **Area:** `economy`, `logistics`, `ingest/parsers/planet_status.py`,
  `ingest/parsers/transport_report.py`

Production and resources come from the sidebar "PLANETENSTATUS" that almost every copied page
contains: stock, production per hour, storage and bunker of the active planet, stored per
paste for the submitter (`PlanetStatus`, newest snapshot per planet flagged). The page
"Wirtschaft" lists members and colonies with totals per member and for the alliance, and marks
storage that is at least 90 % full. A member with several planets is one summary row (sums,
oldest snapshot) that opens the planet rows (user, 2026-12-19). Without coordinates in the
sidebar the active planet comes from the start page ("PLANETENÜBERSICHT [g:s:p] Name", also on
the phone), from the name under "Heimatwelt"/"Kolonie" in the desktop sidebar, or from the page
title of "Wirtschaft"; the own planets under "AUSBAUSTATUS" (only those with work in progress)
help to match the name (2026-12-21, idea from the fork of Frighty91). Transport reports become `Transfer` records (one per
transport, even if both sides paste it); the page "Transfers" sums what each player sent and
received per resource for 7/30/90 days or all time. A transport is booked as a delivery on
the receiver's open orders at the target planet, oldest order first, each capped at its open
quantity (once per transport). Until 2026-12-21 only a single open order was booked; with two
open orders at one planet (e.g. a repeating order whose predecessor was not complete) nothing
was booked (user, 2026-12-21). What a transport carried and no delivery or claim booked can be
assigned to an open order of the receiver by hand under "Letzte Transporte" (sender, receiver,
admins, HP, HC); the requester may delete deliveries a report booked on their order, so a
wrong booking can be assigned again. A transport between one's own planets is neither booked
nor offered for assignment; until 2026-12-23 it was booked on the sender's own order at the
target planet (user, 2026-12-23).

Decisions (user, 2026-12-11): automatic booking on orders; guests do not see economy data by
default, configurable in the site settings ("Gäste sehen Wirtschaftsdaten").

Open:

- The sidebar shows only the active planet. Colonies stay outdated until a member copies a
  page with that colony active. The game's page "Wirtschaft → Produktion & Verbrauch" shows the
  active planet only ("Gesamtwirtschaft aller Kolonien folgt später.", copy of 2026-12-19), so
  no dedicated parser for now. The shipyard JSON lists all planets with their current stock
  (`planets[].resources`, no rates); a possible source for colonies that were not active.
- The owner of a snapshot is the member who pasted it. Pasting someone else's page would file
  it under the wrong member.
- Only resource cargo is known. A transport report with ships has no copy yet; its rows would
  currently be read as resources. Transfers with non-members are stored and counted.

### Orders of resources and ships

- **Status:** done (2026-12-11)
- **Source:** user, 2026-12-11; iwdb `m_bestellung`, `m_bestellung_schiffe` *(GitHub)*
- **Area:** new app `logistics`

A member orders resources and ships to a planet (coordinates, default: home planet), with
purpose ("Zweck") and priority (niedrig / normal / dringend). Ships can only be chosen from the
tech tree (kind "Schiff"). Other members record partial deliveries; a delivery cannot exceed
the open quantity. When every line is delivered, the order is done automatically; deleting a
delivery opens it again. The requester, admins, HP and HC can mark an order as done, cancel
it or open it again; suppliers (or managers) can delete their deliveries. Guests can read.

Added 2026-12-13 (user): the same people can edit an open order (target, priority, purpose,
note, quantities, add or remove lines). A quantity cannot drop below what was already
delivered, so lines with deliveries stay. Lowering quantities to the delivered amount completes
the order. The actions sit at the top of the order page, with a hint that an order can be
marked as done before everything has arrived.

Decisions (user, 2026-12-11): partial deliveries as in the iwdb; ships can be handed over to
other players in the game; ships only from the tech tree; extra fields are purpose and
priority (no deadline, no payment).

Open:

- Energy and population are assumed not to be transportable and are not offered
  (`NOT_TRANSPORTABLE` in `logistics/models.py`). Check in the game, also for credits.
- Orders cannot be edited yet; cancel and create a new one.
- Match deliveries automatically against fleet pastes (iwdb `m_lieferung`). The fleet overview
  is parsed, but a copy with a transport flight (target, cargo) is still missing.
- No notifications; members have to look at the list.

### Derive "owned" buildings from owned research

- **Status:** done (2026-12-10)
- **Source:** user feedback, 2026-12-09
- **Area:** `techtree` (owned marks, path planner)

Original message (German, verbatim):

> verbesserungsvorschlag: wenn forschungen markiert sind als "vorhanden" dann die gebäude, die
> sich daraus bauen lassen, ebenfalls gleich als "vorhanden" markieren sofern alle
> voraussetzungen erfüllt sind dafür

Summary: when a member marks research as owned ("vorhanden"), buildings whose requirements are
then all met should be marked as owned too.

Notes and questions:

- "Owned" for a building currently means it is built, while all requirements met only means it
  *can* be built. Decide whether the derived state is the same `OwnedTech` mark or a separate
  state such as "baubar" (buildable), shown in the list, detail page and planner.
- Requirements may have `min_level`; owned marks have no level. Decide how levelled
  requirements count (ignore the level, or treat them as not met).
- Requirements come per origin page (`Requirement.origin`); use the union of all statements.
  Placeholder items (`is_placeholder`) have unknown requirements and must not be derived.
- Should derivation cascade (building → items that need the building), or only one step from
  research to buildings?
- Triggers: manual toggle (`toggle_owned`) and pastes (`_sync_owned` in
  `techtree/handlers.py`). If marks are stored, removing a research mark must also handle the
  derived marks, and `reparse` must stay idempotent. A computed state (no stored marks) avoids
  both problems.

Decision and implementation (2026-12-10): a computed state "baubar" instead of stored marks
(`buildable_ids` in `techtree/graph.py`). An item is buildable when it is a building, ship or
defense, not owned, not a placeholder, has at least one known requirement and all of them are
owned (union over all origins). `min_level` is ignored, and it does not cascade. Shown in the
list (card mark and status filter "baubar"), on the detail page (badge, "Ermöglicht" chips) and
on the map (node style, tooltip, info panel, legend). Nothing is stored, so toggling marks and
`reparse` need no follow-up.

### Docker test commands in AGENTS.md do not work

- **Status:** done (2026-12-09)
- **Source:** found while testing the rating, 2026-12-09

The documented `docker compose -f compose.yaml -f compose.<db>.yaml run --rm web pytest` failed:
the image had no pytest, the MariaDB user could not create `test_iudb`, and a `.env` was needed.

Fix: `compose.test.yaml` with services `test-sqlite`, `test-postgres` and `test-mariadb`
(own project name `iudb-test`, databases on tmpfs, no `.env`, MariaDB tests as root like CI)
and a `test` stage in the Dockerfile with the dev extras. The runtime image is unchanged and
still the default target. Also added `tests/fixtures/eingang` to `.dockerignore`: raw game
copies were copied into images built from a working copy that had them.

### Paste form right after submitting

- **Status:** done (2026-12-20)
- **Source:** user feedback, 2026-12-20

After submitting, the paste page shows the empty form again instead of a separate result page,
so the next copy can be pasted without a click. A short line per text above the form says what
was recognised; the result tables follow below the form. The "Auswerten" button is also above
the text field.

### Correct the values of new homeworlds

- **Status:** done (2026-12-24)
- **Source:** user feedback, 2026-12-23

The game replaces a planet's values when it becomes a new player's homeworld, so an older geo scan
is wrong. The system view now puts the known homeworld values on top of it (see docs/rating.md,
"Homeworlds").

## Rejected

### iwdb features not taken over

- **Status:** rejected (user, 2026-12-11, comparison with the old iwdb)

- News, shoutbox and personal notepad (`m_news`, `m_shoutbox`, `m_notice`): not wanted; the
  alliance communicates elsewhere.
- Free-text admin log (`m_log`): the automatic audit log is enough.
- Sitting with stored game logins: design rule 8, no game passwords.
- Icewars-only modules: colour table, code book, planet demolitions (`m_colors`, `m_code`,
  `m_sprengung`).
- Admin pages for buildings, ship types, menu and styles: items come from pastes.
