"""Operator CLI.

    python -m app.cli create-user --username <name>   # one-time; prints the TOTP secret to add to your authenticator
    python -m app.cli verify-audit                     # checks the audit hash chain
    python -m app.cli sync-calendar                    # loads config/calendar/*.yaml into the database
    python -m app.cli sync-instruments                 # Kite instrument master (needs today's Kite login)
    python -m app.cli import-constituents --index "NIFTY 500" --file /app/data/inbox/ind_nifty500list.csv
        --source-url <url you downloaded it from> --as-of <date on the file>   (put the CSV in ./data/inbox)
    python -m app.cli import-file --kind results_xbrl --file /app/data/inbox/INFY_Q2.xml --published-at 2026-10-16T16:05
    python -m app.cli backfill --index "NIFTY 500" --interval day --years 5
    python -m app.cli fetch-news                       # news sources now (worker does it every 15 min)
    python -m app.cli run-evals [--llm]                 # classifier eval suite (--llm spends API credit)
    python -m app.cli kill --reason "..." [--flatten]       # engage the kill switch (re-arm only from the dashboard)
"""

from __future__ import annotations

import argparse
import getpass
import json
import sys
from datetime import date
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.audit import log as audit
from app.brokers.kite.gateway import KiteGateway
from app.core.config import get_settings
from app.core.mode import current_mode
from app.core.security import encrypt, hash_password, new_totp_secret, totp_provisioning_uri
from app.db.calendar_sync import sync_calendar
from app.db.models import AuditLog, User
from app.db.session import new_session


def create_user(username: str) -> int:
    key = get_settings().secret_key.get_secret_value()
    with new_session() as db:
        if db.scalar(select(func.count()).select_from(User)):
            print("A user already exists. NEXUS is single-user (spec §11).", file=sys.stderr)
            return 1
        pw = getpass.getpass("Password (min 12 chars): ")
        if pw != getpass.getpass("Repeat password: "):
            print("Passwords do not match.", file=sys.stderr)
            return 1
        secret = new_totp_secret()
        user = User(username=username, password_hash=hash_password(pw), totp_secret_enc=encrypt(key, secret, "totp"))
        db.add(user)
        db.flush()
        audit.append(db, actor="cli", action="user_created", entity="user", entity_id=str(user.id),
                     mode=current_mode(db).value, after={"username": username})
        db.commit()
    print("\nUser created. Add this account to your authenticator app (Google Authenticator, Aegis, 1Password…):")
    print(f"  Secret: {secret}")
    print(f"  URI:    {totp_provisioning_uri(secret, username)}")
    print("This secret is shown once. Store it somewhere safe.")
    return 0


def verify_audit(database: str | None = None) -> int:
    """Verify the audit hash chain; ``database`` checks another database on the same server (restore drill)."""
    if database:
        from sqlalchemy import create_engine
        from sqlalchemy.engine import make_url
        from sqlalchemy.orm import Session as SASession

        url = make_url(get_settings().database_url).set(database=database)
        with SASession(create_engine(url)) as other:
            rows = other.scalars(select(AuditLog).order_by(AuditLog.id)).all()
            broken = audit.verify_chain(rows)
    else:
        with new_session() as db:
            rows = db.scalars(select(AuditLog).order_by(AuditLog.id)).all()
            broken = audit.verify_chain(rows)
    if broken is None:
        print(f"Audit chain intact ({len(rows)} rows).")
        return 0
    print(f"AUDIT CHAIN BROKEN at row id {broken}.", file=sys.stderr)
    return 2


def calendar() -> int:
    with new_session() as db:
        n = sync_calendar(db, get_settings().calendar_dir)
        db.commit()
    print(f"Synced {n} calendar days.")
    return 0


def _gateway_or_exit(db: Session) -> KiteGateway:
    from app.brokers.kite.session import gateway_for

    gw = gateway_for(db, get_settings())
    if gw is None:
        print("No Kite session today. Configure keys in .env and log in from Settings first.", file=sys.stderr)
        raise SystemExit(1)
    return gw


def instruments() -> int:
    from app.market_data.instruments import sync_instruments

    with new_session() as db:
        res = sync_instruments(db, _gateway_or_exit(db), current_mode(db).value)
        db.commit()
    for r in res:
        print(f"{r.exchange}: received {r.received}, new {r.inserted}, changed {r.changed}, delisted {r.delisted}"
              + (f"  WARN {r.warnings}" if r.warnings else ""))
    return 0


