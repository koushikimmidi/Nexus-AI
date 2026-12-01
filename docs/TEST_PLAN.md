# Testing & Validation Plan (refines spec §40)

Tooling: pytest, Hypothesis, pytest-asyncio, testcontainers (real Postgres/Redis in integration tests), import-linter, ruff, mypy --strict on `risk/`, `execution/`, `brokers/`, `indicators/`, `quant/`. Frontend: Vitest + Playwright smoke.

| Layer | What | How | Gate |
|---|---|---|---|
| Indicators | EMA, SMA, RSI (Wilder), MACD, ATR, ADX/DMI, Supertrend, BB, Keltner, OBV, CMF, VWAP, StochRSI | Reference fixtures computed from published worked examples + an independent implementation cross-check; edge cases (NaN, gaps, warm-up, single bar) | Phase 4 |
| No look-ahead | Indicator at bar t unchanged when bars > t are appended | Property test on random series | Phase 4 |
| Statistics | Wilson CI, bootstrap, BH, deflated Sharpe, Brier | Known-answer tests vs. textbook values / scipy | Phase 5 |
| Point-in-time | Every repository query with `as_of` never returns `published_at > as_of` | Property test over randomly timestamped fixture rows; simulated clock | Phase 3+ |
| Backtest bias | (1) deliberately leaky strategy (uses close of t+1) must be detected by the bias harness; (2) survivorship test with synthetic delisted symbol; (3) same seed → identical results | Scenario tests | Phase 5 |
| Charges | ≥ 10 cases vs. Zerodha brokerage-calculator outputs (recorded with date) | Unit | Phase 6 |
| Risk rules | Every rule: limit−ε pass, limit pass/fail per definition, limit+ε fail | Unit, 100% branch coverage on `risk/` | Phase 6 |
| Sizing | qty never exceeds any cap; risk never exceeds configured max; no step increases qty | Hypothesis, 10k examples | Phase 6 |
| Authority | No broker call without a valid, unexpired, correctly signed RiskDecision; tampered signature rejected | Unit + integration | Phase 6–7 |
| Architecture | `risk`/`execution`/`brokers` import no AI modules | import-linter in CI | Phase 1 |
| Order lifecycle | Timeout during place → query-by-tag before retry; duplicate intent → at most one broker order; partial fills; rejection codes | Recorded Kite responses (fixtures in `tests/` only) + fault-injecting fake | Phase 7 |
| Failure modes | WebSocket drop, API timeout, DB restart, Redis restart, LLM outage, stale feed, restart with open positions | Chaos tests in docker compose (kill containers mid-flow) | Phase 7, 14 |
| Kill switch | Engage cancels orders and blocks new ones within 2 s; re-arm requires TOTP | Integration | Phase 7 |
| LLM | Eval set accuracy (AGENTS.md), injection suite, schema validity 100%, uncited claims dropped | Regression on prompt/model change | Phase 10 |
| E2E replay | Replay a historical day (candles + stored news) through the full pipeline at accelerated clock | Scenario | Phase 12 |
| Performance | Stage-1 scan of NIFTY 500 < 10 s on a closed 15-min bar; WebSocket 500 instruments full mode without lag | Benchmark | Phase 4, 2 |
| Live smoke | Read-only Kite calls against your real account (no orders) | Manual-triggered | Phase 2 |
