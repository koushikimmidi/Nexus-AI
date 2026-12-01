"""Phase 16 on a real database with a fake Kite client (no real orders): AUTO approves today's cards only when the mode
is AUTO, you armed it today and the strategy is pre-approved; the Risk Engine then applies the AUTO caps; the kill
switch disarms AUTO; the AUTO gate counts ASSISTED trading days and live trades from the append-only history."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import fakeredis
import pytest
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session, sessionmaker

from app.brokers.kite.gateway import KiteGateway
from app.brokers.kite.orders import KiteOrders
from app.brokers.zerodha import ZerodhaBroker
from app.core.clock import SimulatedClock, get_clock, set_clock
from app.core.config import get_settings
from app.db.models import LiveAcknowledgement, LiveTrade, OrderIntent, StrategyState, SystemModeChange
from app.execution import killswitch
from app.live import approvals, auto, gates, reconcile
from app.live import jobs as live_jobs
from app.live.desk import LiveDesk
from app.risk import config as rcfg
from app.risk.charges import latest_schedule
from app.strategies.registry import get
from tests.integration.test_phase15_db import SID, FakeKite, at, calendar, seeded  # noqa: F401  (fixture)

pytestmark = pytest.mark.integration


def ack(db: Session, kind: str, value: str) -> None:
    db.add(LiveAcknowledgement(ts=get_clock().now(), kind=kind, value=value, actor="tester"))
    db.flush()


def card(db: Session, cal: Any) -> Any:
    return approvals.queue_entry(db, cal, signal_id=None, token=6601, symbol="LIVA", strategy_id=SID,
                                 limit=505.0, stop=470.0, target=570.0, zone=(470.0, 505.0), card={}, qty_preview=2)


@pytest.mark.usefixtures("seeded")
def test_auto_approver(engine: Engine, monkeypatch: pytest.MonkeyPatch) -> None:
    set_clock(SimulatedClock(at(9, 16)))
    db = sessionmaker(bind=engine)()
    try:
        cal = calendar()
        fk = FakeKite()
        fk.px = {"LIVA": 502.0}
        gw = KiteGateway("k", "t", client=fk, sleep=lambda _: None)
        broker = ZerodhaBroker(KiteOrders(gw), latest_schedule(get_settings().charges_dir))
        desk = LiveDesk(db, fakeredis.FakeRedis(), broker, gw)
        monkeypatch.setattr(live_jobs, "broker_for", lambda _db: (broker, gw))
        _, cfg = rcfg.active(db)
        rcfg.save_new_version(db, cfg.model_copy(update={"live_capital_cap_inr": 50_000.0}), "tester", "cap", "PAPER")
        version = get(SID).spec.version
        db.add(StrategyState(strategy_id=SID, version=version, state="LIVE", changed_at=get_clock().now(),
                             changed_by="test"))
        db.add(SystemModeChange(mode="AUTO", changed_at=get_clock().now(), changed_by="test", reason="test"))
        db.flush()
        assert reconcile.run(db, broker, gw).ok

        c = card(db, cal)
        assert c is not None
        assert auto.run(db, desk, cal) == []  # not armed → the card waits for you
        ack(db, "auto_arm", get_clock().now().date().isoformat())
        assert auto.armed_today(db)
        assert auto.run(db, desk, cal) == []  # strategy not pre-approved → still waits
        ack(db, "auto_strategy", auto.strategy_key(SID, version))
        done = auto.run(db, desk, cal)
        assert done == ["entry LIVA: approved"] and c.status == "approved" and c.decided_by == "system:auto"
        it = db.get(OrderIntent, c.intent_id)
        assert it is not None and it.state == "OPEN" and fk.calls[-1][1]["order_type"] == "LIMIT"

        # AUTO caps: at most 1 automatic entry a day → the next card is refused by the Risk Engine (X02)
        fk.cancel_order("regular", it.broker_order_id)  # free the symbol (no position)
        desk.run_cycle()
        reconcile.run(db, broker, gw)
        c2 = card(db, cal)
        assert c2 is not None
        assert auto.run(db, desk, cal) == [] and c2.status == "failed" and "X02" in (c2.note or "")

        # revoking the pre-approval or the kill switch stops AUTO (kill switch also disarms for the day)
        ack(db, "auto_strategy_revoke", auto.strategy_key(SID, version))
        assert not auto.pre_approved(db, SID)
        killswitch.engage(db, "test", "tester", "drill")
        assert not auto.armed_today(db)
    finally:
        db.rollback()
        db.close()


@pytest.mark.usefixtures("seeded")
def test_auto_gate_track_record(engine: Engine) -> None:
    set_clock(SimulatedClock(at(10, 0)))
    db = sessionmaker(bind=engine)()
    try:
        now = get_clock().now()
        missing = " | ".join(auto.unmet(db))
        assert "ASSISTED mode (has 0)" in missing and "closed live trades (has 0)" in missing
        assert "Phase 16" not in " | ".join(gates.unmet(db, "AUTO"))
        start = now - timedelta(days=91)  # ~65 weekdays in ASSISTED
        db.add(SystemModeChange(mode="ASSISTED", changed_at=start, changed_by="test", reason="test"))
        for i in range(30):
            t = start + timedelta(days=2 + 2 * i)
            db.add(LiveTrade(instrument_token=6601, symbol="LIVA", strategy_id=SID, opened_at=t, closed_at=t,
                             qty=1, entry_price=100.0, exit_price=101.0, exit_reason="target", gross_pnl=1.0,
                             charges=0.2, net_pnl=0.8, r_multiple=0.5 + (i % 3) * 0.1))
        db.flush()
        tr = auto.track_record(db, None)
        assert tr["live_mode_days"] >= 60 and tr["live_trades"] == 30
        missing = " | ".join(auto.unmet(db))
        assert "ASSISTED mode" not in missing and "closed live trades" not in missing
        assert "compare live results with paper" in missing  # no paper trades in this database
        assert "pre-approved" in missing and "compliance review" in missing
        db.add(LiveAcknowledgement(ts=now - timedelta(days=31), kind="compliance_review", value="r", actor="t"))
        db.flush()
        assert "fresh compliance review" in " | ".join(auto.unmet(db))  # older than 30 days
        assert db.scalars(select(LiveTrade)).first() is not None
    finally:
        db.rollback()
        db.close()
