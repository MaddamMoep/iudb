# Installation

New to running a server? Start with [hosting.md](hosting.md): it lists what you need and walks
through a complete setup. This page covers all variants.

For one alliance a small Linux vServer (1 CPU, 1 GB RAM) and **SQLite** are enough. PostgreSQL
or MariaDB are only worth it if you already run one or prefer to operate it.

## Option A: Docker (recommended)

Requirement: Docker with the Compose plugin.

```bash
git clone --branch v0.5.0 https://github.com/n4cer/iudb.git iudb && cd iudb   # newest release
cp .env.example .env
```

Set at least these in `.env`:

| Variable | Meaning |
|---|---|
| `IUDB_SECRET_KEY` | long random value: `python3 -c "import secrets; print(secrets.token_urlsafe(50))"` |
| `IUDB_ALLOWED_HOSTS` | domain, e.g. `iudb.example.de` |
| `IUDB_CSRF_TRUSTED_ORIGINS` | the same domain prefixed with `https://` |
| `IUDB_HTTPS` | `true` if a reverse proxy provides HTTPS |
| `IUDB_PROXY_COUNT` | number of proxies in front, usually `1` (for the correct IP in the login lockout) |
| `IUDB_IMAGE_TAG` | released image version, e.g. `0.5.0` (default `latest`) |

`docker compose pull` fetches the released image from `ghcr.io/n4cer/iudb` (for amd64 and
arm64). Add `--build` to `docker compose up` to build the image from the checked-out source
instead, e.g. for a version between releases.

### With SQLite (default)

```bash
docker compose pull && docker compose up -d
docker compose exec web python manage.py createsuperuser
```

The database file lives in the volume `iudb-data` at `/data/iudb.sqlite3`.

### With PostgreSQL

Set `POSTGRES_PASSWORD=...` in `.env`, then:

```bash
docker compose -f compose.yaml -f compose.postgres.yaml pull
docker compose -f compose.yaml -f compose.postgres.yaml up -d
docker compose -f compose.yaml -f compose.postgres.yaml exec web python manage.py createsuperuser
```

### With MariaDB

Set `MARIADB_PASSWORD=...` in `.env`, then:

```bash
docker compose -f compose.yaml -f compose.mariadb.yaml pull
docker compose -f compose.yaml -f compose.mariadb.yaml up -d
docker compose -f compose.yaml -f compose.mariadb.yaml exec web python manage.py createsuperuser
```

Tip: to avoid typing `-f …` every time, add e.g.
`COMPOSE_FILE=compose.yaml:compose.postgres.yaml` to `.env`. To move an existing SQLite
installation to PostgreSQL, see [operations.md](operations.md#switching-databases-eg-sqlite--postgresql).

### Using an existing database

Set `DATABASE_URL` in `.env` and use only `compose.yaml`:

```
DATABASE_URL=postgres://USER:PASSWORD@HOST:5432/iudb
DATABASE_URL=mysql://USER:PASSWORD@HOST:3306/iudb
```

Create MariaDB/MySQL databases with `utf8mb4`, otherwise special characters are lost.

## HTTPS with Caddy

The container listens on `127.0.0.1:8000` only. Put a reverse proxy in front. With Caddy the file
[Caddyfile.example](Caddyfile.example) is enough; the certificate is obtained automatically.
Nginx or Traefik work just as well; they only need to set `X-Forwarded-Proto` and
`X-Forwarded-For`.

## Option B: without Docker (venv + gunicorn + systemd)

Works on any Linux with Python ≥ 3.12, including hosters such as Uberspace.

```bash
git clone --branch v0.5.0 https://github.com/n4cer/iudb.git ~/iudb && cd ~/iudb
python3 -m venv .venv
.venv/bin/pip install .                 # SQLite
.venv/bin/pip install ".[postgres]"     # or with PostgreSQL
.venv/bin/pip install ".[mysql]"        # or with MariaDB (needs libmysqlclient-dev)
cp .env.example .env                    # adjust; also set IUDB_DATA_DIR=/home/<user>/iudb-data
set -a; . ./.env; set +a
.venv/bin/python manage.py migrate
.venv/bin/python manage.py collectstatic --noinput
.venv/bin/python manage.py createsuperuser
```

systemd unit `/etc/systemd/system/iudb.service`:

```ini
[Unit]
Description=iudb
After=network.target

[Service]
User=iudb
WorkingDirectory=/home/iudb/iudb
EnvironmentFile=/home/iudb/iudb/.env
ExecStart=/home/iudb/iudb/.venv/bin/gunicorn config.wsgi --bind 127.0.0.1:8000 --workers 3
Restart=on-failure

[Install]
WantedBy=multi-user.target
```

```bash
sudo systemctl daemon-reload && sudo systemctl enable --now iudb
```

After an update: `git fetch --tags && git checkout vX.Y.Z`, `pip install .`, `migrate`, `collectstatic`, `systemctl restart iudb`.
