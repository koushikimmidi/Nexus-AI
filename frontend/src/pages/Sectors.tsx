import { useQuery } from "@tanstack/react-query";
import { api } from "../api/client";
import { Card, NoData, PageTitle } from "../components/ui";
import { RrgScatter } from "../components/charts";

const pct = (v: number | null) => (v == null ? "—" : `${v > 0 ? "+" : ""}${v.toFixed(2)}%`);
const tone = (v: number | null) => (v == null ? "" : v >= 0 ? "text-emerald-300" : "text-rose-300");

export function Sectors() {
  const q = useQuery({ queryKey: ["sectors"], queryFn: api.sectors, refetchInterval: 300_000 });
  const d = q.data;
  const pts = (d?.sectors ?? [])
    .filter((s) => s.rs_ratio != null && s.rs_momentum != null)
    .map((s) => ({ sector: s.sector, x: s.rs_ratio!, y: s.rs_momentum!, quadrant: s.quadrant, tail: s.tail.slice(-6, -1) }));

  return (
    <>
      <PageTitle sub="Sector indices vs NIFTY 50 on end-of-day data. Themes (news-driven) arrive with the event engine in Phase 11.">
        Sector & Theme Hub
      </PageTitle>
      <div className="grid gap-4">
        <Card title={`Sector rotation${d?.date ? ` · ${d.date}` : ""}`}>
          {!d?.date && <NoData>No sector metrics yet. Needs sector index history from the Kite backfill; computed post-market.</NoData>}
          {pts.length > 0 && (
            <>
              <RrgScatter points={pts} />
              <p className="mt-2 text-xs text-slate-500">{d?.method}. Tails show the last 5 sessions (hover a sector to highlight its path). Not JdK's proprietary RRG formula.</p>
            </>
          )}
        </Card>

        {d && d.sectors.length > 0 && (
          <Card title="Sector performance">
            <div className="overflow-auto">
              <table className="w-full text-left text-xs">
                <thead className="uppercase text-slate-500">
                  <tr>
                    {["Sector", "Quadrant", "1D", "1W", "1M", "3M", "6M", "RS-ratio", "RS-mom"].map((h) => (
                      <th key={h} className="py-1.5 pr-3 font-medium">{h}</th>
                    ))}
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-800">
                  {[...d.sectors].sort((a, b) => (b.ret_20 ?? -1e9) - (a.ret_20 ?? -1e9)).map((s) => (
                    <tr key={s.sector}>
                      <td className="py-1.5 pr-3 font-semibold text-slate-200">{s.sector}</td>
                      <td className="py-1.5 pr-3 text-slate-300">{s.quadrant ?? "—"}</td>
                      {[s.ret_1, s.ret_5, s.ret_20, s.ret_60, s.ret_120].map((v, i) => (
                        <td key={i} className={`py-1.5 pr-3 ${tone(v)}`}>{pct(v)}</td>
                      ))}
                      <td className="py-1.5 pr-3">{s.rs_ratio?.toFixed(2) ?? "—"}</td>
                      <td className="py-1.5 pr-3">{s.rs_momentum?.toFixed(2) ?? "—"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Card>
        )}

        <Card title={`Industry breadth (NIFTY 500 industries)${d?.industries_date ? ` · ${d.industries_date}` : ""}`}>
          {d && d.industries.length === 0 && <NoData>No industry breadth yet. Needs the NIFTY 500 constituent file (with its Industry column) and daily history.</NoData>}
          {d && d.industries.length > 0 && (
            <table className="w-full text-left text-xs">
              <thead className="uppercase text-slate-500">
                <tr>
                  <th className="py-1.5 font-medium">Industry</th>
                  <th className="py-1.5 text-right font-medium">Members</th>
                  <th className="py-1.5 text-right font-medium">% above 50-DMA</th>
                  <th className="py-1.5 text-right font-medium">Avg 1M return</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800">
                {d.industries.map((i) => (
                  <tr key={i.industry}>
                    <td className="py-1.5 text-slate-200">{i.industry}</td>
                    <td className="py-1.5 text-right">{i.members}</td>
                    <td className="py-1.5 text-right">{i.pct_above_50dma?.toFixed(1) ?? "—"}</td>
                    <td className={`py-1.5 text-right ${tone(i.avg_ret_20_pct)}`}>{pct(i.avg_ret_20_pct)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </Card>
      </div>
    </>
  );
}
