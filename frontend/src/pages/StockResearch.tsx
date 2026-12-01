import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { useNavigate, useParams } from "react-router-dom";
import { api, ApiError, fmtIst } from "../api/client";
import { Card, NoData, PageTitle } from "../components/ui";
import { PriceChart } from "../components/PriceChart";
import { FundamentalsSection } from "../components/Fundamentals";
import { NewsForSymbol } from "../components/News";
import { ImpactsForSymbol } from "../components/Impacts";
import { StockResearchAI } from "../components/Research";

const fmt = (v: unknown, d = 2) => (typeof v === "number" ? v.toFixed(d) : v == null ? "—" : String(v));
const ci = (x: number[] | null, d = 2) => (!x ? "—" : `${x[0].toFixed(d)} [${x[1].toFixed(d)}, ${x[2].toFixed(d)}]`);

function Setups({ symbol }: { symbol: string }) {
  const q = useQuery({ queryKey: ["setups", symbol], queryFn: () => api.setups(symbol) });
  return (
    <Card title="Historical setup statistics (this stock only)">
      {q.isLoading && <NoData>Running single-stock backtests…</NoData>}
      {q.data && q.data.results.length === 0 && <NoData>{q.data.note}</NoData>}
      {q.data && q.data.results.length > 0 && (
        <>
          <table className="w-full text-left text-xs">
            <thead className="uppercase text-slate-500"><tr>{["Strategy", "Trades", "Win rate (95% CI)", "Expectancy R (95% CI)", "Sample"].map((h) => <th key={h} className="py-1 pr-2 font-medium">{h}</th>)}</tr></thead>
            <tbody className="divide-y divide-slate-800">
              {q.data.results.map((r) => (
                <tr key={r.strategy_id}>
                  <td className="py-1 pr-2">{r.name} v{r.version}</td>
                  <td className="py-1 pr-2">{r.trades}</td>
                  <td className="py-1 pr-2">{ci(r.win_rate, 3)}</td>
                  <td className="py-1 pr-2">{ci(r.expectancy_r)}</td>
                  <td className={`py-1 pr-2 ${r.sample_status === "OK" ? "" : "text-amber-300"}`}>{r.sample_status === "OK" ? "OK" : "insufficient"}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="mt-2 text-xs text-slate-500">{q.data.note} Period {q.data.results[0]?.period.join(" → ")}.</p>
        </>
      )}
    </Card>
  );
}

export function StockResearch() {
  const { symbol } = useParams();
  const nav = useNavigate();
  const [input, setInput] = useState(symbol ?? "");
  const q = useQuery({ queryKey: ["research", symbol], queryFn: () => api.research(symbol!), enabled: !!symbol, retry: false });
  const r = q.data;
  const v = (r?.technical?.values ?? {}) as Record<string, unknown>;
  const struct = (v.structure ?? {}) as Record<string, string | null>;
  return (
    <>
      <PageTitle sub="Everything NEXUS knows about one stock, with sources and dates. Sections that need later phases say so.">
        Stock Research{r ? ` · ${r.symbol}` : ""}
      </PageTitle>
      <form className="mb-4 flex gap-2" onSubmit={(e) => { e.preventDefault(); if (input) nav(`/research/${input.toUpperCase()}`); }}>
        <input className="rounded border border-slate-700 bg-slate-950 px-2 py-1 text-sm" placeholder="NSE symbol, e.g. INFY" value={input} onChange={(e) => setInput(e.target.value)} />
        <button className="rounded bg-sky-600 px-3 py-1 text-sm font-semibold text-white hover:bg-sky-500">Open</button>
      </form>
      {!symbol && <NoData>Enter a symbol, or open one from the Stock Finder.</NoData>}
      {q.isError && <NoData>{q.error instanceof ApiError ? q.error.message : "Not found."}</NoData>}
      {r && (
        <div className="grid gap-4">
          <Card title={`${r.symbol}${r.name && r.name !== r.symbol ? ` · ${r.name}` : ""}`} right={<span className="text-xs text-slate-500">data through {r.data_through ?? "—"}</span>}>
            <p className="mb-2 text-xs text-slate-400">
              {r.industry ?? "industry unknown"} · {r.indexes.join(", ") || "not in an imported index"} · lot {r.lot_size} · tick {r.tick_size}
              {r.delisted_at && <span className="text-rose-300"> · delisted {r.delisted_at}</span>}
            </p>
            {r.chart.candles.length > 0 ? <PriceChart data={r.chart} /> : <NoData>No daily candles stored for this stock yet.</NoData>}
          </Card>
          <div className="grid gap-4 lg:grid-cols-2">
            <Card title={`Technical summary${r.technical ? ` · ${r.technical.date}` : ""}`}>
              {!r.technical ? <NoData>No technical snapshot yet.</NoData> : (
                <div className="space-y-2 text-xs">
                  <dl className="grid grid-cols-2 gap-x-4 gap-y-1">
                    <dt className="text-slate-500">C1 (technical, v0)</dt><dd>{fmt(r.technical.c1, 1)}</dd>
                    <dt className="text-slate-500">RS rank vs universe</dt><dd>{fmt(r.technical.rs_rank, 0)}</dd>
                    <dt className="text-slate-500">RSI 14 · ADX 14</dt><dd>{fmt(v.rsi14, 1)} · {fmt(v.adx14, 1)}</dd>
                    <dt className="text-slate-500">ATR % · RVol</dt><dd>{fmt(v.atr_pct)} · {fmt(v.rvol20)}</dd>
                    <dt className="text-slate-500">Supertrend · weekly</dt><dd>{v.supertrend_dir === 1 ? "up" : v.supertrend_dir === -1 ? "down" : "—"} · {fmt(v.weekly_trend)}</dd>
                    <dt className="text-slate-500">Structure</dt><dd>{struct.highs ?? "—"}/{struct.lows ?? "—"} ({struct.trend ?? "—"})</dd>
                    <dt className="text-slate-500">From 52-week high</dt><dd>{fmt(v.dist_from_52w_high_pct)}%</dd>
                    <dt className="text-slate-500">RS vs NIFTY (63d)</dt><dd>{fmt(v.rs63_vs_nifty_pct)} pts</dd>
                    <dt className="text-slate-500">Candles</dt><dd>{(v.candles as string[] | undefined)?.join(", ") || "—"}</dd>
                    <dt className="text-slate-500">RSI divergence</dt><dd>{fmt(v.rsi_divergence)}</dd>
                  </dl>
                  <p className="text-slate-400">Setups: <b className="text-slate-200">{r.technical.setups.join(", ") || "none"}</b> · Flags: {r.technical.flags.join(", ") || "none"}</p>
                  {r.technical.c1_components && <p className="text-slate-500">C1 parts: {Object.entries(r.technical.c1_components).map(([k, x]) => `${k} ${x}`).join(" · ")}</p>}
                </div>
              )}
            </Card>
            <Card title="Context & risk inputs">
              <div className="space-y-2 text-xs">
                <p className="text-slate-400">Market regime: {r.regime ? `${r.regime.trend.replace("_", " ")}, ${r.regime.volatility} volatility (${r.regime.date})` : "unknown"}</p>
                <p className="text-slate-400">Factor betas: {Object.keys(r.betas).length ? Object.entries(r.betas).map(([k, b]) => `${k} ${b.toFixed(2)}`).join(" · ") : "not computed yet"}</p>
                <p className="text-slate-400">Paper position: {r.paper_position ? `${r.paper_position.qty} @ ${r.paper_position.avg_price.toFixed(2)}, stop ${fmt(r.paper_position.stop)}` : "none"}</p>
                {r.dq_incidents.length > 0 ? (
                  <ul className="list-disc pl-4 text-amber-300">{r.dq_incidents.map((d, i) => <li key={i}>{d.severity}: {d.check} ({d.subject})</li>)}</ul>
                ) : <p className="text-emerald-300">No open data-quality incidents.</p>}
                {r.corporate_actions.length > 0 && <p className="text-slate-400">Corporate actions: {r.corporate_actions.map((c) => `${c.ex_date} ${c.label} (${c.status})`).join("; ")}</p>}
              </div>
            </Card>
          </div>
          <FundamentalsSection symbol={r.symbol} />
          <StockResearchAI symbol={r.symbol} />
          <ImpactsForSymbol symbol={r.symbol} />
          <NewsForSymbol symbol={r.symbol} />
          <Setups symbol={r.symbol} />
          <div className="grid gap-4 lg:grid-cols-2">
            <Card title="Signals & paper trades for this stock">
              {r.signals.length === 0 && r.journal.length === 0 ? <NoData>None yet.</NoData> : (
                <ul className="space-y-0.5 text-xs text-slate-400">
                  {r.signals.map((s, i) => <li key={`s${i}`}>{s.date} · {s.strategy_id} · {s.status}</li>)}
                  {r.journal.map((j, i) => <li key={`j${i}`}>{fmtIst(j.closed_at)} · closed ({j.exit_reason}) · R {fmt(j.r_multiple)}</li>)}
                </ul>
              )}
            </Card>
            <Card title="Coming in later phases">
              <ul className="space-y-0.5 text-xs text-slate-500">
                {Object.entries(r.unavailable).map(([k, p]) => <li key={k}>{k.replaceAll("_", " ")}: {p}</li>)}
              </ul>
            </Card>
          </div>
        </div>
      )}
    </>
  );
}
