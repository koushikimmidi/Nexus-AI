import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { api, ApiError, type DeclaredRow, type GraphClaim, type SensRow } from "../api/client";
import { Card, NoData, PageTitle } from "../components/ui";
import { Badge } from "../components/News";

const INPUT = "rounded border border-slate-700 bg-slate-950 px-2 py-1 text-xs";
const BTN = "rounded bg-slate-700 px-2.5 py-1 text-xs font-semibold hover:bg-slate-600 disabled:opacity-40";

async function b64(file: File): Promise<string> {
  const bytes = new Uint8Array(await file.arrayBuffer());
  let bin = "";
  for (let i = 0; i < bytes.length; i += 0x8000) bin += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  return btoa(bin);
}

function Claims({ claims }: { claims: GraphClaim[] }) {
  return (
    <ul className="ml-3 list-disc text-[11px] text-slate-500">
      {claims.map((c) => (
        <li key={c.id}>
          <span className={c.status === "verified" ? "text-emerald-300" : c.status === "rejected" ? "text-rose-300" : "text-amber-300"}>{c.status}</span>
          {" · "}{c.source.startsWith("http") ? <a className="hover:underline" href={c.source} target="_blank" rel="noopener noreferrer nofollow">{c.source}</a> : c.source}
          {c.page ? ` p.${c.page}` : ""}{c.quote ? ` · “${c.quote}”` : ""}
        </li>
      ))}
    </ul>
  );
}

function Declared({ rows }: { rows: DeclaredRow[] }) {
  if (!rows.length) return null;
  return (
    <ul className="space-y-1">
      {rows.map((r) => (
        <li key={r.symbol}>
          <Link to={`/research/${r.symbol}`} className="text-sky-300 hover:underline">{r.symbol}</Link>
          {r.weight != null && ` · ${r.weight}${r.unit?.startsWith("pct") ? "%" : ""}`}{" "}
          <Badge cls={r.verified ? "bg-emerald-500/15 text-emerald-300" : "bg-amber-500/15 text-amber-300"}>{r.verified ? "verified" : "pending review"}</Badge>
          <Claims claims={r.claims} />
        </li>
      ))}
    </ul>
  );
}

function SensTable({ rows }: { rows: SensRow[] }) {
  return (
    <table className="w-full text-left">
      <thead className="uppercase text-slate-500"><tr>{["Stock", "β", "t", "n", "Expected", "95% range"].map((h) => <th key={h} className="py-1 pr-2 font-medium">{h}</th>)}</tr></thead>
      <tbody className="divide-y divide-slate-800">
        {rows.map((r) => (
          <tr key={r.symbol}><td className="py-1 pr-2"><Link className="text-sky-300 hover:underline" to={`/research/${r.symbol}`}>{r.symbol}</Link></td>
            <td className="py-1 pr-2">{r.beta.toFixed(3)}</td><td className="py-1 pr-2">{r.t}</td><td className="py-1 pr-2">{r.n}</td>
            <td className="py-1 pr-2">{r.expected_move_pct}%</td><td className="py-1 pr-2 text-slate-400">{r.range_pct[0]}% … {r.range_pct[1]}%</td></tr>
        ))}
      </tbody>
    </table>
  );
}

