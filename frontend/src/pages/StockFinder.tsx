import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { api, type FinderRow } from "../api/client";
import { Card, NoData, PageTitle } from "../components/ui";
import { ClassBadge } from "../components/Research";

const INPUT = "rounded border border-slate-700 bg-slate-950 px-2 py-1 text-xs";

function Row({ r, rejected }: { r: FinderRow; rejected?: boolean }) {
  const qc = useQueryClient();
  const toggle = useMutation({
    mutationFn: async () => { if (r.watchlisted) await api.removeWatch(r.symbol); else await api.addWatch(r.symbol); },
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["finder"] }); qc.invalidateQueries({ queryKey: ["watchlist"] }); },
  });
  return (
    <tr className={r.shortlisted ? "" : rejected ? "text-slate-500" : "text-slate-400"}>
      <td className="py-1 pr-2">
        <Link className="font-semibold text-sky-300 hover:underline" to={`/research/${r.symbol}`}>{r.symbol}</Link>
        {r.shortlisted && <span className="ml-1 rounded bg-sky-500/15 px-1 text-[10px] text-sky-300">shortlist</span>}
      </td>
      <td className="py-1 pr-2">{r.score ?? "—"} <ClassBadge c={r.classification} />{r.coverage != null && r.coverage < 0.7 && <span className="text-[10px] text-slate-500"> cov {Math.round(r.coverage * 100)}%</span>}</td>
      <td className="py-1 pr-2">{r.sector ?? "—"}</td>
      <td className="py-1 pr-2">{r.c1?.toFixed(1) ?? "—"}</td>
      <td className="py-1 pr-2">{r.c5?.toFixed(0) ?? "—"}</td>
      <td className="py-1 pr-2">{r.c7?.toFixed(0) ?? "—"}</td>
      <td className="py-1 pr-2">{r.rs_rank?.toFixed(0) ?? "—"}</td>
      <td className="py-1 pr-2">{r.rsi14?.toFixed(1) ?? "—"}</td>
      <td className="py-1 pr-2">{r.adx14?.toFixed(1) ?? "—"}</td>
      <td className="py-1 pr-2">{r.rvol20?.toFixed(2) ?? "—"}</td>
      <td className="py-1 pr-2">{r.weekly_trend ?? "—"}</td>
      <td className="py-1 pr-2">₹{r.median_traded_value_cr} Cr</td>
      <td className="py-1 pr-2 text-slate-400">{rejected ? r.reasons?.join("; ") : r.setups.join(", ") || "—"}</td>
      <td className="py-1 pr-2 text-right">
        <button className="text-xs text-slate-400 hover:text-amber-300" onClick={() => toggle.mutate()} title="Watchlist">
          {r.watchlisted ? "★" : "☆"}
        </button>
      </td>
    </tr>
  );
}

const HEAD = ["Symbol", "Score", "Sector", "C1", "C5", "C7", "RS rank", "RSI", "ADX", "RVol", "Weekly", "Liquidity", "Setups", ""];

export function StockFinder() {
  const [f, setF] = useState({ min_c1: "", min_rs_rank: "", setup: "", weekly_trend: "", sector: "" });
  const params = Object.fromEntries(Object.entries(f).filter(([, v]) => v !== ""));
  const q = useQuery({ queryKey: ["finder", params], queryFn: () => api.finder(params), refetchInterval: 300_000 });
  const wl = useQuery({ queryKey: ["watchlist"], queryFn: api.watchlist });
  const [showRejected, setShowRejected] = useState(false);
  const sectors = Array.from(new Set([...(q.data?.passed ?? []), ...(q.data?.rejected ?? [])].map((r) => r.sector).filter(Boolean))).sort();
  return (
    <>
      <PageTitle sub={q.data?.score_note ?? "Hard gates first, then a technical ranking. A rank is not a trade."}>Stock Finder</PageTitle>
      <div className="grid gap-4">
        <Card title={`Scan${q.data?.date ? ` · ${q.data.date}` : ""}`}>
          <div className="mb-3 flex flex-wrap gap-2 text-xs">
            <input className={`${INPUT} w-20`} placeholder="min C1" value={f.min_c1} onChange={(e) => setF({ ...f, min_c1: e.target.value })} />
            <input className={`${INPUT} w-24`} placeholder="min RS rank" value={f.min_rs_rank} onChange={(e) => setF({ ...f, min_rs_rank: e.target.value })} />
            <select className={INPUT} value={f.setup} onChange={(e) => setF({ ...f, setup: e.target.value })}>
              <option value="">any setup</option>
              {["volume_breakout", "trend_pullback", "squeeze_release_up"].map((s) => <option key={s}>{s}</option>)}
            </select>
            <select className={INPUT} value={f.weekly_trend} onChange={(e) => setF({ ...f, weekly_trend: e.target.value })}>
              <option value="">any weekly trend</option>
              {["up", "sideways", "down"].map((s) => <option key={s}>{s}</option>)}
            </select>
            <select className={INPUT} value={f.sector} onChange={(e) => setF({ ...f, sector: e.target.value })}>
              <option value="">any sector</option>
              {sectors.map((s) => <option key={s as string}>{s}</option>)}
            </select>
          </div>
          {q.data && <p className="mb-2 text-xs text-slate-500">Gates: {q.data.gates.join(" · ")}</p>}
          {q.data && !q.data.date && <NoData>No technical snapshots yet. They are computed after the close once daily history is backfilled.</NoData>}
          {q.data && q.data.date && q.data.passed.length === 0 && <NoData>Nothing passes the gates and filters.</NoData>}
          {q.data && q.data.passed.length > 0 && (
            <div className="max-h-[32rem] overflow-auto">
              <table className="w-full text-left text-xs">
                <thead className="sticky top-0 bg-slate-900 uppercase text-slate-500"><tr>{HEAD.map((h) => <th key={h} className="py-1 pr-2 font-medium">{h}</th>)}</tr></thead>
                <tbody className="divide-y divide-slate-800">{q.data.passed.map((r) => <Row key={r.symbol} r={r} />)}</tbody>
              </table>
            </div>
          )}
          {q.data && q.data.rejected.length > 0 && (
            <div className="mt-3">
              <button className="text-xs text-slate-400 hover:text-slate-200" onClick={() => setShowRejected(!showRejected)}>
                {showRejected ? "Hide" : "Show"} {q.data.rejected.length} rejected (with reasons)
              </button>
              {showRejected && (
                <table className="mt-2 w-full text-left text-xs">
                  <thead className="uppercase text-slate-500"><tr>{HEAD.map((h, i) => <th key={i} className="py-1 pr-2 font-medium">{i === 12 ? "Rejected because" : h}</th>)}</tr></thead>
                  <tbody className="divide-y divide-slate-800">{q.data.rejected.map((r) => <Row key={r.symbol} r={r} rejected />)}</tbody>
                </table>
              )}
            </div>
          )}
        </Card>
        <Card title="Watchlist">
          {wl.data && wl.data.length === 0 && <NoData>Empty. Use ☆ in the scan to add a stock.</NoData>}
          {wl.data && wl.data.length > 0 && (
            <div className="flex flex-wrap gap-2 text-xs">
              {wl.data.map((w) => <Link key={w.symbol} to={`/research/${w.symbol}`} className="rounded bg-slate-800 px-2 py-1 text-slate-200 hover:bg-slate-700">{w.symbol}</Link>)}
            </div>
          )}
        </Card>
      </div>
    </>
  );
}
