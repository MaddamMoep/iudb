# iudb – alliance database for IceUniverse

A database for one alliance in the browser game [IceUniverse](https://iceuniverse.de), inspired by
the old Icewars database "iwdb". Members copy game pages (Ctrl+A, Ctrl+C) and paste them into
iudb, which parses them and makes the data available to all members.

The user interface is in German, like the game. Code, comments and documentation are in English
(see [AGENTS.md](AGENTS.md) and [CONTRIBUTING.md](CONTRIBUTING.md)).

![Start page of iudb with demo data: stats, best free planets, latest geo scans and recent pastes](docs/images/home.png)

*Start page with demo data from the anonymized test fixtures.*

> **Status: early version.** The game is in alpha and its pages still change. That is why iudb
> stores every pasted text raw and can parse it again after a parser update.

## Features

- **Members:** access by invite link only; roles admin / member / guest (read-only); login
  lockout after failed attempts; one-time links from an admin to reset a forgotten password;
  audit log of all important actions. Members set their play
  style (Buddler and its Chemie, Eisen and Eis-Wasser variants, Fleeter, Forscher, Händler,
  Monarch, Wandler) in the profile. Overviews of the members'
  known planets and of their buildings (count on all planets, from the building JSON, and per
  planet with the userscript), and their build queues (what is built where, when slots free up).
- **Geo scans:** paste geological survey reports. Table with filters (galaxy, system range,
  planet type, life conditions, densities, ice amount, gravity range, moon, rating, score, age;
  most of them in a row under the column headings), planet types marked with the colour of
  the system's nebula, sorting, a score from densities,
  life conditions, moon and special properties with a rating tier derived from it
  (configurable, see [docs/rating.md](docs/rating.md)), small bars under the densities, a planet
  page with the score and bars for each density, history per planet, CSV export, saved
  personal filters (one can be the default), a filter on the gravity range a member can
  colonize (game default 0.5 g to 2 g, taken from the pasted
  Genetik page or set in the profile), a highscore of who submitted how many geo
  scans and system views, and a list of known planets that still need a geo scan (filters on
  galaxy, system range, planet type and occupancy); members claim planets there for a survey,
  one by one or a whole system, so two do not survey the same planet.
- **Tech tree:** paste research and building pages. They build up the tech tree with costs,
  requirements and unlocks, as a list and as a graph. The **path planner** shows the way to a
  goal in the right order, with the total research points and resources, and the research
  duration from the member's FP per hour. Changes after game updates are kept as history and
  listed per pasted text on a "Techtree-Änderungen" page.
- **Universe:** paste galaxy maps, solar systems, rankings and the diplomacy page. Overview of
  all galaxies coloured by the age of the last system view, by scan progress (how many free
  planets that can be scanned have a geo scan) or, as a political map, by diplomacy status, or by the members' visibility range, a list of systems in sight whose view is old or missing, statistics per galaxy and alliance (coverage, colonies, shares), system
  pages with owners, a player list (alliance, points, planets, last seen) and an alliance list
  with diplomacy colours (own, Bündnis, NAP, Krieg). Single players can be marked as Feind or Freund. Ownership changes are recorded. Members can **reserve free
  planets** ("bitte nicht besiedeln"); a reservation ends when it expires, is released or the
  planet shows up colonised. The geo scan list shows owners and filters on free planets.
- **Orders:** members order resources or ships (from the tech tree) to one of their planets,
  with purpose and priority. Others record what they sent as partial deliveries; an order is
  done when everything has arrived, or when the requester closes it early or cancels it. Open
  orders can be edited (target, priority, quantities; not below what was already delivered).
  An order can repeat every few days with the same lines (daily job `repeat_orders`).
  The transport calculator tells how many transporters an amount (or the rest of an open order)
  needs, from the cargo capacity of the ships in the tech tree or the members' fleets and the space each resource takes.
- **Offers:** members offer resources or ships they have to spare. Others claim part of it for
  one of their planets, or the provider names the recipient (also afterwards); the provider marks claims as sent, or a pasted transport report does. An offer is given away when
  everything is claimed, or when the provider closes or withdraws it.
- **Economy:** every pasted game page updates the stock and production per hour of the planet
  that was active while copying (sidebar "Planetenstatus"): overview per member and colony
  with totals and nearly full storage marked, sortable by resource, research points and age.
  Pasted transport reports give transfer rankings (who sent and received what, and the balance
  of both; points weighted per resource in the settings, ships with their build costs or values
  admins set, alliance treasury bookings as credits), mark
  matching offer claims as sent and are booked automatically on a matching open order.
  The pasted alliance treasury page shows the balance, the alliance tax, deposits and
  withdrawals per member and each member's tax statement.
  Guests see this only if the site settings allow it.
- **Userscript (optional):** forwards the research, buildings, shipyard, ranking and galaxy
  views, the planet status, the build queues and buildings per planet, the fleet with its flights and the fleet reports (transports, ship
  transfers, geo surveys) a member opens in the game, without copying (passive; see [docs/parser.md](docs/parser.md)).
- **AI assistants (optional, off by default):** an MCP server lets members ask iudb from Claude,
  ChatGPT or IDE agents, with their own rights; a second setting lets assistants also paste pages,
  reserve planets and book deliveries and claims (see [docs/mcp.md](docs/mcp.md)).
- **Monitoring (optional):** Prometheus metrics at `/metrics` behind a token, and logfmt lines
  for logins, failed logins and other audit events (see [docs/operations.md](docs/operations.md)).
- **Start page:** key figures (new geo scans this week, own tech tree progress, open orders), the
  best free and unreserved planets by score with a mark when their gravity suits the member, the
  newest geo scans, recent pastes and the member's own reservations.
- **Phone friendly:** collapsible menu, sideways scrolling tables, foldable filters, pinch zoom
  on the tech tree map and pasting from the clipboard (see [docs/mobile.md](docs/mobile.md)).
  The look (colours, components) is described in [docs/design.md](docs/design.md).
- **Database of your choice:** SQLite (default), PostgreSQL or MariaDB/MySQL.

## Running iudb on the internet

You need a small Linux server (about 3–5 € a month), a domain or subdomain and an hour of time.
[docs/hosting.md](docs/hosting.md) walks you through it step by step, from the empty server to
the first invite link. Releases and their notes are listed under
[Releases](https://github.com/n4cer/iudb/releases); [CHANGELOG.md](CHANGELOG.md) collects all
changes.

## Quick start with Docker

```bash
cp .env.example .env        # set IUDB_SECRET_KEY and your domain
docker compose pull         # released image from ghcr.io (or: docker compose up -d --build)
docker compose up -d
docker compose exec web python manage.py createsuperuser
```

Then log in at http://127.0.0.1:8000 and create links for the other members under
*Einladungen*. For use on the internet, put a reverse proxy with HTTPS in front (example in
[docs/Caddyfile.example](docs/Caddyfile.example)).

Details: [docs/installation.md](docs/installation.md) (with and without Docker, all three
databases) and [docs/operations.md](docs/operations.md) (backup, retention, updates, switching databases).

## Development

```bash
python -m venv .venv
.venv/bin/pip install -e ".[dev]"        # Windows: .venv\Scripts\pip ...
export IUDB_DEBUG=1                      # Windows PowerShell: $env:IUDB_DEBUG = "1"
python manage.py migrate
python manage.py createsuperuser
python manage.py runserver
pytest
ruff check . && ruff format --check .
```

How parsers work and how to adapt them to game changes: [docs/parser.md](docs/parser.md).
Before contributing, read [CONTRIBUTING.md](CONTRIBUTING.md).

## Principles

- **Data from members:** pasted text, uploaded files, or what the game itself offers, such as
  official share links, or passively forwarded from the member's own game tab (only what the
  member opens anyway). No scraping, bots or automated game actions.
- **No game passwords** are stored.
- No handwritten SQL, so all three databases work. CI runs the tests against SQLite,
  PostgreSQL and MariaDB.
- No code from the old iwdb was reused, only the ideas.

## License

[MIT](LICENSE). Bundled libraries under `core/static/iudb/vendor/` are under their own licenses:
htmx (0BSD) and Pico CSS (MIT).
