import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, ApiError, fmtIst, type CorpAction } from "../api/client";
import { Card, NoData } from "./ui";

const SEV: Record<string, string> = {
  error: "bg-rose-500/15 text-rose-300",
  warn: "bg-amber-500/15 text-amber-300",
  info: "bg-slate-500/15 text-slate-400",
};
const BTN = "rounded px-2.5 py-1 text-xs font-semibold disabled:opacity-50";

function describe(details: Record<string, unknown> | null): string {
  if (!details) return "";
  if ("sessions" in details) return `${details.from} → ${details.to} (${details.sessions} sessions)`;
  if ("log_return" in details) {
    const r = Number(details.log_return);
    const ca = details.possible_corporate_action ? ` · possible ${details.possible_corporate_action}` : "";
    return `move ${(100 * (Math.exp(r) - 1)).toFixed(1)}%${ca}`;
  }
  if ("expected" in details) return `last bar ${details.last_bar}, expected ${details.expected}`;
  if ("diff_pct" in details) return `daily ${details.daily_close} vs intraday ${details.intraday_last_close} (${details.diff_pct}%)`;
  return JSON.stringify(details);
}

export function DataQualityPanel() {
  const qc = useQueryClient();
  const inc = useQuery({ queryKey: ["incidents"], queryFn: () => api.incidents("open"), refetchInterval: 30_000 });
  const runs = useQuery({ queryKey: ["dqruns"], queryFn: api.dqRuns, refetchInterval: 30_000 });
  const [msg, setMsg] = useState<string | null>(null);
  const run = useMutation({ mutationFn: api.runDq, onSuccess: () => setMsg("Checks queued; results appear in a minute or two.") });
  const ack = useMutation({ mutationFn: api.acknowledge, onSuccess: () => qc.invalidateQueries({ queryKey: ["incidents"] }) });
  const last = runs.data?.[0];
  const sev = inc.data?.open_by_severity ?? {};

  return (
    <Card
      title="Data quality"
      right={
        <button className={`${BTN} bg-slate-700 hover:bg-slate-600`} disabled={run.isPending} onClick={() => run.mutate()}>
          Run checks now
        </button>
      }
    >
      <div className="mb-3 flex flex-wrap gap-4 text-xs text-slate-400">
        <span>Open: <b className="text-rose-300">{sev.error ?? 0}</b> error · <b className="text-amber-300">{sev.warn ?? 0}</b> warn · <b>{sev.info ?? 0}</b> info</span>
        {last ? (
          <span>
            Last run {fmtIst(last.started_at)} · {last.scope} · {last.instruments} instruments
            {last.summary && ` · ${last.summary.ca_candidates} new corporate-action candidates`}
          </span>
        ) : (
          <span>No run yet. Checks run after the post-market backfill on trading days.</span>
        )}
      </div>
      {last?.notes?.calendar_unavailable_years && (
        <p className="mb-3 rounded border border-amber-500/30 bg-amber-500/10 p-2 text-xs text-amber-200">
          Gap and staleness checks were skipped for {last.notes.calendar_unavailable_years.join(", ")}: no verified NSE calendar.
        </p>
      )}
      {msg && <p className="mb-2 text-xs text-slate-300">{msg}</p>}
      {inc.data && inc.data.items.length === 0 && <NoData>No open incidents.</NoData>}
      {inc.data && inc.data.items.length > 0 && (
        <div className="max-h-96 overflow-auto">
          <table className="w-full text-left text-xs">
            <thead className="sticky top-0 bg-slate-900 uppercase text-slate-500">
              <tr>
                <th className="py-1.5 font-medium">Severity</th>
                <th className="py-1.5 font-medium">Check</th>
                <th className="py-1.5 font-medium">Symbol</th>
                <th className="py-1.5 font-medium">Detail</th>
                <th className="py-1.5 font-medium">Last seen</th>
                <th />
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800">
              {inc.data.items.map((i) => (
                <tr key={i.id}>
                  <td className="py-1.5"><span className={`rounded px-1.5 py-0.5 ${SEV[i.severity]}`}>{i.severity}</span></td>
                  <td className="py-1.5 font-mono">{i.check}</td>
                  <td className="py-1.5">{i.symbol ?? i.instrument_token ?? "—"}</td>
                  <td className="py-1.5 text-slate-400">{describe(i.details)}</td>
                  <td className="py-1.5 text-slate-500">{fmtIst(i.last_seen_at)}</td>
                  <td className="py-1.5 text-right">
                    <button className="text-slate-400 hover:text-slate-200" onClick={() => ack.mutate(i.id)}>Acknowledge</button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Card>
  );
}

function CorpActionRow({ c }: { c: CorpAction }) {
  const qc = useQueryClient();
  const [announced, setAnnounced] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const decide = useMutation({
    mutationFn: (confirm: boolean) => api.decideCorpAction(c.id, confirm, announced),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["corpactions"] }),
    onError: (e) => setErr(e instanceof ApiError ? e.message : "failed"),
  });
  const ev = c.evidence ?? {};
  return (
    <tr>
      <td className="py-1.5">{c.symbol ?? c.instrument_token}</td>
      <td className="py-1.5">{c.ex_date}</td>
      <td className="py-1.5">{c.label}</td>
      <td className="py-1.5 text-slate-400">
        {ev.prev_close} → open {ev.open} (×{ev.gap_ratio}){ev.volume_ratio != null && ` · vol ×${ev.volume_ratio}`}
      </td>
      <td className="py-1.5">
        <input type="date" className="rounded border border-slate-700 bg-slate-950 px-1 py-0.5 text-xs" value={announced}
          max={c.ex_date} onChange={(e) => setAnnounced(e.target.value)} title="Announcement date (optional)" />
      </td>
      <td className="py-1.5 text-right whitespace-nowrap">
        <button className={`${BTN} bg-emerald-700 hover:bg-emerald-600`} disabled={decide.isPending} onClick={() => decide.mutate(true)}>Confirm</button>{" "}
        <button className={`${BTN} bg-slate-700 hover:bg-slate-600`} disabled={decide.isPending} onClick={() => decide.mutate(false)}>Reject</button>
        {err && <div className="text-rose-400">{err}</div>}
      </td>
    </tr>
  );
}

export function CorporateActionsPanel() {
  const q = useQuery({ queryKey: ["corpactions"], queryFn: () => api.corpActions("candidate"), refetchInterval: 60_000 });
  return (
    <Card title="Corporate-action candidates (need your review)">
      <p className="mb-3 text-xs text-slate-500">
        Detected from overnight price jumps matching standard split or bonus ratios. Nothing is applied until you confirm.
        Confirm only after checking the company's exchange announcement; enter its date if you know it.
      </p>
      {q.data && q.data.length === 0 && <NoData>No candidates awaiting review.</NoData>}
      {q.data && q.data.length > 0 && (
        <div className="max-h-80 overflow-auto">
          <table className="w-full text-left text-xs">
            <thead className="uppercase text-slate-500">
              <tr>
                <th className="py-1.5 font-medium">Symbol</th>
                <th className="py-1.5 font-medium">Ex-date</th>
                <th className="py-1.5 font-medium">Looks like</th>
                <th className="py-1.5 font-medium">Evidence</th>
                <th className="py-1.5 font-medium">Announced</th>
                <th />
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800">
              {q.data.map((c) => <CorpActionRow key={c.id} c={c} />)}
            </tbody>
          </table>
        </div>
      )}
    </Card>
  );
}
