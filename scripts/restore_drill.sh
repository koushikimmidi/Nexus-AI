#!/usr/bin/env bash
# Restore drill (spec §35 "database backups with tested restores"). Run from the repo root (Git Bash or Linux):
#   bash scripts/restore_drill.sh       restore the newest backup into a scratch DB, check it, drop it
#
# Pass = checksum matches, pg_restore succeeds, every key table restored with rows ≤ live (live keeps growing), the
# audit hash chain verifies on the restored copy. The result is written to backups/last_restore_drill.json.
# Needs only Docker: the checks run with the Python inside the api container.
set -uo pipefail
export MSYS_NO_PATHCONV=1  # Git Bash on Windows must not rewrite container paths
cd "$(dirname "$0")/.." || exit 1
out=backups/last_restore_drill.json
now="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
fail() {
  printf '{"ok": false, "at": "%s", "message": "%s"}\n' "$now" "$1" | tee "$out"
  docker compose exec -T backup bash /scripts/restore_check.sh drop >/dev/null 2>&1
  exit 1
}

echo "1/3 restoring newest backup into nexus_restore_drill…"
report="$(docker compose exec -T backup bash /scripts/restore_check.sh restore 2>/dev/null)" \
  || fail "restore failed (docker compose logs backup)"
echo "2/3 verifying the audit hash chain on the restored copy…"
audit="$(docker compose exec -T api python -m app.cli verify-audit --database nexus_restore_drill 2>&1)" \
  || fail "audit chain: $audit"
echo "$audit"
echo "3/3 checking row counts and dropping the scratch database…"
docker compose exec -T backup bash /scripts/restore_check.sh drop >/dev/null 2>&1
result="$(docker compose exec -T api python -c '
import json, sys
r, audit, now = json.loads(sys.argv[1]), sys.argv[2].strip(), sys.argv[3]
c = r["counts"]
bad = {t: v for t, v in c.items() if (v["restored"] < 0 <= v["live"]) or v["restored"] > v["live"] >= 0}
ok = not bad and c["audit_log"]["restored"] > 0
print(json.dumps({"ok": ok, "at": now, "dump": r["dump"], "sha256": r["sha256"], "audit": audit, "counts": c,
                  "mismatches": bad}, indent=1))
sys.exit(0 if ok else 1)
' "$report" "$audit" "$now")"
status=$?
echo "$result" > "$out"
if [ $status -ne 0 ]; then echo "RESTORE DRILL FAILED: $result"; exit 1; fi
echo "RESTORE DRILL PASSED: $(echo "$report" | sed -n 's/.*"dump": "\([^"]*\)".*/\1/p') · $audit"
