# Assisted live trading (Phase 15)

Real money. NEXUS never trades live by itself: every entry and every scheduled exit waits for your approval with
your authenticator code. Stops and targets sit at Zerodha as GTT orders, so positions stay protected if NEXUS or
your PC is down. Orders are LIMIT (or GTT LIMIT legs) only: no market orders (compliance item 6).

## One-time go-live checklist
All of these must be true before the mode can switch to ASSISTED. The Approval Queue page lists what is still open.
1. NEXUS runs on the VPS (docs/RUNBOOKS/deploy_vps.md) and its public IPv4 is registered as the static IP in the Kite
   developer console. Record the same IP on the Approval Queue page (needs your code).
2. Read docs/COMPLIANCE_CHECKLIST.md and record the review on the Approval Queue page (needs your code).
3. Set the live capital cap: Risk Centre → configuration → `live_capital_cap_inr` (needs your code). There is no
   default. NEXUS only ever uses this slice of your account; its loss limits are measured on it.
4. At least one strategy reaches LIVE_ELIGIBLE in the Strategy Laboratory: ≥ 60 paper trading days, ≥ 50 closed paper
   trades, paper drawdown within the limit, a strategy-health check that is not DEGRADED, your compliance review, then
   your code.
5. Kill switch armed, today's Kite login done, and a clean reconciliation in the last 15 minutes (runs every 5
   minutes; "Reconcile now" on the Approval Queue page).
6. Switch the mode to ASSISTED in the "Operating mode" card on the Approval Queue page (reason + your code).

Live limits (the stricter of these and the paper limits apply): 0.25% risk per trade, ≤ 3 open positions, ≤ 2 new
entries a day, delivery (CNC) longs only, daily loss 1%, weekly 2%, monthly 6%, drawdown 5%. **Any loss-limit breach
switches back to PAPER at once**; open positions keep their GTT protection.

## Every trading day
- 08:45–09:10: log in to Kite (Settings → Connect Zerodha). Check System Health: `live_execution` should be ok.
- 09:15–09:20: approval cards from last night's signals are open for 5 minutes (`NEXUS_APPROVAL_TTL_MINUTES`).
  Telegram tells you when cards are queued. A card also expires early if the price leaves the entry zone.
  Approving re-checks everything with Zerodha's live quote (spread, circuit band) and a fresh Risk Engine decision;
  if anything fails, nothing is sent and the card shows why.
- After a fill NEXUS places the GTT (stop + target). Live positions show their GTT id; "NONE" in red = act now.
- Scheduled exits (strategy rule, time stop) arrive as exit cards, open the whole next session. Until you approve,
  the GTT keeps protecting the position.
- 16:05: NEXUS trails stops (never wider; the GTT is updated) and records the day's live equity.

## Autonomous (AUTO, Phase 16)
- Gate (Approval Queue → Autonomous lists what is missing): every ASSISTED gate, ≥ 60 ASSISTED trading days, ≥ 30
  closed live trades, live results not significantly worse than paper, no reconciliation issue in 28 days, a compliance
  review ≤ 30 days old, at least one strategy pre-approved (state LIVE, your code). Then switch to AUTO (your code).
- **Every trading day you want AUTO to trade, arm it** before 09:15 (your code). Unarmed days behave like ASSISTED.
- AUTO approves the 09:15 cards of pre-approved strategies within the first minute, with the same live checks, at most
  1 automatic entry a day and 2 open positions. Telegram reports each automatic decision.
- Stop it: Disarm (rest of the day), revoke a strategy, switch to PAPER/ASSISTED, or the kill switch (also disarms).

## When something goes wrong
| Symptom | What NEXUS does | What you do |
|---|---|---|
| Reconciliation issue (System Health `live_execution` down) | Blocks new live entries (Risk X04); alerts | Compare the issue with Kite (orders, holdings, GTT). Fix the cause in Kite, then "Reconcile now" |
| "not protected by an active GTT" / "GTT refused" | Alerts; re-protects; exits at once if the price is already through the stop | Check Kite → GTT; place a stop manually if needed |
| Order outcome unknown (timeout) | Never resubmits; finds it by tag within 2 minutes or marks it rejected | Nothing, unless reconciliation then reports an unknown order |
| Exit not filling | Cancels and re-prices from the last price up to 3 times a day, then alerts and restores the GTT | Exit manually in Kite if you want out now |
| Kite session expired | Alerts; GTT protection stays at Zerodha | Log in again |
| Loss limit breached | Switches to PAPER, expires entry cards, cancels open live entry orders | Review; going back to ASSISTED needs your code and the gates |
| Anything else | | Engage the kill switch (cancels open live entry orders at Zerodha, expires entry cards; "flatten" also exits all live positions) |

Manual trades in your Zerodha account are yours: NEXUS ignores holdings it did not open, but reconciliation flags a
NEXUS position that Zerodha no longer shows (for example, if you sold it in Kite) until the records agree.
