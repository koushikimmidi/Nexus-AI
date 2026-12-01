import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { api, ApiError, fmtIst, type ClusterRow } from "../api/client";
import { Card, NoData } from "./ui";

const INPUT = "rounded border border-slate-700 bg-slate-950 px-2 py-1 text-xs";
const CRED: Record<string, string> = {
  primary: "bg-emerald-500/15 text-emerald-300", tier1: "bg-sky-500/15 text-sky-300",
  established: "bg-indigo-500/15 text-indigo-300", secondary: "bg-slate-600/30 text-slate-300",
  social: "bg-amber-500/15 text-amber-300",
};
const SENT: Record<string, string> = { positive: "text-emerald-300", negative: "text-rose-300", mixed: "text-amber-300", neutral: "text-slate-300" };

export function Badge({ children, cls }: { children: React.ReactNode; cls: string }) {
  return <span className={`rounded px-1.5 py-0.5 text-[10px] font-medium ${cls}`}>{children}</span>;
}

function entityLink(e: string) {
  const [kind, ref] = e.split(":");
  if (kind === "company") return <Link key={e} to={`/research/${ref}`} className="rounded bg-slate-800 px-1.5 py-0.5 text-[10px] text-sky-300 hover:bg-slate-700">{ref}</Link>;
  return <span key={e} className="rounded bg-slate-800 px-1.5 py-0.5 text-[10px] text-slate-400">{kind}:{ref}</span>;
}

function LabelForm({ id, types, current }: { id: number; types: Record<string, string>; current?: { event_type: string; direction: string; entities: string[] } | null }) {
  const qc = useQueryClient();
  const [et, setEt] = useState(current?.event_type ?? "");
  const [dir, setDir] = useState(current?.direction ?? "neutral");
  const [ents, setEnts] = useState((current?.entities ?? []).join(", "));
  const m = useMutation({
    mutationFn: () => api.labelCluster(id, { event_type: et, direction: dir, entities: ents.split(",").map((s) => s.trim()).filter(Boolean) }),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["news-cluster", id] }); qc.invalidateQueries({ queryKey: ["news"] }); },
  });
  return (
    <form className="mt-2 flex flex-wrap items-center gap-2 border-t border-slate-800 pt-2" onSubmit={(e) => { e.preventDefault(); m.mutate(); }}>
      <span className="text-[11px] text-slate-500">Your label (builds the evaluation set):</span>
      <select className={INPUT} value={et} onChange={(e) => setEt(e.target.value)}>
        <option value="">event type…</option>
        {Object.keys(types).map((k) => <option key={k} value={k}>{k}</option>)}
      </select>
      <select className={INPUT} value={dir} onChange={(e) => setDir(e.target.value)}>
        {["positive", "negative", "mixed", "neutral"].map((d) => <option key={d}>{d}</option>)}
      </select>
      <input className={`${INPUT} w-44`} placeholder="NSE symbols, comma-separated" value={ents} onChange={(e) => setEnts(e.target.value)} />
      <button disabled={!et || m.isPending} className="rounded bg-slate-700 px-2 py-1 text-xs font-semibold hover:bg-slate-600 disabled:opacity-40">Save label</button>
      {m.isSuccess && <span className="text-[11px] text-emerald-300">Saved ({m.data.labelled_total} labelled)</span>}
      {m.isError && <span className="text-[11px] text-rose-300">{m.error instanceof ApiError ? m.error.message : "failed"}</span>}
    </form>
  );
}

function Detail({ id, types }: { id: number; types: Record<string, string> }) {
  const q = useQuery({ queryKey: ["news-cluster", id], queryFn: () => api.newsCluster(id) });
  if (!q.data) return <p className="text-xs text-slate-500">Loading…</p>;
  const d = q.data;
  const c = d.classifications[0];
  return (
    <div className="space-y-2 bg-slate-950/60 px-3 py-2 text-xs">
      <ul className="space-y-1">
        {d.documents.map((doc) => (
          <li key={doc.id}>
            <Badge cls={CRED[doc.credibility] ?? CRED.secondary}>{doc.credibility}</Badge>{" "}
            <a href={doc.url} target="_blank" rel="noopener noreferrer nofollow" className="text-slate-200 hover:underline">{doc.title}</a>
            <span className="text-slate-500"> · {doc.domain ?? doc.source_id} · {fmtIst(doc.published_at)}{doc.estimated ? " (time estimated)" : ""}</span>
            {doc.injection_flags.length > 0 && <span className="text-rose-300"> · injection-like text: {doc.injection_flags.join(", ")}</span>}
            {doc.summary && <p className="text-slate-500">{doc.summary}</p>}
          </li>
        ))}
      </ul>
      {c && (
        <div className="rounded border border-slate-800 p-2 text-slate-400">
          <p>{c.event_type} · <span className={SENT[c.sentiment]}>{c.sentiment}</span> · {c.novelty} · {c.scope} · {c.duration} · confidence {c.confidence.toFixed(2)}</p>
          {c.credibility_note && <p>{c.credibility_note}</p>}
          {c.dropped.length > 0 && <p className="text-amber-300">Dropped uncited mentions: {c.dropped.map((x) => x.mention).join(", ")}</p>}
          <p className="text-[10px] text-slate-600">{c.model} · {c.prompt_version} · {fmtIst(c.created_at)}</p>
        </div>
      )}
      <p className="text-slate-500">Resolver: {d.entities.map((e) => `${e.kind}:${e.ref} ("${e.mention}", ${e.method})`).join(" · ") || "no entities"}</p>
      <LabelForm id={id} types={types} current={d.label} />
    </div>
  );
}