def constituents(index: str, file: Path, source_url: str, as_of: date) -> int:
    from app.market_data.universe import import_constituents

    with new_session() as db:
        r = import_constituents(db, index, file, source_url, as_of, current_mode(db).value)
        db.commit()
    print(f"{index}: {r.rows} rows · +{r.added} -{r.removed} ={r.unchanged}")
    if r.unresolved:
        print(f"Unresolved symbols (sync instruments first?): {', '.join(r.unresolved[:30])}"
              + (" …" if len(r.unresolved) > 30 else ""))
    return 0


def backfill(index: str, interval: str, years: float) -> int:
    from app.market_data.jobs import run_backfill

    run_backfill(index, interval, years, "cli", extra_index_symbols=True)
    print("Backfill finished; see `docker compose logs worker` or Data Health for coverage.")
    return 0


def kill(reason: str, flatten: bool) -> int:
    from app.execution import killswitch

    with new_session() as db:
        n = killswitch.engage(db, "cli", "cli", reason, "flatten" if flatten else "cancel_orders")
        db.commit()
    print(f"Kill switch ENGAGED ({n} entry orders cancelled). Re-arm from the dashboard (TOTP required).")
    return 0


def import_file(kind: str, file: Path, published_at: str | None, symbol: str | None, status: str,
                list_name: str | None, note: str | None) -> int:
    from datetime import datetime

    from app.core.clock import IST
    from app.fundamentals import imports
    from app.fundamentals.jobs import snapshot_universe

    pub = None
    if published_at:
        pub = datetime.fromisoformat(published_at)
        pub = pub if pub.tzinfo else pub.replace(tzinfo=IST)
    with new_session() as db:
        try:
            r = imports.import_file(db, kind, file.name, file.read_bytes(), actor="cli", mode=current_mode(db).value,
                                    published_at=pub, symbol=symbol, status=status, list_name=list_name,
                                    source_note=note)
        except imports.ImportRejected as e:
            print(f"Rejected: {e}")
            return 1
        db.commit()
    shown = {k: v for k, v in r.items() if k not in ("tokens", "unmapped", "errors", "warnings")}
    print(shown)
    for key in ("errors", "warnings", "unmapped"):
        if r.get(key):
            print(f"{key} ({len(r[key])}): " + "; ".join(map(str, r[key][:15])))
    if not r.get("duplicate"):
        from app.core.clock import get_clock, to_ist

        print(f"Fundamental snapshots recomputed for {snapshot_universe(to_ist(get_clock().now()).date())} companies")
    return 0


def fetch_news() -> int:
    from app.news.jobs import classify_pending, fetch_all

    print("Fetched (new documents per source):", fetch_all())
    print("Classification:", classify_pending())
    return 0


def run_evals(use_llm: bool) -> int:

    from app.agents.evals import runner

    with new_session() as db:
        out = runner.run(db, use_llm=use_llm)
        db.commit()
    print(json.dumps({k: v for k, v in out.items() if k != "targets"}, indent=2, default=str))
    return 0


def graph_cmd(what: str) -> int:

    from app.events import jobs as ev

    out: object = ev.nightly() if what == "sync" else ev.weekly_studies() if what == "studies" else ev.refresh_impacts()
    print(json.dumps(out, indent=2, default=str))
    return 0


def research_cmd(kind: str) -> int:

    from app.research.run import run

    with new_session() as db:
        r = run(db, kind, triggered_by="cli")
        print(json.dumps({"run_id": r.id, "status": r.status, "summary": r.summary,
                          "steps": [(s["name"], s["status"], s.get("error")) for s in r.steps]}, indent=2,
                         default=str))
    return 0


def learning_cmd() -> int:

    from app.learning.jobs import run

    print(json.dumps(run(), indent=2, default=str))
    return 0


def health_cmd() -> int:
    """All component checks as JSON (used by scripts/chaos_drill.sh); exit 0 always, the JSON carries the states."""
    from redis import Redis

    from app.api.system import collect_health
    from app.core.calendar import TradingCalendar

    s = get_settings()
    with new_session() as db:
        rep = collect_health(db, Redis.from_url(s.redis_url), TradingCalendar.load_dir(s.calendar_dir), s)
        print(json.dumps({"overall": rep.overall, "mode": rep.mode.value,
                          "components": {c.name: c.status for c in rep.components}}))
    return 0


