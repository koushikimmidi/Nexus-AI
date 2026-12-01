import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { api, fmtTimeIst, inr } from "../api/client";
import { Card, NoData, PageTitle, StatusBadge } from "../components/ui";
import { PortfolioCard } from "../components/PortfolioCard";
import { TREND_COLORS, TREND_LABEL } from "../components/charts";
import { UpcomingEventsCard } from "../components/Fundamentals";
import { KillSwitchCard } from "../components/KillSwitch";

function PaperPnlCard() {
  const q = useQuery({ queryKey: ["paper"], queryFn: api.paperAccount, refetchInterval: 30_000 });
  const a = q.data;
  const t = (v: number) => (v >= 0 ? "text-emerald-300" : "text-rose-300");
  return (
    <Card title="Paper P&L (day / week / month)">
      {!a ? <NoData>Loading…</NoData> : (
        <dl className="grid grid-cols-2 gap-y-1.5">
          <dt className="text-slate-500">Equity</dt><dd>{inr(a.equity)}</dd>
          <dt className="text-slate-500">Today</dt><dd className={t(a.day_pnl)}>{inr(a.day_pnl)}</dd>
          <dt className="text-slate-500">Week</dt><dd className={t(a.week_pnl)}>{inr(a.week_pnl)}</dd>
          <dt className="text-slate-500">Month</dt><dd className={t(a.month_pnl)}>{inr(a.month_pnl)}</dd>
          <dt className="text-slate-500">Open positions</dt><dd>{a.positions.length}</dd>
        </dl>
      )}
      <Link to="/paper" className="mt-3 inline-block text-xs text-sky-400 hover:underline">Open Paper Trading →</Link>
    </Card>
  );
}

function RegimeCard() {
  const q = useQuery({ queryKey: ["regime-latest"], queryFn: () => api.regime(5), refetchInterval: 300_000 });
  const r = q.data?.latest;
  return (
    <Card title="Market regime">
      {!r ? (
        <NoData>No regime yet (needs NIFTY 50 history).</NoData>
      ) : (
        <dl className="grid grid-cols-2 gap-y-1.5">
          <dt className="text-slate-500">Trend</dt>
          <dd className="flex items-center gap-2">
            <span className="inline-block h-2.5 w-2.5 rounded-sm" style={{ background: TREND_COLORS[r.trend] }} />
            {TREND_LABEL[r.trend]}
          </dd>
          <dt className="text-slate-500">Volatility</dt><dd>{r.volatility}</dd>
          <dt className="text-slate-500">Breadth</dt><dd>{r.breadth}</dd>
          <dt className="text-slate-500">Global</dt><dd>{r.overlay.replace("_", " ")}</dd>
          <dt className="text-slate-500">Session</dt><dd>{r.date}</dd>
        </dl>
      )}
      <Link to="/market" className="mt-3 inline-block text-xs text-sky-400 hover:underline">Open Market Intelligence →</Link>
    </Card>
  );
}

export function CommandCentre() {
  const health = useQuery({ queryKey: ["health"], queryFn: api.health, refetchInterval: 30_000 });
  const cal = useQuery({ queryKey: ["calendar"], queryFn: api.calendarToday, refetchInterval: 60_000 });

  return (
    <>
      <PageTitle sub="Zerodha data is read-only. Trading happens only in the paper account (PAPER mode).">
        Command Centre
      </PageTitle>
      <div className="grid gap-4 lg:grid-cols-3">
        <Card title="System health" right={health.data && <StatusBadge status={health.data.overall} />}>
          {health.isLoading && <NoData>Checking…</NoData>}
          {health.isError && <NoData>Health endpoint unreachable.</NoData>}
          {health.data && (
            <ul className="space-y-1.5">
              {health.data.components
                .filter((c) => c.status !== "not_configured")
                .map((c) => (
                  <li key={c.name} className="flex items-center justify-between">
                    <span className="text-slate-400">{c.name}</span>
                    <StatusBadge status={c.status} />
                  </li>
                ))}
            </ul>
          )}
          <Link to="/health" className="mt-3 inline-block text-xs text-sky-400 hover:underline">
            Open Data Health →
          </Link>
        </Card>

        <Card title="Market session (NSE)">
          {cal.data?.status === "unavailable" && (
            <div className="space-y-2">
              <StatusBadge status="down" />
              <p className="text-slate-400">{cal.data.detail}</p>
              <p className="text-xs text-slate-500">See config/calendar/README.md.</p>
            </div>
          )}
          {cal.data?.status === "ok" && (
            <dl className="grid grid-cols-2 gap-y-1.5">
              <dt className="text-slate-500">Today (IST)</dt>
              <dd>{cal.data.date_ist}</dd>
              <dt className="text-slate-500">Trading day</dt>
              <dd>{cal.data.is_trading_day ? "Yes" : `No${cal.data.holiday ? ` · ${cal.data.holiday}` : ""}`}</dd>
              {cal.data.session && (
                <>
                  <dt className="text-slate-500">Session</dt>
                  <dd>
                    {fmtTimeIst(cal.data.session.open_ist)}–{fmtTimeIst(cal.data.session.close_ist)} IST ({cal.data.session.type})
                  </dd>
                </>
              )}
              <dt className="text-slate-500">Market now</dt>
              <dd>{cal.data.market_open_now ? "Open" : "Closed"}</dd>
              <dt className="text-slate-500">Next trading day</dt>
              <dd>{cal.data.next_trading_day ?? "—"}</dd>
            </dl>
          )}
        </Card>

        <PortfolioCard />
        <PaperPnlCard />
        <RegimeCard />
        <KillSwitchCard />
        <UpcomingEventsCard />
      </div>
    </>
  );
}
