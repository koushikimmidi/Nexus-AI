# Backups and restore

## What runs automatically
The `backup` service (same Postgres/TimescaleDB image as `db`) runs `deploy/backup/backup.sh loop`:
- daily at `NEXUS_BACKUP_AT` (default 02:30 IST), and on start if the newest dump is older than 24 h (machine was off);
- `pg_dump` custom format → `backups/nexus_<UTC time>.dump`, a `.sha256` checksum, a readability check
  (`pg_restore --list`), retention `NEXUS_BACKUP_KEEP_DAYS` (14 days, never fewer than 3 dumps);
- status in `backups/last_backup.json`, shown as the `backups` component on System Health
  (down if the last backup failed or is > 36 h old).

Take one now: `docker compose exec backup bash /scripts/backup.sh once`

## Off-machine copies (do this weekly)
`backups/` is on the same disk as the database. Copy the newest `.dump` + `.sha256` to another device (USB drive,
your cloud drive). The dump contains your journal, audit log and users table (password hashes, encrypted TOTP
secrets), so store it somewhere private. The TOTP secrets inside are encrypted with `NEXUS_SECRET_KEY`: keep the
encrypted `.env` copy ([secrets.md](secrets.md)) separately from the dumps.

## Monthly restore drill
`bash scripts/restore_drill.sh` restores the newest dump into a scratch database `nexus_restore_drill`, checks the
checksum, compares row counts of key tables with live, verifies the audit hash chain on the restored copy, and drops
the scratch database. Result: `backups/last_restore_drill.json`. Takes about a minute; safe while NEXUS runs.

## Real recovery (database lost or corrupted)
1. Engage the kill switch if the API still answers. Stop writers:
   `docker compose stop api worker marketdata`
2. Pick the dump: newest one whose checksum matches
   (`cd backups && sha256sum -c nexus_<stamp>.dump.sha256`).
3. Recreate the database and restore (TimescaleDB needs the pre/post restore calls):
   ```bash
   docker compose exec -T db psql -U nexus -d postgres -c "DROP DATABASE IF EXISTS nexus WITH (FORCE)"
   docker compose exec -T db psql -U nexus -d postgres -c "CREATE DATABASE nexus"
   docker compose exec -T db psql -U nexus -d nexus -c "CREATE EXTENSION IF NOT EXISTS timescaledb; SELECT timescaledb_pre_restore();"
   docker compose exec -T backup pg_restore -h db -U nexus --no-owner -d nexus /backups/nexus_<stamp>.dump
   docker compose exec -T db psql -U nexus -d nexus -c "SELECT timescaledb_post_restore();"
   ```
   (If the whole Docker volume is gone, `docker compose up -d db` first creates an empty one.)
4. `docker compose up -d` (migrate runs first and brings the schema to the current version).
5. `docker compose exec api python -m app.cli verify-audit` → "Audit chain intact".
6. Data after the dump time is gone: re-run backfills for candles (`app.cli backfill`), and reconcile positions with
   Kite before re-arming.
