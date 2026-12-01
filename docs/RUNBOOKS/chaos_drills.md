# Chaos drills

Monthly, **outside market hours** (it restarts services, including the feed and the database):
```
bash scripts/chaos_drill.sh                 # all: redis worker marketdata api db
bash scripts/chaos_drill.sh redis worker    # a subset
```
For each service the drill SIGKILLs the container's main process from the Docker host (what an OOM kill or crash
looks like; `docker kill` would not count, because Docker treats it as a deliberate stop and does not restart), then
requires within 180 s (`RECOVER_SECONDS`):
- Docker's restart policy restarted it, with no manual `up`;
- every health component is back to its pre-drill status;
- the operating mode is unchanged;
- afterwards, the audit hash chain verifies.

Result: `backups/last_chaos_drill.json`; console log in `backups/chaos_drill.log` when run in the background.

If a scenario fails: `docker compose up -d` restores the stack; then read `docker compose logs <service>` and record
the gap in `TODO.md`. Each scenario is independent, so the remaining ones still run.
