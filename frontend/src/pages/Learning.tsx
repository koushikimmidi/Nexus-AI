import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { api, ApiError, fmtIst, type CalRow, type ProposalRow } from "../api/client";
import { Card, NoData, PageTitle } from "../components/ui";
import { Badge } from "../components/News";

const STATUS: Record<string, string> = {
  OK: "bg-emerald-500/15 text-emerald-300", WATCH: "bg-amber-500/15 text-amber-300",
  DEGRADED: "bg-rose-500/20 text-rose-300", INSUFFICIENT: "bg-slate-700 text-slate-400",
};
const fmt = (v: number | null | undefined, d = 2) => (v == null ? "—" : v.toFixed(d));
const pct = (v: number | null | undefined) => (v == null ? "—" : `${Math.round(v * 100)}%`);

function Proposal({ p }: { p: ProposalRow }) {
  const qc = useQueryClient();
  const [totp, setTotp] = useState("");
  const [note, setNote] = useState("");
  const m = useMutation({
    mutationFn: (decision: string) => api.decideProposal(p.id, decision, totp, note || undefined),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["proposals"] }); qc.invalidateQueries({ queryKey: ["learning-health"] }); },
  });
  const prop = p.proposal as Record<string, unknown>;
  return (
    <li className="space-y-1 py-2 text-xs">
      <p><Badge cls="bg-indigo-500/15 text-indigo-300">{p.kind.replace("_", " ")}</Badge> <b>{p.target}</b> <span className="text-slate-500">· {fmtIst(p.created_at)}</span></p>
      {p.kind === "score_weights" ? (
        <p className="text-slate-300">Proposed weights: {Object.entries((prop.proposed ?? {}) as Record<string, number>).map(([k, v]) => `${k} ${v}`).join(" · ")}
          <span className="block text-slate-500">{String(prop.deploy ?? "")}</span></p>
      ) : <p className="text-slate-300">{String(prop.from)} → <b>{String(prop.to)}</b>{prop.effect ? ` (${String(prop.effect)})` : ""}</p>}
      <p className="text-slate-500">Evidence: {Object.entries(p.evidence).filter(([k]) => !k.endsWith("_id") && k !== "proposed").map(([k, v]) => `${k} ${Array.isArray(v) ? v.join("; ") : typeof v === "object" ? JSON.stringify(v) : String(v)}`).join(" · ")}</p>
      <div className="flex flex-wrap items-center gap-2">
        <input className="w-24 rounded border border-slate-700 bg-slate-950 px-2 py-1" placeholder="6-digit code" value={totp} onChange={(e) => setTotp(e.target.value)} />
        <input className="w-56 rounded border border-slate-700 bg-slate-950 px-2 py-1" placeholder="note (optional)" value={note} onChange={(e) => setNote(e.target.value)} />
        <button disabled={totp.length !== 6 || m.isPending} onClick={() => m.mutate("approved")} className="rounded bg-emerald-700/70 px-2 py-1 font-semibold hover:bg-emerald-600 disabled:opacity-40">Approve</button>
        <button disabled={totp.length !== 6 || m.isPending} onClick={() => m.mutate("rejected")} className="rounded bg-rose-800/70 px-2 py-1 font-semibold hover:bg-rose-700 disabled:opacity-40">Reject</button>
        {m.isError && <span className="text-rose-300">{m.error instanceof ApiError ? m.error.message : "failed"}</span>}
      </div>
    </li>
  );
}

function Reliability({ pts }: { pts: { bin: string; n: number; mean_pred: number; observed: number }[] }) {
  if (!pts?.length) return null;
  return (
    <table className="mt-1 w-full text-left text-[11px]">
      <thead className="text-slate-500"><tr><th className="pr-2 font-medium">Forecast bin</th><th className="pr-2 font-medium">n</th><th className="pr-2 font-medium">Forecast</th><th className="pr-2 font-medium">Observed</th><th className="font-medium" /></tr></thead>
      <tbody>
        {pts.map((p) => (
          <tr key={p.bin}><td className="pr-2">{p.bin}</td><td className="pr-2">{p.n}</td><td className="pr-2">{pct(p.mean_pred)}</td><td className="pr-2">{pct(p.observed)}</td>
            <td className="w-32"><div className="relative h-1.5 rounded bg-slate-800">
              <div className="absolute h-1.5 rounded bg-sky-500/60" style={{ width: `${p.observed * 100}%` }} />
              <div className="absolute -top-0.5 h-2.5 w-0.5 bg-amber-300" style={{ left: `${p.mean_pred * 100}%` }} />
            </div></td></tr>
        ))}
      </tbody>
    </table>
  );
}

