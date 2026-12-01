import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { api, fmtIst, type ReportSection } from "../api/client";
import { Card, NoData, PageTitle } from "../components/ui";
import { Badge } from "../components/News";
import { ClassBadge } from "../components/Research";

type AI = { status: string; reason?: string; findings?: { claim: string; source_refs: string[] }[]; risks?: string[];
  recommendation?: string; uncertainty?: string; missing_data?: string[]; dropped_claims?: number };

function AIBlock({ d }: { d: AI }) {
  if (d.status !== "ok") return <NoData>{d.status === "not run" ? "Not run." : `AI unavailable: ${d.reason}`}</NoData>;
  return (
    <div className="space-y-1 text-xs">
      <ul className="list-disc space-y-0.5 pl-4">{d.findings?.map((f, i) => <li key={i}>{f.claim} <span className="text-[10px] text-slate-500">[{f.source_refs.join(", ")}]</span></li>)}</ul>
      {d.recommendation && <p className="text-slate-400">View: {d.recommendation} · uncertainty {d.uncertainty}</p>}
      {!!d.risks?.length && <p className="text-slate-400">Risks: {d.risks.join(" · ")}</p>}
      {!!d.missing_data?.length && <p className="text-amber-300/80">Missing: {d.missing_data.join(" · ")}</p>}
      {!!d.dropped_claims && <p className="text-[10px] text-slate-600">{d.dropped_claims} uncited claims dropped by the validator</p>}
    </div>
  );
}

function fmtValue(v: unknown): string {
  if (v == null || v === "") return "—";
  if (Array.isArray(v)) return v.map(fmtValue).join(" · ") || "—";
  if (typeof v === "object") return Object.entries(v as Record<string, unknown>).map(([k, x]) => `${k}: ${fmtValue(x)}`).join(" · ");
  if (typeof v === "number") return Number.isInteger(v) ? String(v) : v.toFixed(4).replace(/0+$/, "").replace(/\.$/, "");
  return String(v);
}

function KV({ obj }: { obj: Record<string, unknown> }) {
  const entries = Object.entries(obj);
  if (!entries.length) return <NoData>No data.</NoData>;
  const simple = entries.filter(([, v]) => v == null || typeof v !== "object");
  const nested = entries.filter(([, v]) => v != null && typeof v === "object");
  return (
    <div className="space-y-2 text-xs">
      <dl className="grid grid-cols-1 gap-x-6 gap-y-0.5 sm:grid-cols-2">
        {simple.map(([k, v]) => (
          <div key={k} className="flex justify-between gap-2"><dt className="text-slate-500">{k}</dt><dd className="text-right">{fmtValue(v)}</dd></div>
        ))}
      </dl>
      {nested.map(([k, v]) => (
        <p key={k} className="break-words"><span className="text-slate-500">{k}: </span>{fmtValue(v)}</p>
      ))}
    </div>
  );
}