export function ClusterList({ rows, types }: { rows: ClusterRow[]; types: Record<string, string> }) {
  const [open, setOpen] = useState<number | null>(null);
  return (
    <ul className="divide-y divide-slate-800">
      {rows.map((c) => (
        <li key={c.id} className="py-2">
          <button className="w-full text-left" onClick={() => setOpen(open === c.id ? null : c.id)}>
            <div className="flex flex-wrap items-center gap-1.5 text-xs">
              <Badge cls={CRED[c.top_credibility] ?? CRED.secondary}>{c.top_credibility}</Badge>
              <Badge cls={c.verification === "CONFIRMED" ? "bg-emerald-500/15 text-emerald-300" : "bg-amber-500/15 text-amber-300"}>{c.verification}</Badge>
              {c.injection_flagged && <Badge cls="bg-rose-500/20 text-rose-300">injection-like text</Badge>}
              {c.labelled && <Badge cls="bg-slate-700 text-slate-300">labelled</Badge>}
              <span className="text-slate-500">{fmtIst(c.last_published_at)} · {c.size} report{c.size > 1 ? "s" : ""} · {c.sources} source{c.sources > 1 ? "s" : ""}</span>
            </div>
            <p className="mt-0.5 text-sm text-slate-100">{c.headline}</p>
          </button>
          <div className="mt-1 flex flex-wrap items-center gap-1">
            {c.classification
              ? <span className="text-xs text-slate-400">{c.classification.event_type} · <span className={SENT[c.classification.sentiment]}>{c.classification.sentiment}</span> · {c.classification.scope}</span>
              : <span className="text-xs italic text-slate-500">{c.status === "unavailable" ? "classification unavailable" : "not classified"}</span>}
            {c.entities.slice(0, 8).map(entityLink)}
          </div>
          {open === c.id && <div className="mt-2"><Detail id={c.id} types={types} /></div>}
        </li>
      ))}
    </ul>
  );
}

export function NewsForSymbol({ symbol }: { symbol: string }) {
  const q = useQuery({ queryKey: ["news", "symbol", symbol], queryFn: () => api.newsClusters({ symbol, hours: "720", limit: "20" }) });
  const tax = useQuery({ queryKey: ["news-taxonomy"], queryFn: api.newsTaxonomy });
  return (
    <Card title="News (last 30 days)">
      {q.data && q.data.clusters.length === 0 && <NoData>No news clusters mention this company yet.</NoData>}
      {q.data && q.data.clusters.length > 0 && <ClusterList rows={q.data.clusters} types={tax.data?.types ?? {}} />}
    </Card>
  );
}

export function LlmUsageCard() {
  const q = useQuery({ queryKey: ["llm-status"], queryFn: api.llmStatus, refetchInterval: 60_000 });
  const src = useQuery({ queryKey: ["news-sources"], queryFn: api.newsSources, refetchInterval: 60_000 });
  const ev = useQuery({ queryKey: ["evals-latest"], queryFn: api.evalsLatest });
  const s = q.data;
  const pct = s ? Math.min(100, (s.spent_today_inr / s.daily_cap_inr) * 100) : 0;
  const pre = (ev.data?.prefilter ?? null) as null | { flagged: number; cases: number };
  return (
    <Card title="News sources & AI usage">
      <div className="space-y-3 text-xs">
        {s && (
          <div>
            <p className="text-slate-300">
              Claude ({s.model}): {s.configured ? `₹${s.spent_today_inr.toFixed(2)} of ₹${s.daily_cap_inr} today` : "not configured"}
              {s.configured && ` · ${s.pending_clusters} clusters waiting`}
            </p>
            {s.configured && (
              <div className="mt-1 h-1.5 w-full rounded bg-slate-800">
                <div className={`h-1.5 rounded ${pct >= s.soft_cap_pct ? "bg-amber-400" : "bg-sky-500"}`} style={{ width: `${pct}%` }} />
              </div>
            )}
            {s.note && <p className="mt-1 text-slate-500">{s.note}</p>}
            {Object.keys(s.by_status).length > 0 && <p className="text-slate-500">Today: {Object.entries(s.by_status).map(([k, v]) => `${k} ${v}`).join(" · ")}</p>}
          </div>
        )}
        {src.data && (
          <table className="w-full text-left">
            <thead className="uppercase text-slate-500"><tr>{["Source", "Tier", "Docs", "Last run"].map((h) => <th key={h} className="py-1 pr-2 font-medium">{h}</th>)}</tr></thead>
            <tbody className="divide-y divide-slate-800">
              {src.data.map((x) => (
                <tr key={x.id} className={x.enabled ? "" : "text-slate-600"}>
                  <td className="py-1 pr-2" title={x.note ?? ""}>{x.name}{!x.enabled && " (off)"}</td>
                  <td className="py-1 pr-2">{x.credibility}</td>
                  <td className="py-1 pr-2">{x.documents}</td>
                  <td className={`py-1 pr-2 ${x.last_run?.status === "ok" ? "text-slate-400" : "text-amber-300"}`}>
                    {x.last_run ? `${x.last_run.status} · ${fmtIst(x.last_run.at)}${x.last_run.error ? ` · ${x.last_run.error.slice(0, 60)}` : ""}` : "—"}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        <p className="text-slate-500">
          Evaluation: {pre ? `injection pre-filter flagged ${pre.flagged}/${pre.cases} payloads` : "not run yet"} · run{" "}
          <code className="text-slate-400">python -m app.cli run-evals</code> (add <code className="text-slate-400">--llm</code> to test Claude; spends credit within the cap)
        </p>
      </div>
    </Card>
  );
}
