# Operations

## First admin and members

1. `python manage.py createsuperuser` creates the first admin (with Docker prefix it with
   `docker compose exec web …`).
2. Log in and enter the alliance name and tag under **Einstellungen**.
3. Create one link per member under **Einladungen**. The link is shown only once, is valid for
   7 days by default and for a single registration. Partner alliances get the role **Gast**
   (read-only).
4. Paste the alliance overview page (Allianzen → Übersicht) to take over the in-game ranks
   HP, HC and Mitglied. It also fills in the alliance name and tag if they are still empty.
5. Deactivate members who leave the alliance under **Mitglieder → bearbeiten**. Their data is
   kept.

### Roles and ranks

iudb keeps two separate things per user:

- **Role (Zugang)** – what the account may do technically: **Admin** (everything, including
  settings, re-parsing, deleting texts, audit log and the Django admin), **Mitglied** (paste and
  read) and **Gast** (read only).
- **Rank (Rang im Spiel)** – HP, HC or Mitglied, as in the game. Members with rank **HP** or
  **HC** may additionally invite people and manage members: create and revoke invites (not for
  the admin role), deactivate accounts, switch between Mitglied and Gast, and set ranks below
  their own. An HP can manage HCs and members, an HC only members. Nobody but an admin can edit
  admins. Guests never get management rights, whatever their rank.

#### Forgotten passwords

iudb sends no e-mails. An admin opens **Mitglieder → bearbeiten**, creates a link with "Link zum
Zurücksetzen des Passworts erstellen" and sends it to the member, e.g. in an in-game message.

- The link is shown only once, is valid for 24 hours and works once; a new link replaces an older one.
- Only admins create such links, not HP or HC, and only a superuser creates one for a superuser.
- The new password ends the member's other sessions and lifts a login lockout. Access tokens and
  connected assistants keep working: after a stolen password, revoke them as well.
- The audit log shows who created a link and when it was used.

#### Acting for a member

Admins can use iudb as another member, e.g. for someone who is away: "als … handeln" in the member
list. It works for active accounts with the role Mitglied, not for admins and guests. A bar on every
page shows it and leads back; it ends after an hour or on logout. Meanwhile the member's
rights apply and everything is stored in the member's name.

- The audit log shows the member and "durch …" with the admin, also for start and end; the log lines
  get `by=<admin>`. A text pasted this way names the admin on its page.
- The member sees on the start page for seven days that an admin acted for them.
- Password, access tokens and connected assistants of the member and the Django admin stay closed.
- The bookmarklet and the userscript do not switch: they send the admin's own game tab.