function Section({ s }: { s: ReportSection }) {
  const d = s.data as never;
  let body: React.ReactNode;
  if (s.source === "ai") body = <AIBlock d={d} />;
  else if (s.id === "shortlist") {
    const rows = (s.data as { rows: { symbol: string; score: number; classification: string; coverage: number; components: Record<string, { value: number | null }>; research: AI }[]; note: string });
    body = rows.rows.length === 0 ? <NoData>No stocks passed the hard gates.</NoData> : (
      <div className="space-y-3">
        <table className="w-full text-left text-xs">
          <thead className="uppercase text-slate-500"><tr>{["Stock", "Score", "Class", "Cov", "C1", "C2", "C3", "C4", "C5", "C6", "C7", "C8", "AI view"].map((h) => <th key={h} className="py-1 pr-2 font-medium">{h}</th>)}</tr></thead>
          <tbody className="divide-y divide-slate-800">
            {rows.rows.map((r) => (
              <tr key={r.symbol}>
                <td className="py-1 pr-2"><Link to={`/research/${r.symbol}`} className="text-sky-300 hover:underline">{r.symbol}</Link></td>
                <td className="py-1 pr-2">{r.score}</td><td className="py-1 pr-2"><ClassBadge c={r.classification} /></td>
                <td className="py-1 pr-2">{Math.round(r.coverage * 100)}%</td>
                {["C1", "C2", "C3", "C4", "C5", "C6", "C7", "C8"].map((k) => <td key={k} className="py-1 pr-2 text-slate-400">{r.components[k]?.value ?? "—"}</td>)}
                <td className="py-1 pr-2 text-slate-400">{r.research.status === "ok" ? r.research.recommendation : "unavailable"}</td>
              </tr>
            ))}
          </tbody>
        </table>
        {rows.rows.filter((r) => r.research.status === "ok").map((r) => (
          <div key={r.symbol}><p className="text-xs font-semibold text-slate-300">{r.symbol}</p><AIBlock d={r.research} /></div>
        ))}
        <p className="text-[10px] text-slate-600">{rows.note}</p>
      </div>
    );
  } else if (s.id === "events") {
    const ev = s.data as { headline: string; verification: string; published: string; affected: { symbol: string; direction: string; priced_in: string; confidence: string }[] }[];
    body = ev.length === 0 ? <NoData>No events in the window.</NoData> : (
      <ul className="space-y-1 text-xs">{ev.map((e, i) => (
        <li key={i}><Badge cls={e.verification === "CONFIRMED" ? "bg-emerald-500/15 text-emerald-300" : "bg-amber-500/15 text-amber-300"}>{e.verification}</Badge> {e.headline}
          <span className="text-slate-500"> → {e.affected.map((a) => `${a.symbol} ${a.direction} (${a.priced_in.toLowerCase().replaceAll("_", " ")}, ${a.confidence})`).join(", ") || "no affected stocks"}</span></li>
      ))}</ul>
    );
  } else if (s.id === "missing") {
    const m = s.data as string[];
    body = m.length ? <ul className="list-disc pl-4 text-xs text-amber-300/80">{m.map((x) => <li key={x}>{x}</li>)}</ul> : <p className="text-xs text-emerald-300">Nothing missing.</p>;
  } else if (s.id === "audit") {
    const a = s.data as { run_id: number; steps: { name: string; status: string; ms: number; error?: string }[]; spent_inr: number; budget_inr: number; versions: Record<string, string> };
    body = (
      <div className="space-y-1 text-xs">
        <p className="text-slate-400">Run #{a.run_id} · AI spend ₹{a.spent_inr.toFixed(2)} of ₹{a.budget_inr} budget</p>
        <p className="text-slate-500">{a.steps.map((st) => `${st.name}: ${st.status} (${st.ms} ms)${st.error ? ` — ${st.error}` : ""}`).join(" · ")}</p>
        <p className="text-[10px] text-slate-600">{Object.entries(a.versions).map(([k, v]) => `${k} ${v}`).join(" · ")}</p>
      </div>
    );
  } else if (s.id === "plans" && Array.isArray(s.data)) {
    const plans = s.data as Record<string, unknown>[];
    body = <ul className="space-y-2 text-xs">{plans.map((p, i) => (
      <li key={i}><b>{String(p.symbol)}</b> {String(p.action)} · {String(p.strategy)} · entry {String(p.entry)} · stop {String(p.stop_loss)} · qty {String(p.quantity)} · R:R {String(p.rr_after_costs)}
        {(p.risk_decision as { approved?: boolean; reasons?: string[] } | null)?.approved === false && <p className="text-rose-300">Risk Engine rejected: {((p.risk_decision as { reasons?: string[] }).reasons ?? []).join("; ")}</p>}
        {(p.devils_advocate as { objections?: { claim: string; severity: string }[] })?.objections?.map((o, j) => <p key={j} className="text-amber-300/80">• [{o.severity}] {o.claim}</p>)}</li>
    ))}</ul>;
  } else if (Array.isArray(s.data)) {
    body = <pre className="whitespace-pre-wrap text-[11px] text-slate-400">{JSON.stringify(s.data, null, 1)}</pre>;
  } else {
    body = <KV obj={s.data as Record<string, unknown>} />;
  }
  return (
    <Card title={s.title} right={<Badge cls={s.source === "ai" ? "bg-indigo-500/15 text-indigo-300" : "bg-slate-700 text-slate-300"}>{s.source === "ai" ? "AI · cited" : "computed"}</Badge>}>
      {body}
    </Card>
  );
}

