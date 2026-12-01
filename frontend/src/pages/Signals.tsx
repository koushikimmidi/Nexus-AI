import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { api } from "../api/client";
import { Card, NoData, PageTitle } from "../components/ui";

export function Signals() {
  const q = useQuery({ queryKey: ["signals"], queryFn: api.signals, refetchInterval: 60_000 });
  return (
    <>
      <PageTitle sub="Every signal with its trade plan, the Risk Engine's verdict (and why), and what happened to the order. Rejected signals are kept on purpose.">
        Signals
      </PageTitle>
      <Card title="All signals">
        {q.data && q.data.length === 0 && (
          <NoData>No signals yet. Only strategies in OOS_VALIDATED state or later produce them; none qualify yet.</NoData>
        )}
        {q.data && q.data.length > 0 && (
          <table className="w-full text-left text-xs">
            <thead className="uppercase text-slate-500">
              <tr>{["Date", "Symbol", "Action", "Strategy", "Plan", "Risk verdict", "Order"].map((h) => <th key={h} className="py-1 pr-2 font-medium">{h}</th>)}</tr>
            </thead>
            <tbody className="divide-y divide-slate-800">
              {q.data.map((s) => (
                <tr key={s.signal_id} className="align-top">
                  <td className="py-1 pr-2">{s.date}</td>
                  <td className="py-1 pr-2"><Link to={`/research/${s.symbol}`} className="text-sky-300 hover:underline">{s.symbol}</Link></td>
                  <td className="py-1 pr-2">{s.action}</td>
                  <td className="py-1 pr-2 text-slate-400">{s.strategy}</td>
                  <td className="py-1 pr-2 text-slate-400">
                    limit {String(s.plan.limit)} · stop {Number(s.plan.stop).toFixed(2)} · target {s.plan.target ? Number(s.plan.target).toFixed(2) : "trailing"}
                  </td>
                  <td className="py-1 pr-2">
                    {!s.risk ? "—" : s.risk.approved ? (
                      <span className="text-emerald-300">approved ×{s.risk.qty} (bound by {s.risk.binding}) · cfg v{s.risk.config_version}</span>
                    ) : (
                      <span className="text-rose-300">rejected: {s.risk.reasons.join("; ")}</span>
                    )}
                  </td>
                  <td className="py-1 pr-2">{s.order ? `${s.order.state} ${s.order.filled_qty}/${s.order.qty}${s.order.avg_price ? ` @ ${s.order.avg_price.toFixed(2)}` : ""}` : "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Card>
    </>
  );
}