function Queries() {
  const [factor, setFactor] = useState("brent");
  const [move, setMove] = useState("6");
  const [ownerQ, setOwnerQ] = useState("");
  const [exp, setExp] = useState({ rel: "REVENUE_EXPOSURE", toType: "country", to: "usa", industry: "" });
  const [syms, setSyms] = useState("");
  const f = useMutation({ mutationFn: () => api.qFactor(factor, Number(move)) });
  const o = useMutation({ mutationFn: () => api.qOwner(ownerQ) });
  const e = useMutation({ mutationFn: () => api.qExposed(exp.rel, exp.toType, exp.to, exp.industry) });
  const s = useMutation({ mutationFn: () => api.qShared(syms) });
  return (
    <div className="grid gap-4 xl:grid-cols-2">
      <Card title="1 · A factor moved — who is sensitive, who declares exposure?">
        <form className="mb-2 flex flex-wrap gap-2" onSubmit={(ev) => { ev.preventDefault(); f.mutate(); }}>
          <select className={INPUT} value={factor} onChange={(ev) => setFactor(ev.target.value)}>
            {["brent", "usdinr", "dxy", "us10y", "nasdaq", "sp500", "vix", "nifty", "fii"].map((x) => <option key={x}>{x}</option>)}
          </select>
          <input className={`${INPUT} w-20`} value={move} onChange={(ev) => setMove(ev.target.value)} />
          <span className="self-center text-xs text-slate-500">% (pp for yields)</span>
          <button className={BTN}>Ask</button>
        </form>
        {f.data && (
          <div className="space-y-2 text-xs">
            {f.data.note && <NoData>{f.data.note}</NoData>}
            <p className="text-slate-500">{f.data.significant} of {f.data.computed_for} stocks significantly sensitive · {f.data.method}</p>
            {f.data.most_negative.length > 0 && <><p className="text-rose-300">Most negative</p><SensTable rows={f.data.most_negative} /></>}
            {f.data.most_positive.length > 0 && <><p className="text-emerald-300">Most positive</p><SensTable rows={f.data.most_positive} /></>}
            {f.data.declared.length > 0 && <><p className="text-slate-300">Declared exposure (filings)</p><Declared rows={f.data.declared} /></>}
            {f.data.disagreements.length > 0 && <p className="text-amber-300">Declared vs observed disagree: {f.data.disagreements.map((d) => `${d.symbol} (${d.issue})`).join("; ")}</p>}
          </div>
        )}
      </Card>
      <Card title="2 · Who owns this plant / brand?">
        <form className="mb-2 flex gap-2" onSubmit={(ev) => { ev.preventDefault(); o.mutate(); }}>
          <input className={`${INPUT} w-64`} placeholder="plant, facility or brand name" value={ownerQ} onChange={(ev) => setOwnerQ(ev.target.value)} />
          <button className={BTN} disabled={ownerQ.length < 2}>Ask</button>
        </form>
        {o.data && (o.data.results.length === 0 ? <NoData>{o.data.note}</NoData> : (
          <ul className="space-y-2 text-xs">{o.data.results.map((r, i) => (
            <li key={i}>{r.asset} ({r.asset_type}) → <Link className="text-sky-300 hover:underline" to={`/research/${r.owner}`}>{r.owner}</Link>{" "}
              <Badge cls={r.verified ? "bg-emerald-500/15 text-emerald-300" : "bg-amber-500/15 text-amber-300"}>{r.verified ? "verified" : "pending"}</Badge>
              {r.us_revenue && <span className="text-slate-400"> · US revenue {r.us_revenue.weight ?? "?"}%</span>}
              <Claims claims={r.claims} /></li>))}</ul>
        ))}
      </Card>
      <Card title="3 · Exposed to a country / segment / commodity">
        <form className="mb-2 flex flex-wrap gap-2" onSubmit={(ev) => { ev.preventDefault(); e.mutate(); }}>
          <select className={INPUT} value={exp.rel} onChange={(ev) => setExp({ ...exp, rel: ev.target.value })}>
            {["REVENUE_EXPOSURE", "INPUT_COST_EXPOSURE", "CURRENCY_EXPOSURE", "SUPPLIES_TO", "CUSTOMER_OF"].map((x) => <option key={x}>{x}</option>)}
          </select>
          <select className={INPUT} value={exp.toType} onChange={(ev) => setExp({ ...exp, toType: ev.target.value })}>
            {["country", "commodity", "segment", "currency", "company"].map((x) => <option key={x}>{x}</option>)}
          </select>
          <input className={`${INPUT} w-28`} value={exp.to} onChange={(ev) => setExp({ ...exp, to: ev.target.value })} />
          <input className={`${INPUT} w-36`} placeholder="industry filter (e.g. Textiles)" value={exp.industry} onChange={(ev) => setExp({ ...exp, industry: ev.target.value })} />
          <button className={BTN}>Ask</button>
        </form>
        {e.data && (
          <div className="space-y-2 text-xs">
            {e.data.note && <NoData>{e.data.note}</NoData>}
            <Declared rows={e.data.verified} />
            {e.data.pending_review.length > 0 && <><p className="text-amber-300">Pending review (not used in decisions)</p><Declared rows={e.data.pending_review} /></>}
          </div>
        )}
      </Card>
      <Card title="4 · Which holdings share a macro exposure?">
        <form className="mb-2 flex gap-2" onSubmit={(ev) => { ev.preventDefault(); s.mutate(); }}>
          <input className={`${INPUT} w-64`} placeholder="symbols (blank = paper positions)" value={syms} onChange={(ev) => setSyms(ev.target.value)} />
          <button className={BTN}>Ask</button>
        </form>
        {s.data && (
          <div className="space-y-1 text-xs">
            {s.data.note && <NoData>{s.data.note}</NoData>}
            <p className="text-slate-500">Holdings: {s.data.holdings.join(", ") || "none"} · {s.data.rule}</p>
            {s.data.empirical.map((g, i) => <p key={i}><b>{g.factor}</b> ({g.sign}): {g.members.map((m) => `${m.symbol} β ${m.beta.toFixed(2)}`).join(", ")}</p>)}
            {s.data.declared.map((g, i) => <p key={`d${i}`}>{g.relationship} → {g.to}: {g.members.join(", ")}</p>)}
            {s.data.holdings.length > 0 && !s.data.empirical.length && !s.data.declared.length && <NoData>No shared significant exposure.</NoData>}
          </div>
        )}
      </Card>
    </div>
  );
}

