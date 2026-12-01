# ADR-0004: Assisted live execution design (Phase 15)

Date: 2026-12-01 · Status: accepted (your decisions of 2026-12-01); extended by ADR-0005 (AUTO)

## Context
Phase 15 adds real-money orders through Zerodha Kite Connect in ASSISTED mode (spec §3 mode 4, §28–§30). NSE's retail
algo rules forbid algo market orders (compliance item 6). The system must stay safe when NEXUS, the PC or the network
fails, and it must never assume an order succeeded because an API call returned.

## Decision
1. **Approval at the moment of trading.** Signals after the close queue cards; a card opens at the next session's
   open for `approval_ttl_minutes` (5) or until the price leaves the entry zone. Approval (TOTP) triggers a fresh Risk
   Engine decision with Zerodha's live quote; only an approved, signed decision reaches Execution.
2. **A separate live slice.** NEXUS's live equity = your capital cap + realised + unrealised P&L of NEXUS live trades.
   Loss limits and drawdown use that slice; your other holdings are ignored. Live limits are the stricter of the
   general and the `live_*` limits (RiskConfig.for_mode). New live-only rules X01–X04 (cap set, entries per day, CNC
   longs only, reconciliation clean).
3. **Broker-side protection with GTT OCO** (two LIMIT legs: stop leg at stop − band, target leg at target). Updated
   on fills and trailing; followed every minute; failure → alert, re-protect, or exit with a marketable LIMIT.
4. **Writes never retried.** Only `app/brokers/kite/orders.py` calls Kite write endpoints (test-enforced). Ambiguous
   outcomes → UNKNOWN → resolved by tag from the order book.
5. **Reconciliation every 5 minutes**; any issue blocks new live entries until clean; exits are never blocked.
6. **Loss guard**: any live loss-limit breach switches to PAPER automatically.
7. **Exits**: GTT-triggered and protective exits run without a new approval (you approved the stop with the entry);
   scheduled exits (strategy rule, time stop) need approval; kill-switch flatten is your explicit action.

## Consequences
- You must be present at 09:15–09:20 to take overnight signals (configurable TTL).
- Live and paper run side by side: paper keeps trading the same signals, so live vs paper can be compared.
- The backtester still models exits as next-open fills (TODO): live and paper exits use marketable limits that may
  not fill in a fast market.
