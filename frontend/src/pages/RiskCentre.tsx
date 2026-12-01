import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, ApiError, fmtIst, type DecisionRecord } from "../api/client";
import { Card, NoData, PageTitle } from "../components/ui";

const BTN = "rounded px-2.5 py-1 text-xs font-semibold disabled:opacity-50";
const INPUT = "rounded border border-slate-700 bg-slate-950 px-2 py-1 text-xs";

const GROUPS: [string, string[]][] = [
  ["Per trade", ["risk_per_trade_pct", "max_allocation_pct", "min_reward_risk", "min_stop_atr", "max_spread_pct",
    "liquidity_pct_of_median_volume", "min_median_traded_value_cr", "min_circuit_headroom_pct", "max_signal_age_bars",
    "slippage_allowance_pct"]],
  ["Portfolio", ["max_open_positions", "max_sector_pct", "max_theme_pct", "correlation_threshold",
    "max_correlated_cluster_pct", "max_factor_exposure", "max_gross_exposure_pct", "max_open_risk_pct"]],
  ["Loss limits", ["max_daily_loss_pct", "max_weekly_loss_pct", "max_monthly_loss_pct", "max_drawdown_pct",
    "max_consecutive_losses"]],
  ["Events & execution", ["results_blackout_days", "macro_event_risk_multiplier", "expiry_day_intraday_multiplier",
    "max_orders_per_second", "max_orders_per_minute", "max_orders_per_day", "max_modifications_per_order",
    "decision_ttl_seconds"]],
  ["Live (ASSISTED) & AUTO", ["live_capital_cap_inr", "live_risk_per_trade_pct", "live_max_open_positions",
    "live_max_entries_per_day", "live_max_daily_loss_pct", "live_max_weekly_loss_pct", "live_max_drawdown_pct",
    "auto_max_entries_per_day", "auto_max_open_positions"]],
];

