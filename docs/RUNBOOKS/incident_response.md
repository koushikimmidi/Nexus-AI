# Incident response

## 0. First minute
1. **Market open and anything touching orders looks wrong?** Engage the kill switch first, investigate second.
2. Note the time (IST) and what you saw. Every action you take on the dashboard is audited anyway.
3. Open **System Health** and find the red component. Container states:
   `docker compose ps` · logs: `docker compose logs --tail 200 <service>`

## 1. By component
| Component | Typical cause | Fix |
|---|---|---|
| Docker Desktop: "An unexpected error occurred … The file cannot be accessed by the system" | Leftover Unix-socket files from an earlier crash that Windows won't delete | Quit Docker, then `powershell -ExecutionPolicy Bypass -File scripts\start_docker.ps1` (moves the stuck folders aside and starts Docker). Then `docker compose up -d`. |
| `database` down | db container stopped, disk full | `docker compose up -d db`; check disk (`docker system df`, free space on the host). If the data volume is damaged, see [backups_restore.md](backups_restore.md) "Real recovery". |
| `redis` down | container stopped | `docker compose up -d redis`. Redis holds only transient state (heartbeats, streams, watchdog state); nothing to restore. |
| `worker` down | crash loop, import error after an update | `docker compose logs --tail 200 worker`; `docker compose up -d worker`. Scheduled jobs that were missed by > 10 min are skipped (misfire grace), the next run catches up. |
| `market_data_feed` degraded/down | not logged in today, Kite outage, network | Log in (Settings → Connect Zerodha). If logged in: `docker compose restart marketdata`. Check the https://kite.trade forum for outages. The Risk Engine rejects orders whose data is stale. |
| `zerodha_kite` degraded | token expired (daily) | Daily login. |
| `trading_calendar` down | no verified NSE calendar for this year | Add `config/calendar/nse_<year>.yaml` from the official NSE holiday circular, then `docker compose exec api python -m app.cli sync-calendar` and restart worker. Market jobs stay blocked until then (by design). |
| `data_quality` degraded | open error incidents | **Data Health** → read the incident; usually missing or stale bars. The Risk Engine rejects orders on stale data; incidents do not by themselves exclude a symbol, so consider the kill switch if the gaps are widespread. |
| `news_feeds` degraded | a source failing | Usually a site change or rate limit; the deterministic pipeline continues with the other sources. |
| `llm` degraded | daily cap (₹70) soft limit reached | Expected on busy days; non-critical agents pause, resume tomorrow. |
| `backups` down/degraded | backup failed or too old; restore drill old | [backups_restore.md](backups_restore.md). |

## 2. Orders and positions (live modes only)
- Compare NEXUS **Portfolio** with Kite (web/app) positions. The broker is the source of truth for fills.
- An order NEXUS shows as pending but Kite shows filled (or the reverse): engage kill switch, reconcile manually in
  Kite, then restart `worker` so the next broker snapshot (every 15 min in market hours) refreshes state.
- Order rejected "IP not allowed": the server's public IP changed or is not registered. See
  [deploy_vps.md](deploy_vps.md) "Static IP".

## 3. After the incident
- Re-arm the kill switch only once the cause is understood (authenticator code required).
- `docker compose exec api python -m app.cli verify-audit` must print "Audit chain intact".
- Write one line in `TODO.md` if a fix is needed in code. Never fix an incident by loosening risk limits.
