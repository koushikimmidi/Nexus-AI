# Critical Decisions for You (batch 1 of N)

Only genuinely blocking items. Each has a recommended default that I'll use if you just say "approve".

| # | Decision | Blocks | Recommended default |
|---|---|---|---|
| D1 | **Approve the re-ordered roadmap** (deterministic paper-trading desk first, AI/news/KG after) | Phase 1 start | Approve |
| D2 | **Confirm your Kite Connect app is the paid ₹500/month plan** (the free "Personal" plan has no market data) | Phase 2 | Paid plan; you'll share the API key/secret only via the local `.env` file, never in chat |
| D3 | **Paper capital & universe** for sizing and scans | Phase 5–7 | Paper capital ₹2,00,000; NIFTY 500 on daily bars; NIFTY 100 on 15-min bars |
| D4 | **NSE/BSE file downloads** (bhavcopy, delivery, bulk/block, FII/DII, surveillance lists, announcements). I couldn't verify their terms automatically. | Phase 3 (partial), Phase 9 | Keep connectors disabled; you check the terms in a browser and either enable them or use manual upload of the official files |
| D5 | **Anthropic API key + daily LLM cap** | Phase 10 (≈ 5–6 months away) | Get a key before Phase 10; cap ₹70/day; Haiku 5.5 for classification, Sonnet 5.5 for research/red team, Opus 5.5 off |

**Resolution (2026-11-26):** You approved D1–D5 with the recommended defaults ("Approve, start Phase 1").

Next batch (later phases): VPS provider & region, live-trading capital, intraday-live enablement, Telegram command scope.
