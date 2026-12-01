"""Assisted live execution (Phase 15, spec §3 mode 4, §28–§30).

Deterministic, no AI imports (import-linter). Every live order: your approval in the dashboard (TOTP) → fresh Risk
Engine decision against the LIVE portfolio and the live limits → Execution → Zerodha. Protective stops/targets live at
Zerodha as GTT OCO orders so positions stay protected if NEXUS is down.
"""
