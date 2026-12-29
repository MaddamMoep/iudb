# MCP server: asking iudb from an AI assistant

iudb has a small MCP server (Model Context Protocol). A member connects it to an AI assistant
and asks in plain language, e.g. "Welche freien Planeten mit Gold gibt es in Galaxie 3 nahe
3:42:3?". The assistant calls iudb's tools and answers from the results. The tools read with
the rights of the member whose access token is used; if the admin allows it, a few tools also
write in the member's name (see "Write tools").

## Switching it on

The admin turns on "MCP-Zugang für KI-Assistenten erlauben" in the settings (off by default).
**Data leaves the alliance:** questions and iudb's answers go to the provider of the assistant.
The profile page says so next to the connection details.

A second setting, "KI-Assistenten dürfen auch schreiben" (off by default), adds the write
tools. The profile and the consent page of OAuth tell the member whether the assistant may
change something.

## Connecting

The server address is `https://<iudb>/mcp`. Guests cannot connect.

**With OAuth** (connectors in claude.ai, Claude Desktop and the Claude apps, ChatGPT and other
clients that add remote servers by URL): add a custom connector with the address. The client
registers itself, sends the member to iudb's consent page ("Assistent mit iudb verbinden"),
and gets an access token valid for one hour plus a refresh token. Connected assistants are
listed in the profile and can be disconnected there.

**With an access token** (Claude Code, configuration files): the member creates a token in the
profile ("Userscript und Zugangsschlüssel"; the same tokens serve the userscript; a separate
one named "MCP" can be revoked on its own) and sends it as `Authorization: Bearer iudb_…`.

- **Claude Code:** `claude mcp add --transport http iudb https://<iudb>/mcp --header "Authorization: Bearer iudb_…"`
- **Clients with a JSON configuration** (Claude Desktop, Cursor, VS Code): either as an HTTP
  server with that header, if the client supports it, or through the bridge `mcp-remote`:

  ```json
  {
    "mcpServers": {
      "iudb": {
        "command": "npx",
        "args": ["mcp-remote", "https://<iudb>/mcp", "--header", "Authorization:${IUDB_AUTH}"],
        "env": {"IUDB_AUTH": "Bearer iudb_…"}
      }
    }
  }
  ```

  (The header value goes through an environment variable because some clients split arguments
  at spaces, on Windows in particular.)

## Tools

| Tool | What it answers | Built on |
|---|---|---|
| `search_scans` | planets with a geo scan, filtered like the scan list (galaxy, system range, type, rating, densities, gravity, specials (`special` as text, `must` and `without` as lists of names, nebulae included), moon, age, occupancy, visibility range (`visible`: `me` or `alliance`), "fits me"), with owner and reservation | `scans.filters.ScanFilterForm`, `scans.queries.scanned_planets` |
| `get_planet` | one planet with all geo scans, owner, reservation and owner changes | `scans`, `universe` |
| `unscanned_planets` | known, scannable planets without a geo scan, optionally by distance to a position; who claimed each for a survey (`claim`: `free` or `mine`), filter by visibility range (`visible`) | `scans.filters.UnscannedFilterForm`, `scans.queries.unscanned_planets` |
| `find_player` | player by (part of the) name: alliance, diplomacy, mark (Feind/Freund), points, rank, planets, estimated activity with the gain of the last 24 and 72 h; for a single match also the last 20 rankings (`score_history`) | `universe`, `universe.activity` |
| `get_alliance` | alliance by tag: diplomacy, points, members with their estimated activity, score history from the pasted rankings | `universe`, `universe.activity` |
| `inactive_players` | players whose points have not risen for more than `min_hours` (default 72), longest first; filter by galaxy, system range, alliance and diplomacy; players without enough history and absent members are only counted | `universe.activity` |
| `solar_system` | one solar system like its page: center, feature, every position with type, owner, diplomacy, mark of the owner, reservation, survey claim, surveys on their way and the latest geo scan; `visible_to`: members who see the system | `universe`, `scans`, `fleet.surveys_by_coords` |
| `absences` | current and upcoming absences of members | `accounts.Absence` |
| `orders` | orders with what is still missing and what is on its way (`under_way`, from the active flights, with economy access only; open by default; mine; one by id) | `logistics` |
| `offers` | offers of spare resources or ships with what is still available and who claimed what (open by default; mine; by item; one by id) | `logistics` |
| `economy` | stock, production per hour and storage per member and planet from the latest pasted sidebar, FP per hour, nearly full storage, totals (the credit balance once per member), credits with tax and welfare from the game API; filter by member, resource, nearly full | `economy.PlanetStatus` |
| `transfer_ranking` | the transfer page's rankings (sent, received, balance) for 7, 30, 90 days or all, with points, amounts, handed-over ships and treasury bookings; filter by player | `logistics.views.transfer_rankings` |
| `alliance_treasury` | treasury balance and tax settings from the latest treasury page, deposits and payouts per member, recent bookings; filter by member | `economy.TreasurySnapshot`, `TreasuryTransaction` |
| `member_buildings` | buildings of the active members: count on all planets or only "owned", and per planet where the userscript sent the planet's buildings; filter by building and member | `techtree.OwnedTech`, `techtree.PlanetBuilding` |
| `member_constructions` | build queues of the members' planets: slots, free slots, buildings in construction and waiting, when the queue ends, ship orders with the next and the last finish | `techtree.MemberPlanet`, `techtree.views.queue_state` |
| `incoming_fleets` | fleets of other players on their way to the members' planets with arrival, origin, owner of the origin planet, mission and diplomacy (`suspicious`: not from the own or an allied alliance); warning time per planet | `fleet.incoming` |
| `defense_plans` | open attacks and drills (`drill`) entered by the members, with the promised ships, their latest departure (`leave_by`) and whether they fly already | `fleet.defense` |
| `member_ships` | ships per member and planet from the fleet overview with totals (`can_scan` marks ships that can fly geo surveys), active flights (with `cargo`, `survey_result_at` and `recall`), open shipyard orders and shipyard slots; filter by member and ship | `fleet` |
| `tech_plan` | the steps to a research, building or ship, with FP and costs using the member's government factor; what the member already owns is left out | `techtree.graph.plan_for` |