export function Reports() {
  const qc = useQueryClient();
  const list = useQuery({ queryKey: ["reports"], queryFn: api.reports, refetchInterval: 30_000 });
  const runs = useQuery({ queryKey: ["runs"], queryFn: api.runs, refetchInterval: 15_000 });
  const [id, setId] = useState<number | null>(null);
  const shown = id ?? list.data?.[0]?.id ?? null;
  const rep = useQuery({ queryKey: ["report", shown], queryFn: () => api.report(shown!), enabled: shown != null });
  const [kind, setKind] = useState("manual");
  const start = useMutation({ mutationFn: () => api.startRun(kind), onSuccess: () => setTimeout(() => { qc.invalidateQueries({ queryKey: ["runs"] }); qc.invalidateQueries({ queryKey: ["reports"] }); }, 3000) });
  return (
    <>
      <PageTitle sub="Pre-market, post-market and weekly research runs. Computed sections first; AI sections are marked, cite their evidence, and are dropped claim-by-claim when uncited.">Research Reports</PageTitle>
      <div className="grid gap-4 xl:grid-cols-4">
        <div className="space-y-4">
          <Card title="Run now">
            <div className="flex gap-2 text-xs">
              <select className="rounded border border-slate-700 bg-slate-950 px-2 py-1" value={kind} onChange={(e) => setKind(e.target.value)}>
                {["manual", "pre_market", "post_market", "weekly"].map((k) => <option key={k}>{k}</option>)}
              </select>
              <button className="rounded bg-sky-600 px-3 py-1 font-semibold text-white hover:bg-sky-500" onClick={() => start.mutate()}>{start.isPending ? "…" : "Start"}</button>
            </div>
            {start.isSuccess && <p className="mt-1 text-[11px] text-slate-400">Queued. AI parts respect the daily cap and the per-run budget.</p>}
          </Card>
          <Card title="Reports">
            {list.data && list.data.length === 0 && <NoData>No reports yet. Runs are scheduled 08:30 and 18:15 on trading days, and Saturday 10:30.</NoData>}
            <ul className="space-y-1 text-xs">
              {list.data?.map((r) => (
                <li key={r.id}><button className={`text-left hover:underline ${r.id === shown ? "text-sky-300" : "text-slate-300"}`} onClick={() => setId(r.id)}>{r.title}</button>
                  <span className="block text-[10px] text-slate-500">{fmtIst(r.created_at)}</span></li>
              ))}
            </ul>
          </Card>
          <Card title="Recent runs">
            <ul className="space-y-1 text-xs">
              {runs.data?.slice(0, 8).map((r) => (
                <li key={r.id}><span className={r.status === "completed" ? "text-emerald-300" : r.status === "running" ? "text-sky-300" : "text-amber-300"}>{r.status}</span> · #{r.id} {r.kind} · ₹{r.spent_inr.toFixed(2)}
                  <span className="block text-[10px] text-slate-500">{r.steps.filter((s) => s.status !== "ok").map((s) => `${s.name}: ${s.status}`).join(" · ") || "all steps ok"}</span></li>
              ))}
            </ul>
          </Card>
        </div>
        <div className="space-y-4 xl:col-span-3">
          {rep.data ? (
            <>
              <h2 className="text-lg font-semibold text-slate-100">{rep.data.title}</h2>
              {rep.data.sections.map((s) => <Section key={s.id} s={s} />)}
            </>
          ) : <NoData>Select a report.</NoData>}
        </div>
      </div>
    </>
  );
}
