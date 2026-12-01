import { useQuery } from "@tanstack/react-query";
import { api, fmtIst, type AgentOut, type Finding, type ScoreOut } from "../api/client";
import { Card, NoData } from "./ui";
import { Badge } from "./News";

const CLASS_CLS: Record<string, string> = {
  "High priority": "bg-emerald-500/20 text-emerald-300", Strong: "bg-sky-500/20 text-sky-300", Watchlist: "bg-indigo-500/15 text-indigo-300",
  Weak: "bg-slate-600/30 text-slate-300", Reject: "bg-rose-500/15 text-rose-300", Unscored: "bg-slate-700 text-slate-400",
};

export function ClassBadge({ c }: { c: string | null | undefined }) {
  if (!c) return null;
  return <Badge cls={CLASS_CLS[c] ?? CLASS_CLS.Unscored}>{c}</Badge>;
}

export function ScoreBreakdown({ s }: { s: ScoreOut }) {
  return (
    <div className="space-y-2 text-xs">
      <p>
        <b className="text-lg text-slate-100">{s.score ?? "—"}</b> <ClassBadge c={s.classification} />{" "}
        <span className="text-slate-500">coverage {(s.coverage * 100).toFixed(0)}% · {s.version} · {s.date}</span>
      </p>
      <table className="w-full text-left">
        <tbody className="divide-y divide-slate-800">
          {Object.entries(s.components).sort(([a], [b]) => a.localeCompare(b)).map(([k, c]) => (
            <tr key={k}>
              <td className="py-1 pr-2 text-slate-500">{k}</td>
              <td className="py-1 pr-2">{c.name}</td>
              <td className="py-1 pr-2 text-slate-500">w {c.weight}</td>
              <td className="py-1 pr-2 w-40">
                {c.value == null ? <span className="text-slate-500">unavailable</span> : (
                  <div className="flex items-center gap-2">
                    <div className="h-1.5 w-24 rounded bg-slate-800"><div className="h-1.5 rounded bg-sky-500" style={{ width: `${c.value}%` }} /></div>
                    <span>{c.value}</span>
                  </div>
                )}
              </td>
              <td className="py-1 pr-2 text-[11px] text-slate-500">{c.reason ?? ""}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="text-[10px] text-slate-600">Weights v0 (UNVALIDATED). Unavailable components' weight is redistributed and coverage shown; coverage &lt; 70% caps the class at Watchlist. A score never authorises a trade.</p>
    </div>
  );
}

function Findings({ items, label }: { items?: Finding[]; label?: string }) {
  if (!items?.length) return null;
  return (
    <div>
      {label && <p className="mt-1 text-slate-400">{label}</p>}
      <ul className="list-disc space-y-0.5 pl-4">
        {items.map((f, i) => (
          <li key={i}>
            {f.severity && <span className={f.severity === "high" ? "text-rose-300" : f.severity === "medium" ? "text-amber-300" : "text-slate-400"}>[{f.severity}] </span>}
            {f.claim} <span className="text-[10px] text-slate-500">[{f.source_refs.join(", ")}]</span>
          </li>
        ))}
      </ul>
    </div>
  );
}

export function AgentView({ o }: { o: AgentOut }) {
  if (o.status !== "ok") return <NoData>AI analysis unavailable: {o.reason}</NoData>;
  const out = o.output;
  return (
    <div className="space-y-1 text-xs text-slate-300">
      {out.recommendation && <p>Evidence is <b>{out.recommendation.replace("_", " ")}</b> · uncertainty {out.uncertainty}{out.injection_suspected && <span className="text-rose-300"> · injection-like text in sources</span>}</p>}
      <Findings items={out.findings} />
      <Findings items={out.objections} label="Objections" />
      <Findings items={out.disconfirming_evidence} label="Disconfirming evidence" />
      {!!out.invalidation_conditions?.length && <p className="text-slate-400">Invalidation: {out.invalidation_conditions.join(" · ")}</p>}
      {!!out.risks?.length && <p className="text-slate-400">Risks: {out.risks.join(" · ")}</p>}
      {!!out.missing_data?.length && <p className="text-amber-300/80">Missing: {out.missing_data.join(" · ")}</p>}
      <p className="text-[10px] text-slate-600">
        {o.agent} · {o.prompt_version} · {fmtIst(o.created_at)}{out.llm_usage && ` · ${out.llm_usage.model} ₹${out.llm_usage.cost_inr.toFixed(2)}`}
        {o.dropped_claims.length > 0 && ` · ${o.dropped_claims.length} uncited claims dropped`}{o.reason?.startsWith("cached") && " · cached"}
      </p>
    </div>
  );
}

export function StockResearchAI({ symbol }: { symbol: string }) {
  const sc = useQuery({ queryKey: ["score", symbol], queryFn: () => api.scoreFor(symbol), retry: false });
  const ra = useQuery({ queryKey: ["agent", symbol, "research_analyst"], queryFn: () => api.agentOutputs(symbol, "research_analyst") });
  const da = useQuery({ queryKey: ["agent", symbol, "devils_advocate"], queryFn: () => api.agentOutputs(symbol, "devils_advocate") });
  const pl = useQuery({ queryKey: ["plans", symbol], queryFn: () => api.plans(symbol) });
  const plan = pl.data?.[0]?.plan as Record<string, unknown> | undefined;
  return (
    <div className="grid gap-4 lg:grid-cols-2">
      <Card title="Opportunity score">
        {sc.data?.score ? <ScoreBreakdown s={sc.data.score} /> : <NoData>Not scored yet (scores are computed after the close and in each research run).</NoData>}
      </Card>
      <div className="grid gap-4">
        <Card title="Research brief (AI, cited)">
          {ra.data && ra.data.length === 0 && <NoData>No research yet: stocks are researched when they make the shortlist in a research run.</NoData>}
          {ra.data?.[0] && <AgentView o={ra.data[0]} />}
        </Card>
        <Card title="Trade setup & Devil's Advocate">
          {!plan && <NoData>No trade card: cards exist only for signals from validated strategies.</NoData>}
          {plan && (
            <div className="space-y-1 text-xs text-slate-300">
              <p>{String(plan.action)} · {String(plan.strategy)} v{String(plan.strategy_version)} · entry {String(plan.entry)} · stop {String(plan.stop_loss)} · T1 {String((plan.targets as Record<string, unknown>)?.T1 ?? "—")}</p>
              <p className="text-slate-400">qty {String(plan.quantity)} · capital ₹{String(plan.capital_required)} · max loss ₹{String(plan.max_planned_loss_inr)} · R:R after costs {String(plan.rr_after_costs)}</p>
              {(() => {
                const rd = plan.risk_decision as { approved?: boolean; approved_qty?: number; binding?: string; reasons?: string[] } | null;
                if (!rd) return <p className="text-slate-500">No risk decision on file.</p>;
                return rd.approved
                  ? <p className="text-emerald-300">Risk Engine: approved ×{rd.approved_qty} (bound by {rd.binding})</p>
                  : <p className="text-rose-300">Risk Engine: rejected — {(rd.reasons ?? []).join("; ")}</p>;
              })()}
              {(plan.devils_advocate as { status?: string; reason?: string } | undefined)?.status === "not run"
                ? <p className="text-slate-500">Devil's Advocate not run: {(plan.devils_advocate as { reason?: string }).reason}</p>
                : da.data?.[0] && <AgentView o={da.data[0]} />}
            </div>
          )}
        </Card>
      </div>
    </div>
  );
}
