# MCP server: asking iudb from an AI assistant

iudb has a small MCP server (Model Context Protocol). A member connects it to an AI assistant
and asks in plain language, e.g. "Welche freien Planeten mit Gold gibt es in Galaxie 3 nahe
3:42:3?". The assistant calls iudb's tools and answers from the results. The tools only read,
with the rights of the member whose access token is used.

## Switching it on

The admin turns on "MCP-Zugang für KI-Assistenten erlauben" in the settings (off by default).
**Data leaves the alliance:** questions and iudb's answers go to the provider of the assistant.
The profile page says so next to the connection details.

## Connecting

Each member creates an access token in the profile ("Userscript und Zugangsschlüssel"; the same
tokens serve the userscript; a separate one named "MCP" can be revoked on its own). Guests get
no tokens. The server address is `https://<iudb>/mcp/`, the token goes into the header
`Authorization: Bearer iudb_…`.

- **Claude Code:** `claude mcp add --transport http iudb https://<iudb>/mcp/ --header "Authorization: Bearer iudb_…"`
- **Clients with a JSON configuration** (Claude Desktop, Cursor, VS Code): either as an HTTP
  server with that header, if the client supports it, or through the bridge `mcp-remote`:

  ```json
  {
    "mcpServers": {
      "iudb": {
        "command": "npx",
        "args": ["mcp-remote", "https://<iudb>/mcp/", "--header", "Authorization:${IUDB_AUTH}"],
        "env": {"IUDB_AUTH": "Bearer iudb_…"}
      }
    }
  }
  ```

  (The header value goes through an environment variable because some clients split arguments
  at spaces, on Windows in particular.)
- Clients that only accept OAuth for remote servers (connectors in web interfaces) do not work
  yet; iudb would have to become an OAuth provider for that.

## Tools

| Tool | What it answers | Built on |
|---|---|---|
| `search_scans` | planets with a geo scan, filtered like the scan list (galaxy, system range, type, rating, densities, gravity, specials, moon, age, occupancy, "fits me"), with owner and reservation | `scans.filters.ScanFilterForm`, `scans.queries.scanned_planets` |
| `get_planet` | one planet with all geo scans, owner, reservation and owner changes | `scans`, `universe` |
| `unscanned_planets` | known, scannable planets without a geo scan, optionally by distance to a position | `scans.filters.UnscannedFilterForm`, `scans.queries.unscanned_planets` |
| `find_player` | player by (part of the) name: alliance, diplomacy, points, rank, planets | `universe` |
| `get_alliance` | alliance by tag: diplomacy, points, members | `universe` |
| `absences` | current and upcoming absences of members | `accounts.Absence` |
| `orders` | orders with what is still missing (open by default; mine; one by id) | `logistics` |
| `offers` | offers of spare resources or ships with what is still available and who claimed what (open by default; mine; by item; one by id) | `logistics` |
| `economy` | stock, production per hour and storage per member and planet from the latest pasted sidebar, FP per hour, nearly full storage, totals; filter by member, resource, nearly full | `economy.PlanetStatus` |
| `member_ships` | ships per member and planet from the fleet overview with totals, active flights, open shipyard orders and shipyard slots; filter by member and ship | `fleet` |
| `tech_plan` | the steps to a research, building or ship, with FP and costs using the member's government factor; what the member already owns is left out | `techtree.graph.plan_for` |

`economy` and `member_ships` follow the pages: guests only see them if the setting "Gäste sehen
Wirtschaftsdaten" is on (guests get no tokens today, so this is a safeguard).

Results are JSON (`structuredContent`, and the same as text). Keys are English, values and
labels German like the site; every planet, player, alliance and order carries its `url` on iudb.

## Protocol

Stateless "streamable HTTP" with plain JSON responses (`mcp/views.py`): one POST per JSON-RPC
request, `initialize`, `ping`, `tools/list` and `tools/call`; notifications get `202`. No
server-sent events (`GET` gives `405`) and no sessions. Protocol versions 2024-11-05 to
2025-11-25 are accepted. Requests from a browser page of another origin are refused (DNS
rebinding). At most `IUDB_MCP_PER_MINUTE` requests per token and minute (default 60).
Tool calls are logged at INFO (`mcp tool=… user=…`), not in the audit log.

## Adding a tool

Add a function with `@tool(...)` in `mcp/tools.py`: name, German title and description (the
assistant reads them to pick a tool), and a JSON schema of the arguments. Reuse the querysets
and forms of the pages instead of writing new queries, check the member's rights like the page
does, raise `ToolError` with a German message for wrong input, and add a test in
`tests/test_mcp.py`. Write tools come later, each behind its own permission and logged with
`AuditEvent`.
