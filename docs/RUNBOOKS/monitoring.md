# Monitoring

## Inside NEXUS
- **System Health** page: every component with status and detail; the same checks feed the two items below.
- **Watchdog** (worker, every 2 minutes): when a component is `down` for 2 checks in a row
  (`NEXUS_WATCHDOG_DOWN_CHECKS`), one alert "⚠️ <component> is DOWN" goes to the alert queue (dashboard + Telegram
  if configured); one "✅ <component> recovered" when it comes back. State is kept in Redis, so a worker restart
  does not repeat alerts. Components that are not configured never alert.
- **Limitation**: the watchdog lives in the worker, so it cannot report the worker itself, or the whole machine,
  being down. Docker restarts crashed containers (verified by the chaos drill); for "the whole box is down" use an
  external check (below).

## `/api/metrics` (Prometheus text format)
Off by default (404). To enable, set a long random token in `.env`:
```
NEXUS_METRICS_TOKEN=<python -c "import secrets;print(secrets.token_urlsafe(32))">
```
then `docker compose up -d api`. Scrape with the header `Authorization: Bearer <token>`:
```
curl -s -H "Authorization: Bearer $TOKEN" http://127.0.0.1:8000/api/metrics
```
Exposes health states and counters only (no prices, positions, P&L or secrets):
`nexus_up`, `nexus_component_status{component}`, `nexus_component_configured{component}`, `nexus_mode{mode}`,
`nexus_alerts_queued`, `nexus_llm_spend_inr_today`, `nexus_backup_age_hours{ok}`,
`nexus_restore_drill_age_hours{ok}`, `nexus_build_info{version}`.
On the VPS, Caddy blocks `/api/metrics` from the internet; scrape it on the server itself or over a VPN.

## External uptime check (recommended on the VPS)
A free uptime service pinging `https://<NEXUS_DOMAIN>/api/health` every 5 minutes tells you when the whole server
or Docker is down (the one failure NEXUS cannot report itself). `/api/health` returns only `{"status":"ok","version"}`.
