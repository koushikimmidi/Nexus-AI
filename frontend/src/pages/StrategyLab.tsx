import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, ApiError, inr, type Interval, type StrategyOut } from "../api/client";
import { Card, NoData, PageTitle } from "../components/ui";
import { ValueLine } from "../components/charts";

const BTN = "rounded px-2.5 py-1 text-xs font-semibold disabled:opacity-50";
const iv = (x: Interval | null | undefined, d = 2) =>
  !x || x.estimate == null ? "—" : `${x.estimate.toFixed(d)} [${x.lo?.toFixed(d)}, ${x.hi?.toFixed(d)}]`;

function Gates({ s }: { s: StrategyOut }) {
  const qc = useQueryClient();
  const g = useQuery({ queryKey: ["gates", s.id], queryFn: () => api.gates(s.id) });
  const [err, setErr] = useState<string | null>(null);
  const promote = useMutation({
    mutationFn: (state: string) => {
      // Real-money states need your authenticator code (the server checks the gates first).
      const live = state === "LIVE_ELIGIBLE" || state === "LIVE";
      const code = live ? window.prompt(`${state} enables real-money trading for ${s.id}. Enter your 6-digit code:`) ?? "" : undefined;
      return api.setStrategyState(s.id, state, code);
    },
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["gates", s.id] }); qc.invalidateQueries({ queryKey: ["strategies"] }); },
    onError: (e) => setErr(e instanceof ApiError ? e.message : "refused"),
  });
  if (!g.data) return null;
  return (
    <div className="mt-2 rounded border border-slate-800 bg-slate-950 p-2 text-xs">
      <div className="text-slate-400">
        Next state: <b className="text-slate-200">{g.data.next ?? "—"}</b>
        {g.data.unmet.length === 0 && g.data.next && (
          <button className={`${BTN} ml-2 bg-emerald-700 hover:bg-emerald-600`} onClick={() => promote.mutate(g.data!.next!)}>
            Move to {g.data.next}
          </button>
        )}
      </div>
      {g.data.unmet.length > 0 && (
        <ul className="mt-1 list-disc pl-4 text-amber-300">{g.data.unmet.map((u) => <li key={u}>{u}</li>)}</ul>
      )}
      {err && <p className="mt-1 text-rose-400">{err}</p>}
    </div>
  );
}

function RunForm({ strategies }: { strategies: StrategyOut[] }) {
  const qc = useQueryClient();
  const [sid, setSid] = useState(strategies[0]?.id ?? "");
  const [kind, setKind] = useState("is_oos");
  const [universe, setUniverse] = useState("NIFTY 500");
  const [start, setStart] = useState("2021-01-01");
  const [end, setEnd] = useState(new Date().toISOString().slice(0, 10));
  const [params, setParams] = useState<Record<string, string>>({});
  const [msg, setMsg] = useState<string | null>(null);
  const s = strategies.find((x) => x.id === sid);
  const run = useMutation({
    mutationFn: () => api.runBacktest({
      strategy_id: sid, kind, universe, start, end,
      params: Object.fromEntries(Object.entries(params).filter(([, v]) => v !== "").map(([k, v]) => [k, Number(v)])),
    }),
    onSuccess: (r) => { setMsg(`Queued ${r.id.slice(0, 8)}…`); qc.invalidateQueries({ queryKey: ["backtests"] }); },
    onError: (e) => setMsg(e instanceof ApiError ? e.message : "failed"),
  });
  const input = "rounded border border-slate-700 bg-slate-950 px-2 py-1 text-xs";
  return (
    <div className="space-y-3 text-xs">
      <div className="flex flex-wrap gap-2">
        <select className={input} value={sid} onChange={(e) => { setSid(e.target.value); setParams({}); }}>
          {strategies.map((x) => <option key={x.id} value={x.id}>{x.name} v{x.version}</option>)}
        </select>
        <select className={input} value={kind} onChange={(e) => setKind(e.target.value)}>
          <option value="is_oos">In-sample / out-of-sample (70/30)</option>
          <option value="single">Single run</option>
          <option value="walk_forward">Walk-forward (2y train / 6m test)</option>
        </select>
        <input className={input} value={universe} onChange={(e) => setUniverse(e.target.value)} title="Universe (imported index)" />
        <input className={input} type="date" value={start} onChange={(e) => setStart(e.target.value)} />
        <input className={input} type="date" value={end} onChange={(e) => setEnd(e.target.value)} />
        <button className={`${BTN} bg-sky-600 text-white hover:bg-sky-500`} disabled={run.isPending || !sid} onClick={() => run.mutate()}>
          Run backtest
        </button>
      </div>
      {s && (
        <div className="grid grid-cols-2 gap-2 md:grid-cols-4">
          {Object.entries(s.params).map(([k, p]) => (
            <label key={k} className="flex flex-col gap-0.5 text-slate-400" title={p.description}>
              <span>{k} <span className="text-slate-600">[{p.lo}–{p.hi}]</span></span>
              <input className={input} placeholder={String(p.default)} value={params[k] ?? ""}
                onChange={(e) => setParams({ ...params, [k]: e.target.value })} />
            </label>
          ))}
        </div>
      )}
      {msg && <p className="text-slate-300">{msg}</p>}
      <p className="text-slate-500">Costs: verified Zerodha delivery charges. Fills: next open with slippage. Data: stored Kite daily candles.</p>
    </div>
  );
}

