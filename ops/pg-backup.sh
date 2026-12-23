#!/bin/sh
# Daily PostgreSQL backups. Runs in the `backup` service of docker-compose.yml.
#
#   docker compose exec backup sh /ops/pg-backup.sh now
#   docker compose exec backup sh /ops/pg-backup.sh restore /backups/FILE.dump
#
# The usual PG* variables say which database.
set -eu

DIR=/backups
KEEP_DAYS="${BACKUP_KEEP_DAYS:-14}"

alert() {
  echo "$1" >&2
  [ -n "${ALERT_URL:-}" ] || return 0
  case "$ALERT_URL" in
    */api/webhooks/*) wget -q -T 10 -O /dev/null --header "Content-Type: application/json" --post-data "{\"content\":\"$1\"}" "$ALERT_URL" ;;
    *) wget -q -T 10 -O /dev/null --post-data "$1" "$ALERT_URL" ;;
  esac || echo "the alert could not be sent" >&2
}

backup() {
  file="$DIR/verbotech-$(date -u +%Y%m%dT%H%M%SZ).dump"
  # Read back before it gets its real name, so a cut-off dump is never kept.
  if pg_dump --format=custom --no-owner --file="$file.partial" \
     && pg_restore --file=/dev/null "$file.partial"; then
    mv "$file.partial" "$file"
    find "$DIR" -name 'verbotech-*.dump' -mtime "+$KEEP_DAYS" ! -path "$file" -delete
    echo "saved $file"
  else
    rm -f "$file.partial"
    return 1
  fi
}

case "${1:-loop}" in
  now) backup ;;
  restore)
    [ -f "${2:-}" ] || { echo "usage: restore /backups/FILE.dump" >&2; exit 2; }
    pg_restore --file=/dev/null "$2"
    echo "saving the current database first"
    backup
    pg_restore --clean --if-exists --no-owner --single-transaction --exit-on-error \
      --dbname="$PGDATABASE" "$2"
    echo "restored $2"
    ;;
  loop)
    while true; do
      if [ -z "$(find "$DIR" -name 'verbotech-*.dump' -mmin -1440)" ]; then
        backup || alert "Database backup failed. See the backup service logs."
      fi
      sleep 900
    done
    ;;
  *) echo "usage: pg-backup.sh [loop|now|restore FILE]" >&2; exit 2 ;;
esac
