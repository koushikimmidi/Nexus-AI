import { useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { api, fmtIst } from "../api/client";
import { Card, NoData, PageTitle } from "../components/ui";
import { FlowsCard } from "../components/Fundamentals";

const FRESH: Record<string, string> = {
  fresh: "text-emerald-300",
  stale: "text-amber-300",
  no_data: "text-slate-500",
};

function fmtNum(v: number | null): string {
  if (v == null) return "missing";
  return Math.abs(v) >= 1000 ? v.toLocaleString("en-IN", { maximumFractionDigits: 2 }) : v.toFixed(3).replace(/\.?0+$/, "");
}

export function Macro() {
  const m = useQuery({ queryKey: ["macro"], queryFn: api.macro, refetchInterval: 120_000 });
  const b = useQuery({ queryKey: ["breadth"], queryFn: () => api.breadth(30), refetchInterval: 300_000 });
  const [msg, setMsg] = useState<string | null>(null);
  const refresh = useMutation({ mutationFn: api.refreshMacro, onSuccess: () => setMsg("Refresh queued.") });
  const rows = b.data?.rows ?? [];
  const latest = rows[rows.length - 1];

  return (
    <>
      <PageTitle sub="End-of-day and periodic data. Each value is shown as of the latest observation actually published.">
        Macro & Cross-Asset
      </PageTitle>
      <div className="grid gap-4">
        <Card
          title="Global macro (FRED)"
          right={
            <button className="rounded bg-slate-700 px-2.5 py-1 text-xs font-semibold hover:bg-slate-600 disabled:opacity-50"
              disabled={refresh.isPending || !m.data?.configured} onClick={() => refresh.mutate()}>
              Refresh
            </button>
          }
        >
          {msg && <p className="mb-2 text-xs text-slate-300">{msg}</p>}
          {m.data && !m.data.configured && (
            <NoData>
              FRED is not configured. Get a free API key at fred.stlouisfed.org, then add NEXUS_FRED_API_KEY to .env and restart.
            </NoData>
          )}
          {m.data?.configured && m.data.series.length === 0 && <NoData>No series fetched yet. Click Refresh.</NoData>}
          {m.data && m.data.series.length > 0 && (
            <table className="w-full text-left text-sm">
              <thead className="text-xs uppercase text-slate-500">
                <tr>
                  <th className="pb-2 font-medium">Series</th>
                  <th className="pb-2 font-medium">Category</th>
                  <th className="pb-2 text-right font-medium">Latest value</th>
                  <th className="pb-2 text-right font-medium">For</th>
                  <th className="pb-2 font-medium">Status</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800">
                {m.data.series.map((s) => (
                  <tr key={s.series_id}>
                    <td className="py-1.5">
                      <div className="font-mono text-xs text-slate-300">{s.series_id}</div>
                      <div className="text-xs text-slate-500">{s.title ?? "—"}{s.units ? ` · ${s.units}` : ""}</div>
                    </td>
                    <td className="py-1.5 text-xs text-slate-400">{s.category}</td>
                    <td className="py-1.5 text-right">{fmtNum(s.value_now)}</td>
                    <td className="py-1.5 text-right text-xs text-slate-500">{s.value_obs_date ?? "—"}</td>
                    <td className={`py-1.5 text-xs ${FRESH[s.freshness]}`}>
                      {s.last_error ? <span className="text-rose-300">error: {s.last_error}</span> : s.freshness.replace("_", " ")}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          {m.data && <p className="mt-3 text-[10px] text-slate-600">{m.data.attribution}</p>}
        </Card>

        <Card title={`Market breadth${b.data ? ` · ${b.data.universe}` : ""} (end of day)`}>
          {rows.length === 0 && <NoData>No breadth yet. It is computed from stored daily candles after the post-market checks.</NoData>}
          {latest && (
            <>
              <dl className="mb-3 grid grid-cols-2 gap-y-1.5 text-sm md:grid-cols-4">
                <dt className="text-slate-500">Date</dt><dd>{latest.date}</dd>
                <dt className="text-slate-500">Advances / declines</dt><dd>{latest.advances} / {latest.declines}</dd>
                <dt className="text-slate-500">&gt; 50-DMA</dt><dd>{latest.pct_above_50dma?.toFixed(1) ?? "—"}%</dd>
                <dt className="text-slate-500">&gt; 200-DMA</dt><dd>{latest.pct_above_200dma?.toFixed(1) ?? "—"}%</dd>
                <dt className="text-slate-500">52w highs / lows</dt><dd>{latest.new_52w_highs ?? "—"} / {latest.new_52w_lows ?? "—"}</dd>
                <dt className="text-slate-500">Members used</dt><dd>{latest.members_used}</dd>
              </dl>
              {!latest.membership_point_in_time && (
                <p className="text-xs text-amber-300">Membership before your first constituent import uses that list (survivorship bias).</p>
              )}
              <p className="text-xs text-slate-500">Uses raw closes; a split day can show as a decline until corporate actions are confirmed.</p>
            </>
          )}
          {b.dataUpdatedAt > 0 && <p className="mt-2 text-[10px] text-slate-600">Loaded {fmtIst(new Date(b.dataUpdatedAt).toISOString())}</p>}
        </Card>
        <FlowsCard />
      </div>
    </>
  );
}