Universe data follows the same split: every member may paste galaxy views and rankings, but only
admins, HP and HC may apply the diplomacy page, change an alliance's diplomacy status by hand or
mark a single player as Feind or Freund (on the player's page).
Members may reserve free planets for themselves and extend or release their own reservations;
admins, HP and HC may reserve for others and release any reservation. How long a reservation
lasts is set under Einstellungen ("Planetenreservierung gilt", default 14 days).

The thresholds of the geo scan rating and the points for a moon and for special properties are
also set under Einstellungen; see [rating.md](rating.md). `python manage.py rating_stats` shows
the distribution of the scores to help choose the thresholds.

## Updates

New versions are published as [GitHub releases](https://github.com/n4cer/iudb/releases) with
notes on what changed; [CHANGELOG.md](../CHANGELOG.md) lists them all. With the released image:

```bash
git fetch --tags && git checkout vX.Y.Z   # the new version
# set IUDB_IMAGE_TAG=X.Y.Z in .env
docker compose pull && docker compose up -d      # migrations run automatically on startup
```

To follow `main` between releases, build from source instead:

```bash
git pull
IUDB_COMMIT=$(git rev-parse --short HEAD) docker compose up -d --build
```

`IUDB_COMMIT` puts the commit into the image: the page footer and the metric `iudb_info` show
it. Without it iudb runs the same and reports the commit as unknown.

After an update that changes parsers, re-parse the stored texts (see below).

## Re-parsing texts (`reparse`)

Every pasted text is stored raw. When a parser changes, for example because the game changed a
format, everything can be parsed again:

```bash
docker compose exec web python manage.py reparse              # unrecognized and failed texts
docker compose exec web python manage.py reparse --outdated   # all with an older parser version
docker compose exec web python manage.py reparse --parser geo_report
docker compose exec web python manage.py reparse --all --dry-run
```

Admins can also re-parse or delete single texts on a text's detail page. Deleting a text also
deletes the scans created from it.

## Backup

**SQLite (Docker):** `manage.py backup` makes a consistent copy while iudb is running (SQLite
online backup, also in WAL mode). Each run writes a file of its own,
`/data/backups/iudb-YYYY-MM-DD-HHMMSS.sqlite3`, so a backup right before an update does not
replace the night's one; it keeps all backups of the newest 14 days (`IUDB_BACKUP_DIR`,
`IUDB_BACKUP_KEEP`, or `--dir` / `--keep`). The backups lie in the same volume as the database,
so they protect against mistakes and failed updates, not against losing the disk: copy them to
another machine as well.

```bash
docker compose exec -T web python manage.py backup
docker compose cp web:/data/backups/ ./iudb-backups     # copy off the volume
```

A backup file is a normal SQLite database. To restore, stop iudb, copy the file over
`/data/iudb.sqlite3` (delete `iudb.sqlite3-wal` and `-shm` if present) and start again.

**PostgreSQL:** `docker/backup_postgres.sh DIRECTORY [DAYS]` runs on the Docker host and writes
`iudb-YYYY-MM-DD-HHMMSS.dump` (`pg_dump` custom format), then deletes dumps older than 14 days
(or `DAYS`). `manage.py backup` refuses to run with PostgreSQL.

```bash
docker/backup_postgres.sh ~/backup/iudb
```

To restore a dump (with `COMPOSE_FILE` set as described in [installation.md](installation.md)):

```bash
docker compose stop web
docker compose exec -T db dropdb -U iudb --force iudb
docker compose exec -T db createdb -U iudb iudb
docker compose exec -T db pg_restore -U iudb -d iudb --exit-on-error < iudb-DATE.dump
docker compose up -d
```

**MariaDB:**

```bash
docker compose -f compose.yaml -f compose.mariadb.yaml exec db sh -c 'mariadb-dump -u iudb -p"$MARIADB_PASSWORD" iudb' > iudb-$(date +%F).sql
```

**Database-independent** (JSON; to switch databases use `copy_database`, see below):

```bash
docker compose exec web python manage.py dumpdata --natural-foreign --exclude contenttypes \
  --exclude auth.permission --exclude axes --exclude sessions --indent 1 > iudb-$(date +%F).json
```

## Player activity

iudb estimates from the score history (`PlayerScore`, one entry per player, category and
ranking) whether a player still plays (`universe/activity.py`). The player list (with a filter
and sorting), the player and alliance pages and the MCP tools `find_player`, `get_alliance` and
`inactive_players` show it:

| `activity` | Time without a gain in total points |
|---|---|
| `active` | at most `IUDB_ACTIVITY_ACTIVE_HOURS` (default 24) |
| `quiet` | more than that, at most `IUDB_ACTIVITY_INACTIVE_HOURS` (default 72) |
| `probably_inactive` | more than `IUDB_ACTIVITY_INACTIVE_HOURS` |
| `unknown` | missing from the newest ranking, or no gain seen and the history is shorter than `IUDB_ACTIVITY_INACTIVE_HOURS` |

- The time counts up to the newest ranking, not up to now. An incomplete copy is not used as the
  newest ranking.
- Falling points are no activity. Without any gain the time counts from the first entry.
- For members of this iudb, a building order that is new compared with the planet's previous
  report counts as activity once it has started; a waiting order that starts by itself does not.
  A member entered as absent is at most `quiet`. Missing or old economy data say nothing.
- `points_24h` and `points_72h` are empty when there is no ranking from about that time (up to 12
  hours earlier).
- It stays an estimate: long orders keep active players silent, and points go on rising after the
  last login until the queues are empty.

Players are matched by the game's player id from the ranking JSON, so a rename keeps the history.
Text copies of the ranking have no id and are matched by name.

## Data growth and retention

Growth comes mostly from the stored raw texts, above all the API JSON exports (80–330 KB each).
With the userscript they came to about 10 MB a day for one alliance; stored as differences (see
below) about 1 MB a day remains.

- **Pasted texts are never deleted** (they are needed for `reparse`). Texts of 8 KB or more
  are stored zlib-compressed at first (about 10× smaller). The daily `cleanup` (task `texts`)
  then stores texts of 512 bytes or more as their differences to a similar earlier text of the
  same member and page; each one is restored and compared before the old form is replaced. This
  is transparent for parsers and pages, but the columns of `ingest_paste` are not readable as
  text any more. Admins can still delete single texts by hand. A deleted text that served as
  the base for others stays in `ingest_textbase` until none of them needs it.
- **Results** (what a text created or changed, shown on its page) keep one line per record, but
  more than 10 unchanged records are stored as a single line with their number. "Neu auswerten"
  on the text's page or `reparse` creates the result again.
- **`manage.py cleanup`** deletes data past its retention period. Run it daily:

  | Task | Default | Setting (days, `0` = keep forever) |
  |---|---|---|
  | `audit`: audit log entries (**Protokoll**) | older than 365 days | `IUDB_KEEP_AUDIT_DAYS` |
  | `login_log`: login logs and old failed attempts (django-axes) | older than 90 days | `IUDB_KEEP_LOGIN_LOG_DAYS` |
  | `oauth`: OAuth codes, disconnected or expired assistants, clients registered but never connected | codes after one day, clients after 7 days | – (connections expire after `IUDB_OAUTH_REFRESH_DAYS`, default 60, without use) |
  | `planet_status`: planet status snapshots (one per paste with the status sidebar) | thinned to the day's last one per member and planet after 30 days | `IUDB_PLANET_STATUS_FULL_DAYS` |
  | `scores`: player and alliance score history | thinned to the day's last value after 30 days | `IUDB_SCORE_FULL_DAYS` |
  | `sessions`: expired sessions | always | – |
  | `texts`: pasted texts, stored as differences (nothing is deleted) | always | – |

  `--dry-run` only counts, `--only audit scores` limits the tasks, `--list` shows them. Other
  apps add tasks in `<app>/cleanup.py` with `@cleanup_task` (see `core/cleanup.py`).
- **`manage.py repeat_orders`** creates the next order of every recurring order that is due
  (same requester, target and lines; the schedule moves to the new order). Run it daily as
  well; without it, recurring orders do not repeat.
- Everything else (scans, tech tree, orders, reservations) is current data or small and stays
  until it is deleted in the app. Tech item revisions are only written when an item changes, so
  they grow with the game, not with the number of pastes.
- SQLite reuses freed space but does not shrink the file. `VACUUM` only pays off after a large
  deletion or the first run of the `texts` task (`pragma freelist_count` shows the free pages). To shrink it, make a backup, then:

  ```bash
  docker compose stop web
  docker compose run --rm --entrypoint python web -c "import sqlite3; sqlite3.connect('/data/iudb.sqlite3').execute('VACUUM')"
  docker compose up -d
  ```

Daily cron job on the Docker host (backup first, then clean up and repeat orders; use the
container name from `docker ps` or `docker compose -f /path/to/compose.yaml exec -T web`):

```cron
30 3 * * * docker exec iudb-web-1 python manage.py backup && docker exec iudb-web-1 python manage.py cleanup && docker exec iudb-web-1 python manage.py repeat_orders
```

With PostgreSQL, let the dump script take the place of `backup`:

```cron
30 3 * * * /opt/iudb/docker/backup_postgres.sh $HOME/backup/iudb && docker exec iudb-web-1 python manage.py cleanup && docker exec iudb-web-1 python manage.py repeat_orders
```

With MariaDB, use the dump command above. The metrics
`iudb_database_bytes` and `iudb_last_backup_timestamp_seconds` (SQLite only) show growth and the
age of the newest backup.

## Switching databases (e.g. SQLite → PostgreSQL)

`manage.py copy_database SOURCE` copies every row of another database into the configured one
and then compares each field. It runs in one transaction: if anything differs, the target stays
as it was. The source is only read. Unlike `dumpdata`/`loaddata` it keeps the microseconds of
timestamps, sessions (nobody has to log in again) and login logs. Both databases must have the
same migrations, so switch without updating iudb at the same time.

About 46,000 rows with 150 MB took half a minute. iudb is offline from step 2 to step 6; pages
that members open in the game meanwhile are not captured by the userscript until they open them
again.

1. Try it first with a copy of a backup, on another machine or under another project name.
2. Stop iudb and make a last backup. Copy it off the volume:
   ```bash
   docker compose stop web
   docker compose run --rm web python manage.py backup
   docker compose cp web:/data/backups/ ./iudb-backups
   ```
3. Add to `.env` (the password becomes part of a URL: letters and digits only, e.g. from
   `openssl rand -hex 24`):
   ```
   POSTGRES_PASSWORD=...
   COMPOSE_FILE=compose.yaml:compose.postgres.yaml
   ```
4. Start only the database, then copy. The migrations create the empty tables:
   ```bash
   docker compose up -d --wait db
   docker compose run --rm web python manage.py copy_database sqlite:////data/iudb.sqlite3
   ```
   Go on only if the last line says "keine Abweichung".
5. Rename the old file, so nothing uses or backs it up by mistake:
   ```bash
   docker compose run --rm --entrypoint mv web /data/iudb.sqlite3 /data/iudb-vor-postgres.sqlite3
   ```
6. `docker compose up -d`, then check login, scans, tech tree and a page sent by the userscript.
7. Change the daily cron job (see "Data growth and retention"): with PostgreSQL
   `manage.py backup` fails, and everything after `&&` would no longer run.

**Going back:** before step 6 remove the two lines from `.env` and rename the file back. Later,
stop `web`, copy the data back into a SQLite file and only then change `.env`:

```bash
docker compose stop web
docker compose run --rm -e DATABASE_URL=sqlite:////data/iudb.sqlite3 web \
  python manage.py copy_database postgres://iudb:PASSWORD@db:5432/iudb
```

A target that already contains data is refused unless you add `--overwrite`.

## Monitoring

### Health check

`/healthz` answers `ok` without a login and is exempt from the HTTPS redirect, for the Docker
health check and external uptime probes. Through the reverse proxy it is reachable at
`https://<domain>/healthz`. Directly on the container port, send `Host: localhost`
(always allowed); other hosts not in `IUDB_ALLOWED_HOSTS`, such as `127.0.0.1`, get a 400.

### Metrics (Prometheus)

`/metrics` serves metrics in the Prometheus text format. It is **off** unless
`IUDB_METRICS_TOKEN` is set. The scraper must then send the token as a bearer token; without it,
or with a wrong one, the answer is 404, as if the page did not exist. The endpoint is also
reachable through the reverse proxy, so always use a long random token, generated like the
secret key. You may also block `/metrics` in the proxy.

```yaml
# Prometheus
scrape_configs:
  - job_name: iudb
    authorization:
      credentials: <IUDB_METRICS_TOKEN>
    static_configs:
      - targets: ["localhost:8000"]
```

All values are counted from the database on each scrape, so they are correct with several
gunicorn workers and survive restarts:

| Metric | Meaning |
|---|---|
| `iudb_info{version}` | running version |
| `iudb_users{role,active}` | accounts by role and active state |
| `iudb_pastes{parser,status}` | stored texts by parser (`none` = not recognized) and status (`ok`, `partial`, `unrecognized`, `error`, `pending`) |
| `iudb_pastes_outdated` | texts parsed with an older parser version; run `reparse --outdated` |
| `iudb_last_paste_timestamp_seconds` | time of the latest paste |
| `iudb_objects{type}` | planets, geo scans, tech items, solar systems, players, alliances |
| `iudb_reservations_active`, `iudb_invites_open` | active reservations, open invite links |
| `iudb_audit_events{action}` | audit log entries by action, e.g. `account.login`, `paste.submitted`; a gauge, because `cleanup` deletes old entries |
| `iudb_login_lockouts_active` | name/IP pairs currently locked out |
| `iudb_database_bytes` | SQLite only: size of the database file including the WAL |
| `iudb_last_backup_timestamp_seconds` | SQLite only: time of the newest file from `manage.py backup` |

With PostgreSQL, add `compose.postgres-exporter.yaml` to `COMPOSE_FILE` for the size of the
database, its connections and `pg_up`. The exporter listens on `127.0.0.1:9189`
(`IUDB_PG_EXPORTER_PORT`).

A rising `iudb_pastes{status="error"}` usually means the game changed a page and a parser needs
an update (see [parser.md](parser.md)).

### Log lines for log collectors

Besides the usual Django and gunicorn output on stdout/stderr, iudb writes one line per
security-relevant event (logger `iudb.audit`, level INFO) in logfmt:

```
iudb-audit action=account.login user=Name ip=203.0.113.5 msg="Name angemeldet"
iudb-audit action=account.login_failed user="Some Name" ip=203.0.113.5 msg="Anmeldung fehlgeschlagen: Some Name"
```

If an admin acts for the member, `by=<admin>` follows after `user`.
`action` is the same as in the audit log, plus `account.login_failed` and `account.locked_out`.
These two are only logged, not stored in the audit table, so password guessing cannot fill the
database. Values with spaces or quotes are quoted and escaped; a user name cannot add fields or
lines. Note that invite links and password reset links contain a secret token in the path
(`/konto/einladung/<token>/`, `/konto/passwort-neu/<token>/`): remove it from access logs before
shipping them to a central log store.

## Security

- Always serve over HTTPS (`IUDB_HTTPS=true`).
- `python manage.py check --deploy` lists missing security settings.
- After 5 wrong passwords, login is locked for that name + IP for one hour. To unlock:
  `python manage.py axes_reset_username <name>`.
- The **Protokoll** (admin menu) shows logins, invites, role changes and pasted texts.
- **Access tokens** (Profil → "Zugangsschlüssel") let the userscript send game responses in a
  member's name. Only a hash is stored; members revoke their own, creation and revocation are
  logged. A token stops working when its member becomes a guest or is deactivated. The
  userscript endpoint accepts `IUDB_CAPTURE_PER_MINUTE` requests per token and minute
  (default 60, counted per server process); "Userscript … erlauben" in the settings turns it
  off completely.
- **MCP server** (`/mcp`, see [mcp.md](mcp.md)): off by default ("MCP-Zugang … erlauben"); the write tools
  need a second setting ("KI-Assistenten dürfen auch schreiben", also off).
  When on, members' questions and iudb's answers go to the AI provider they use. Limit:
  `IUDB_MCP_PER_MINUTE` requests per token and minute (default 60). Assistants connect either
  with an access token or through OAuth (consent page `/oauth/authorize/`); connected
  assistants are listed in the member's profile, connecting and disconnecting is logged
  (`oauth.authorized`, `oauth.revoked`). OAuth needs the site to be reachable over HTTPS
  under its public name, since the discovery documents carry absolute URLs.
