# ADR-0005: Autonomous execution as an automatic approver (Phase 16)

Date: 2026-12-01 · Status: accepted (your decisions of 2026-12-01)

## Context
Spec §3 mode 5: risk-approved orders within pre-approved strategies and limits are submitted automatically, only after
mode 4 has a validated track record and a compliance review. A second order path would double the surface that can
place real orders.

## Decision
1. **No new order path.** AUTO approves the same approval cards ASSISTED uses (`app/live/auto.py` → `approvals.approve`
   with `auto=True`). Every automatic order gets the live-quote checks, a fresh Risk Engine decision and Execution's
   checks, exactly as a manual approval.
2. **Three independent conditions**: mode AUTO (gate below), armed by you today (TOTP, per day), strategy pre-approved
   by you (state LIVE, TOTP). The Risk Engine re-checks the last two (X05, X06) so a bug in the approver cannot bypass
   them.
3. **Tighter limits** for automatic decisions: ≤ 1 entry a day, ≤ 2 open positions (`RiskConfig.for_mode("AUTO")`).
4. **Gate** from append-only evidence: ASSISTED trading days from the mode history, closed live trades, live-vs-paper
   mean R (one-sided z), reconciliation runs, the compliance review's age.
5. **Easy to stop**: disarm, revoke and the kill switch need no code; any loss breach → PAPER (as in ASSISTED).

## Consequences
- AUTO cannot be used until months of real ASSISTED trading exist; that is intended.
- Arming is a daily habit; forgetting it is safe (cards wait for you).
