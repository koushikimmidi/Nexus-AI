from app.core.logging import redact_secrets
from app.core.mode import Mode, live_mode_gates


def test_redacts_secret_like_keys() -> None:
    out = redact_secrets(None, "info", {"event": "x", "access_token": "abc", "api_key": "k", "symbol": "INFY"})
    assert out["access_token"] == "***" and out["api_key"] == "***" and out["symbol"] == "INFY"


def test_live_modes_locked_paper_allowed() -> None:
    assert live_mode_gates(Mode.PAPER) == []
    assert live_mode_gates(Mode.ASSISTED)
    assert live_mode_gates(Mode.AUTO)
