import { Fragment, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api, fmtIst } from "../api/client";
import { Card, NoData, PageTitle } from "../components/ui";

const STATE_TONE: Record<string, string> = {
  FILLED: "text-emerald-300", PARTIAL: "text-amber-300", OPEN: "text-sky-300",
  REJECTED: "text-rose-300", CANCELLED: "text-slate-400", EXPIRED: "text-slate-500",
};

function Events({ id }: { id: string }) {
  const q = useQuery({ queryKey: ["order-events", id], queryFn: () => api.orderEvents(id) });
  if (!q.data) return <span className="text-slate-500">loading…</span>;
  return (
    <ol className="space-y-0.5 text-slate-400">
      {q.data.map((e, i) => (
        <li key={i}>{fmtIst(e.ts)} · {e.from ?? "—"} → <b className="text-slate-200">{e.to}</b>{e.detail ? ` · ${JSON.stringify(e.detail)}` : ""}</li>
      ))}
    </ol>
  );
}

export function Orders() {
  const q = useQuery({ queryKey: ["paper-orders"], queryFn: api.paperOrders, refetchInterval: 10_000 });
  const [open, setOpen] = useState<string | null>(null);
  return (
    <>
      <PageTitle sub="Every order comes from a signed Risk Engine decision (one order per decision). History below is append-only.">Orders</PageTitle>
      <Card title="Orders (paper broker)">
        {q.data && q.data.length === 0 && <NoData>No orders yet.</NoData>}
        {q.data && q.data.length > 0 && (
          <table className="w-full text-left text-xs">
            <thead className="uppercase text-slate-500">
              <tr>{["Created", "Tag", "Symbol", "Action", "Type", "Qty (filled)", "Price", "Valid for", "State", "Reason"].map((h) => <th key={h} className="py-1 pr-2 font-medium">{h}</th>)}</tr>
            </thead>
            <tbody className="divide-y divide-slate-800">
              {q.data.map((o) => (
                <Fragment key={o.intent_id}>
                  <tr className="cursor-pointer hover:bg-slate-900" onClick={() => setOpen(open === o.intent_id ? null : o.intent_id)}>
                    <td className="py-1 pr-2 text-slate-500">{fmtIst(o.created_at)}</td>
                    <td className="py-1 pr-2 font-mono">{o.tag}</td>
                    <td className="py-1 pr-2">{o.symbol}</td>
                    <td className="py-1 pr-2">{o.action}</td>
                    <td className="py-1 pr-2">{o.order_type}{o.limit_price ? ` @${o.limit_price}` : ""}{o.trigger_price ? ` trg ${o.trigger_price}` : ""}</td>
                    <td className="py-1 pr-2">{o.qty} ({o.filled_qty})</td>
                    <td className="py-1 pr-2">{o.avg_price?.toFixed(2) ?? "—"}</td>
                    <td className="py-1 pr-2">{o.valid_for_date}</td>
                    <td className={`py-1 pr-2 font-semibold ${STATE_TONE[o.state] ?? ""}`}>{o.state}</td>
                    <td className="py-1 pr-2 text-slate-400">{o.reason ?? ""}</td>
                  </tr>
                  {open === o.intent_id && (
                    <tr><td colSpan={10} className="bg-slate-950 px-3 py-2"><Events id={o.intent_id} /><p className="mt-1 text-[10px] text-slate-600">risk decision {o.decision_id}</p></td></tr>
                  )}
                </Fragment>
              ))}
            </tbody>
          </table>
        )}
      </Card>
    </>
  );
}