function CalCard({ rows }: { rows: CalRow[] }) {
  const by = (k: string) => rows.filter((r) => r.kind === k);
  const sf = rows.find((r) => r.kind === "score_forward" && r.key === "all");
  const ics = (sf?.details.information_coefficients ?? {}) as Record<string, { n_dates: number; mean: number | null; t: number | null }>;
  const deciles = (sf?.details.deciles ?? []) as { decile: number; n: number; mean_excess: number; hit_rate: number }[];
  return (
    <Card title="Calibration & predictive value">
      {rows.length === 0 ? <NoData>Not computed yet. It runs after the close (18:40 IST) or with "Run now".</NoData> : (
        <div className="space-y-4 text-xs">
          {["signal_hit", "classifier"].map((kind) => (
            <div key={kind}>
              <p className="font-semibold text-slate-300">{kind === "signal_hit" ? "Strategy hit-rate estimate vs outcomes" : "News classifier confidence vs your labels"}</p>
              {by(kind).map((r) => (
                <div key={r.key} className="mt-1">
                  <p className="text-slate-400">{r.key} · n {r.n} · Brier {fmt(r.brier, 3)}{r.details.baseline_brier != null && ` (baseline ${fmt(r.details.baseline_brier as number, 3)})`} · forecast {pct(r.mean_pred)} · observed {pct(r.hit_rate)}</p>
                  {r.details.note != null && <p className="text-slate-500">{String(r.details.note)}</p>}
                  <Reliability pts={r.details.reliability as never} />
                </div>
              ))}
            </div>
          ))}
          <div>
            <p className="font-semibold text-slate-300">Event Impact Engine: direction hit rate (horizon elapsed)</p>
            <p className="text-slate-400">{by("impact_direction").map((r) => r.n ? `${r.key} ${pct(r.hit_rate)} (n ${r.n})` : String(r.details.note ?? "")).join(" · ")}</p>
          </div>
          <div>
            <p className="font-semibold text-slate-300">Opportunity score vs forward 10-session excess return</p>
            {!sf || sf.n === 0 ? <p className="text-slate-500">{String(sf?.details.note ?? "no data")}</p> : (
              <>
                <p className="text-slate-400">n {sf.n} · overall hit rate {pct(sf.hit_rate)} · by class: {by("score_forward").filter((r) => r.key.startsWith("class:")).map((r) => `${r.key.slice(6)} ${pct(r.hit_rate)} (n ${r.n})`).join(" · ")}</p>
                <p className="mt-1 text-slate-400">Information coefficient (rank correlation with forward return; |t| ≥ 2 = real signal):</p>
                <div className="flex flex-wrap gap-2">
                  {Object.entries(ics).map(([k, v]) => (
                    <span key={k} className={`rounded px-1.5 py-0.5 ${v.t != null && Math.abs(v.t) >= 2 ? (v.mean! > 0 ? "bg-emerald-500/15 text-emerald-300" : "bg-rose-500/15 text-rose-300") : "bg-slate-800 text-slate-400"}`}>
                      {k} {fmt(v.mean, 3)} (t {fmt(v.t, 1)})
                    </span>
                  ))}
                </div>
                {deciles.length > 0 && <p className="mt-1 text-slate-500">Deciles (low → high score) mean excess: {deciles.map((d) => `${(d.mean_excess * 100).toFixed(2)}%`).join(" · ")}</p>}
              </>
            )}
          </div>
        </div>
      )}
    </Card>
  );
}

