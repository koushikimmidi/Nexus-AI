import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { api, fmtIst, type Impact, type MarketEventOut } from "../api/client";
import { Card, NoData } from "./ui";
import { Badge } from "./News";

const STATUS_CLS: Record<string, string> = {
  VALIDATED: "bg-emerald-500/15 text-emerald-300", EMPIRICAL: "bg-sky-500/15 text-sky-300",
  UNVALIDATED: "bg-slate-600/30 text-slate-300", DECAYING: "bg-amber-500/15 text-amber-300", RETIRED: "bg-slate-700 text-slate-500",
};
const PRICED: Record<string, string> = {
  NOT_YET_REFLECTED: "text-sky-300", PARTIALLY_REFLECTED: "text-indigo-300", FULLY_REFLECTED: "text-slate-400",
  OVERREACTION: "text-amber-300", CONTRADICTORY_REACTION: "text-rose-300", NO_PRICE_DATA: "text-slate-500",
};
const CONF: Record<string, string> = { high: "text-emerald-300", medium: "text-sky-300", low: "text-slate-500" };

function ImpactRow({ i }: { i: Impact }) {
  return (
    <tr className="align-top">
      <td className="py-1 pr-2"><Link to={`/research/${i.symbol}`} className="text-sky-300 hover:underline">{i.symbol}</Link></td>
      <td className="py-1 pr-2 text-slate-500">{i.order}</td>
      <td className={`py-1 pr-2 ${i.expected_direction === "positive" ? "text-emerald-300" : "text-rose-300"}`}>{i.expected_direction}</td>
      <td className="py-1 pr-2">{i.expected_move_range_pct ? `${i.expected_move_range_pct[0]}% … ${i.expected_move_range_pct[1]}%` : "unknown"} · {i.horizon_days}d</td>
      <td className={`py-1 pr-2 ${PRICED[i.priced_in_status] ?? ""}`}>{i.priced_in_status.replaceAll("_", " ").toLowerCase()}
        {i.abnormal_return_since_event_pct != null && <span className="text-slate-500"> ({i.abnormal_return_since_event_pct}%)</span>}</td>
      <td className={`py-1 pr-2 ${CONF[i.confidence]}`}>{i.confidence}</td>
      <td className="py-1 pr-2"><Badge cls={STATUS_CLS[i.rule_status ?? ""] ?? STATUS_CLS.UNVALIDATED}>{i.rule_status ?? "—"}</Badge></td>
      <td className="py-1 pr-2 text-[11px] text-slate-500">{i.relationship_path.join(" → ")}</td>
    </tr>
  );
}

export function EventCard({ e }: { e: MarketEventOut }) {
  const [all, setAll] = useState(false);
  const rows = all ? e.affected : e.affected.slice(0, 8);
  return (
    <li className="py-3">
      <div className="flex flex-wrap items-center gap-1.5 text-xs">
        <Badge cls={e.kind === "factor_shock" ? "bg-sky-500/15 text-sky-300" : "bg-indigo-500/15 text-indigo-300"}>{e.kind === "factor_shock" ? "market data" : "news"}</Badge>
        <Badge cls={e.verification === "CONFIRMED" ? "bg-emerald-500/15 text-emerald-300" : "bg-amber-500/15 text-amber-300"}>{e.verification}</Badge>
        <span className="text-slate-400">{e.event_type}</span>
        <span className="text-slate-500">· {fmtIst(e.first_published_at)}</span>
      </div>
      <p className="mt-0.5 text-sm text-slate-100">{e.headline}</p>
      {e.affected.length === 0 ? <p className="text-xs italic text-slate-500">No affected stocks found by the rules, graph or sensitivities.</p> : (
        <table className="mt-1 w-full text-left text-xs">
          <thead className="uppercase text-slate-500"><tr>{["Stock", "Ord", "Dir", "Expected", "Priced in", "Conf", "Rule", "Path"].map((h) => <th key={h} className="py-1 pr-2 font-medium">{h}</th>)}</tr></thead>
          <tbody className="divide-y divide-slate-800">{rows.map((i) => <ImpactRow key={`${i.symbol}-${i.rule_id}`} i={i} />)}</tbody>
        </table>
      )}
      {e.affected.length > 8 && <button className="mt-1 text-xs text-slate-400 hover:text-slate-200" onClick={() => setAll(!all)}>{all ? "Show fewer" : `Show all ${e.affected.length}`}</button>}
      {e.missing_data.length > 0 && <p className="mt-1 text-[11px] text-amber-300/80">Missing: {e.missing_data.join(" · ")}</p>}
    </li>
  );
}

