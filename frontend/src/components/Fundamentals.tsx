import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { api, fmtIst, type EarningsRow, type FundamentalsOut, type Num } from "../api/client";
import { Card, NoData } from "./ui";

const cr = (v: unknown) => (typeof v === "number" ? (v / 1e7).toLocaleString("en-IN", { maximumFractionDigits: 1 }) : "—");
const pct = (v: Num | undefined, d = 1) => (v == null ? "—" : `${(v * 100).toFixed(d)}%`);
const num = (v: unknown, d = 2) => (typeof v === "number" ? v.toFixed(d) : "—");
const tone = (v: Num | undefined) => (v == null ? "" : v > 0 ? "text-emerald-300" : v < 0 ? "text-rose-300" : "");

const RATIOS: [string, string, (v: Num) => string][] = [
  ["roe", "ROE", (v) => pct(v)], ["roce", "ROCE", (v) => pct(v)], ["roa", "ROA", (v) => pct(v)],
  ["ebitda_margin", "EBITDA margin (TTM)", (v) => pct(v)], ["pat_margin", "PAT margin (TTM)", (v) => pct(v)],
  ["revenue_cagr_3y", "Revenue CAGR 3y", (v) => pct(v)], ["pat_cagr_3y", "PAT CAGR 3y", (v) => pct(v)],
  ["cfo_pat_3y", "CFO / PAT (3y)", (v) => num(v)], ["debt_equity", "Debt / equity", (v) => num(v)],
  ["net_debt_ebitda", "Net debt / EBITDA", (v) => num(v)], ["interest_coverage", "Interest coverage", (v) => num(v, 1)],
  ["current_ratio", "Current ratio", (v) => num(v)], ["receivable_days", "Receivable days", (v) => num(v, 0)],
  ["inventory_days", "Inventory days", (v) => num(v, 0)], ["pe", "P/E (TTM)", (v) => num(v, 1)],
  ["pb", "P/B", (v) => num(v, 2)], ["ev_ebitda", "EV / EBITDA", (v) => num(v, 1)], ["peg", "PEG", (v) => num(v)],
  ["fcf_yield", "FCF yield", (v) => pct(v)],
];

function Quality({ f }: { f: FundamentalsOut }) {
  const s = f.snapshot;
  if (!s) return <Card title="Fundamentals & forensic"><NoData>No snapshot yet. Import results (Data Health → Import) and it is computed automatically.</NoData></Card>;
  const fo = s.forensic as Record<string, Num | Record<string, boolean | null>>;
  const crit = (fo.piotroski_criteria ?? {}) as Record<string, boolean | null>;
  const c5c = (s.c5_components ?? {}) as Record<string, unknown>;
  const c7c = (s.c7_components ?? {}) as Record<string, unknown>;
  return (
    <Card title={`Fundamentals & forensic · ${s.as_of}`} right={<span className="text-xs text-slate-500">{f.basis} · {s.formula_version}</span>}>
      <div className="space-y-3 text-xs">
        <div className="flex flex-wrap gap-4">
          <p><span className="text-slate-500">C5 quality/forensic/valuation:</span> <b className="text-slate-100">{num(s.c5, 1)}</b>
            <span className="text-slate-500"> ({["quality", "forensic", "valuation"].map((k) => `${k} ${num(c5c[k], 0)}`).join(" · ")})</span></p>
          <p><span className="text-slate-500">C7 institutional:</span> <b className="text-slate-100">{num(s.c7, 1)}</b>
            <span className="text-slate-500"> ({["deals", "promoter"].map((k) => `${k} ${num(c7c[k], 0)}`).join(" · ")})</span></p>
        </div>
        <dl className="grid grid-cols-1 gap-x-6 gap-y-1 sm:grid-cols-2">
          {RATIOS.map(([k, label, f]) => (
            <div key={k} className="flex justify-between gap-2"><dt className="text-slate-500">{label}</dt><dd>{f(s.ratios[k] ?? null)}</dd></div>
          ))}
        </dl>
        <div className="rounded border border-slate-800 p-2">
          <p>
            Piotroski F <b>{fo.piotroski == null ? "—" : String(fo.piotroski)}</b>/9 ·
            Beneish M <b className={typeof fo.beneish_m === "number" && fo.beneish_m > -1.78 ? "text-amber-300" : ""}>{num(fo.beneish_m, 2)}</b> ·
            Altman Z <b className={typeof fo.altman_z === "number" && fo.altman_z < 1.8 ? "text-amber-300" : ""}>{num(fo.altman_z, 2)}</b> ·
            Accruals {num(fo.accruals, 3)}
          </p>
          {Object.keys(crit).length > 0 && (
            <p className="mt-1 text-slate-500">
              {Object.entries(crit).map(([k, v]) => `${v === null ? "?" : v ? "✓" : "✗"} ${k.replaceAll("_", " ")}`).join(" · ")}
            </p>
          )}
          <p className="mt-1 text-[10px] text-slate-600">Thresholds: Beneish &gt; −1.78 suggests possible manipulation; Altman &lt; 1.8 distress zone; Piotroski ≤ 3 weak.</p>
        </div>
        {[...s.notes, ...((c5c.notes as string[]) ?? []), ...((c7c.notes as string[]) ?? [])].length > 0 && (
          <ul className="list-disc pl-4 text-slate-500">{[...s.notes, ...((c5c.notes as string[]) ?? []), ...((c7c.notes as string[]) ?? [])].map((n) => <li key={n}>{n}</li>)}</ul>
        )}
        {f.restated_values > 0 && <p className="text-amber-300">{f.restated_values} restated values on file: each date uses the version public at that time.</p>}
      </div>
    </Card>
  );
}