export function Learning() {
  const qc = useQueryClient();
  const pr = useQuery({ queryKey: ["proposals"], queryFn: api.proposals });
  const hl = useQuery({ queryKey: ["learning-health"], queryFn: api.learningHealth });
  const cal = useQuery({ queryKey: ["calibration"], queryFn: api.calibration });
  const out = useQuery({ queryKey: ["outcomes"], queryFn: () => api.learningOutcomes(180) });
  const run = useMutation({ mutationFn: api.learningRun, onSuccess: () => setTimeout(() => qc.invalidateQueries(), 4000) });
  const open = pr.data?.proposed ?? [];
  const decided = [...(pr.data?.approved ?? []), ...(pr.data?.rejected ?? [])];
  return (
    <>
      <PageTitle sub="How well NEXUS's forecasts match what happened, which strategies are degrading, and what it proposes to change. Nothing changes without your approval and authenticator code.">
        Learning Loop
      </PageTitle>
      <div className="grid gap-4 xl:grid-cols-2">
        <Card title={`Proposals (${open.length} open)`} right={<button className="rounded bg-slate-700 px-2.5 py-1 text-xs font-semibold hover:bg-slate-600" onClick={() => run.mutate()}>{run.isSuccess ? "Running…" : "Run now"}</button>}>
          {open.length === 0 ? <NoData>No open proposals.</NoData> : <ul className="divide-y divide-slate-800">{open.map((p) => <Proposal key={p.id} p={p} />)}</ul>}
          {decided.length > 0 && <p className="mt-2 text-[11px] text-slate-500">Decided: {decided.slice(0, 8).map((p) => `#${p.id} ${p.target} ${p.status} by ${p.decided_by}`).join(" · ")}</p>}
        </Card>
        <Card title="Strategy health (paper vs backtest)">
          {hl.data && hl.data.strategies.length === 0 && <NoData>Not computed yet.</NoData>}
          {hl.data && hl.data.strategies.length > 0 && (
            <table className="w-full text-left text-xs">
              <thead className="uppercase text-slate-500"><tr>{["Strategy", "State", "Health", "Paper n · R", "Backtest n · R", "p", "Losses"].map((h) => <th key={h} className="py-1 pr-2 font-medium">{h}</th>)}</tr></thead>
              <tbody className="divide-y divide-slate-800">
                {hl.data.strategies.map((s) => (
                  <tr key={s.strategy} className="align-top" title={s.reasons.join("\n")}>
                    <td className="py-1 pr-2"><Link to="/strategies" className="text-sky-300 hover:underline">{s.strategy}</Link></td>
                    <td className="py-1 pr-2 text-slate-400">{s.state}</td>
                    <td className="py-1 pr-2"><Badge cls={STATUS[s.status] ?? STATUS.INSUFFICIENT}>{s.status}</Badge></td>
                    <td className="py-1 pr-2">{s.n_live} · {fmt(s.mean_r_live)}</td>
                    <td className="py-1 pr-2">{s.n_backtest} · {fmt(s.mean_r_backtest)}</td>
                    <td className="py-1 pr-2">{fmt(s.p_degraded, 3)}</td>
                    <td className="py-1 pr-2">{s.consecutive_losses}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          {hl.data?.input_drift?.components && (
            <p className="mt-2 text-xs text-slate-400">Input drift (PSI, latest day vs 60 days): {Object.entries(hl.data.input_drift.components).map(([k, v]) => `${k} ${v.psi == null ? "—" : v.psi.toFixed(2)}${v.flag && v.flag !== "stable" ? ` (${v.flag})` : ""}`).join(" · ")}</p>
          )}
        </Card>
      </div>
      <div className="mt-4 grid gap-4 xl:grid-cols-2">
        <CalCard rows={cal.data ?? []} />
        <Card title="Signal outcomes (180 days)">
          {out.data && out.data.length === 0 && <NoData>No signals yet. Only validated strategies produce them.</NoData>}
          {out.data && out.data.length > 0 && (
            <table className="w-full text-left text-xs">
              <thead className="uppercase text-slate-500"><tr>{["Date", "Stock", "Strategy", "Risk", "Kind", "Result", "R", "MAE/MFE", "p̂"].map((h) => <th key={h} className="py-1 pr-2 font-medium">{h}</th>)}</tr></thead>
              <tbody className="divide-y divide-slate-800">
                {out.data.map((o) => (
                  <tr key={o.signal_id}>
                    <td className="py-1 pr-2">{o.date}</td>
                    <td className="py-1 pr-2"><Link className="text-sky-300 hover:underline" to={`/research/${o.symbol}`}>{o.symbol}</Link></td>
                    <td className="py-1 pr-2 text-slate-400">{o.strategy}</td>
                    <td className="py-1 pr-2">{o.accepted ? "approved" : "rejected"}</td>
                    <td className="py-1 pr-2 text-slate-400">{o.kind}</td>
                    <td className={`py-1 pr-2 ${o.hit ? "text-emerald-300" : o.status === "final" ? "text-rose-300" : "text-slate-500"}`}>{o.status === "final" ? o.exit_reason : o.status}</td>
                    <td className="py-1 pr-2">{fmt(o.r)}</td>
                    <td className="py-1 pr-2 text-slate-400">{fmt(o.mae_r)} / {fmt(o.mfe_r)}</td>
                    <td className="py-1 pr-2 text-slate-400">{pct(o.p_hat)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          <p className="mt-2 text-[10px] text-slate-600">Rejected or unfilled signals are evaluated as counterfactuals from daily bars (stop before target when both are touched); they never enter the live performance figures.</p>
        </Card>
      </div>
    </>
  );
}
