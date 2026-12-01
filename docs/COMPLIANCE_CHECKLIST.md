# Compliance Checklist (must be fully ☑ before any live order)

NEXUS is a **self-built personal algo** ("tech-savvy retail investor" in SEBI/NSE terms): one person's own Zerodha
Kite Connect API key, orders only for their own account, self-capped at 5 orders per second, paper by default.
Not legal advice. The regulator texts below were read in full on 2026-11-30; re-check for newer circulars before going
live (search sebi.gov.in → Legal → Circulars and NSE circulars for "retail algorithmic").

## Primary sources (read in full 2026-11-30)
| Ref | Document | Key points for NEXUS |
|---|---|---|
| S1 | SEBI circular SEBI/HO/MIRSD/MIRSD-PoD/P/CIR/2025/0000013, 4 Feb 2025, "Safer participation of retail investors in Algorithmic trading" ([page](https://www.sebi.gov.in/legal/circulars/feb-2025/safer-participation-of-retail-investors-in-algorithmic-trading_91614.html), [PDF](https://www.sebi.gov.in/sebi_data/attachdocs/feb-2025/1738665456458.pdf)) | ¶5.I(c): a self-built algo is registered with the exchange through the broker **only if it crosses the order-per-second threshold**; may then be used for family (self, spouse, dependent children, dependent parents). ¶5.I(d): brokers allow API access only via a client-specific API key and **whitelisted static IP**, OAuth only, **2FA**. |
| S2 | SEBI circular SEBI/HO/MIRSD/MIRSD-PoD/P/CIR/2025/132, 30 Sep 2025 (timeline extension) ([page](https://www.sebi.gov.in/legal/circulars/sep-2025/extension-of-timeline-for-implementation-of-sebi-circular-dated-february-04-2025-on-safer-participation-of-retail-investors-in-algorithmic-trading-_96979.html), [PDF](https://www.sebi.gov.in/sebi_data/attachdocs/sep-2025/1759232056254.pdf)) | ¶8: framework + exchange standards apply to **all brokers from 1 April 2026** (already in force). |
| N1 | NSE circular NSE/INVG/67858, 5 May 2025, implementation standards ([PDF](https://nsearchives.nseindia.com/content/circulars/INVG67858.pdf)) | A.1–A.2: client must give the broker a static IP (primary, optional secondary). A.4: unregistered algos run through **one** predefined API key only. A.6: IP change **at most once per calendar week**. A.7: one IP ↔ one client, sharing only within family (SEBI circular of 3 Dec 2024). A.8: **API sessions logged out daily** before the next trading day. B.2/F: threshold **10 orders per second per exchange/segment**, measured on the broker server's calendar second. G: all algo orders tagged (broker side). I(h): hosting text, see N3 Q5. |
| N2 | NSE circular NSE/INVG/69289, 24 Jul 2025, corrigendum to operational modalities (NSE/INVG/69255) ([PDF](https://nsearchives.nseindia.com/content/circulars/INVG69289.pdf)) | Client Direct API orders carry NNF id `444444444444` with 13th digit 0/2/4 (always ALGO). Set by the **broker**; nothing for NEXUS to send. |
| N3 | NSE FAQ on retail algo, 3 Nov 2025 ([PDF](https://nsearchives.nseindia.com/web/sites/default/files/inline-files/FAQ_Retail_Algo_03112025_NSE.pdf)) | Q5/Q6: a tech-savvy client hosts the algo **at their own end on a static IP** (not on the broker's servers); static IP needed only for such clients. Q8: every API order is an algo order and is tagged, even under 10 OPS. Q9: individual tech-savvy clients **need not join monthly mock sessions**. **Q11: "Algo orders with order type as Market Order are not permitted"** (citing NSE/MSD/67753 ¶8.1.1.12), see item 6. |
| Z1 | Zerodha support, "Static IP" ([page](https://support.zerodha.com/category/trading-and-markets/general-kite/kite-api/articles/static-ip)) | Static IP required for API order placement from 1 April 2026; only order endpoints are IP-checked (WebSocket, order book, positions work from any IP); 1 primary (required) + 1 secondary; ISP, cloud or VPS IPs accepted; family = spouse, dependent children, dependent parents. |
| Z2 | Zerodha support, "Kite Connect API FAQs" ([page](https://support.zerodha.com/category/trading-and-markets/general-kite/kite-api/articles/kite-connect-api-faqs)) | 10 OPS per client account (HTTP 429 above; rejected requests also count); orders from unregistered IPs rejected; IPv4 and IPv6 supported (egress must match the whitelisted family); market orders must carry market protection (0 = rejected); access token valid for the trading day; no sandbox; no redistribution of Kite data. |

## Checklist
| # | Item | Status | Evidence / source | Verified on |
|---|---|---|---|---|
| 1 | SEBI 4 Feb 2025 circular read in full | ☑ | S1 | 2026-11-30 |
| 2 | NSE implementation standards + operational-modalities corrigendum + FAQ read | ☑ | N1, N2, N3 (NSE/INVG/69255 itself and NSE/INVG/70309 not read: they concern the NNF tables, already revised by N2, and algo-provider empanelment) | 2026-11-30 |
| 3 | Under the threshold → no exchange registration | ☑ | S1 ¶5.I(c), N1 B.2 & F (10 OPS per exchange/segment), Z2 | 2026-11-30 |
| 4 | NEXUS self-cap ≤ 5 OPS in risk + execution, tested; one API key only | ☑ | Risk M04a–c + execution RateLimiter (config ceiling 9 OPS); single key in `.env` (N1 A.4) | 2026-11-30 |
| 5 | Static IP registered in the Kite developer console (primary; optional secondary) | ☐ **user action** at go-live (Phase 15: ASSISTED mode is refused until you record the IP on the Approval Queue page): the VPS public IPv4 (deploy/setup_vps.sh prints it); ≤ 1 change per calendar week | N1 A.1–A.6, Z1; docs/RUNBOOKS/deploy_vps.md | — |
| 6 | Order types allowed for algo orders | ☑ **decided by the user 2026-12-01: no market orders, in paper and live.** N3 Q11 says algo market orders are not permitted (NSE/MSD/67753 ¶8.1.1.12). Risk M06 now allows only LIMIT and SL (stop-limit) and rejects MARKET and SL-M (SL-M becomes a market order when triggered). Entries and targets are LIMIT; stops are SL with the limit 2% below the trigger; scheduled exits are marketable LIMITs 2% below the bar's open; an exit the market moved through is re-priced from the close up to 3 times a day, then a high alert. Z2 still documents protected market orders; optional: ask Zerodha support how those reach the exchange (does not change this decision). | N3 Q11, Z2, RISK_RULES M06, `app/monitoring/desk.py` | 2026-12-01 |
| 7 | No credential/TOTP automation; daily login by the user | ☑ by design. Kite token valid for the trading day; NEXUS treats it as expired at 06:00 IST next day and requires a fresh manual login (N1 A.8 daily logout is enforced at the broker) | ARCHITECTURE, Z2 | 2026-11-30 |
| 8 | 2FA / OAuth on API access | ☑ broker-side (Kite login is OAuth-style with 2FA), NEXUS never handles the Zerodha password or TOTP | S1 ¶5.I(d), N1 I(c)–(d) | 2026-11-30 |
| 9 | Hosting: algo on own machine/VPS with static IP | ☑ allowed for tech-savvy clients | N3 Q5, Z1 | 2026-11-30 |
| 10 | Family use | ☑ personal use only; static IP / algo shared with nobody (family sharing allowed but not used) | S1 ¶5.I(c), N1 A.7 | 2026-11-30 |
| 11 | Mock sessions | ☑ not required for individual tech-savvy clients | N3 Q9 | 2026-11-30 |
| 12 | Algo order tagging | ☑ broker-side (NNF 444444444444 + ALGO digit); nothing to send from NEXUS | N2, N3 Q7–Q8 | 2026-11-30 |
| 13 | Zerodha Kite Connect terms & data policy (no redistribution, personal use) | ☑ partial: FAQ terms read (Z2); the developer-console Terms of Use page itself to be read at sign-up | Z2 | 2026-11-30 |
| 14 | Data licence terms recorded per source (DATA_SOURCES.md) | ☐ NSE/BSE website terms pending | — | — |
| 15 | FRED terms: personal, non-commercial, no ML training, attribution | ☑ | FRED legal page | 2026-11-26 |
| 16 | GDELT attribution + link in UI | ☐ | GDELT about page | — |
| 17 | Charges schedule verified against Zerodha's page | ☑ | config/charges/zerodha_2026-11-27.yaml (https://zerodha.com/charges) | 2026-11-27 |
| 18 | Tax treatment (STCG/LTCG) informational only, verified | ☐ | — | — |
| 19 | Personal use only, no signal distribution | ☑ by design | — | 2026-11-26 |
| 20 | Audit trail kept ≥ 5 years (broker obligation; NEXUS keeps its own) | ☑ hash-chained audit log, nightly backups, tested restore | N1 I(a); backups/last_restore_drill.json | 2026-11-30 |

## Verification log
| Date | What | Result |
|---|---|---|
| 2026-11-26 | SEBI circular header, Zerodha FAQ, FRED terms | partial |
| 2026-11-27 | Zerodha charges page | charges config verified |
| 2026-11-30 | S1, S2, N1, N2, N3 PDFs downloaded and read in full; Z1, Z2 pages read | items 1–4, 7–12, 20 ☑; new open item 6 (market orders) |
| 2026-12-01 | User decision on item 6: LIMIT/SL only in every mode; implemented and tested | item 6 ☑ |
