# Contributing

Thanks for your interest in NEXUS AI. Issues and pull requests are welcome; please read this first.

## Ground rules

These are non-negotiable and every change is reviewed against them:

1. **No fabricated data.** Every number comes from a cited source or from computation on stored data.
2. **Deterministic core, AI periphery.** AI/LLM code (`app/agents`) must never place, size or approve orders.
   `app.risk`, `app.execution` and `app.brokers` may not import AI code (import-linter enforces this).
3. **The Risk Engine is the final authority.** No order path may bypass a signed Risk Engine decision.
4. **PAPER is the default.** Nothing may enable live trading or change risk limits implicitly.
5. **Point-in-time correctness.** Data used in a decision or backtest must have been known at that moment.
6. **Secrets stay in `.env`.** Never in code, tests, logs, fixtures or the frontend.
7. **No market orders.** LIMIT and stop-limit only (NSE retail-algo rules).

## Development workflow

1. Fork and clone, then follow [docs/INSTALLATION.md](docs/INSTALLATION.md) (section 11 for the dev setup).
2. Create a branch: `git checkout -b feature/short-description`.
3. Make the change with tests. Risk Engine changes must keep **100% branch coverage**.
4. Run the full check before pushing:
   ```bash
   cd backend && uv run ruff check . && uv run mypy app && uv run lint-imports && uv run pytest -q
   cd ../frontend && npm run build
   ```
   (Windows: `scripts\check.ps1`.)
5. Update the relevant docs: `CHANGELOG.md`, `docs/ASSUMPTIONS.md`, `docs/RISK_RULES.md`, ADRs, runbooks.
6. Open a pull request using the template and describe what changed, why, and how you tested it.

## Style

- Python: ruff + mypy (strict) clean, type-annotated, small pure functions where possible.
- Database changes go through a new Alembic migration; append-only tables stay append-only.
- TypeScript: strict mode; the API client in `frontend/src/api/client.ts` mirrors the backend schemas.
- Commit messages: short imperative summary line, details in the body.

## Reporting bugs and ideas

Use the issue templates. For anything security-related, follow [SECURITY.md](SECURITY.md) instead.
