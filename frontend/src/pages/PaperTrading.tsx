import { useQuery } from "@tanstack/react-query";
import { api, fmtIst, inr } from "../api/client";
import { Card, NoData, PageTitle } from "../components/ui";
import { ValueLine } from "../components/charts";
import { KillSwitchCard } from "../components/KillSwitch";

const tone = (v: number) => (v >= 0 ? "text-emerald-300" : "text-rose-300");
const ci = (x: (number | null)[], d = 2) => (x[0] == null ? "—" : `${x[0]!.toFixed(d)} [${x[1]?.toFixed(d)}, ${x[2]?.toFixed(d)}]`);

export function PaperTrading() {
  const acct = useQuery({ queryKey: ["paper"], queryFn: api.paperAccount, refetchInterval: 15_000 });
  const eq = useQuery({ queryKey: ["paper-equity"], queryFn: api.paperEquity, refetchInterval: 300_000 });
  const sig = useQuery({ queryKey: ["paper-signals"], queryFn: api.paperSignals, refetchInterval: 60_000 });
  const jr = useQuery({ queryKey: ["paper-journal"], queryFn: api.paperJournal, refetchInterval: 60_000 });
  const al = useQuery({ queryKey: ["alerts"], queryFn: api.alerts, refetchInterval: 30_000 });
  const a = acct.data;
  return (
    <>
      <PageTitle sub="Simulated orders on real market bars, through the same Risk Engine → Execution path live trading will use. No real money.">
        Paper Trading
      </PageTitle>
      <div className="grid gap-4 lg:grid-cols-3">
        <div className="lg:col-span-2">
          <Card title="Paper account">
            {!a ? <NoData>Loading…</NoData> : (
              <dl className="grid grid-cols-2 gap-x-4 gap-y-1.5 text-sm md:grid-cols-4">
                <dt className="text-slate-500">Equity</dt><dd>{inr(a.equity)}</dd>
                <dt className="text-slate-500">Since start</dt><dd className={tone(a.equity - a.starting_capital)}>{inr(a.equity - a.starting_capital)}</dd>
                <dt className="text-slate-500">Today</dt><dd className={tone(a.day_pnl)}>{inr(a.day_pnl)}</dd>
                <dt className="text-slate-500">This week / month</dt><dd><span className={tone(a.week_pnl)}>{inr(a.week_pnl)}</span> / <span className={tone(a.month_pnl)}>{inr(a.month_pnl)}</span></dd>
                <dt className="text-slate-500">Cash (settled)</dt><dd>{inr(a.cash)}</dd>
                <dt className="text-slate-500">Unsettled (T+1)</dt><dd>{inr(a.unsettled_cash)}</dd>
                <dt className="text-slate-500">Drawdown</dt><dd>{a.drawdown_pct}%</dd>
                <dt className="text-slate-500">Last processed</dt><dd className="text-xs">{a.last_processed_at ? fmtIst(a.last_processed_at) : "never"}</dd>
              </dl>
            )}
            {eq.data && eq.data.length > 1 && (
              <div className="mt-3"><ValueLine label="Paper equity" fmt={(v) => inr(v).replace(/\.\d+$/, "")} points={eq.data.map((e) => ({ date: e.date, value: e.equity }))} /></div>
            )}
          </Card>
        </div>
        <KillSwitchCard />
      </div>
      <div className="mt-4 grid gap-4">
        <Card title="Open positions">
          {a && a.positions.length === 0 && <NoData>No open paper positions.</NoData>}
          {a && a.positions.length > 0 && (
            <table className="w-full text-left text-xs">
              <thead className="uppercase text-slate-500">
                <tr>{["Symbol", "Qty", "Avg", "Last", "Stop", "Target", "Unrealised", "Days", "Strategy", "Pending"].map((h) => <th key={h} className="py-1 pr-2 font-medium">{h}</th>)}</tr>
              </thead>
              <tbody className="divide-y divide-slate-800">
                {a.positions.map((p) => (
                  <tr key={p.symbol}>
                    <td className="py-1 pr-2 font-semibold text-slate-200">{p.symbol}</td>
                    <td className="py-1 pr-2">{p.qty}</td>
                    <td className="py-1 pr-2">{p.avg_price.toFixed(2)}</td>
                    <td className="py-1 pr-2">{p.last_price?.toFixed(2) ?? "—"}</td>
                    <td className="py-1 pr-2">{p.stop?.toFixed(2) ?? "—"}</td>
                    <td className="py-1 pr-2">{p.target?.toFixed(2) ?? "trailing"}</td>
                    <td className={`py-1 pr-2 ${tone(p.unrealized)}`}>{inr(p.unrealized)}</td>
                    <td className="py-1 pr-2">{p.bars_held}</td>
                    <td className="py-1 pr-2 text-slate-400">{p.strategy_id ?? "—"}</td>
                    <td className="py-1 pr-2 text-amber-300">{p.pending_exit ?? ""}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </Card>
        <Card title="Signals (from validated strategies only)">
          {sig.data && sig.data.length === 0 && (
            <NoData>No signals yet. Signals are generated only by strategies in OOS_VALIDATED state or later; none are validated yet, so "no trade" is the correct output.</NoData>
          )}
          {sig.data && sig.data.length > 0 && (
            <table className="w-full text-left text-xs">
              <thead className="uppercase text-slate-500"><tr>{["Date", "Symbol", "Strategy", "Limit", "Stop", "Status"].map((h) => <th key={h} className="py-1 pr-2 font-medium">{h}</th>)}</tr></thead>
              <tbody className="divide-y divide-slate-800">
                {sig.data.map((s) => (
                  <tr key={s.signal_id}>
                    <td className="py-1 pr-2">{s.signal_date}</td>
                    <td className="py-1 pr-2">{s.symbol}</td>
                    <td className="py-1 pr-2 text-slate-400">{s.strategy_id}</td>
                    <td className="py-1 pr-2">{String(s.plan.limit)}</td>
                    <td className="py-1 pr-2">{Number(s.plan.stop).toFixed(2)}</td>
                    <td className={`py-1 pr-2 ${s.status === "ordered" ? "text-emerald-300" : s.status === "risk_rejected" ? "text-rose-300" : ""}`}>{s.status}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </Card>
        <Card title="Trade journal">
          {jr.data?.summary && (
            <p className="mb-2 text-xs text-slate-400">
              {jr.data.summary.trades} trades · win rate {ci(jr.data.summary.win_rate, 3)} · expectancy (R) {ci(jr.data.summary.expectancy_r)} · net {inr(jr.data.summary.net_pnl)}
              {jr.data.summary.sample_status === "INSUFFICIENT_SAMPLE" && <span className="text-amber-300"> · insufficient sample (live gate needs ≥ 50 paper trades)</span>}
            </p>
          )}
          {jr.data && jr.data.entries.length === 0 && <NoData>No closed paper trades yet.</NoData>}
          {jr.data && jr.data.entries.length > 0 && (
            <table className="w-full text-left text-xs">
              <thead className="uppercase text-slate-500"><tr>{["Closed", "Symbol", "Qty", "Entry → exit", "Reason", "R", "Net", "Charges", "Days"].map((h) => <th key={h} className="py-1 pr-2 font-medium">{h}</th>)}</tr></thead>
              <tbody className="divide-y divide-slate-800">
                {jr.data.entries.map((j, i) => (
                  <tr key={i}>
                    <td className="py-1 pr-2 text-slate-500">{fmtIst(j.closed_at)}</td>
                    <td className="py-1 pr-2">{j.symbol}</td>
                    <td className="py-1 pr-2">{j.qty}</td>
                    <td className="py-1 pr-2">{j.entry_price} → {j.exit_price}</td>
                    <td className="py-1 pr-2 text-slate-400">{j.exit_reason}</td>
                    <td className={`py-1 pr-2 ${tone(j.r_multiple ?? 0)}`}>{j.r_multiple?.toFixed(2) ?? "—"}</td>
                    <td className={`py-1 pr-2 ${tone(j.net_pnl)}`}>{inr(j.net_pnl)}</td>
                    <td className="py-1 pr-2 text-slate-400">{j.charges.toFixed(2)}</td>
                    <td className="py-1 pr-2">{j.bars_held}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </Card>
        <Card title="Recent alerts">
          {al.data && al.data.length === 0 && <NoData>No alerts yet.</NoData>}
          {al.data && al.data.length > 0 && (
            <ul className="max-h-64 space-y-1 overflow-auto text-xs">
              {al.data.map((x) => (
                <li key={x.id} className="border-b border-slate-800 pb-1">
                  <span className="text-slate-500">{fmtIst(x.created_at)} · {x.kind} · {x.status}</span>
                  <pre className="whitespace-pre-wrap font-sans text-slate-300">{x.text}</pre>
                </li>
              ))}
            </ul>
          )}
        </Card>
      </div>
    </>
  );
}
