# Data Source Matrix

Checked 2026-11-26. Costs are monthly, ₹. **Status:** `AVAILABLE` (usable now) · `PENDING_TERMS` (connector built, disabled until you verify the provider's terms) · `PAID_ONLY` · `UNAVAILABLE`.
Latency classes: **RT** real-time · **DL** delayed (minutes) · **EOD** end of day · **PER** periodic (weekly/monthly/quarterly).

## 1. Matrix by domain (Section 7 of the spec)

| § | Domain | Free / Starter source | Access | Latency | History | Status | Paid upgrade (value per ₹) |
|---|---|---|---|---|---|---|---|
| 7.A | Ticks, quotes, depth | Kite WebSocket | Official API (paid plan ₹500) | RT | — (store forward) | AVAILABLE* | — |
| 7.A | OHLCV minute→daily | Kite historical | Official API | RT/EOD | Daily many years; minute depth to be measured | AVAILABLE* | Licensed NSE vendor for deep intraday (high cost) |
| 7.A | Indices, India VIX | Kite (index instruments) | Official API | RT | as above | AVAILABLE* | — |
| 7.A | Breadth (A/D, % > DMA) | **Computed** from universe candles | Derived | EOD/intraday | as candles | AVAILABLE* | — |
| 7.A | Delivery volume/% | NSE bhavcopy/MTO files | Permitted download? | EOD | years | PENDING_TERMS | — |
| 7.A | Pre-open data | Kite quotes 09:00–09:15 | Official API | RT | store forward | AVAILABLE* | — |
| 7.A | Circuit limits / bands | Kite quote (`upper/lower_circuit_limit`) | Official API | RT | store forward | AVAILABLE* | — |
| 7.A | Corporate-action adjusted series | Kite candles + own adjustment | Derived | EOD | — | AVAILABLE* (needs CA file, below) | — |
| 7.B | Futures OI, option chains, IV, PCR | Kite quotes on NFO instruments | Official API | RT | **store forward only** | AVAILABLE* | Historical options data vendor |
| 7.B | F&O ban list, MWPL | NSE daily files | Permitted download? | EOD | — | PENDING_TERMS | — |
| 7.C | ASM/GSM/ESM/T2T lists | NSE/BSE surveillance pages | Permitted download? | EOD | — | PENDING_TERMS · **manual import built (Phase 9)** | — |
| 7.D | Corporate announcements | NSE/BSE announcement feeds/RSS | Permitted download? | DL | years | PENDING_TERMS | Licensed filings feed |
| 7.D | Results, XBRL, shareholding, pledges, SAST/PIT | NSE/BSE filings | Permitted download? | PER | years | PENDING_TERMS · **manual import built for XBRL results + shareholding (Phase 9)** | — |
| 7.D | Transcripts, presentations, annual reports | Company IR websites | Public docs | PER | years | AVAILABLE (manual/targeted, per-site terms) | — |
| 7.E | Fundamentals (PIT) | Own extraction from filings (XBRL + PDF via Claude) | Derived | PER | from filings | PENDING_TERMS + needs API key | CMIE Prowess / ACE Equity / Capitaline (₹ thousands/mo — **quote required**) — highest value per ₹ for §15 |
| 7.E | Consensus estimates | — | — | — | — | PAID_ONLY | Licensed estimates vendor |
| 7.F | FII/DII daily | NSE / NSDL published data | Permitted download? | EOD | years | PENDING_TERMS · **manual import built (Phase 9)** | — |
| 7.F | Bulk/block deals | NSE/BSE daily files | Permitted download? | EOD | years | PENDING_TERMS · **manual import built (Phase 9)** | — |
| 7.F | MF holdings, AMFI flows | AMFI / AMC monthly portfolio disclosures | Public docs | PER (monthly) | years | PENDING_TERMS | — |
| 7.F | Index inclusion/exclusion | NSE Indices press releases | Public docs | PER | — | PENDING_TERMS | — |
| 7.G | RBI rates, liquidity, reserves, credit | RBI DBIE / press releases | Official public | PER | decades | PENDING_TERMS (verify DBIE terms) | — |
| 7.G | CPI, WPI, IIP, GDP | MOSPI / Office of Economic Adviser releases; FRED mirrors some India series | Official / FRED API | PER | decades | AVAILABLE via FRED (personal use) | — |
| 7.G | PMI | S&P Global (HSBC India PMI) | Paid | PER | — | PAID_ONLY (headline in news) | — |
| 7.G | G-Sec 10Y | FRED India 10Y series (monthly) / RBI | API | PER | decades | AVAILABLE (monthly granularity only) | Daily yield vendor |
| 7.G | Budget, GST, PLI, duty changes, SEBI circulars | Government/SEBI press releases, PIB RSS | Public RSS | DL | years | PENDING_TERMS (RSS usually permitted) | — |
| 7.H | US/Europe/Asia indices | FRED (S&P 500, Nasdaq, Nikkei daily) | API | EOD | decades | AVAILABLE | Real-time global feed |
| 7.H | US yields, DXY proxy, USD/INR | FRED (DGS2, DGS10, DTWEXBGS, DEXINUS) + Kite CDS USDINR futures | API | EOD / RT (Kite) | decades | AVAILABLE | — |
| 7.H | Central bank decisions | Official sites RSS (Fed, ECB, BoJ) | Public RSS | DL | — | AVAILABLE · **live (Phase 10)**, checked 2026-11-27 | — |
| 7.H | GIFT NIFTY | — | NSE IX licence | RT | — | PAID_ONLY | — |
| 7.H | Global peers / ADRs | FRED doesn't cover; free EOD sources have restrictive terms | — | — | — | UNAVAILABLE on free path | Global EOD API (~₹1–2k/mo) — 2nd best value per ₹ |
| 7.I | Brent, WTI, nat gas, gold | FRED (DCOILBRENTEU, DCOILWTICO, DHHNGSP) + Kite MCX quotes | API | EOD / RT (MCX) | decades | AVAILABLE | — |
| 7.I | LME metals, iron ore, HRC | FRED monthly IMF commodity series; MCX base metals via Kite | API | PER / RT | decades | AVAILABLE (partial) | LME licence |
| 7.I | Agri (sugar, cotton, palm oil) | FRED monthly IMF series; NCDEX not on Kite | API | PER | decades | AVAILABLE (monthly) | — |
| 7.I | Baltic Dry, container freight | — | — | — | — | PAID_ONLY | — |
| 7.J | Geopolitics, conflicts, sanctions | GDELT 2.0 events + GKG | Free, commercial OK, citation required | 15 min | 2015+ | AVAILABLE | — |
| 7.J | Tariffs / anti-dumping (India DGTR) | Govt notifications / PIB RSS | Public | PER | — | PENDING_TERMS | — |
| 7.K | Auto sales, cement, power, telecom, DGCA, ports | Company monthly filings (exchange) + ministry/regulator releases | Public | PER | years | PENDING_TERMS | Alt-data vendor |
| 7.K | USFDA warning letters, 483s, import alerts | openFDA APIs + FDA data dashboard | Free official API | PER | years | AVAILABLE (verify openFDA terms in Phase 6) | — |
| 7.L | Monsoon, rainfall, reservoirs | IMD press releases / CWC bulletins | Public | PER (daily/weekly) | — | PENDING_TERMS | — |
| 7.M | News media | GDELT + publisher RSS (only feeds whose terms permit) | RSS | DL | — | AVAILABLE (headline+summary+URL only) · **built (Phase 10)**; GDELT rate-limited from this IP so far | Licensed news API (₹3–15k/mo) — 3rd best value per ₹ |
| 7.N | Social sentiment | — | — | — | — | UNAVAILABLE | X/Reddit APIs (expensive, low value) |
| 7.O | Credit ratings | Rating agency press releases; exchange disclosures | Public | DL | — | PENDING_TERMS | — |
| 7.O | NCLT/IBC, court rulings | IBBI public data; news | Public | PER | — | PENDING_TERMS | — |
| 7.P | Market calendar | NSE holiday list (once a year, manual entry into `trading_calendar` with source URL) + RBI/FOMC calendars | Manual | PER | — | AVAILABLE | — |
|  | ↳ 2026 file | NSE/CMTR/71775, 72260, 76941 (nsearchives.nseindia.com), read 2026-12-01 | Manual | — | — | LOADED | 2027 pending NSE circular |

\* AVAILABLE requires the **paid** Kite Connect plan.

## 2. What the free path achieves (Phases 1–11)

| Capability | Free path |
|---|---|
| Real-time & historical prices, indices, VIX, breadth, circuit bands | ✅ full |
| Technical engine, regime, sector RS/rotation | ✅ full |
| Quant engine, backtester, paper trading, risk, monitoring | ✅ full (backtests tagged `SURVIVORSHIP_BIASED` until G3 solved) |
| Derivatives positioning | ✅ from the day snapshots start (no history) |
| Global macro & commodities | ✅ daily/monthly via FRED + MCX/CDS via Kite |
| Global event monitoring | ✅ GDELT (15-min) |
| Exchange filings, flows, surveillance lists, delivery % | ⏳ once you confirm NSE/BSE terms (or manual upload) |
| Fundamentals & forensic | ✅ deterministic from imported XBRL/CSV (Phase 9); PDF extraction needs the Anthropic key |
| Consensus estimates, PMI, GIFT NIFTY, LME, freight, social | ❌ |

## 3. Budget tiers

| Tier | Contents | ₹/month (est.) |
|---|---|---|
| **Starter (your choice)** | Kite Connect ₹500 · Claude API (lean, capped) ~₹1,300–1,800 · PC hosting ₹0 · FRED/GDELT/RSS free | **~₹1,800–2,300** |
| Standard | Starter + VPS with static IP (~₹700–1,000) + global EOD API (~₹1,500) + higher LLM cap (~₹3,500) | ~₹6,000–7,500 |
| Professional | Standard + licensed fundamentals/estimates (quote required, typically ₹5k–25k) + licensed news (₹5k–15k) | ₹20,000+ |

All third-party prices other than Kite are **estimates** — verify at purchase time.

## 4. Manual import templates (Phase 9, decision D4)

All CSVs are UTF-8 with a header row; column names are matched ignoring case and punctuation. Dates: `2026-03-31`,
`31-Mar-2026`, `31-03-2026` or `31/03/2026`. Numbers may contain commas; `(1,000)` is negative.

**statements_csv**: `symbol, period_end, period_type, consolidated, line_item, value[, period_start, unit]`
- `period_type`: `Q`, `H`, `9M`, `FY` (flows) or `I` (balance-sheet date). `unit`: `INR` (default), `INR_LAKH`,
  `INR_CR`. `eps_basic`, `eps_diluted`, `face_value` are never rescaled.
- `line_item`: revenue, other_income, total_income, cost_materials, purchases_stock, change_inventories,
  employee_cost, finance_costs, depreciation, other_expenses, total_expenses, exceptional_items, pbt, tax, pat,
  pat_owners, eps_basic, eps_diluted, cfo, capex, dividends_paid · total_assets, current_assets, current_liabilities,
  total_liabilities, total_equity, equity_share_capital, other_equity, borrowings_noncurrent, borrowings_current,
  trade_receivables, inventories, trade_payables, cash, ppe · paid_up_capital, face_value.

**shareholding**: `symbol, quarter_end, category, pct[, pledged_pct]` (category e.g. PROMOTER, PUBLIC, FII, DII, MF).

**fii_dii**: NSE's CSV (`Category, Date, Buy Value, Sell Value, Net Value`, ₹ crore) or
`date, category, buy, sell[, net, segment, status]`. Net must equal buy − sell.

**bulk_deals / block_deals**: NSE's CSV (`Date, Symbol, Security Name, Client Name, Buy/Sell, Quantity Traded,
Trade Price / Wght. Avg. Price, Remarks`).

**surveillance**: `Symbol[, Stage]`, one list per file (choose the list when importing). The file is the complete list.

**corporate_events**: NSE board-meeting CSV (`SYMBOL, PURPOSE, BOARD MEETING DATE`) or
`symbol, event_type, event_date[, purpose]`. Types: RESULTS, BOARD_MEETING, AGM, EGM, DIVIDEND, BONUS, SPLIT, RIGHTS,
BUYBACK, FUND_RAISING, MNA, OTHER (from the purpose text when there is no type column).