def main(argv: list[str] | None = None) -> int:
    from app.fundamentals.imports import KINDS as IMPORT_KINDS

    p = argparse.ArgumentParser(prog="nexus")
    sub = p.add_subparsers(dest="cmd", required=True)
    cu = sub.add_parser("create-user")
    cu.add_argument("--username", required=True)
    va = sub.add_parser("verify-audit")
    va.add_argument("--database", help="check another database on the same server (e.g. the restore-drill copy)")
    sub.add_parser("sync-calendar")
    sub.add_parser("health", help="all health checks as JSON")
    sub.add_parser("sync-instruments")
    ic = sub.add_parser("import-constituents")
    ic.add_argument("--index", required=True)
    ic.add_argument("--file", required=True, type=Path)
    ic.add_argument("--source-url", required=True)
    ic.add_argument("--as-of", required=True, type=date.fromisoformat)
    bf = sub.add_parser("backfill")
    bf.add_argument("--index", required=True)
    bf.add_argument("--interval", required=True,
                    choices=["minute", "3minute", "5minute", "10minute", "15minute", "30minute", "60minute", "day"])
    bf.add_argument("--years", type=float, default=5)
    im = sub.add_parser("import-file", help="import an official file you downloaded (decision D4)")
    im.add_argument("--kind", required=True, choices=sorted(IMPORT_KINDS))
    im.add_argument("--file", required=True, type=Path)
    im.add_argument("--published-at", help="when the file became public, ISO 8601 (IST if no offset); "
                                          "default: now, which is always safe")
    im.add_argument("--symbol", help="NSE symbol for an XBRL filing that does not name one")
    im.add_argument("--status", default="PROVISIONAL", choices=["PROVISIONAL", "FINAL"], help="FII/DII files")
    im.add_argument("--list-name", help="surveillance: ASM, GSM, ESM, T2T, SUSPENDED or FO_BAN")
    im.add_argument("--note", help="where the file came from (URL), stored with the import")
    sub.add_parser("fetch-news", help="fetch all enabled news sources now, then classify (if a key is set)")
    ev = sub.add_parser("run-evals", help="news classifier evaluation suite")
    ev.add_argument("--llm", action="store_true", help="also run the Claude parts (spends API credit, within the cap)")
    gr = sub.add_parser("graph", help="knowledge graph and event-impact jobs")
    gr.add_argument("what", choices=["sync", "studies", "impacts"],
                    help="sync = structure + sensitivities; studies = event studies; impacts = detect + assess events")
    rr = sub.add_parser("research-run", help="run the research pipeline now (scores, shortlist, agents, report)")
    rr.add_argument("--kind", default="manual", choices=["pre_market", "post_market", "weekly", "manual"])
    sub.add_parser("learning", help="evaluate outcomes, calibration, strategy health, drift and proposals now")
    kl = sub.add_parser("kill")
    kl.add_argument("--reason", required=True)
    kl.add_argument("--flatten", action="store_true", help="also exit all paper positions at the next bar")
    args = p.parse_args(argv)
    if args.cmd == "create-user":
        return create_user(args.username)
    if args.cmd == "verify-audit":
        return verify_audit(args.database)
    if args.cmd == "sync-instruments":
        return instruments()
    if args.cmd == "import-constituents":
        return constituents(args.index, args.file, args.source_url, args.as_of)
    if args.cmd == "import-file":
        return import_file(args.kind, args.file, args.published_at, args.symbol, args.status, args.list_name,
                           args.note)
    if args.cmd == "fetch-news":
        return fetch_news()
    if args.cmd == "run-evals":
        return run_evals(args.llm)
    if args.cmd == "graph":
        return graph_cmd(args.what)
    if args.cmd == "research-run":
        return research_cmd(args.kind)
    if args.cmd == "learning":
        return learning_cmd()
    if args.cmd == "health":
        return health_cmd()
    if args.cmd == "kill":
        return kill(args.reason, args.flatten)
    if args.cmd == "backfill":
        return backfill(args.index, args.interval, args.years)
    return calendar()


if __name__ == "__main__":
    raise SystemExit(main())
