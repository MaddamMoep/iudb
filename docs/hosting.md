# Running iudb on the internet

This guide is for an alliance that wants its own iudb online and has not run a server before. It
goes from an empty rented server to the first invite link. It takes about an hour.
[installation.md](installation.md) covers other ways to install, e.g. PostgreSQL, MariaDB or
no Docker.

## What you need

| | What | Notes |
|---|---|---|
| **Server** | a small Linux vServer: 1 vCPU, 1 GB RAM, 10 GB disk, Debian 12/13 or Ubuntu 24.04 | about 3–5 € a month at the usual German hosters. One alliance needs very little: after a week of daily use the database was about 5 MB. |
| **Access** | SSH login as root or as a user with `sudo` | the hoster shows the IP address and initial password after ordering |
| **Domain** | a domain or a subdomain, e.g. `iudb.example.de` | a subdomain of a domain you already have is enough. HTTPS needs a name; an IP address alone is not enough. |
| **DNS entry** | an `A` record (and `AAAA` for IPv6) pointing to the server's IP | set it at your domain provider; it can take up to an hour to work |
| **Open ports** | 22 (SSH), 80 and 443 (web) | some hosters have an extra firewall in their web panel |
| **Skills** | log in with SSH, edit a text file with `nano`, copy commands | nothing more |

**Not suitable:** plain web space or PHP hosting. iudb is a Python application that runs
permanently; it needs a server where you can run Docker or your own processes. Hosters such as
Uberspace work without Docker, see [installation.md, Option B](installation.md).

**At home:** a Raspberry Pi or home server also works (the image exists for ARM, too). You then
need a dynamic DNS name and port forwarding of 80 and 443 on your router. Your home connection
is then reachable from the internet; a rented server keeps that away from your home network.

## Step by step

Log in to the server (`ssh root@<server-ip>`). The commands below assume root; with a normal user
put `sudo` in front.

### 1. Update the system and set up the firewall

```bash
apt update && apt full-upgrade -y
apt install -y git ufw unattended-upgrades
ufw allow OpenSSH && ufw allow 80/tcp && ufw allow 443/tcp && ufw enable
```

`unattended-upgrades` installs security updates automatically.

### 2. Install Docker

```bash
curl -fsSL https://get.docker.com | sh
docker compose version        # must print a version
```

This is Docker's official install script. Details: <https://docs.docker.com/engine/install/>.

### 3. Get iudb

Use the newest release from <https://github.com/n4cer/iudb/releases> (here `0.2.0`):

```bash
git clone --branch v0.2.0 https://github.com/n4cer/iudb.git /opt/iudb
cd /opt/iudb
cp .env.example .env
```

### 4. Configure

Create a secret key:

```bash
python3 -c "import secrets; print(secrets.token_urlsafe(50))"
```

Open `.env` with `nano .env` and set:

```
IUDB_SECRET_KEY=<the key from above>
IUDB_ALLOWED_HOSTS=iudb.example.de
IUDB_CSRF_TRUSTED_ORIGINS=https://iudb.example.de
IUDB_HTTPS=true
IUDB_PROXY_COUNT=1
IUDB_IMAGE_TAG=0.2.0
```

Use your own domain. Keep the key secret; Django uses it to sign cookies and other data. Save with
Ctrl+O, Enter, and leave with Ctrl+X.

### 5. Start iudb

```bash
docker compose pull
docker compose up -d
docker compose ps             # "web" should become "healthy" after a few seconds
```

This downloads the finished image; nothing is built on the server. iudb now listens on
`127.0.0.1:8000`, reachable only from the server itself. The database (SQLite) lives in the
Docker volume `iudb-data`.

### 6. HTTPS with Caddy

Caddy is a web server that gets and renews the HTTPS certificate from Let's Encrypt by itself.

```bash
apt install -y caddy
cat > /etc/caddy/Caddyfile <<'EOF'
iudb.example.de {
	encode gzip
	reverse_proxy 127.0.0.1:8000
}
EOF
systemctl reload caddy
```

Again, use your own domain. Open `https://iudb.example.de` in the browser; the login page should
appear. If the certificate fails, the DNS entry is usually not active yet, or port 80 is blocked
(see "Troubleshooting").

### 7. First admin and the first members

```bash
docker compose exec web python manage.py createsuperuser
```

Log in, enter the alliance name and tag under **Einstellungen**, and create invite links under
**Einladungen**. [operations.md](operations.md#first-admin-and-members) describes roles, ranks and
the next steps.

## After the setup

- **Check:** `docker compose exec web python manage.py check --deploy` should report no
  problems.
- **Backups:** set up a daily backup and copy the files to another machine as well (see
  [operations.md, Backup](operations.md#backup)). Example with `crontab -e`:

  ```
  30 3 * * * cd /opt/iudb && docker compose exec -T web python manage.py backup && docker compose exec -T web python manage.py cleanup && docker compose exec -T web python manage.py repeat_orders
  ```

  `cleanup` deletes data past its retention period, `repeat_orders` creates recurring orders
  that are due (see [operations.md](operations.md#data-growth-and-retention)).

  Many hosters also offer snapshots of the whole server for a small fee.
- **Watch the releases:** on GitHub, "Watch → Custom → Releases" tells you about new versions.

## Updates

Read the release notes first; they say whether something special is needed. Then:

```bash
cd /opt/iudb
git fetch --tags && git checkout v0.2.0      # the new version
nano .env                                    # IUDB_IMAGE_TAG=0.2.0
docker compose pull && docker compose up -d  # migrations run automatically on startup
```

If the release notes mention changed parsers, re-parse the stored texts with
`docker compose exec web python manage.py reparse --outdated`.

## Troubleshooting

| Symptom | Cause and fix |
|---|---|
| "Bad Request (400)" | the domain is missing in `IUDB_ALLOWED_HOSTS`. Fix `.env`, then `docker compose up -d`. |
| "CSRF verification failed" when logging in | `IUDB_CSRF_TRUSTED_ORIGINS` must be the exact address with `https://`, e.g. `https://iudb.example.de`. |
| "Too many redirects" in the browser | the reverse proxy does not tell iudb that the request came in over HTTPS. Caddy does this by itself; with Nginx add `proxy_set_header X-Forwarded-Proto $scheme;`. |
| The browser warns about the certificate, or Caddy cannot get one | check the DNS entry (`ping iudb.example.de` must show the server's IP) and that ports 80 and 443 are open, also in the hoster's firewall. Caddy's log: `journalctl -u caddy`. |
| "502 Bad Gateway" | iudb is not running. `docker compose ps` and `docker compose logs web` show why; a missing `IUDB_SECRET_KEY` is the most common cause. |
| "Die Anmeldung ist für diesen Namen vorübergehend gesperrt" | the login is locked for an hour after 5 wrong passwords. Unlock: `docker compose exec web python manage.py axes_reset_username <name>`. |
| Forgot the admin password | `docker compose exec web python manage.py changepassword <name>` |
