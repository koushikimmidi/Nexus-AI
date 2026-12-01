import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, ApiError, fmtIst } from "../api/client";
import { Card } from "./ui";

const INPUT = "rounded border border-slate-700 bg-slate-950 px-2 py-1 text-xs";

/** Engage is one click (plus a reason). Re-arming needs a reason and your authenticator code. */
export function KillSwitchCard() {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["kill"], queryFn: api.killState, refetchInterval: 10_000 });
  const [reason, setReason] = useState("");
  const [totp, setTotp] = useState("");
  const [flatten, setFlatten] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const done = (m: string) => { setMsg(m); setReason(""); setTotp(""); qc.invalidateQueries({ queryKey: ["kill"] }); qc.invalidateQueries({ queryKey: ["paper"] }); };
  const engage = useMutation({
    mutationFn: () => api.killEngage(reason || "manual stop from dashboard", flatten ? "flatten" : "cancel_orders"),
    onSuccess: (r) => done(`Engaged. ${r.cancelled_entries} entry orders cancelled.`),
    onError: (e) => setMsg(e instanceof ApiError ? e.message : "failed"),
  });
  const rearm = useMutation({
    mutationFn: () => api.killRearm(reason, totp),
    onSuccess: () => done("Re-armed."),
    onError: (e) => setMsg(e instanceof ApiError ? e.message : "failed"),
  });
  const engaged = q.data?.engaged;
  return (
    <Card title="Kill switch" right={q.data && (
      <span className={`rounded px-2 py-0.5 text-xs font-semibold ${engaged ? "bg-rose-600 text-white" : "bg-emerald-600/20 text-emerald-300"}`}>
        {engaged ? "ENGAGED" : "armed"}
      </span>)}>
      <div className="space-y-2 text-xs">
        {q.data?.last && <p className="text-slate-500">Last: {q.data.last.action} by {q.data.last.actor} ({q.data.last.source}) {fmtIst(q.data.last.ts)}{q.data.last.reason ? ` · ${q.data.last.reason}` : ""}</p>}
        <input className={`${INPUT} w-full`} placeholder={engaged ? "Reason for re-arming" : "Reason (optional)"} value={reason} onChange={(e) => setReason(e.target.value)} />
        {!engaged ? (
          <div className="flex items-center gap-3">
            <button className="rounded bg-rose-600 px-3 py-1.5 font-semibold text-white hover:bg-rose-500 disabled:opacity-50" disabled={engage.isPending} onClick={() => engage.mutate()}>
              STOP: engage kill switch
            </button>
            <label className="flex items-center gap-1 text-slate-400">
              <input type="checkbox" checked={flatten} onChange={(e) => setFlatten(e.target.checked)} /> also exit all positions
            </label>
          </div>
        ) : (
          <div className="flex gap-2">
            <input className={`${INPUT} w-28`} placeholder="6-digit code" inputMode="numeric" value={totp} onChange={(e) => setTotp(e.target.value)} />
            <button className="rounded bg-slate-700 px-3 py-1.5 font-semibold hover:bg-slate-600 disabled:opacity-50"
              disabled={rearm.isPending || reason.length < 5 || totp.length < 6} onClick={() => rearm.mutate()}>Re-arm</button>
          </div>
        )}
        <p className="text-slate-500">Engaging cancels open entry orders and blocks new ones. Protective exits always continue. Also: Telegram /kill, CLI.</p>
        {msg && <p className="text-slate-300">{msg}</p>}
      </div>
    </Card>
  );
}