export function AssessmentsCard() {
  const [days, setDays] = useState(7);
  const q = useQuery({ queryKey: ["assessments", days], queryFn: () => api.assessments({ days: String(days), limit: "60" }), refetchInterval: 300_000 });
  return (
    <Card title="Impact assessments" right={
      <select className="rounded border border-slate-700 bg-slate-950 px-2 py-1 text-xs" value={days} onChange={(e) => setDays(Number(e.target.value))}>
        {[7, 30, 90].map((d) => <option key={d} value={d}>{d} days</option>)}
      </select>}>
      {q.data && q.data.events.length === 0 && <NoData>No assessed events yet. Factor shocks appear once market and FRED data are stored; news events once clusters are classified (needs the Anthropic key).</NoData>}
      {q.data && q.data.events.length > 0 && <ul className="divide-y divide-slate-800">{q.data.events.map((e) => <EventCard key={e.event_id} e={e} />)}</ul>}
      <p className="mt-2 text-[10px] text-slate-600">Expected range = β ± 1.96·SE × factor move, or a validated event study's mean ± SD; unknown when neither exists. Abnormal return = stock − NIFTY 50 since the event.</p>
    </Card>
  );
}

export function RulesCard() {
  const q = useQuery({ queryKey: ["event-rules"], queryFn: api.eventRules });
  const [open, setOpen] = useState<string | null>(null);
  return (
    <Card title="Transmission rules & event studies">
      {q.data && q.data.length === 0 && <NoData>Rules load on the first impact run.</NoData>}
      <ul className="divide-y divide-slate-800 text-xs">
        {q.data?.map((r) => {
          const key = r.studies.filter((s) => s.window === "0,5");
          return (
            <li key={r.rule_id} className="py-2">
              <button className="w-full text-left" onClick={() => setOpen(open === r.rule_id ? null : r.rule_id)}>
                <Badge cls={STATUS_CLS[r.status] ?? STATUS_CLS.UNVALIDATED}>{r.status}</Badge>{" "}
                <span className="font-mono text-slate-200">{r.rule_id}</span> <span className="text-slate-500">v{r.version}</span>
                <p className="text-slate-400">{r.rationale}</p>
                <p className="text-slate-500">{r.status_reason}</p>
              </button>
              {open === r.rule_id && (
                <table className="mt-1 w-full text-left">
                  <thead className="uppercase text-slate-500"><tr>{["Group", "n", "Mean [0,+5]", "Hit", "p (BH)", "Status", "Members"].map((h) => <th key={h} className="py-1 pr-2 font-medium">{h}</th>)}</tr></thead>
                  <tbody className="divide-y divide-slate-800">
                    {key.map((s) => {
                      const gi = Number(s.group.split(":")[1]);
                      const b = s.breakdown as { status?: string; members?: number };
                      return (
                        <tr key={s.group}>
                          <td className="py-1 pr-2 text-slate-400">{r.affected[gi]?.note ?? s.group}</td>
                          <td className="py-1 pr-2">{s.n}</td>
                          <td className="py-1 pr-2">{s.mean == null ? "—" : `${(s.mean * 100).toFixed(2)}%`}</td>
                          <td className="py-1 pr-2">{s.hit_rate == null ? "—" : `${Math.round(s.hit_rate * 100)}%`}</td>
                          <td className="py-1 pr-2">{s.p_adj ?? "—"}</td>
                          <td className="py-1 pr-2">{b.status ?? "—"}</td>
                          <td className="py-1 pr-2 text-slate-500">{b.members ?? 0}</td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              )}
            </li>
          );
        })}
      </ul>
      <p className="mt-2 text-[10px] text-slate-600">Hypotheses until proven: VALIDATED needs ≥ 20 events, the expected sign and BH-adjusted p ≤ 0.10 on [0,+5] market-adjusted returns. Edit config/events/transmission_rules.yaml.</p>
    </Card>
  );
}

export function ImpactsForSymbol({ symbol }: { symbol: string }) {
  const q = useQuery({ queryKey: ["assessments", "symbol", symbol], queryFn: () => api.assessments({ days: "30", symbol }) });
  const c4 = useQuery({ queryKey: ["c4", symbol], queryFn: () => api.c4(symbol), retry: false });
  const mine = (q.data?.events ?? []).map((e) => ({ e, i: e.affected.filter((a) => a.symbol === symbol) }));
  return (
    <Card title="Event impacts on this stock (30 days)" right={c4.data && <span className="text-xs text-slate-400">C4 event alignment: <b className="text-slate-100">{c4.data.c4}</b></span>}>
      {mine.length === 0 ? <NoData>No assessed events affect this stock.</NoData> : (
        <ul className="space-y-1 text-xs">
          {mine.map(({ e, i }) => i.map((x) => (
            <li key={`${e.event_id}-${x.rule_id}`}>
              <span className="text-slate-500">{fmtIst(e.first_published_at)}</span> · {e.headline} →{" "}
              <span className={x.expected_direction === "positive" ? "text-emerald-300" : "text-rose-300"}>{x.expected_direction}</span>
              {x.expected_move_range_pct && ` ${x.expected_move_range_pct[0]}…${x.expected_move_range_pct[1]}%`} · {x.priced_in_status.replaceAll("_", " ").toLowerCase()} · {x.confidence} · {x.rule_id} ({x.rule_status})
            </li>
          )))}
        </ul>
      )}
    </Card>
  );
}
