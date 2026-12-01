#!/usr/bin/env bash
# NEXUS database backups (runs inside the `backup` service, which uses the same Postgres/TimescaleDB image as `db`).
#
#   backup.sh once      take one backup now
#   backup.sh loop      take a backup every day at BACKUP_AT (HH:MM, container TZ), forever; on start, catch up
#                       if the newest dump is older than 24h (laptop off or asleep at BACKUP_AT)
#
# Each backup: pg_dump custom format → SHA-256 checksum → readability check (pg_restore --list) → retention
# (delete dumps older than BACKUP_KEEP_DAYS, always keeping the newest BACKUP_KEEP_MIN) → /backups/last_backup.json.
set -euo pipefail

DIR=/backups
KEEP_DAYS="${BACKUP_KEEP_DAYS:-14}"
KEEP_MIN="${BACKUP_KEEP_MIN:-3}"
AT="${BACKUP_AT:-02:30}"
export PGHOST="${PGHOST:-db}" PGUSER="${PGUSER:-nexus}" PGDATABASE="${PGDATABASE:-nexus}"
export PGPASSWORD="${POSTGRES_PASSWORD:?POSTGRES_PASSWORD must be set}"

status() {  # status <ok:true|false> <file> <bytes> <sha256> <message>
  printf '{"ok": %s, "at": "%s", "file": "%s", "bytes": %s, "sha256": "%s", "message": "%s"}\n' \
    "$1" "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$2" "${3:-0}" "$4" "$5" > "$DIR/last_backup.json.tmp"
  mv "$DIR/last_backup.json.tmp" "$DIR/last_backup.json"
}

one() {
  mkdir -p "$DIR"
  local stamp file
  stamp="$(date -u +%Y%m%dT%H%M%SZ)"
  file="$DIR/nexus_${stamp}.dump"
  echo "backup: dumping to $file"
  if ! pg_dump --format=custom --compress=6 --no-owner --file="$file.partial"; then
    rm -f "$file.partial"; status false "" 0 "" "pg_dump failed"; return 1
  fi
  mv "$file.partial" "$file"
  if ! pg_restore --list "$file" > /dev/null; then
    status false "$(basename "$file")" "$(stat -c %s "$file")" "" "dump is not readable by pg_restore"; return 1
  fi
  local sum
  sum="$(sha256sum "$file" | cut -d' ' -f1)"
  echo "$sum  $(basename "$file")" > "$file.sha256"
  # retention: by age, but never below KEEP_MIN newest dumps
  mapfile -t dumps < <(ls -1t "$DIR"/nexus_*.dump 2>/dev/null)
  local i=0
  for d in "${dumps[@]}"; do
    i=$((i + 1))
    if [ "$i" -gt "$KEEP_MIN" ] && [ -n "$(find "$d" -mtime +"$KEEP_DAYS" -print)" ]; then
      echo "backup: retention removes $(basename "$d")"
      rm -f "$d" "$d.sha256"
    fi
  done
  status true "$(basename "$file")" "$(stat -c %s "$file")" "$sum" "ok"
  echo "backup: ok ($(stat -c %s "$file") bytes, sha256 $sum)"
}

case "${1:-loop}" in
  once) one ;;
  loop)
    echo "backup: daily at $AT ($(date +%Z)), keep ${KEEP_DAYS} days (min ${KEEP_MIN})"
    until pg_isready -q; do sleep 5; done
    # Catch up on start: no backup yet, or the newest dump is older than a day (the machine was off or asleep at $AT).
    if [ -z "$(find "$DIR" -maxdepth 1 -name 'nexus_*.dump' -mmin -1440 -print -quit 2>/dev/null)" ]; then
      echo "backup: no dump in the last 24h, taking one now"
      one || true
    fi
    while true; do
      now=$(date +%s)
      next=$(date -d "today $AT" +%s)
      [ "$next" -le "$now" ] && next=$(date -d "tomorrow $AT" +%s)
      sleep $((next - now))
      one || echo "backup: FAILED (see last_backup.json)"
    done ;;
  *) echo "usage: backup.sh once|loop" >&2; exit 2 ;;
esac
