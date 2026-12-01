"""Access point that guarantees every built-in strategy module is imported (and therefore registered)."""

from __future__ import annotations

from app.strategies import library as _library  # noqa: F401  (registers built-in strategies)
from app.strategies import library2 as _library2  # noqa: F401  (Phase 12 strategies)
from app.strategies.base import REGISTRY, Strategy


def all_strategies() -> dict[str, type[Strategy]]:
    return dict(REGISTRY)


def get(strategy_id: str) -> type[Strategy]:
    try:
        return REGISTRY[strategy_id]
    except KeyError:
        raise KeyError(f"unknown strategy {strategy_id!r}") from None
