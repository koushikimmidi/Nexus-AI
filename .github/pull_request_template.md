## What changed

## Why

## How it was tested
- [ ] `uv run ruff check .`, `uv run mypy app`, `uv run lint-imports`
- [ ] `uv run pytest -q` (and integration tests if the database is touched)
- [ ] Risk Engine coverage still 100% (if `app/risk` changed)
- [ ] `npm run build` (if the frontend changed)

## Safety checklist
- [ ] No order path bypasses a signed Risk Engine decision
- [ ] No AI code imported into `app.risk`, `app.execution` or `app.brokers`
- [ ] Nothing enables live trading or changes risk limits implicitly
- [ ] No market orders introduced; no secrets in code, tests or logs
- [ ] Docs updated (CHANGELOG, ASSUMPTIONS, RISK_RULES, runbooks/ADRs as relevant)
