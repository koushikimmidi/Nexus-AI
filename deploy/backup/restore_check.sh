#!/usr/bin/env bash
# Restore half of the restore drill (runs inside the `backup` service).
#
#   restore_check.sh restore [DUMP]   verify checksum, restore DUMP (default: newest) into nexus_restore_drill,
#                                     print row counts as JSON (restored vs live)
#   restore_check.sh drop             drop nexus_restore_drill
#
# TimescaleDB requires timescaledb_pre_restore()/post_restore() around pg_restore; the image is the same as `db`,
# so extension versions match.
set -euo pipefail
DIR=/backups
DRILL=nexus_restore_drill
export PGHOST="${PGHOST:-db}" PGUSER="${PGUSER:-nexus}" PGPASSWORD="${POSTGRES_PASSWORD:?}"
TABLES="audit_log users candles_1d signals order_intents journal_entries risk_decisions financial_statements documents research_reports"

count() {  # count <db> <table> → number or -1 if the table does not exist
  psql -d "$1" -tAc "SELECT CASE WHEN to_regclass('public.$2') IS NULL THEN -1 ELSE (SELECT count(*) FROM public.$2) END" 2>/dev/null || echo -1
}

case "${1:-}" in
  restore)
    dump="${2:-$(ls -1t "$DIR"/nexus_*.dump | head -1)}"
    [ -f "$dump" ] || { echo '{"ok": false, "message": "no dump found"}'; exit 1; }
    expected="$(cut -d' ' -f1 "$dump.sha256")"
    actual="$(sha256sum "$dump" | cut -d' ' -f1)"
    [ "$expected" = "$actual" ] || { echo "{\"ok\": false, \"message\": \"checksum mismatch for $(basename "$dump")\"}"; exit 1; }
    psql -d postgres -qc "DROP DATABASE IF EXISTS $DRILL WITH (FORCE)" >&2
    psql -d postgres -qc "CREATE DATABASE $DRILL" >&2
    psql -d "$DRILL" -qc "CREATE EXTENSION IF NOT EXISTS timescaledb; SELECT timescaledb_pre_restore();" >&2
    pg_restore --no-owner --exit-on-error -d "$DRILL" "$dump" >&2
    psql -d "$DRILL" -qc "SELECT timescaledb_post_restore();" >&2
    printf '{"ok": true, "dump": "%s", "sha256": "%s", "counts": {' "$(basename "$dump")" "$actual"
    first=1
    for t in $TABLES; do
      [ $first -eq 1 ] || printf ', '
      first=0
      printf '"%s": {"restored": %s, "live": %s}' "$t" "$(count "$DRILL" "$t")" "$(count nexus "$t")"
    done
    printf '}}\n' ;;
  drop)
    psql -d postgres -qc "DROP DATABASE IF EXISTS $DRILL WITH (FORCE)" ;;
  *) echo "usage: restore_check.sh restore [DUMP] | drop" >&2; exit 2 ;;
esac