`economy`, `member_ships`, `incoming_fleets`, `defense_plans`, `member_constructions`, `transfer_ranking` and `alliance_treasury` follow the pages: guests only see them if the setting "Gäste sehen
Wirtschaftsdaten" is on (guests get no tokens today, so this is a safeguard).

The activity is an estimate from the rankings, see [operations.md, "Player activity"](operations.md#player-activity).

### Write tools

Listed in `tools/list` and callable only when both settings are on and the member may submit
(never for guests); otherwise a call answers with a tool error. Each one uses the same service
as its page, so the rules are the same, and logs the same `AuditEvent` with "(per MCP)" added.
Annotations: `readOnlyHint: false`, `destructiveHint: false`.

| Tool | What it does | Built on |
|---|---|---|
| `submit_page` | stores and parses a copied game page like the paste page; a known text is not stored twice | `ingest.services.submit` |
| `reserve_planet` | reserves a free, known planet for the member | `universe.reservations.reserve` |
| `release_reservation` | releases the active reservation of a planet (own, or any as admin, HP or HC) | `universe.reservations.release` |
| `add_delivery` | books what the member sent for an open order; items by name, e.g. `{"Eisen": 5000}`, at most what is missing | `logistics.booking.book_delivery` |
| `claim_offer` | claims items of another member's open offer for one of the member's planets | `logistics.booking.book_claim` |

Results are JSON (`structuredContent`, and the same as text). Keys are English, values and
labels German like the site; every planet, player, alliance and order carries its `url` on iudb.

## Protocol

Stateless "streamable HTTP" with plain JSON responses (`mcp/views.py`): one POST per JSON-RPC
request, `initialize`, `ping`, `tools/list` and `tools/call`; notifications get `202`. No
server-sent events (`GET` gives `405`) and no sessions. Protocol versions 2024-11-05 to
2025-11-25 are accepted. Requests from a browser page of another origin are refused (DNS
rebinding). At most `IUDB_MCP_PER_MINUTE` requests per token and minute (default 60).
Tool calls are logged at INFO (`mcp tool=… user=…`); only what the write tools change goes to
the audit log.

## OAuth

iudb is its own authorization server (`mcp/oauth.py`, models in `mcp/models.py`), following
the MCP authorization specification:

| What | Where |
|---|---|
| Protected resource metadata (RFC 9728) | `/.well-known/oauth-protected-resource` (also with `/mcp` appended); named in the `WWW-Authenticate` header of every 401 from `/mcp` |
| Authorization server metadata (RFC 8414) | `/.well-known/oauth-authorization-server`; the issuer is the site root |
| Dynamic client registration (RFC 7591) | `POST /oauth/register/`: public clients only (`token_endpoint_auth_method` `none`), redirect URIs on https or http loopback, at most 10 registrations per IP and minute |
| Authorization | `GET /oauth/authorize/`: login, then the consent page; code flow with PKCE (`S256` only); `resource` (RFC 8707) must name `/mcp` (with or without slash) if sent; answers carry `iss` |
| Token | `POST /oauth/token/`: `authorization_code` (one use, 10 minutes, bound to client, redirect URI and challenge) and `refresh_token` (rotated on every use, bound to the client) |

Access tokens start with `iudba_`, refresh tokens with `iudbr_`; only their SHA-256 hashes are
stored. A grant stops working when it is disconnected, when its member becomes a guest or is
deactivated, and after `IUDB_OAUTH_REFRESH_DAYS` (default 60) without a refresh. Client ID
metadata documents (URLs as client ids) are not supported; iudb never fetches URLs from
clients. `manage.py cleanup` removes old codes, disconnected grants and clients that never
connected.

## Adding a tool

Add a function with `@tool(...)` in `mcp/tools.py`: name, German title and description (the
assistant reads them to pick a tool), and a JSON schema of the arguments. Reuse the querysets
and forms of the pages instead of writing new queries, check the member's rights like the page
does, raise `ToolError` with a German message for wrong input, and add a test in
`tests/test_mcp.py`. A tool that changes data gets `write=True` (and `idempotent=False` if a
second call books again), calls the service the page uses (move the logic out of the view if it
lives there), logs with `_log`, and gets a test in `tests/test_mcp_write.py`.
