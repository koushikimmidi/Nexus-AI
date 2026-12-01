import { useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { api, fmtIst } from "../api/client";
import { Card, NoData, PageTitle } from "../components/ui";
import { PercentLine, RegimeStrip, TREND_COLORS, TREND_LABEL } from "../components/charts";

const DIM_LABEL: Record<string, string> = {
  low: "Low", normal: "Normal", high: "High", extreme: "Extreme", unknown: "Unknown",
  broad: "Broad", narrow: "Narrow", deteriorating: "Deteriorating",
  risk_on: "Risk-on", risk_off: "Risk-off", neutral: "Neutral",
};

function Dim({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded border border-slate-800 bg-slate-950 px-3 py-2">
      <div className="text-[11px] uppercase tracking-wide text-slate-500">{label}</div>
      <div className="text-sm font-semibold text-slate-100">{DIM_LABEL[value] ?? TREND_LABEL[value] ?? value}</div>
    </div>
  );
}

export function MarketIntelligence() {
  const reg = useQuery({ queryKey: ["regime"], queryFn: () => api.regime(500), refetchInterval: 300_000 });
  const br = useQuery({ queryKey: ["breadth-long"], queryFn: () => api.breadth(500), refetchInterval: 300_000 });
  const tech = useQuery({ queryKey: ["technical"], queryFn: () => api.technical("c1", 25), refetchInterval: 300_000 });
  const [msg, setMsg] = useState<string | null>(null);
  const rebuild = useMutation({ mutationFn: () => api.rebuildAnalytics(3), onSuccess: () => setMsg("History rebuild queued (3 years). This can take a few minutes.") });
  const r = reg.data?.latest;

  return (
    <>
      <PageTitle sub="Deterministic regime rules (regime-1.0) on end-of-day data. Narrative is a template that cites the inputs; it is not advice.">
        Market Intelligence
      </PageTitle>
      <div className="grid gap-4">
        <Card
          title="Current regime"
          right={
            <button className="rounded bg-slate-700 px-2.5 py-1 text-xs font-semibold hover:bg-slate-600 disabled:opacity-50"
              disabled={rebuild.isPending} onClick={() => rebuild.mutate()}>
              Rebuild history
            </button>
          }
        >
          {msg && <p className="mb-2 text-xs text-slate-300">{msg}</p>}
          {!r && <NoData>No regime yet. Needs NIFTY 50 daily history (≥ 210 sessions) from the Kite backfill; computed post-market.</NoData>}
          {r && (
            <div className="space-y-3">
              <div className="grid grid-cols-2 gap-2 md:grid-cols-5">
                <div className="rounded border border-slate-800 bg-slate-950 px-3 py-2">
                  <div className="text-[11px] uppercase tracking-wide text-slate-500">Trend</div>
                  <div className="flex items-center gap-2 text-sm font-semibold text-slate-100">
                    <span className="inline-block h-2.5 w-2.5 rounded-sm" style={{ background: TREND_COLORS[r.trend] }} />
                    {TREND_LABEL[r.trend]}
                  </div>
                </div>
                <Dim label="Volatility" value={r.volatility} />
                <Dim label="Breadth" value={r.breadth} />
                <Dim label="Global overlay" value={r.overlay} />
                <div className="rounded border border-slate-800 bg-slate-950 px-3 py-2">
                  <div className="text-[11px] uppercase tracking-wide text-slate-500">Risk multiplier</div>
                  <div className="text-sm font-semibold text-slate-100">{r.risk_multiplier}×</div>
                </div>
              </div>
              <p className="text-sm leading-relaxed text-slate-300">{r.narrative}</p>
              <p className="text-xs text-slate-500">
                Session {r.date} · published {fmtIst(r.published_at)} · {r.rule_version} · the Risk Engine (Phase 6) has final authority over sizing.
              </p>
            </div>
          )}
        </Card>

        <Card title="Regime history (trend)">
          {reg.data && reg.data.history.length > 0 ? <RegimeStrip rows={reg.data.history} /> : <NoData>No history yet.</NoData>}
        </Card>

        <Card title={`% of ${br.data?.universe ?? "NIFTY 500"} above 50-day average`}>
          {br.data && br.data.rows.length > 1 ? (
            <PercentLine label="Above 50-DMA" points={br.data.rows.map((x) => ({ date: x.date, value: x.pct_above_50dma }))} />
          ) : (
            <NoData>No breadth history yet.</NoData>
          )}
        </Card>

        <Card title={`Strongest technical setups${tech.data?.date ? ` · ${tech.data.date}` : ""}`}>
          <p className="mb-2 text-xs text-slate-500">
            Ranked by the technical component C1 (weights v0, unvalidated). A ranking, not a signal: no trade is implied.
          </p>
          {tech.data && tech.data.items.length === 0 && <NoData>No technical snapshots yet (computed post-market).</NoData>}
          {tech.data && tech.data.items.length > 0 && (
            <div className="overflow-auto">
              <table className="w-full text-left text-xs">
                <thead className="uppercase text-slate-500">
                  <tr>
                    {["Symbol", "C1", "RS rank", "Close", "RSI", "ADX", "ATR %", "RVol", "Weekly", "Setups / flags"].map((h) => (
                      <th key={h} className="py-1.5 pr-3 font-medium">{h}</th>
                    ))}
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-800">
                  {tech.data.items.map((t) => (
                    <tr key={t.symbol}>
                      <td className="py-1.5 pr-3 font-semibold text-slate-200">{t.symbol}</td>
                      <td className="py-1.5 pr-3">{t.c1?.toFixed(1) ?? "—"}</td>
                      <td className="py-1.5 pr-3">{t.rs_rank?.toFixed(0) ?? "—"}</td>
                      <td className="py-1.5 pr-3">{t.close?.toFixed(2) ?? "—"}</td>
                      <td className="py-1.5 pr-3">{t.rsi14?.toFixed(1) ?? "—"}</td>
                      <td className="py-1.5 pr-3">{t.adx14?.toFixed(1) ?? "—"}</td>
                      <td className="py-1.5 pr-3">{t.atr_pct?.toFixed(2) ?? "—"}</td>
                      <td className="py-1.5 pr-3">{t.rvol20?.toFixed(2) ?? "—"}</td>
                      <td className="py-1.5 pr-3">{t.weekly_trend ?? "—"}</td>
                      <td className="py-1.5 pr-3 text-slate-400">{[...t.setups, ...t.flags].join(", ") || "—"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Card>
      </div>
    </>
  );
}
