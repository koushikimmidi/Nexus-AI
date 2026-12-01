# Installation guide

This guide takes you from a clean machine to a running NEXUS AI dashboard, then through connecting live data.
NEXUS starts in **PAPER** mode: nothing here can place a real order.

- [1. Requirements](#1-requirements)
- [2. Install the prerequisites](#2-install-the-prerequisites)
- [3. Get the code](#3-get-the-code)
- [4. Create your `.env`](#4-create-your-env)
- [5. Start the stack](#5-start-the-stack)
- [6. Create your dashboard user](#6-create-your-dashboard-user)
- [7. Check System Health](#7-check-system-health)
- [8. Connect data sources](#8-connect-data-sources)
- [9. Load the stock universe and price history](#9-load-the-stock-universe-and-price-history)
- [10. Everyday commands](#10-everyday-commands)
- [11. Development setup (optional)](#11-development-setup-optional)
- [12. Deploying to a VPS (before live trading)](#12-deploying-to-a-vps-before-live-trading)
- [13. Troubleshooting](#13-troubleshooting)

---

## 1. Requirements

| | Minimum | Recommended |
|---|---|---|
| OS | Windows 10/11, macOS 13+, or Linux (Ubuntu 22.04+) | Windows 11 / Ubuntu 24.04 |
| CPU / RAM | 4 cores / 8 GB | 8 cores / 16 GB |
| Disk | 20 GB free | 50 GB SSD (5 years of NIFTY 500 daily + 2 years of 15-minute bars fit comfortably) |
| Software | Docker Desktop (or Docker Engine + Compose v2), Git | plus `uv` and Node.js 24 for development |
| Accounts (optional at first) | — | Zerodha Kite Connect (paid plan), FRED API key (free), Telegram bot, Anthropic API key |

You can install and explore the dashboard **without any accounts**. Market data, alerts and AI features switch on
as you add keys.

## 2. Install the prerequisites

**Windows**
1. Install [Docker Desktop](https://www.docker.com/products/docker-desktop/) (WSL 2 backend). Restart when asked.
2. Install [Git for Windows](https://git-scm.com/download/win). It includes Git Bash.
3. Start Docker Desktop and wait for "Engine running".
   - If Docker Desktop ever fails to start with *"The file cannot be accessed by the system"*, start it with
     `powershell -ExecutionPolicy Bypass -File scripts\start_docker.ps1` (see [Troubleshooting](#13-troubleshooting)).

**macOS**
1. Install [Docker Desktop for Mac](https://www.docker.com/products/docker-desktop/) and start it.
2. Git: `xcode-select --install` (or `brew install git`).

**Linux (Ubuntu)**
```bash
sudo apt-get update && sudo apt-get install -y git ca-certificates curl
curl -fsSL https://get.docker.com | sudo sh          # Docker Engine + Compose plugin
sudo usermod -aG docker "$USER" && newgrp docker     # run docker without sudo
```

Check:
```bash
docker --version && docker compose version && git --version
```

## 3. Get the code

```bash
git clone <this-repository-url> nexus-ai
cd nexus-ai
```

## 4. Create your `.env`

All configuration lives in `.env`, which is git-ignored. **Never commit it or share it.**

```bash
cp .env.example .env            # Windows PowerShell: Copy-Item .env.example .env
```

Set the two required values:

| Variable | How to fill it |
|---|---|
| `NEXUS_SECRET_KEY` | A long random string. Generate one: `python -c "import secrets;print(secrets.token_urlsafe(48))"` (or any password manager's 48+ character generator). It encrypts stored tokens and signs sessions: **do not change it later** (see [docs/RUNBOOKS/secrets.md](RUNBOOKS/secrets.md)). |
| `POSTGRES_PASSWORD` | Another random string, used by the local database. |

Leave the other keys empty for now. If port 8088 is busy on your machine, change `NEXUS_WEB_PORT`.

## 5. Start the stack

```bash
docker compose up -d --build
```

The first build downloads images and dependencies (5–15 minutes). Then check that everything is up:

```bash
docker compose ps
```

You should see `db`, `redis`, `api` (healthy), `worker`, `marketdata`, `web` and `backup` running, and `migrate`
exited with code 0 (it applies database migrations and stops).

## 6. Create your dashboard user

NEXUS is single-user and requires a password plus a time-based one-time code (TOTP).

```bash
docker compose run --rm api python -m app.cli create-user --username <you>
```

It asks for a password and prints a **TOTP secret**. Add it to an authenticator app (Google Authenticator,
Microsoft Authenticator, 1Password, Aegis…). Store the secret safely: you need the code to sign in and to approve
anything sensitive (mode changes, risk limits, live trades).

Open **http://localhost:8088** and sign in.

## 7. Check System Health

Dashboard → **Data Health / System Health**. On a fresh install you will see:

| Component | Expected at first | Fix |
|---|---|---|
| database, redis, worker | ok | — |
| trading_calendar | ok or degraded | A file per year in `config/calendar/` copied from NSE's official circular. "degraded" in December just means next year's file is not added yet. See [config/calendar/README.md](../config/calendar/README.md). |
| zerodha_kite | not configured | [Section 8.1](#81-zerodha-kite-connect) |
| macro_feeds | not configured | [Section 8.2](#82-fred-macro-data) |
| llm | not configured | [Section 8.4](#84-anthropic-optional-ai-features) |
| backups | degraded until the first nightly dump | runs at 02:30 IST, and on start if the last dump is older than 24 h |
| live_execution | not configured | Normal in PAPER mode |

## 8. Connect data sources

After editing `.env`, apply it with:
```bash
docker compose up -d
```

### 8.1 Zerodha Kite Connect

Needed for prices, the live feed and (much later) live orders. Requires a paid Kite Connect app.

1. In the [Kite developer console](https://developers.kite.trade/) open your app and set the **redirect URL** to
   `http://localhost:8088/api/kite/callback` (on a VPS: `https://<your-domain>/api/kite/callback`).
2. Add to `.env`:
   ```
   NEXUS_KITE_API_KEY=your_api_key
   NEXUS_KITE_API_SECRET=your_api_secret
   ```
3. `docker compose up -d`, then Dashboard → **Settings → Connect Zerodha** and log in on Kite's own page.
   Kite tokens expire every day at 06:00 IST, so repeat the login each trading morning. NEXUS never stores your
   Zerodha password or TOTP.

### 8.2 FRED (macro data)

Free key from the [FRED API page](https://fred.stlouisfed.org/docs/api/api_key.html) (personal, non-commercial use):
```
NEXUS_FRED_API_KEY=your_key
```

### 8.3 Telegram (alerts and approvals)

1. Create a bot with [@BotFather](https://t.me/BotFather) and copy its token.
2. Send your bot a message, then get your numeric chat id (for example from [@userinfobot](https://t.me/userinfobot)).
3. Add:
   ```
   NEXUS_TELEGRAM_BOT_TOKEN=123456:ABC...
   NEXUS_TELEGRAM_CHAT_ID=123456789
   ```
4. Dashboard → Settings → **Send test message**. Commands such as `/kill` are accepted only from your chat id.

### 8.4 Anthropic (optional AI features)

News classification and research agents. Off when empty. A daily cost cap is enforced (`NEXUS_LLM_DAILY_CAP_INR`).
```
NEXUS_ANTHROPIC_API_KEY=your_key
```

## 9. Load the stock universe and price history

1. **Sync instruments:** Settings → Sync instruments (also runs daily at 08:00 IST).
2. **Index constituents:** download the official NIFTY 500 and NIFTY 100 constituent CSVs from
   [niftyindices.com](https://www.niftyindices.com/) in your browser, save them in `data/inbox/`, then:
   ```bash
   docker compose exec api python -m app.cli import-constituents --index "NIFTY 500" --file /app/data/inbox/ind_nifty500list.csv --source-url <page-you-downloaded-from> --as-of <YYYY-MM-DD>
   docker compose exec api python -m app.cli import-constituents --index "NIFTY 100" --file /app/data/inbox/ind_nifty100list.csv --source-url <page-you-downloaded-from> --as-of <YYYY-MM-DD>
   ```
3. **Backfill:** Settings → *Backfill NIFTY 500 daily (5y)* and *Backfill NIFTY 100 15-min (2y)*. Progress appears
   under Data Health → coverage. It takes a while because of Kite's rate limits.
4. `docker compose restart marketdata` so the live feed subscribes to the universe.

From here the [feature guide](FEATURE_GUIDE.md) walks through every screen, and
[docs/RUNBOOKS/daily_operations.md](RUNBOOKS/daily_operations.md) describes the daily routine.

## 10. Everyday commands

| Task | Command |
|---|---|
| Start / update after a code change | `docker compose up -d --build` |
| Stop (keeps data) | `docker compose down` |
| Logs | `docker compose logs -f api worker` |
| Health from the CLI | `docker compose exec api python -m app.cli health` |
| Engage the kill switch | `docker compose exec api python -m app.cli kill --reason "..."` |
| Verify the audit chain | `docker compose exec api python -m app.cli verify-audit` |
| Restore drill (monthly) | `bash scripts/restore_drill.sh` |
| Secrets scan | `python scripts/secrets_scan.py --logs` |

Data lives in Docker volumes (`pgdata`, `redisdata`) and `backups/`. `docker compose down -v` **deletes the
database**; don't use `-v` unless you mean it.

## 11. Development setup (optional)

```bash
# backend (Python 3.12 via uv: https://docs.astral.sh/uv/)
cd backend
uv sync
uv run pytest -q                       # unit tests
uv run ruff check . && uv run mypy app && uv run lint-imports

# frontend (Node.js 24)
cd ../frontend
npm install
npm run dev                            # http://localhost:5173, proxies /api to :8000
```

Integration tests use the compose database (use `127.0.0.1`, not `localhost`: on some Windows setups `localhost`
resolves to IPv6 first and hangs):
```bash
NEXUS_TEST_ADMIN_DATABASE_URL="postgresql+psycopg://nexus:<POSTGRES_PASSWORD>@127.0.0.1:5432/postgres" uv run pytest -q -m integration
```
On Windows, `scripts\check.ps1` runs everything CI runs.

## 12. Deploying to a VPS (before live trading)

Live orders through Zerodha must come from a **static IP registered in the Kite developer console** (SEBI/NSE
retail-algo framework). The short version:

1. Rent a small Ubuntu 24.04 VPS (2 vCPU / 4 GB is enough) with a static public IPv4, and point a domain at it.
2. Run `deploy/setup_vps.sh` (updates, firewall, fail2ban, Docker, time sync).
3. Copy your `.env` securely (see [docs/RUNBOOKS/secrets.md](RUNBOOKS/secrets.md): SOPS + age).
4. `docker compose -f docker-compose.yml -f deploy/docker-compose.prod.yml up -d --build` (adds Caddy for HTTPS).
5. Register the VPS IP in the Kite developer console and record it on the Approval Queue page.

Full procedure: [docs/RUNBOOKS/deploy_vps.md](RUNBOOKS/deploy_vps.md). Going live:
[docs/RUNBOOKS/live_trading.md](RUNBOOKS/live_trading.md).

## 13. Troubleshooting

| Problem | Fix |
|---|---|
| Docker Desktop: *"An unexpected error occurred … The file cannot be accessed by the system"* | Windows refuses to delete Docker's leftover socket files after a crash. Quit Docker, then run `powershell -ExecutionPolicy Bypass -File scripts\start_docker.ps1`. It moves the stuck folders aside and starts Docker. |
| `docker compose` says it can't connect to the Docker API | Docker Desktop isn't running yet; start it and wait for "Engine running". |
| Port 8088 (or 8000/5432/6379) already in use | Change `NEXUS_WEB_PORT` in `.env`, or stop the other program. |
| `trading_calendar` is down | No calendar file for the current year in `config/calendar/`. Add it from NSE's official circular, then `docker compose restart worker api marketdata`. |
| "Not logged in to Kite today" | Kite tokens expire at 06:00 IST. Settings → Connect Zerodha. |
| Kite login redirects to an error | The redirect URL in the Kite developer console must exactly match `NEXUS_PUBLIC_BASE_URL` + `/api/kite/callback`. |
| `api` not healthy | `docker compose logs migrate api`. A failed migration or a missing `NEXUS_SECRET_KEY` are the usual causes. |
| Tests hang connecting to Postgres | Use `127.0.0.1` instead of `localhost` in `NEXUS_TEST_ADMIN_DATABASE_URL`. |
| Something else | [docs/RUNBOOKS/incident_response.md](RUNBOOKS/incident_response.md) |
