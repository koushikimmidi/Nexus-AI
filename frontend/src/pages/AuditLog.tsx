import { Fragment, useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { api, fmtIst } from "../api/client";
import { Card, NoData, PageTitle } from "../components/ui";

const INPUT = "rounded border border-slate-700 bg-slate-950 px-2 py-1 text-xs";

export function AuditLog() {
  const [q, setQ] = useState("");
  const [entity, setEntity] = useState("");
  const [open, setOpen] = useState<number | null>(null);
  const params = Object.fromEntries(Object.entries({ q, entity }).filter(([, v]) => v));
  const rows = useQuery({ queryKey: ["audit", params], queryFn: () => api.audit(params) });
  const ents = useQuery({ queryKey: ["audit-entities"], queryFn: api.auditEntities });
  const verify = useMutation({ mutationFn: api.auditVerify });
  return (
    <>
      <PageTitle sub="Append-only and hash-chained: every row's hash depends on all earlier rows, so any edit or deletion is detectable.">Audit Log</PageTitle>
      <Card
        title="Decisions and actions"
        right={<button className="rounded bg-slate-700 px-2.5 py-1 text-xs font-semibold hover:bg-slate-600" onClick={() => verify.mutate()}>Verify chain</button>}
      >
        {verify.data && (
          <p className={`mb-2 text-xs ${verify.data.intact ? "text-emerald-300" : "text-rose-300"}`}>
            {verify.data.intact ? `Chain intact: ${verify.data.rows} rows verified` : `CHAIN BROKEN at row ${verify.data.first_broken_id}`} · {fmtIst(verify.data.checked_at)}
          </p>
        )}
        <div className="mb-3 flex gap-2">
          <input className={INPUT} placeholder="search action / actor / id" value={q} onChange={(e) => setQ(e.target.value)} />
          <select className={INPUT} value={entity} onChange={(e) => setEntity(e.target.value)}>
            <option value="">all entities</option>
            {ents.data?.map((x) => <option key={x}>{x}</option>)}
          </select>
        </div>
        {rows.data && rows.data.length === 0 && <NoData>No matching audit rows.</NoData>}
        {rows.data && rows.data.length > 0 && (
          <table className="w-full text-left text-xs">
            <thead className="uppercase text-slate-500"><tr>{["#", "Time", "Actor", "Action", "Entity", "Mode", "Hash"].map((h) => <th key={h} className="py-1 pr-2 font-medium">{h}</th>)}</tr></thead>
            <tbody className="divide-y divide-slate-800">
              {rows.data.map((a) => (
                <Fragment key={a.id}>
                  <tr className="cursor-pointer hover:bg-slate-900" onClick={() => setOpen(open === a.id ? null : a.id)}>
                    <td className="py-1 pr-2 text-slate-500">{a.id}</td>
                    <td className="py-1 pr-2 text-slate-400">{fmtIst(a.ts)}</td>
                    <td className="py-1 pr-2">{a.actor}</td>
                    <td className="py-1 pr-2 font-mono">{a.action}</td>
                    <td className="py-1 pr-2">{a.entity}{a.entity_id ? `:${a.entity_id}` : ""}</td>
                    <td className="py-1 pr-2">{a.mode}</td>
                    <td className="py-1 pr-2 font-mono text-slate-600">{a.hash}</td>
                  </tr>
                  {open === a.id && (
                    <tr><td colSpan={7} className="bg-slate-950 px-3 py-2">
                      <pre className="whitespace-pre-wrap text-[11px] text-slate-400">{JSON.stringify({ before: a.before, after: a.after }, null, 2)}</pre>
                    </td></tr>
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
