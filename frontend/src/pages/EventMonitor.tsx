import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../api/client";
import { Card, NoData, PageTitle } from "../components/ui";
import { ClusterList, LlmUsageCard } from "../components/News";
import { AssessmentsCard, RulesCard } from "../components/Impacts";

const INPUT = "rounded border border-slate-700 bg-slate-950 px-2 py-1 text-xs";

export function EventMonitor() {
  const qc = useQueryClient();
  const [hours, setHours] = useState("48");
  const [verified, setVerified] = useState(false);
  const [relevant, setRelevant] = useState(true);
  const [symbol, setSymbol] = useState("");
  const [eventType, setEventType] = useState("");
  const params: Record<string, string> = { hours, verified: String(verified), relevant: String(relevant), limit: "150" };
  if (symbol) params.symbol = symbol.toUpperCase();
  if (eventType) params.event_type = eventType;
  const q = useQuery({ queryKey: ["news", params], queryFn: () => api.newsClusters(params), refetchInterval: 120_000 });
  const tax = useQuery({ queryKey: ["news-taxonomy"], queryFn: api.newsTaxonomy });
  const fetchNow = useMutation({ mutationFn: api.newsFetch, onSuccess: () => setTimeout(() => qc.invalidateQueries({ queryKey: ["news"] }), 15_000) });
  return (
    <>
      <PageTitle sub="News clustered by story, with source credibility and verification. Unverified reports can never trigger a trade on their own. Impacts are computed by code from rules, the graph and measured sensitivities.">
        Global Event Monitor
      </PageTitle>
      <div className="mb-4 grid gap-4 xl:grid-cols-3">
        <div className="xl:col-span-2"><AssessmentsCard /></div>
        <RulesCard />
      </div>
      <div className="grid gap-4 xl:grid-cols-3">
        <div className="xl:col-span-2">
          <Card
            title={`Story clusters${q.data ? ` · ${q.data.clusters.length} shown of ${q.data.total_recent}` : ""}`}
            right={<button className="rounded bg-slate-700 px-2.5 py-1 text-xs font-semibold hover:bg-slate-600" onClick={() => fetchNow.mutate()}>
              {fetchNow.isSuccess ? "Fetching…" : "Fetch now"}</button>}
          >
            <div className="mb-3 flex flex-wrap items-center gap-2 text-xs">
              <select className={INPUT} value={hours} onChange={(e) => setHours(e.target.value)}>
                {[["6", "6 h"], ["24", "24 h"], ["48", "48 h"], ["168", "7 days"], ["720", "30 days"]].map(([v, l]) => <option key={v} value={v}>{l}</option>)}
              </select>
              <input className={`${INPUT} w-24`} placeholder="symbol" value={symbol} onChange={(e) => setSymbol(e.target.value)} />
              <select className={INPUT} value={eventType} onChange={(e) => setEventType(e.target.value)}>
                <option value="">any event type</option>
                {Object.keys(tax.data?.types ?? {}).map((k) => <option key={k}>{k}</option>)}
              </select>
              <label className="flex items-center gap-1 text-slate-400"><input type="checkbox" checked={verified} onChange={(e) => setVerified(e.target.checked)} /> confirmed only</label>
              <label className="flex items-center gap-1 text-slate-400"><input type="checkbox" checked={relevant} onChange={(e) => setRelevant(e.target.checked)} /> market-relevant only</label>
            </div>
            {q.data && q.data.clusters.length === 0 && (
              <NoData>{q.data.total_recent === 0 ? "No news fetched in this window yet. The worker polls every 15 minutes, or press Fetch now." : "Nothing matches these filters."}</NoData>
            )}
            {q.data && q.data.clusters.length > 0 && <ClusterList rows={q.data.clusters} types={tax.data?.types ?? {}} />}
          </Card>
        </div>
        <LlmUsageCard />
      </div>
    </>
  );
}
