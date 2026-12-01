# ruff: noqa: E501
"""Regenerate docs/STRATEGIES/<id>.md from the strategy code specs (run from backend/: uv run python ../scripts/gen_strategy_docs.py).

Existing files keep their "Validation status & version history" table; new strategies get a fresh one.
"""

from __future__ import annotations

import inspect
from datetime import date
from pathlib import Path

from app.strategies.registry import all_strategies

OUT = Path(__file__).resolve().parents[1] / "docs" / "STRATEGIES"
HISTORY = "## Validation status & version history"


def fmt(v: float, integer: bool) -> str:
    return str(int(v)) if integer else f"{v:g}"


def render(cls: type) -> str:
    s = cls.spec
    src = Path(inspect.getfile(cls)).name
    lines = [f"# {s.name} (`{s.id}`)", "", f"Version **{s.version}** · timeframe {s.timeframe} · {s.direction} · "
             "initial state **DRAFT**", "", f"**Hypothesis.** {s.hypothesis}", "", "| Rule | Definition |", "|---|---|",
             f"| Entry | {s.entry_rules} |", f"| Exit | {s.exit_rules} |", f"| Initial stop | {s.stop_rule} |",
             f"| Target | {s.target_rule} |", f"| Trailing | {s.trailing_rule} |", "| Time stop | `time_stop_bars` |",
             f"| Liquidity | median traded value ≥ ₹{s.min_median_traded_value_cr} Cr (20 sessions) |",
             f"| Event blackout | {s.event_blackout} |", f"| Minimum sample | {s.min_sample} trades before validation |",
             "", "Regime suitability (hypothesis, to be validated): "
             + ", ".join(f"{k}: {v}" for k, v in s.regime_suitability.items()), "", "## Parameters", "",
             "| Name | Default | Allowed range | Meaning |", "|---|---|---|---|"]
    for name, p in s.params.items():
        lines.append(f"| `{name}` | {fmt(p.default, p.integer)} | {fmt(p.lo, p.integer)} – {fmt(p.hi, p.integer)} | "
                     f"{p.description} |")
    path = OUT / f"{s.id}.md"
    history = (path.read_text(encoding="utf-8").split(HISTORY, 1)[1].split("\nSource:", 1)[0].strip("\n")
               if path.exists() and HISTORY in path.read_text(encoding="utf-8") else
               f"| Date | Version | Change | Evidence |\n|---|---|---|---|\n| {date.today().isoformat()} | {s.version} | "
               "Created (DRAFT). No backtest yet on real data. | — |")
    lines += ["", HISTORY, "", history, "",
              f"Source: `backend/app/strategies/{src}`. Generated from the code spec; edit the code, then regenerate.", ""]
    return "\n".join(lines)


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    for cls in all_strategies().values():
        (OUT / f"{cls.spec.id}.md").write_text(render(cls), encoding="utf-8")
        print("wrote", cls.spec.id)


if __name__ == "__main__":
    main()
