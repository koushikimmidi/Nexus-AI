# Daily operations

## Before 09:00 IST (trading days)
1. Open the dashboard and sign in (password + authenticator code).
2. **System Health**: everything you have configured should be green. Typical morning states:
   - `zerodha_kite` degraded "not logged in today": expected until step 3.
   - `market_data_feed` waiting_for_login: expected until step 3.
   - Anything **down**: go to [incident_response.md](incident_response.md) before trading.
3. **Connect Zerodha** (Settings): log in on Zerodha's own page. The Kite token is valid for this trading day only;
   NEXUS treats it as expired at 06:00 IST tomorrow, so this is a daily step (the NSE standards require daily
   logout of API sessions). NEXUS never stores your Zerodha password or TOTP.
4. Check the mode badge (top bar). It should read **PAPER** unless you deliberately changed it.
5. Pre-market research report (08:30 run) is under **Reports**, if an Anthropic key is configured.

## During market hours
- Signals and fills arrive on Telegram (if configured) and on **Signals / Portfolio**.
- Watch for watchdog alerts ("⚠️ … is DOWN"). One alert per outage, plus a "✅ recovered" message.
- Emergency: Telegram `/kill`, or the kill switch on the dashboard.

## After the close
- 16:15 backfill, 16:45 end-of-day desk run, 16:50 data quality, 17:05 analytics, 17:40 event jobs,
  18:15 research run, 18:40 learning loop (all automatic, IST, trading days).
- Glance at **Data Health** for open error incidents and **Learning Loop** for pending proposals (nothing is applied
  without your approval).

## Weekly / monthly
| When | Task |
|---|---|
| Saturday | Weekly event studies and research run (automatic); read the weekly report |
| Weekly | Copy the newest file in `backups/` off the machine (see [backups_restore.md](backups_restore.md)) |
| Monthly | `bash scripts/restore_drill.sh` (System Health shows "degraded" once the last drill is > 35 days old) |
| Monthly, outside market hours | `bash scripts/chaos_drill.sh` |
| Monthly | `python scripts/secrets_scan.py --logs` |
| December | Add next year's NSE holiday calendar (`config/calendar/nse_<year>.yaml`) from the official NSE circular |
