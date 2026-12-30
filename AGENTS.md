# AGENTS.md

Guidance for anyone working on this repository, human or AI coding agent. Read it before
changing code. [CONTRIBUTING.md](CONTRIBUTING.md) covers the workflow for pull requests.

## What iudb is

A self-hosted database for one alliance in the browser game IceUniverse (iceuniverse.de, in
alpha). Members copy game pages (Ctrl+A, Ctrl+C) and paste them into iudb. Parsers turn the text
into records: geo scans, tech tree items, owned research and buildings.

Stack: Python ≥ 3.12, Django, server-rendered templates with htmx, no JavaScript build step.
Vendored front-end libraries live in `core/static/iudb/vendor/`.

## Language rule

| Element | Language |
|---|---|
| Code identifiers, comments, docstrings | English |
| Documentation (`README.md`, `docs/`, this file) | English |
| Commit messages, pull request texts, issues | English |
| Templates, messages, form labels, `verbose_name`, help texts | **German** |
| Parser warnings and result messages shown to users | **German** |
| Output of management commands used by admins (`reparse`) | **German** |
| Regexes and labels matching game text, test fixtures | **German** (that is the game) |

When a docstring quotes game text, keep the quote in German, e.g.
`"""Split at the heading "Geologischer Sondierungsbericht"."""`.

## Layout

| Path | Contents |
|---|---|
| `config/` | settings (environment-based), URLs, WSGI; `settings_test.py` for pytest |
| `core/` | site settings singleton, base layout, template tags, CSS, vendored JS, `cleanup`, `backup` and `copy_database` |
| `accounts/` | user model with roles admin/member/guest, invites, audit log, permissions |
| `ingest/` | `Paste` model (raw text), parser registry, handler registry, paste views, `reparse` |
| `ingest/parsers/` | one module per game page; shared helpers in `util.py` and `tech_common.py` |
| `scans/` | planets, geo scans, rating, filters, CSV export |
| `techtree/` | tech items, costs, requirements, revisions, owned items, graph and path planner |
| `universe/` | solar systems, players, alliances, diplomacy, planet owners and history, reservations |
| `fleet/` | members' ships per planet and active flights from the fleet overview, joint defense, attack plans |
| `planning/` | build plans of the members and team goals, evaluated against tech tree, buildings and stock |
| `mcp/` | MCP server for AI assistants: JSON-RPC endpoint, read-only tools, OAuth authorization server (see `docs/mcp.md`) |
| `tests/` | pytest suite; `tests/fixtures/` holds anonymized game copies |
| `docs/` | installation, operations, parser guide, MCP server |
| `PLAN.md` | ideas, user feedback and open topics; add new ones there, update status when done |

## Core design rules

1. **Store raw text first.** Every paste is saved as `Paste` before parsing. Parsers may fail or
   change; `manage.py reparse` re-processes stored pastes. Never drop the raw text. Texts are
   stored compressed or as differences to a similar one: always read and write `Paste.raw_text`, never the columns behind it.
2. **Parsers are pure.** `recognize(text) -> float` and `parse(text) -> ParseResult` do not touch
   the database. Domain apps store records through handlers registered with
   `@handles(kind)` in `<app>/handlers.py`. `ingest` must not import domain models.
3. **Handlers are idempotent.** `reparse` runs them again on old pastes. Re-processing an older
   paste must not overwrite newer data (see `_sync_owned` in `techtree/handlers.py`).
4. **Bump the parser `version`** whenever its output changes, so `reparse --outdated` finds
   affected pastes.
5. **Be tolerant.** The game is in alpha. Unknown "label: value" lines go into `extra` instead of
   raising. Add a German warning to the record when something looks off.
6. **Three databases.** SQLite, PostgreSQL and MariaDB/MySQL must all work. Use the Django ORM
   only: no raw SQL, no database-specific fields or lookups, no `JSONField` queries beyond what
   all three support. CI runs the suite on all three.
7. **Migrations** are created with `makemigrations` and committed. Once a release is deployed,
   never edit an existing migration; add a new one.
8. **Security.** No game passwords. Data comes from members: pasted text, uploaded files, or
   ways the game itself offers or allows, such as official share or export links a member
   pastes. Do not block what the game allows; do not build what it does not (scraping, bots,
   automated game actions, logging into the game). Passive capture is allowed: a script in the
   member's own game tab may forward what that tab loads or shows anyway (the game client's
   responses, the page text) without a click. It must not send a single request to the game of
   its own, click, navigate or read pages the member does not open, and no game password or
   game session token may leave the browser. Registration by invite only. Check permissions with `accounts/permissions.py` (`admin_required` for
   technical administration, `manager_required` for member management by admins and HP/HC,
   `submit_required`); guests are read-only. The iudb role (`User.role`) and the in-game rank
   (`User.game_rank`) are separate on purpose; never derive technical rights from the rank alone. Log admin-relevant actions with `AuditEvent.log`.
9. **Keep scope small.** New features go into their own Django app or extend an existing one
   through handlers; avoid coupling apps directly.

## Working with game copies (fixtures)

- Raw copies go into `tests/fixtures/eingang/` (gitignored). Never commit raw copies.
- Before a copy becomes a fixture, **anonymize** it: replace other players' and alliances' names
  (`SpielerA`, `AllyB`, …) and the contributor's own coordinates. The game developer's name may
  stay where it appears as game content.
- Fixture names: `<page>_<YYYY-MM-DD>.txt`; hand-made samples start with `synthetic_`.
- Every parser change needs a test against a real (anonymized) fixture. Keep old fixtures so old
  formats stay covered while they are supported.
- See `docs/parser.md` for the parser workflow and `tests/fixtures/README.md` for details.

## Commands

```bash
python -m venv .venv && .venv/bin/pip install -e ".[dev]"   # Windows: .venv\Scripts\pip
pytest                                   # SQLite, uses config.settings_test
ruff check . && ruff format --check .    # lint and format (line length 120)
python manage.py makemigrations --check --dry-run
```

Testing against PostgreSQL or MariaDB locally (Docker, no `.env` needed; see `compose.test.yaml`):

```bash
docker compose -f compose.test.yaml run --rm --build test-postgres
docker compose -f compose.test.yaml run --rm --build test-mariadb
docker compose -f compose.test.yaml down       # stop the test databases
```

On Windows, set `PYTHONIOENCODING=utf-8` when printing game text to the console.

## Before you finish a change

- `pytest` passes, `ruff check .` and `ruff format --check .` are clean.
- `makemigrations --check` reports no missing migrations.
- User-facing strings are German; comments and docs are English.
- If the change completes or touches a topic in `PLAN.md`, update its status there.
- Docs in `docs/` are updated if behaviour, setup or a parser changed.