function Detail({ id }: { id: string }) {
  const q = useQuery({ queryKey: ["backtest", id], queryFn: () => api.backtest(id),
    refetchInterval: (query) => (query.state.data?.status === "done" || query.state.data?.status === "failed" ? false : 5000) });
  const [child, setChild] = useState<string | null>(null);
  const d = q.data;
  if (!d) return <NoData>Loading…</NoData>;
  if (d.status === "failed") return <p className="text-xs text-rose-300">Failed: {d.error}</p>;
  if (d.status !== "done") return <NoData>{d.status}…</NoData>;
  const m = (d.metrics ?? {}) as Record<string, unknown>;
  const shown = child ? <Detail id={child} /> : null;
  return (
    <div className="space-y-3 text-xs">
      {d.children.length > 0 && (
        <div className="flex flex-wrap gap-2">
          {d.children.map((c) => (
            <button key={c.id} className={`${BTN} ${child === c.id ? "bg-sky-700" : "bg-slate-700"} hover:bg-slate-600`} onClick={() => setChild(c.id)}>
              {c.kind.toUpperCase()} {c.start}→{c.end} · {c.trades ?? 0} trades · E[R] {iv(c.expectancy_r)}
            </button>
          ))}
        </div>
      )}
      {d.children.length > 0 ? shown : (
        <>
          {d.bias_flags && d.bias_flags.length > 0 && (
            <p className="rounded border border-amber-500/30 bg-amber-500/10 p-2 text-amber-200">Bias flags: {d.bias_flags.join(", ")}</p>
          )}
          <dl className="grid grid-cols-2 gap-x-4 gap-y-1 md:grid-cols-4">
            <dt className="text-slate-500">Trades</dt><dd>{String(m.trades)} {m.sample_status === "INSUFFICIENT_SAMPLE" && <span className="text-amber-300">(insufficient sample)</span>}</dd>
            <dt className="text-slate-500">Expectancy (R, 95% CI)</dt><dd>{iv(m.expectancy_r as Interval)}</dd>
            <dt className="text-slate-500">Win rate (95% CI)</dt><dd>{iv(m.win_rate as Interval, 3)}</dd>
            <dt className="text-slate-500">p (E[R] ≤ 0)</dt><dd>{String(m.p_value_expectancy ?? "—")}</dd>
            <dt className="text-slate-500">Net P&L</dt><dd>{inr(Number(m.net_pnl ?? 0))}</dd>
            <dt className="text-slate-500">Charges</dt><dd>{inr(Number(m.total_charges ?? 0))}</dd>
            <dt className="text-slate-500">Max drawdown</dt><dd>{String(m.max_drawdown_pct)}%</dd>
            <dt className="text-slate-500">Sharpe / Sortino</dt><dd>{String(m.sharpe ?? "—")} / {String(m.sortino ?? "—")}</dd>
            <dt className="text-slate-500">Profit factor</dt><dd>{String(m.profit_factor ?? "—")}</dd>
            <dt className="text-slate-500">PSR vs 0</dt><dd>{String(m.psr_vs_zero ?? "—")}</dd>
            <dt className="text-slate-500">Max losing streak</dt><dd>{String(m.max_consecutive_losses ?? "—")}</dd>
            <dt className="text-slate-500">CAGR</dt><dd>{String(m.cagr_pct ?? "—")}%</dd>
          </dl>
          {d.equity && d.equity.length > 1 && (
            <ValueLine label="Equity" fmt={(v) => inr(v).replace(/\.\d+$/, "")} points={d.equity.map(([date, value]) => ({ date, value }))} />
          )}
          {d.trade_list.length > 0 && (
            <div className="max-h-72 overflow-auto">
              <table className="w-full text-left">
                <thead className="sticky top-0 bg-slate-900 uppercase text-slate-500">
                  <tr>{["Symbol", "Entry", "Exit", "Qty", "Exit reason", "R", "Net ₹", "Charges ₹", "Bars"].map((h) => <th key={h} className="py-1 pr-2 font-medium">{h}</th>)}</tr>
                </thead>
                <tbody className="divide-y divide-slate-800">
                  {d.trade_list.map((t, i) => (
                    <tr key={i}>
                      <td className="py-1 pr-2">{t.symbol}</td>
                      <td className="py-1 pr-2">{t.entry_date} @ {t.entry_price.toFixed(2)}</td>
                      <td className="py-1 pr-2">{t.exit_date} @ {t.exit_price.toFixed(2)}</td>
                      <td className="py-1 pr-2">{t.qty}</td>
                      <td className="py-1 pr-2 text-slate-400">{t.exit_reason}</td>
                      <td className={`py-1 pr-2 ${t.r_multiple >= 0 ? "text-emerald-300" : "text-rose-300"}`}>{t.r_multiple.toFixed(2)}</td>
                      <td className="py-1 pr-2">{t.net_pnl.toFixed(0)}</td>
                      <td className="py-1 pr-2 text-slate-400">{t.charges.toFixed(0)}</td>
                      <td className="py-1 pr-2">{t.bars_held}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          <p className="text-[10px] text-slate-600">data {d.data_hash?.slice(0, 12)} · result {d.result_hash?.slice(0, 12)} · {d.engine_version} · commit {d.code_commit} · seed {d.seed}</p>
        </>
      )}
    </div>
  );
}

export function StrategyLab() {
  const st = useQuery({ queryKey: ["strategies"], queryFn: api.strategies });
  const bts = useQuery({ queryKey: ["backtests"], queryFn: api.backtests, refetchInterval: 10_000 });
  const [open, setOpen] = useState<string | null>(null);
  const [sel, setSel] = useState<string | null>(null);
  return (
    <>
      <PageTitle sub="Strategies are hypotheses. A historical result is an estimate with a confidence interval, not a prediction. States change only through evidence gates and your action.">
        Strategy Laboratory
      </PageTitle>
      <div className="grid gap-4">
        <Card title="Strategies">
          {st.data?.map((s) => (
            <div key={s.id} className="border-b border-slate-800 py-2 last:border-0">
              <div className="flex items-center justify-between">
                <button className="text-left" onClick={() => setOpen(open === s.id ? null : s.id)}>
                  <span className="font-semibold text-slate-200">{s.name}</span>{" "}
                  <span className="text-xs text-slate-500">v{s.version}</span>
                </button>
                <span className="rounded bg-slate-800 px-2 py-0.5 text-xs text-slate-300">{s.state}</span>
              </div>
              <p className="text-xs text-slate-400">{s.hypothesis}</p>
              {open === s.id && (
                <div className="mt-2 space-y-1 text-xs text-slate-400">
                  <p><b className="text-slate-300">Entry:</b> {s.entry_rules}</p>
                  <p><b className="text-slate-300">Exit:</b> {s.exit_rules}</p>
                  <p><b className="text-slate-300">Stop:</b> {s.stop_rule} <b className="text-slate-300">Target:</b> {s.target_rule}</p>
                  <p><b className="text-slate-300">Trailing:</b> {s.trailing_rule}</p>
                  <Gates s={s} />
                </div>
              )}
            </div>
          ))}
        </Card>
        <Card title="Run a backtest">{st.data && st.data.length > 0 ? <RunForm strategies={st.data} /> : <NoData>Loading…</NoData>}</Card>
        <Card title="Backtests">
          {bts.data && bts.data.length === 0 && <NoData>No backtests yet. Needs daily history (Kite backfill) and an imported universe.</NoData>}
          {bts.data && bts.data.length > 0 && (
            <table className="w-full text-left text-xs">
              <thead className="uppercase text-slate-500">
                <tr>{["Strategy", "Kind", "Period", "Universe", "Status", "Trades", "E[R] (95% CI)"].map((h) => <th key={h} className="py-1 pr-2 font-medium">{h}</th>)}</tr>
              </thead>
              <tbody className="divide-y divide-slate-800">
                {bts.data.map((b) => (
                  <tr key={b.id} className={`cursor-pointer hover:bg-slate-900 ${sel === b.id ? "bg-slate-900" : ""}`} onClick={() => setSel(b.id)}>
                    <td className="py-1 pr-2">{b.strategy_id} v{b.strategy_version}</td>
                    <td className="py-1 pr-2">{b.kind}</td>
                    <td className="py-1 pr-2">{b.start} → {b.end}</td>
                    <td className="py-1 pr-2">{b.universe}</td>
                    <td className={`py-1 pr-2 ${b.status === "failed" ? "text-rose-300" : ""}`}>{b.status}</td>
                    <td className="py-1 pr-2">{b.trades ?? "—"}</td>
                    <td className="py-1 pr-2">{iv(b.expectancy_r)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </Card>
        {sel && <Card title="Result"><Detail key={sel} id={sel} /></Card>}
      </div>
    </>
  );
}
