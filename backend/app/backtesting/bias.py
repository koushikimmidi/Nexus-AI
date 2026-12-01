"""Look-ahead detection.

For sampled bars i, a strategy's decision computed with the FULL history must equal the decision computed with history
truncated at i. Any difference — or an IndexError from reaching past the truncated end — means the strategy used
information from the future. Run on every strategy in CI; a deliberately leaky strategy must be caught (tested).
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from app.strategies.base import Entry, PositionView, Strategy
from app.technical.engine import Bars


def truncate(b: Bars, end: int) -> Bars:
    return Bars(b.dates[: end + 1], b.open[: end + 1], b.high[: end + 1], b.low[: end + 1], b.close[: end + 1],
                b.volume[: end + 1])


def _same(a: Entry | None, b: Entry | None) -> bool:
    if a is None or b is None:
        return a is b
    def eq(x: float | None, y: float | None) -> bool:
        return (x is None and y is None) or (x is not None and y is not None and math.isclose(x, y, rel_tol=1e-9))
    return eq(a.stop, b.stop) and eq(a.target, b.target) and a.reason == b.reason


@dataclass
class LeakReport:
    checked: int
    leaks: list[int]

    @property
    def clean(self) -> bool:
        return not self.leaks


def check_lookahead(strategy: Strategy, bars: Bars, samples: int = 60, seed: int = 0) -> LeakReport:
    n = len(bars)
    if n < 30:
        return LeakReport(0, [])
    rng = np.random.default_rng(seed)
    points = sorted({int(p) for p in rng.integers(20, n - 1, size=samples)})
    full = strategy.prepare(bars)
    leaks: list[int] = []
    for i in points:
        t = truncate(bars, i)
        try:
            part = strategy.prepare(t)
            a = strategy.entry(full, i, bars)
            b = strategy.entry(part, i, t)
            pos = PositionView(max(0, i - 5), float(bars.close[i - 5]), float(bars.close[i - 5]) * 0.95, None,
                               float(bars.close[i - 5]) * 0.05, 5, float(bars.close[max(0, i - 5) : i + 1].max()))
            ea, eb = strategy.exit(full, i, bars, pos), strategy.exit(part, i, t, pos)
            ta, tb = strategy.trail(full, i, bars, pos), strategy.trail(part, i, t, pos)
        except IndexError:
            leaks.append(i)
            continue
        trail_same = (ta is None and tb is None) or (
            ta is not None and tb is not None and math.isclose(ta, tb, rel_tol=1e-9))
        if not (_same(a, b) and ea == eb and trail_same):
            leaks.append(i)
    return LeakReport(len(points), leaks)
