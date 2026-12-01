# Runs the same checks as CI, locally on Windows.
$ErrorActionPreference = "Stop"
Push-Location "$PSScriptRoot\..\backend"
try {
  uv run ruff check .
  uv run mypy app
  uv run lint-imports
  uv run pytest -q
  uv run pytest -q tests/unit/test_risk_engine.py tests/unit/test_phase5_quant_charges.py --cov=app.risk.engine --cov=app.risk.sizing --cov=app.risk.signing --cov=app.risk.charges --cov-branch --cov-fail-under=100
} finally { Pop-Location }
Push-Location "$PSScriptRoot\..\frontend"
try { npm run build } finally { Pop-Location }
