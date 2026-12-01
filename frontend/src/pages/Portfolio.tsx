import { useQuery } from "@tanstack/react-query";
import { api, ApiError, inr, type PortfolioAnalysis } from "../api/client";
import { Card, NoData, PageTitle } from "../components/ui";

function Analysis({ title, data, error }: { title: string; data?: PortfolioAnalysis; error: unknown }) {
  return (
    <Card title={title}>
      {error ? <NoData>{error instanceof ApiError ? error.message : "Unavailable."}</NoData> : null}
      {data && (
        <div className="space-y-3 text-xs">
          <p className="text-slate-400">Equity {inr(data.equity)} · invested {data.gross_pct}% · concentration (HHI) {data.concentration_hhi}</p>
          {data.breaches.length > 0
            ? <ul className="list-disc space-y-0.5 pl-4 text-amber-300">{data.breaches.map((b) => <li key={b}>{b}</li>)}</ul>
            : <p className="text-emerald-300">Within all portfolio limits.</p>}
          {data.positions.length === 0 ? <NoData>No positions.</NoData> : (
            <table className="w-full text-left">
              <thead className="uppercase text-slate-500"><tr>{["Symbol", "Qty", "Value", "Weight", "Sector"].map((h) => <th key={h} className="py-1 pr-2 font-medium">{h}</th>)}</tr></thead>
              <tbody className="divide-y divide-slate-800">
                {data.positions.map((p) => (
                  <tr key={p.symbol}><td className="py-1 pr-2">{p.symbol}</td><td className="py-1 pr-2">{p.qty}</td><td className="py-1 pr-2">{inr(p.value)}</td>
                    <td className="py-1 pr-2">{p.weight_pct}%</td><td className="py-1 pr-2 text-slate-400">{p.sector ?? "Unclassified"}</td></tr>
                ))}
              </tbody>
            </table>
          )}
          {data.sectors.length > 0 && <p className="text-slate-400">Sectors: {data.sectors.map((s) => `${s.sector} ${s.pct}%`).join(" · ")}</p>}
          <p className="text-slate-400">
            Macro-factor exposure (limit ±{data.factor_limit}): {Object.entries(data.factor_exposure).map(([k, v]) => `${k} ${v == null ? "unknown" : v.toFixed(3)}`).join(" · ")}
          </p>
          {data.clusters.length > 0 && <p className="text-slate-400">Correlated groups: {data.clusters.map((c) => c.join(" + ")).join("; ")}</p>}
          <p className="text-[10px] text-slate-600">{data.note}</p>
        </div>
      )}
    </Card>
  );
}

export function Portfolio() {
  const paper = useQuery({ queryKey: ["paper-analysis"], queryFn: api.paperAnalysis, refetchInterval: 60_000 });
  const kite = useQuery({ queryKey: ["portfolio-analysis"], queryFn: api.portfolioAnalysis, retry: false });
  return (
    <>
      <PageTitle sub="Allocation, concentration, correlated groups and macro-factor exposure, checked against the active risk limits.">Portfolio</PageTitle>
      <div className="grid gap-4 lg:grid-cols-2">
        <Analysis title="Paper portfolio" data={paper.data} error={paper.error} />
        <Analysis title="Zerodha holdings (read-only)" data={kite.data} error={kite.error} />
      </div>
    </>
  );
}
