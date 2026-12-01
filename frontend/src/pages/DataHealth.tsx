import { useQuery } from "@tanstack/react-query";
import { api, fmtIst } from "../api/client";
import { Card, NoData, PageTitle, StatusBadge } from "../components/ui";
import { CorporateActionsPanel, DataQualityPanel } from "../components/QualityPanels";
import { ImportPanel } from "../components/ImportPanel";
import { LlmUsageCard } from "../components/News";

export function DataHealth() {
  const q = useQuery({ queryKey: ["health"], queryFn: api.health, refetchInterval: 15_000 });
  const cov = useQuery({ queryKey: ["coverage"], queryFn: api.coverage, refetchInterval: 30_000 });

  return (
    <>
      <PageTitle sub="Per-component status, refreshed every 15 s. News sources, AI usage and file imports are below.">
        Data Health
      </PageTitle>
      <Card title="Components" right={q.data && <StatusBadge status={q.data.overall} />}>
        {q.isLoading && <NoData>Checking…</NoData>}
        {q.isError && <NoData>Health endpoint unreachable: {(q.error as Error).message}</NoData>}
        {q.data && (
          <table className="w-full text-left text-sm">
            <thead className="text-xs uppercase text-slate-500">
              <tr>
                <th className="pb-2 font-medium">Component</th>
                <th className="pb-2 font-medium">Status</th>
                <th className="pb-2 font-medium">Detail</th>
                <th className="pb-2 text-right font-medium">Latency</th>
                <th className="pb-2 text-right font-medium">Checked</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800">
              {q.data.components.map((c) => (
                <tr key={c.name}>
                  <td className="py-2 font-mono text-xs text-slate-300">{c.name}</td>
                  <td className="py-2">
                    <StatusBadge status={c.status} />
                    {c.phase && <span className="ml-2 text-xs text-slate-600">Phase {c.phase}</span>}
                  </td>
                  <td className="py-2 text-slate-400">{c.detail}</td>
                  <td className="py-2 text-right text-slate-500">{c.latency_ms != null ? `${c.latency_ms.toFixed(1)} ms` : "—"}</td>
                  <td className="py-2 text-right text-xs text-slate-500">{fmtIst(c.checked_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Card>
      <div className="mt-4 grid gap-4">
        <DataQualityPanel />
        <CorporateActionsPanel />
        <Card title="Market data coverage (stored candles)">
          {cov.isLoading && <NoData>Loading…</NoData>}
          {cov.data && cov.data.daily.bars === 0 && cov.data.intraday.length === 0 && (
            <NoData>No candles stored yet. Connect Zerodha, import a universe, then run a backfill.</NoData>
          )}
          {cov.data && (cov.data.daily.bars > 0 || cov.data.intraday.length > 0) && (
            <table className="w-full text-left text-sm">
              <thead className="text-xs uppercase text-slate-500">
                <tr>
                  <th className="pb-2 font-medium">Interval</th>
                  <th className="pb-2 font-medium">Source</th>
                  <th className="pb-2 text-right font-medium">Instruments</th>
                  <th className="pb-2 text-right font-medium">Bars</th>
                  <th className="pb-2 text-right font-medium">From</th>
                  <th className="pb-2 text-right font-medium">To</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800">
                {cov.data.daily.bars > 0 && (
                  <tr>
                    <td className="py-2">day</td>
                    <td className="py-2 text-slate-400">kite_hist</td>
                    <td className="py-2 text-right">{cov.data.daily.instruments}</td>
                    <td className="py-2 text-right">{cov.data.daily.bars.toLocaleString("en-IN")}</td>
                    <td className="py-2 text-right text-xs text-slate-500">{cov.data.daily.from && fmtIst(cov.data.daily.from)}</td>
                    <td className="py-2 text-right text-xs text-slate-500">{cov.data.daily.to && fmtIst(cov.data.daily.to)}</td>
                  </tr>
                )}
                {cov.data.intraday.map((r) => (
                  <tr key={`${r.interval}-${r.source}`}>
                    <td className="py-2">{r.interval}</td>
                    <td className="py-2 text-slate-400">{r.source}</td>
                    <td className="py-2 text-right">{r.instruments}</td>
                    <td className="py-2 text-right">{r.bars.toLocaleString("en-IN")}</td>
                    <td className="py-2 text-right text-xs text-slate-500">{fmtIst(r.from)}</td>
                    <td className="py-2 text-right text-xs text-slate-500">{fmtIst(r.to)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          {cov.data && cov.data.recent_failures.length > 0 && (
            <div className="mt-3 text-xs text-rose-300">
              <p className="mb-1 font-semibold">Recent backfill failures</p>
              <ul className="space-y-0.5">
                {cov.data.recent_failures.map((f, i) => (
                  <li key={i}>
                    token {f.instrument_token} · {f.interval}: {f.error}
                  </li>
                ))}
              </ul>
            </div>
          )}
        </Card>
        <LlmUsageCard />
        <ImportPanel />
      </div>
    </>
  );
}