function ConfigCard() {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["riskcfg"], queryFn: api.riskConfig });
  const hist = useQuery({ queryKey: ["riskhist"], queryFn: api.riskHistory });
  const [edit, setEdit] = useState<Record<string, string> | null>(null);
  const [reason, setReason] = useState("");
  const [totp, setTotp] = useState("");
  const [msg, setMsg] = useState<string | null>(null);
  const save = useMutation({
    mutationFn: () => {
      const cfg: Record<string, unknown> = { ...q.data!.config };
      for (const [k, v] of Object.entries(edit ?? {})) if (v !== "") cfg[k] = Number(v);
      return api.changeRiskConfig(cfg, reason, totp);
    },
    onSuccess: (r) => {
      setMsg(`Saved as version ${r.version}.`);
      setEdit(null); setReason(""); setTotp("");
      qc.invalidateQueries({ queryKey: ["riskcfg"] }); qc.invalidateQueries({ queryKey: ["riskhist"] });
    },
    onError: (e) => setMsg(e instanceof ApiError ? e.message : "save failed"),
  });
  if (!q.data) return <Card title="Risk limits"><NoData>Loading…</NoData></Card>;
  const c = q.data.config, d = q.data.defaults;
  return (
    <Card
      title={`Risk limits · version ${q.data.version}`}
      right={!edit && <button className={`${BTN} bg-slate-700 hover:bg-slate-600`} onClick={() => setEdit({})}>Change limits</button>}
    >
      <div className="grid gap-4 md:grid-cols-2">
        {GROUPS.map(([g, keys]) => (
          <div key={g}>
            <h3 className="mb-1 text-xs font-semibold uppercase tracking-wide text-slate-500">{g}</h3>
            <table className="w-full text-xs">
              <tbody className="divide-y divide-slate-800">
                {keys.map((k) => (
                  <tr key={k}>
                    <td className="py-1 text-slate-400">{k.replaceAll("_", " ")}</td>
                    <td className="py-1 text-right">
                      {edit ? (
                        <input className={`${INPUT} w-24 text-right`} placeholder={String(c[k])} value={edit[k] ?? ""}
                          onChange={(e) => setEdit({ ...edit, [k]: e.target.value })} />
                      ) : (
                        <span className={c[k] !== d[k] ? "text-amber-300" : "text-slate-200"} title={c[k] !== d[k] ? `default ${d[k]}` : "default"}>
                          {String(c[k])}
                        </span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ))}
      </div>
      {edit && (
        <div className="mt-4 space-y-2 rounded border border-amber-500/30 bg-amber-500/5 p-3 text-xs">
          <p className="text-amber-200">Changing risk limits is recorded permanently in the audit log. Every change needs a reason and your authenticator code.</p>
          <input className={`${INPUT} w-full`} placeholder="Reason (at least 10 characters)" value={reason} onChange={(e) => setReason(e.target.value)} />
          <div className="flex gap-2">
            <input className={`${INPUT} w-32`} placeholder="6-digit code" inputMode="numeric" value={totp} onChange={(e) => setTotp(e.target.value)} />
            <button className={`${BTN} bg-amber-600 text-slate-950 hover:bg-amber-500`} disabled={save.isPending || reason.length < 10 || totp.length < 6}
              onClick={() => save.mutate()}>I understand, save new version</button>
            <button className={`${BTN} text-slate-400`} onClick={() => setEdit(null)}>Cancel</button>
          </div>
        </div>
      )}
      {msg && <p className="mt-2 text-xs text-slate-300">{msg}</p>}
      {hist.data && hist.data.length > 0 && (
        <div className="mt-4 text-xs">
          <h3 className="mb-1 font-semibold uppercase tracking-wide text-slate-500">History</h3>
          <ul className="space-y-0.5 text-slate-400">
            {hist.data.map((h) => <li key={h.version}>v{h.version} · {fmtIst(h.created_at)} · {h.created_by}: {h.reason}</li>)}
          </ul>
        </div>
      )}
    </Card>
  );
}

function DecisionView({ d }: { d: DecisionRecord }) {
  const s = d.sizing as Record<string, unknown> | null;
  return (
    <div className="space-y-2 text-xs">
      <p className={d.approved ? "text-emerald-300" : "text-rose-300"}>
        {d.approved ? `APPROVED · quantity ${d.approved_qty}` : "REJECTED"} · config v{d.risk_config_version} · {d.engine_version} · multiplier {d.multiplier}
      </p>
      {s && (
        <p className="text-slate-400">
          Risk budget ₹{String(s.risk_amount)} · per-share risk ₹{String(s.per_share_risk)} · uncapped {String(s.uncapped_qty)} · bound by <b className="text-slate-200">{String(s.binding)}</b>
        </p>
      )}
      <div className="max-h-80 overflow-auto">
        <table className="w-full text-left">
          <thead className="sticky top-0 bg-slate-900 uppercase text-slate-500">
            <tr>{["Rule", "", "Value", "Limit", "Note"].map((h) => <th key={h} className="py-1 pr-2 font-medium">{h}</th>)}</tr>
          </thead>
          <tbody className="divide-y divide-slate-800">
            {d.rules.map((r) => (
              <tr key={r.id} className={r.applicable ? "" : "text-slate-600"}>
                <td className="py-1 pr-2 font-mono">{r.id}</td>
                <td className="py-1 pr-2">
                  {!r.applicable ? "n/a" : r.passed ? <span className="text-emerald-300">✓ pass</span> : <span className="text-rose-300">✗ fail</span>}
                </td>
                <td className="py-1 pr-2">{r.value == null ? "—" : String(r.value)}</td>
                <td className="py-1 pr-2">{r.limit == null ? "—" : String(r.limit)}</td>
                <td className="py-1 pr-2 text-slate-400">{r.name}{r.note ? ` · ${r.note}` : ""}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="text-[10px] text-slate-600">decision {d.decision_id} · signature {d.signature.slice(0, 16)}… · expires {fmtIst(d.expires_at)}</p>
    </div>
  );
}

function Simulator() {
  const qc = useQueryClient();
  const strategies = useQuery({ queryKey: ["strategies"], queryFn: api.strategies });
  const [f, setF] = useState({ symbol: "", action: "BUY_TO_OPEN_LONG", entry: "", stop: "", target: "", strategy_id: "" });
  const [res, setRes] = useState<DecisionRecord | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const run = useMutation({
    mutationFn: () => api.riskCheck({
      symbol: f.symbol, action: f.action, strategy_id: f.strategy_id || null,
      entry: f.entry ? Number(f.entry) : null, stop: f.stop ? Number(f.stop) : null, target: f.target ? Number(f.target) : null,
    }),
    onSuccess: (r) => { setRes(r); setErr(null); qc.invalidateQueries({ queryKey: ["riskdecisions"] }); },
    onError: (e) => { setErr(e instanceof ApiError ? e.message : "failed"); setRes(null); },
  });
  return (
    <Card title="Decision simulator (paper portfolio)">
      <p className="mb-2 text-xs text-slate-500">
        Asks the Risk Engine what it would decide for an order, using stored data (ATR, liquidity, sector, betas, regime). Nothing is ordered. Each check is logged.
      </p>
      <div className="flex flex-wrap gap-2 text-xs">
        <input className={INPUT} placeholder="NSE symbol" value={f.symbol} onChange={(e) => setF({ ...f, symbol: e.target.value.toUpperCase() })} />
        <select className={INPUT} value={f.action} onChange={(e) => setF({ ...f, action: e.target.value })}>
          {["BUY_TO_OPEN_LONG", "ADD", "SELL_TO_CLOSE_LONG", "PARTIAL_EXIT", "TRAIL_STOP"].map((a) => <option key={a}>{a}</option>)}
        </select>
        <input className={`${INPUT} w-24`} placeholder="entry (last close)" value={f.entry} onChange={(e) => setF({ ...f, entry: e.target.value })} />
        <input className={`${INPUT} w-20`} placeholder="stop" value={f.stop} onChange={(e) => setF({ ...f, stop: e.target.value })} />
        <input className={`${INPUT} w-20`} placeholder="target" value={f.target} onChange={(e) => setF({ ...f, target: e.target.value })} />
        <select className={INPUT} value={f.strategy_id} onChange={(e) => setF({ ...f, strategy_id: e.target.value })}>
          <option value="">no strategy</option>
          {strategies.data?.map((s) => <option key={s.id} value={s.id}>{s.name} ({s.state})</option>)}
        </select>
        <button className={`${BTN} bg-sky-600 text-white hover:bg-sky-500`} disabled={!f.symbol || run.isPending} onClick={() => run.mutate()}>Check</button>
      </div>
      {err && <p className="mt-2 text-xs text-rose-300">{err}</p>}
      {res && <div className="mt-3"><DecisionView d={res} /></div>}
    </Card>
  );
}

function Holdings() {
  const q = useQuery({ queryKey: ["portfolio-analysis"], queryFn: api.portfolioAnalysis, retry: false });
  return (
    <Card title="Your Zerodha holdings vs limits (read-only)">
      {q.isError && <NoData>{q.error instanceof ApiError ? q.error.message : "Unavailable."}</NoData>}
      {q.data && (
        <div className="space-y-3 text-xs">
          <p className="text-slate-400">Equity ₹{q.data.equity.toLocaleString("en-IN")} · invested {q.data.gross_pct}% · concentration (HHI) {q.data.concentration_hhi}</p>
          {q.data.breaches.length > 0 ? (
            <ul className="list-disc space-y-0.5 pl-4 text-amber-300">{q.data.breaches.map((b) => <li key={b}>{b}</li>)}</ul>
          ) : <p className="text-emerald-300">Within all portfolio limits.</p>}
          <p className="text-slate-400">
            Factor exposure (limit ±{q.data.factor_limit}): {Object.entries(q.data.factor_exposure).map(([k, v]) => `${k} ${v == null ? "unknown" : v.toFixed(3)}`).join(" · ")}
          </p>
          {q.data.clusters.length > 0 && <p className="text-slate-400">Correlated groups: {q.data.clusters.map((c) => c.join(" + ")).join("; ")}</p>}
          <p className="text-[10px] text-slate-600">{q.data.note}</p>
        </div>
      )}
    </Card>
  );
}

function Recent() {
  const q = useQuery({ queryKey: ["riskdecisions"], queryFn: api.riskDecisions, refetchInterval: 30_000 });
  return (
    <Card title="Recent risk decisions">
      {q.data && q.data.length === 0 && <NoData>No decisions yet.</NoData>}
      {q.data && q.data.length > 0 && (
        <table className="w-full text-left text-xs">
          <thead className="uppercase text-slate-500">
            <tr>{["Time", "Symbol", "Action", "Mode", "Source", "Result", "Why"].map((h) => <th key={h} className="py-1 pr-2 font-medium">{h}</th>)}</tr>
          </thead>
          <tbody className="divide-y divide-slate-800">
            {q.data.map((d) => (
              <tr key={d.decision_id}>
                <td className="py-1 pr-2 text-slate-500">{fmtIst(d.created_at)}</td>
                <td className="py-1 pr-2">{d.symbol}</td>
                <td className="py-1 pr-2">{d.action}</td>
                <td className="py-1 pr-2">{d.mode}</td>
                <td className="py-1 pr-2 text-slate-400">{d.source}</td>
                <td className={`py-1 pr-2 ${d.approved ? "text-emerald-300" : "text-rose-300"}`}>{d.approved ? `approved ×${d.approved_qty}` : "rejected"}</td>
                <td className="py-1 pr-2 text-slate-400">{d.reasons.slice(0, 2).join("; ")}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </Card>
  );
}

export function RiskCentre() {
  return (
    <>
      <PageTitle sub="The Risk Engine is deterministic and has final authority over every order. AI components cannot change these limits.">
        Risk Centre
      </PageTitle>
      <div className="grid gap-4">
        <ConfigCard />
        <Simulator />
        <Holdings />
        <Recent />
      </div>
    </>
  );
}
