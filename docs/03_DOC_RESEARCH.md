# 03 — Current Documentation Research

**Date checked:** 2026-11-26 (all items below). Every fact carries its source. Items marked **UNVERIFIED** could not be confirmed from a primary source on that date and must be re-checked before the phase that depends on them.

Source classes: **P** = primary (official provider/regulator page) · **S** = secondary (blog/forum/third party).

---

## 1. Zerodha Kite Connect

### 1.1 Plans and pricing
| Fact | Value | Class | Source |
|---|---|---|---|
| Kite Connect **Personal** | Free. Orders, GTT, alerts, margins, portfolio. **No live market data, no historical data.** | P | [Kite Connect FAQ](https://support.zerodha.com/category/trading-and-markets/general-kite/kite-api/articles/kite-connect-api-faqs) |
| Kite Connect (paid) | **₹500 / month per API key**; adds live WebSocket market data + historical candles | P | same |
| Separate historical-data add-on | Discontinued (no longer charged separately) | S | [marketcalls](https://www.marketcalls.in/fintech/zerodha-makes-trading-api-free-for-personal-use-bundles-historical-data-with-connect-api.html) |
| Fee credit for active traders (≥ ₹2,000 brokerage/month → ₹500 credit) | Reported Oct 2026 | S — **UNVERIFIED** | [onwrist](https://onwrist.in/blog/kite-connect-api-free-active-traders) |
| Sandbox environment | **None** | P | FAQ |

**Implication for NEXUS:** the **paid** plan is mandatory — the free Personal plan has no market data, so nothing in Phases 2–13 can run on it.

### 1.2 Authentication / session
| Fact | Value | Source |
|---|---|---|
| Login flow | Browser → `https://kite.zerodha.com/connect/login?v=3&api_key=…` → `request_token` on redirect URL → POST `/session/token` with `checksum = SHA-256(api_key + request_token + api_secret)` → `access_token` | [User docs](https://kite.trade/docs/connect/v3/user/) (P) |
| `request_token` | Valid "only a few minutes", single use | P |
| `access_token` expiry | **06:00 next day** ("regulatory requirement") unless logged out | P (User docs). FAQ says "before market open" — consistent |
| New session | Generating a new session with the same API key invalidates the older token | P (FAQ) |
| Auth header | `Authorization: token api_key:access_token` | P |

**Implication:** a **manual daily login** is required (07:30–09:00 IST). NEXUS will not automate credential/TOTP entry (spec §28). The dashboard will show a "Login to Kite" button and a pre-market alert if no valid session exists.

### 1.3 Rate limits ([Exceptions page](https://kite.trade/docs/connect/v3/exceptions/), P)
| Endpoint | Limit |
|---|---|
| Quote | 1 req/s |
| Historical candles | 3 req/s |
| Order placement | 10 req/s; **400 orders/min**; **5,000 orders/day** per user/API key |
| Order modifications | max **25 per order** |
| All other endpoints | 10 req/s |
| Orders per second (regulatory) | **10 OPS per client account** (not per app); excess → HTTP 429; invalid requests count too (FAQ, P) |
| HTTP 403 | Session expired → relogin |

### 1.4 WebSocket ([WebSocket docs](https://kite.trade/docs/connect/v3/websocket/), P)
- Endpoint `wss://ws.kite.trade?api_key=…&access_token=…`
- **3,000 instruments per connection, up to 3 connections per API key** (→ 9,000 max).
- Modes: `ltp` (8 bytes), `quote` (44 bytes, no depth), `full` (184 bytes, 5-level depth).
- Heartbeat byte every few seconds when idle.
- NIFTY 500 + indices fits in **one** connection.

### 1.5 Historical data ([Historical docs](https://kite.trade/docs/connect/v3/historical/), P)
- Intervals: `minute, 3minute, 5minute, 10minute, 15minute, 30minute, 60minute, day`.
- **Max days per request per interval is NOT stated on the page — UNVERIFIED.** (Community reports ~60 days for minute data; must be measured in Phase 2 and chunked accordingly.)
- `continuous=1` for expired NFO/MCX futures (day candles).
- Kite instruments master contains only **currently listed** instruments → survivorship-bias-free backtests need another source of delisted securities (see 02_GAP_RISK_ANALYSIS).

### 1.6 Orders, tags, market protection ([Orders docs](https://kite.trade/docs/connect/v3/orders/), P)
- Varieties: `regular, amo, co, iceberg, auction`. Validity: `DAY, IOC, TTL`.
- **`tag`: alphanumeric, max 20 chars** → NEXUS uses it to carry a short order-intent ID (idempotency).
- **Market orders via API must carry `market_protection`** (>0 to 100, or −1 auto); value 0 is rejected (FAQ + Orders docs, P). NEXUS defaults to LIMIT orders anyway.
- Iceberg 2–50 legs; auto-slice max 10 slices.

### 1.7 GTT ([GTT docs](https://kite.trade/docs/connect/v3/gtt/), P)
- Types: `single` and `two-leg` (OCO — ideal for stop + target on CNC holdings).
- Statuses: active, triggered, disabled, expired, cancelled, rejected, deleted.
- **Max active GTTs and trigger-distance rules not on the page — UNVERIFIED.**

### 1.8 Static IP (FAQ + [static-IP article](https://support.zerodha.com/category/trading-and-markets/general-kite/kite-api/articles/static-ip), P)
- Required for **order placement** via API (article: effective **1 April 2026**; FAQ text still says 2025 — stale). **All other endpoints (WebSocket, historical, positions) work from any IP.**
- Up to 2 IPs (primary + optional secondary), IPv4/IPv6; change max once per calendar week.
- May be shared only with immediate family.

**Implication:** paper trading on your home PC needs **no** static IP. A static IP (cloud VPS) is needed only from Phase 14 (live orders).

---

## 2. SEBI / Exchange retail algo framework

| Fact | Value | Class | Source |
|---|---|---|---|
| SEBI circular | "Safer participation of retail investors in algorithmic trading", **4 Feb 2025**, No. SEBI/HO/MIRSD/MIRSD-PoD/P/CIR/2025/0000013 | P (header only — body not retrieved) | [SEBI](https://www.sebi.gov.in/legal/circulars/feb-2025/safer-participation-of-retail-investors-in-algorithmic-trading_91614.html) |
| Full applicability | 1 April 2026 (after glide-path extensions) | S | [Zerodha Substack](https://inthemoneybyzerodha.substack.com/p/sebi-algo-trading-changes-april-2026) |
| Threshold | **10 orders/second** per client per exchange | P (Zerodha FAQ) | FAQ |
| Self-built algo below 10 OPS | **No exchange registration required** | P (Zerodha FAQ item 8) | FAQ |
| Above 10 OPS | Registration with exchange, unique Algo-ID, fees, strategy write-up | P (Zerodha) | FAQ |
| Static IP | Mandatory regardless of order rate | P (Zerodha) | FAQ |
| Order tagging by exchange for API orders | Exchanges classify API orders separately from 1 Apr 2026 | S — mechanics **UNVERIFIED** | Substack |
| NSE implementation circular (May 2025) | **NOT RETRIEVED — UNVERIFIED** | — | NSE site timed out |
| 2FA/OAuth requirement wording | **UNVERIFIED** | — | — |

**Design consequence:** NEXUS hard-caps itself at **≤ 5 orders/second and ≤ 200 orders/minute** (half the broker limits), so it can never cross the registration threshold. This cap lives in the Risk Engine and the Execution Engine (defence in depth).

Before Phase 14, obtain and cite: the SEBI circular PDF body, the NSE implementation-standards circular, and Zerodha's current algo policy → `COMPLIANCE_CHECKLIST.md`.

---

## 3. Anthropic Claude API

Source: Anthropic's official `claude-api` reference bundled with Claude Code (model table cached 2026-11-03); re-verify at <https://platform.claude.com/docs/en/about-claude/pricing> before Phase 6.

| Model | ID | Input $/MTok | Output $/MTok | Role in NEXUS |
|---|---|---|---|---|
| Claude Haiku 5.5 | `claude-haiku-5-5` | 0.10 (≤100K prompt) | 0.50 | High-volume news classification, entity extraction |
| Claude Sonnet 5.5 | `claude-sonnet-5-5` | 2.00 | 10.00 | Company research, red team, filings extraction |
| Claude Opus 5.5 | `claude-opus-5-5` | 4.00 | 20.00 | Optional: weekly synthesis, conflicting-evidence reports |

Features relevant to NEXUS:
- **Structured outputs:** `output_config: {format: …}` (JSON schema) and `strict: true` on tool definitions → every agent output validated against Pydantic schemas.
- **Prompt caching:** cache reads ≈ 0.1× input price (Opus/Sonnet 5.5 cache reads listed at $0.20/$0.10). Stable system prompt + company dossier first, volatile content last.
- **Message Batches API:** 50% discount, asynchronous (up to 24 h) → overnight research.
- **Citations** on document blocks (PDF page locations) → satisfies §8.3 "citations to source document and page".
- Forced `tool_choice` (`any`/`tool`) is **rejected** on Opus 5.5 / Sonnet 5.5 → use structured outputs instead.
- `temperature` is **no longer accepted** (400 from API version 2026-10-21). Spec §22.3 "low temperature for extraction" must be replaced by: structured outputs + low `effort` + deterministic validators.
- Rate limits are per organisation tier — **UNVERIFIED** until you create an API key (Console → Limits).

**Status:** you do not yet have an API key. The deterministic pipeline (Phases 1–5, 8, 10, 11) does not need one.

---

## 4. NSE / BSE official data access

| Item | Status |
|---|---|
| NSE website Terms of Use (automated access, reuse) | **UNVERIFIED** — page timed out twice on 2026-11-26 |
| NSE real-time data licensing page | **UNVERIFIED** — timed out |
| BSE terms | **UNVERIFIED** — HTTP 403 to automated fetch |

**Working assumption (to verify by hand in a browser before Phase 3):** NSE/BSE websites are not licensed APIs; automated scraping is treated as **not permitted** for production. Real-time/derived market data redistribution requires an NSE data licence. NEXUS therefore:
1. Uses Kite Connect for prices (licensed via broker).
2. Treats NSE/BSE archive files (bhavcopy, delivery, bulk/block deals, FII/DII, ASM/GSM lists, corporate announcements) as **"permitted download — pending verification"**, fetched at most once per day per file, politely, with a kill-switch per connector, and **disabled by default** until you confirm the terms.

---

## 5. Telegram Bot API

| Fact | Value | Source |
|---|---|---|
| Cost | Free ("at no cost" by default) | [Bots FAQ](https://core.telegram.org/bots/faq) (P) |
| Per-chat limit | Avoid > **1 message/second** in a single chat (bursts → 429) | P |
| Group limit | 20 messages/minute | P |
| Broadcast | ~30 messages/second | P |
| `sendMessage` text | 1–4096 chars | [Bot API](https://core.telegram.org/bots/api) (P, not verbatim-confirmed) |

**Design:** a single private chat; NEXUS's alert queue enforces ≤ 1 msg/s, dedups by `(alert_type, symbol, window)`, and batches low-priority alerts into digests.

---

## 6. Other free sources checked

| Source | Facts | Source |
|---|---|---|
| FRED | Free API key required. Terms: **non-commercial/personal use only; no scraping; no use to train ML/LLMs**; attribution required. No numeric rate limit published (Bank's discretion). | [FRED API](https://fred.stlouisfed.org/docs/api/fred/), [FRED legal](https://fred.stlouisfed.org/legal/) (P) |
| GDELT 2.0 | Events, mentions, GKG update **every 15 minutes**; free for any use incl. commercial; redistribution allowed with citation + link | [GDELT about](https://www.gdeltproject.org/about.html) (P) |

---

## 7. Verification log

| Date | Item | Result | By |
|---|---|---|---|
| 2026-11-26 | Kite FAQ, Exceptions, WebSocket, User, Orders, Historical, GTT | Read OK | Claude |
| 2026-11-26 | Zerodha static-IP article | Read OK | Claude |
| 2026-11-26 | SEBI circular page | Header only | Claude |
| 2026-11-26 | NSE ToU / data licensing | Timeout | Claude |
| 2026-11-26 | BSE | 403 | Claude |
| 2026-11-26 | Telegram FAQ / Bot API | Read OK (partial) | Claude |
| 2026-11-26 | FRED, GDELT | Read OK | Claude |
