# Runbooks

Short, do-this-now procedures. Commands run from the repo root (Git Bash on Windows, or the VPS shell).
The dashboard is http://localhost:8088 locally, https://<NEXUS_DOMAIN> on the VPS.

| Runbook | Use when |
|---|---|
| [daily_operations.md](daily_operations.md) | Every trading day: morning login, checks, end of day |
| [incident_response.md](incident_response.md) | Something is red on System Health, a Telegram alert, or trading looks wrong |
| [backups_restore.md](backups_restore.md) | Backups, the monthly restore drill, real recovery from a backup |
| [monitoring.md](monitoring.md) | Watchdog alerts, `/api/metrics`, an external uptime check |
| [chaos_drills.md](chaos_drills.md) | Monthly failure-injection drill |
| [secrets.md](secrets.md) | Rotating keys, moving `.env` to another machine, the secrets scan |
| [deploy_vps.md](deploy_vps.md) | Moving NEXUS to a VPS, static IP registration, updates |
| [live_trading.md](live_trading.md) | Going live (ASSISTED), the daily approval routine, live incidents |

Ground rules that apply in every runbook:
- **When in doubt, engage the kill switch** (dashboard, Telegram `/kill`, or
  `docker compose exec api python -m app.cli kill --reason "..."`). It only blocks new entries and cancels open entry
  orders; add `--flatten` to also exit paper positions at the next bar. Re-arming needs your authenticator code.
- A crash or restart never changes the operating mode; NEXUS starts in whatever mode was last set (PAPER by default).
- Never paste secrets into chats, tickets or logs. Never change risk limits as an incident fix.