function Results({ f }: { f: FundamentalsOut }) {
  const e = f.earnings;
  const rows: EarningsRow[] = e.results.slice(0, 8);
  return (
    <Card title="Results & market reaction">
      {rows.length === 0 ? <NoData>No quarterly results imported.</NoData> : (
        <>
          <table className="w-full text-left text-xs">
            <thead className="uppercase text-slate-500">
              <tr>{["Quarter", "Published", "Revenue ₹Cr", "YoY", "PAT ₹Cr", "YoY", "EPS", "Reaction", "vs NIFTY", "20d drift"].map((h, i) => <th key={i} className="py-1 pr-2 font-medium">{h}</th>)}</tr>
            </thead>
            <tbody className="divide-y divide-slate-800">
              {rows.map((r) => (
                <tr key={r.quarter_end}>
                  <td className="py-1 pr-2">{r.quarter_end}</td>
                  <td className="py-1 pr-2 text-slate-400">{fmtIst(r.published_at)}</td>
                  <td className="py-1 pr-2">{cr(r.revenue)}</td><td className={`py-1 pr-2 ${tone(r.revenue_yoy)}`}>{pct(r.revenue_yoy)}</td>
                  <td className="py-1 pr-2">{cr(r.pat)}</td><td className={`py-1 pr-2 ${tone(r.pat_yoy)}`}>{pct(r.pat_yoy)}</td>
                  <td className="py-1 pr-2">{num(r.eps)}</td>
                  <td className={`py-1 pr-2 ${tone(r.reaction)}`}>{pct(r.reaction)}</td>
                  <td className={`py-1 pr-2 ${tone(r.reaction_excess)}`}>{pct(r.reaction_excess)}</td>
                  <td className={`py-1 pr-2 ${tone(r.drift_20d)}`}>{pct(r.drift_20d)}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="mt-2 text-xs text-slate-400">
            Average reaction {pct(e.summary.reaction?.mean)} over {e.summary.reaction?.n ?? 0} results
            ({e.summary.reaction?.positive_share == null ? "—" : `${Math.round(e.summary.reaction.positive_share * 100)}% up`}) ·
            20-day drift {pct(e.summary.drift_20d?.mean)} · consensus: {e.consensus}
          </p>
          <p className="text-[10px] text-slate-600">{e.note} Reaction = first session after publication (after 15:30 IST → next day).</p>
        </>
      )}
    </Card>
  );
}

function Ownership({ f }: { f: FundamentalsOut }) {
  const quarters = Array.from(new Set(f.shareholding.map((s) => s.quarter_end))).slice(0, 4);
  const cats = Array.from(new Set(f.shareholding.map((s) => s.category)));
  const cell = (q: string, c: string) => f.shareholding.find((s) => s.quarter_end === q && s.category === c);
  return (
    <Card title="Ownership & deals">
      <div className="space-y-3 text-xs">
        {quarters.length === 0 ? <NoData>No shareholding pattern imported.</NoData> : (
          <table className="w-full text-left">
            <thead className="uppercase text-slate-500"><tr><th className="py-1 pr-2 font-medium">Holder</th>{quarters.map((q) => <th key={q} className="py-1 pr-2 font-medium">{q}</th>)}</tr></thead>
            <tbody className="divide-y divide-slate-800">
              {cats.map((c) => (
                <tr key={c}><td className="py-1 pr-2">{c}</td>
                  {quarters.map((q) => { const x = cell(q, c); return <td key={q} className="py-1 pr-2">{x ? `${x.pct.toFixed(2)}%${x.pledged_pct ? ` (pledged ${x.pledged_pct}%)` : ""}` : "—"}</td>; })}
                </tr>
              ))}
            </tbody>
          </table>
        )}
        {f.deals.length === 0 ? <NoData>No bulk/block deals on file.</NoData> : (
          <ul className="space-y-0.5 text-slate-400">
            {f.deals.slice(0, 10).map((d, i) => (
              <li key={i}><span className={d.side === "BUY" ? "text-emerald-300" : "text-rose-300"}>{d.side}</span> {d.qty.toLocaleString("en-IN")} @ {d.price} · {d.type} · {d.client} · {d.date}</li>
            ))}
          </ul>
        )}
      </div>
    </Card>
  );
}

function Events({ f }: { f: FundamentalsOut }) {
  return (
    <Card title="Events & restrictions">
      <div className="space-y-2 text-xs">
        <p>
          Next results:{" "}
          {f.next_results ? <b className={f.next_results.trading_days <= 3 ? "text-amber-300" : ""}>{f.next_results.date} (in {f.next_results.trading_days} trading days{f.next_results.exact ? "" : ", approx."})</b> : <span className="text-slate-500">no date on file</span>}
        </p>
        <p>
          Surveillance:{" "}
          {f.surveillance.length ? <b className="text-rose-300">{f.surveillance.join(", ")}</b>
            : <span className="text-slate-400">not listed{f.surveillance_lists_loaded.length ? ` (checked ${f.surveillance_lists_loaded.join(", ")})` : " (no lists imported yet: unknown)"}</span>}
        </p>
        {f.events.length > 0 && (
          <ul className="space-y-0.5 text-slate-400">{f.events.slice(0, 10).map((e, i) => <li key={i}>{e.date} · {e.type}{e.purpose ? ` · ${e.purpose}` : ""}</li>)}</ul>
        )}
      </div>
    </Card>
  );
}

export function FundamentalsSection({ symbol }: { symbol: string }) {
  const q = useQuery({ queryKey: ["fundamentals", symbol], queryFn: () => api.fundamentals(symbol), retry: false });
  if (q.isLoading) return <NoData>Loading fundamentals…</NoData>;
  if (!q.data) return null;
  return (
    <>
      <div className="grid gap-4 lg:grid-cols-2">
        <Quality f={q.data} />
        <div className="grid gap-4"><Events f={q.data} /><Ownership f={q.data} /></div>
      </div>
      <Results f={q.data} />
    </>
  );
}

export function UpcomingEventsCard() {
  const q = useQuery({ queryKey: ["events-calendar", 14], queryFn: () => api.eventsCalendar(14), refetchInterval: 600_000 });
  const ev = q.data?.events ?? [];
  const mine = ev.filter((e) => e.held || e.watchlisted);
  return (
    <Card title="Upcoming events (14 days)">
      {q.data && q.data.loaded === 0 && <NoData>No corporate events imported yet (Data Health → Import).</NoData>}
      {q.data && q.data.loaded > 0 && ev.length === 0 && <NoData>Nothing in the next 14 days.</NoData>}
      {ev.length > 0 && (
        <ul className="space-y-0.5 text-xs">
          {(mine.length ? mine : ev).slice(0, 12).map((e, i) => (
            <li key={i} className={e.held ? "text-amber-300" : "text-slate-300"}>
              {e.date} · <Link className="hover:underline" to={`/research/${e.symbol}`}>{e.symbol}</Link> · {e.type}
              {e.held && " · HELD"}{e.watchlisted && !e.held && " · watchlist"}
            </li>
          ))}
          {mine.length > 0 && ev.length > mine.length && <li className="text-slate-500">+{ev.length - mine.length} events for other stocks</li>}
        </ul>
      )}
    </Card>
  );
}

export function FlowsCard() {
  const q = useQuery({ queryKey: ["flows", 30], queryFn: () => api.flows(30) });
  const cash = (q.data?.series ?? []).filter((s) => s.segment === "CASH");
  const days = Array.from(new Set(cash.map((s) => s.date))).slice(-10).reverse();
  const get = (d: string, c: string) => cash.find((s) => s.date === d && s.category === c);
  return (
    <Card title="FII / DII cash flows (₹ Cr, end of day)">
      {q.data && cash.length === 0 && (
        <NoData>{q.data.latest_on_file ? `No FII/DII data in the last 30 days (latest on file: ${q.data.latest_on_file}).` : "No FII/DII files imported yet (Data Health → Import)."}</NoData>
      )}
      {cash.length > 0 && q.data && (
        <>
          <p className="mb-2 text-xs text-slate-400">30-day net: {Object.entries(q.data.net_totals_cr).map(([k, v]) => <span key={k} className={`mr-3 ${tone(v)}`}>{k} {v.toLocaleString("en-IN")}</span>)}</p>
          <table className="w-full text-left text-xs">
            <thead className="uppercase text-slate-500"><tr>{["Date", "FII net", "DII net", "Status"].map((h) => <th key={h} className="py-1 pr-2 font-medium">{h}</th>)}</tr></thead>
            <tbody className="divide-y divide-slate-800">
              {days.map((d) => {
                const f = get(d, "FII"), di = get(d, "DII");
                return (
                  <tr key={d}><td className="py-1 pr-2">{d}</td>
                    <td className={`py-1 pr-2 ${tone(f?.net_cr ?? null)}`}>{f ? f.net_cr.toLocaleString("en-IN") : "—"}</td>
                    <td className={`py-1 pr-2 ${tone(di?.net_cr ?? null)}`}>{di ? di.net_cr.toLocaleString("en-IN") : "—"}</td>
                    <td className="py-1 pr-2 text-slate-500">{[f?.status, di?.status].filter(Boolean)[0]}</td></tr>
                );
              })}
            </tbody>
          </table>
          <p className="mt-1 text-[10px] text-slate-600">{q.data.note}</p>
        </>
      )}
    </Card>
  );
}
