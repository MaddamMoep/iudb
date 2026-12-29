#!/bin/sh
# Dump the PostgreSQL database of a running iudb (compose.postgres.yaml) on the Docker host.
#
#   docker/backup_postgres.sh DIRECTORY [DAYS]
#
# Writes DIRECTORY/iudb-YYYY-MM-DD-HHMMSS.dump (pg_dump custom format) and, only after a complete
# dump, deletes dumps older than DAYS (default 14). Restore: docs/operations.md.
set -eu
umask 077

dir=${1:?usage: backup_postgres.sh DIRECTORY [DAYS]}
days=${2:-14}
case $days in '' | *[!0-9]*) echo "DAYS must be a number" >&2; exit 2 ;; esac
mkdir -p "$dir"
dir=$(cd "$dir" && pwd)
cd "$(dirname "$0")/.."

# Named explicitly, so it works from cron and without COMPOSE_FILE in .env.
compose() { docker compose -f compose.yaml -f compose.postgres.yaml exec -T db "$@"; }

target="$dir/iudb-$(date +%Y-%m-%d-%H%M%S).dump"
trap 'rm -f "$target.part"' EXIT
compose pg_dump -U iudb -Fc iudb > "$target.part" < /dev/null
compose pg_restore --list < "$target.part" > /dev/null   # readable archive?
mv "$target.part" "$target"
echo "Gesichert: $target ($(du -h "$target" | cut -f1))"
find "$dir" -maxdepth 1 -type f -name 'iudb-*.dump' -mtime "+$days" -print -delete