function Explorer() {
  const [q, setQ] = useState("");
  const [id, setId] = useState<number | null>(null);
  const hits = useQuery({ queryKey: ["graph-search", q], queryFn: () => api.graphSearch(q), enabled: q.length >= 2 });
  const ent = useQuery({ queryKey: ["graph-entity", id], queryFn: () => api.graphEntity(id!), enabled: id != null });
  return (
    <Card title="Explore">
      <input className={`${INPUT} mb-2 w-72`} placeholder="search company, industry, commodity, plant…" value={q} onChange={(e) => setQ(e.target.value)} />
      <div className="flex flex-wrap gap-1">
        {hits.data?.map((h) => <button key={h.id} onClick={() => setId(h.id)} className="rounded bg-slate-800 px-1.5 py-0.5 text-[11px] text-slate-300 hover:bg-slate-700">{h.type}:{h.key}</button>)}
      </div>
      {ent.data && (
        <div className="mt-3 space-y-2 text-xs">
          <p className="text-sm text-slate-100">{ent.data.name} <span className="text-slate-500">({ent.data.type}:{ent.data.key})</span></p>
          {ent.data.sensitivities.length > 0 && (
            <p className="text-slate-400">Sensitivities (250d): {ent.data.sensitivities.map((s) => `${s.factor} ${s.beta?.toFixed(2) ?? "—"}±${s.se?.toFixed(2) ?? "—"}`).join(" · ")}</p>
          )}
          <ul className="space-y-1">
            {ent.data.relationships.map((r) => (
              <li key={r.id}>
                <span className="text-slate-500">{r.direction === "out" ? "→" : "←"}</span> <span className="font-mono">{r.type}</span>{" "}
                {r.other && <button className="text-sky-300 hover:underline" onClick={() => setId(r.other!.id)}>{r.other.type}:{r.other.name}</button>}
                {r.weight != null && ` · ${r.weight}${r.unit?.startsWith("pct") ? "%" : ""}`}{" "}
                <Badge cls={r.verified ? "bg-emerald-500/15 text-emerald-300" : "bg-amber-500/15 text-amber-300"}>{r.verified ? "verified" : "unverified"}</Badge>
                <span className="text-slate-600"> {r.source_kind}{r.valid_to ? ` · until ${r.valid_to}` : ""}</span>
                <Claims claims={r.claims} />
              </li>
            ))}
          </ul>
        </div>
      )}
    </Card>
  );
}

