# API Inventory

| API | Docs URL | Checked | Used for | Auth |
|---|---|---|---|---|
| Kite Connect v3 (SDK kiteconnect 5.2.2) | https://kite.trade/docs/connect/v3/ | 2026-11-26 | Phase 2: login (redirect_params), instruments, historical, WebSocket, holdings/positions/margins. No orders. | api_key + daily access_token |
| Anthropic Messages (SDK anthropic 2.14.0) | https://platform.claude.com/docs/ | 2026-11-27 (SDK reference) | Phase 10 news classifier: structured outputs (`output_config.format`), effort low, prompt caching | API key (not yet obtained) |
| Telegram Bot API | https://core.telegram.org/bots/api | 2026-11-26 | Alerts | Bot token |
| FRED / ALFRED | https://fred.stlouisfed.org/docs/api/fred/ | 2026-11-26 | Phase 3: series metadata, observations, vintages (config/macro/fred_series.yaml) | API key (free; not yet configured) |
| GDELT DOC 2.0 API | https://api.gdeltproject.org/api/v2/doc/doc | 2026-11-27 (returned 429: max one request per 5 s) | Phase 10 news queries (`mode=artlist&format=json`) | none |
| Fed / ECB / BoJ press RSS | federalreserve.gov/feeds/press_all.xml · ecb.europa.eu/rss/press.html · boj.or.jp/en/rss/whatsnew.xml | 2026-11-27 (200, RSS 2.0) | Phase 10 primary-source news | none |
| pypdf 7.2.0 (library, not an API) | https://pypdf.readthedocs.io/ | 2026-11-27 | Phase 11: text per page for annual-report extraction | — |
| Kite Connect orders + GTT (Phase 15) | https://kite.trade/docs/connect/v3/orders/ · /gtt/ | 2026-12-01 (pages read; SDK 5.2.2 signatures checked) | Live LIMIT/SL CNC orders, cancel, order book, trades, GTT OCO place/modify/delete/get; `ltp`/`quote` reads | api_key + daily access_token; orders only from the registered static IP |
| NEXUS `/api/metrics` (own endpoint) | docs/RUNBOOKS/monitoring.md | 2026-11-30 | Prometheus text for an external scraper | Bearer NEXUS_METRICS_TOKEN |
| SEBI / NSE circulars (reference) | see docs/COMPLIANCE_CHECKLIST.md | 2026-11-30 (PDFs read in full) | Compliance checklist | — |
| Zerodha charges page (reference, not an API) | https://zerodha.com/charges | 2026-11-27 | Charges schedule config | — |
| NSE/BSE published files (not an API; manual import only, decision D4) | nseindia.com / bseindia.com | layouts assumed, **not yet checked against real files** | Phase 9: XBRL results, FII/DII, bulk/block deals, surveillance lists, board meetings | none (you download in a browser) |