function Review() {
  const qc = useQueryClient();
  const p = useQuery({ queryKey: ["pending-claims"], queryFn: api.pendingClaims });
  const m = useMutation({ mutationFn: ({ id, d }: { id: number; d: string }) => api.reviewClaim(id, d), onSuccess: () => { qc.invalidateQueries({ queryKey: ["pending-claims"] }); qc.invalidateQueries({ queryKey: ["graph-summary"] }); qc.invalidateQueries({ queryKey: ["graph-entity"] }); } });
  const [file, setFile] = useState<File | null>(null);
  const [pdf, setPdf] = useState<File | null>(null);
  const [sym, setSym] = useState("");
  const imp = useMutation({ mutationFn: async () => api.importClaims(file!.name, await b64(file!)), onSuccess: () => qc.invalidateQueries({ queryKey: ["pending-claims"] }) });
  const ext = useMutation({ mutationFn: async () => api.extractReport(sym, pdf!.name, await b64(pdf!)), onSuccess: () => qc.invalidateQueries({ queryKey: ["pending-claims"] }) });
  return (
    <Card title="Add & review exposure claims">
      <div className="space-y-2 text-xs">
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-slate-400">Claims CSV:</span>
          <input type="file" accept=".csv" className={INPUT} onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
          <button className={BTN} disabled={!file || imp.isPending} onClick={() => imp.mutate()}>Import</button>
          {imp.data && <span className="text-slate-400">{imp.data.imported}/{imp.data.rows} imported{imp.data.errors.length ? ` · ${imp.data.errors.length} errors: ${imp.data.errors.slice(0, 2).join("; ")}` : ""}</span>}
        </div>
        <p className="text-[11px] text-slate-500">Columns: from_symbol, rel_type, to_type, to_key, to_name, weight, unit, source_url, page, quote, confidence. Every row is pending until you verify it below.</p>
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-slate-400">Annual report / presentation PDF:</span>
          <input className={`${INPUT} w-24`} placeholder="symbol" value={sym} onChange={(e) => setSym(e.target.value)} />
          <input type="file" accept=".pdf" className={INPUT} onChange={(e) => setPdf(e.target.files?.[0] ?? null)} />
          <button className={BTN} disabled={!pdf || !sym || ext.isPending} onClick={() => ext.mutate()}>{ext.isPending ? "Extracting…" : "Extract with Claude"}</button>
        </div>
        {ext.isError && <p className="text-rose-300">{ext.error instanceof ApiError ? ext.error.message : "failed"}</p>}
        {ext.data && <p className="text-slate-400">{JSON.stringify(ext.data)}</p>}
        <p className="text-[11px] text-slate-500">Extraction needs the Anthropic key (budget-capped). Each claim must quote text found on the cited page or it is dropped.</p>
        <h3 className="pt-2 font-semibold uppercase text-slate-500">Pending ({p.data?.length ?? 0})</h3>
        {p.data && p.data.length === 0 && <NoData>Nothing to review.</NoData>}
        <ul className="divide-y divide-slate-800">
          {p.data?.map((c) => (
            <li key={c.claim_id} className="py-1.5">
              <b>{c.from}</b> <span className="font-mono">{c.rel_type}</span> {c.to}{c.weight != null && ` · ${c.weight}${c.unit?.startsWith("pct") ? "%" : ""}`}
              <span className="text-slate-500"> · {c.source_kind} · conf {c.confidence.toFixed(2)}</span>
              <p className="text-slate-400">“{c.quote ?? "no quote"}” — {c.source}{c.page ? ` p.${c.page}` : ""}</p>
              <div className="mt-1 flex gap-2">
                <button className="rounded bg-emerald-700/60 px-2 py-0.5 text-[11px] hover:bg-emerald-600" onClick={() => m.mutate({ id: c.claim_id, d: "verified" })}>Verify</button>
                <button className="rounded bg-rose-800/60 px-2 py-0.5 text-[11px] hover:bg-rose-700" onClick={() => m.mutate({ id: c.claim_id, d: "rejected" })}>Reject</button>
              </div>
            </li>
          ))}
        </ul>
      </div>
    </Card>
  );
}

export function KnowledgeGraph() {
  const s = useQuery({ queryKey: ["graph-summary"], queryFn: api.graphSummary });
  const sync = useMutation({ mutationFn: api.graphSync });
  return (
    <>
      <PageTitle sub="Companies, industries, indices and declared exposures, each with its source. Official classifications are verified automatically; everything else counts only after you verify it.">
        Knowledge Graph
      </PageTitle>
      <div className="grid gap-4">
        <Card title="Graph" right={<button className={BTN} onClick={() => sync.mutate()}>{sync.isSuccess ? "Queued" : "Rebuild + run studies"}</button>}>
          {s.data && (
            <p className="text-xs text-slate-400">
              Entities: {Object.entries(s.data.entities).map(([k, v]) => `${k} ${v}`).join(" · ") || "none"}<br />
              Relationships: {Object.entries(s.data.relationships).map(([k, v]) => `${k} ${v}`).join(" · ") || "none"}<br />
              Claims: {Object.entries(s.data.claims).map(([k, v]) => `${k} ${v}`).join(" · ") || "none"}
            </p>
          )}
        </Card>
        <Queries />
        <div className="grid gap-4 xl:grid-cols-2">
          <Explorer />
          <Review />
        </div>
      </div>
    </>
  );
}
