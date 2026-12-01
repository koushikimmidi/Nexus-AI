import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, ApiError, fmtIst, fmtTimeIst, inr, type ApprovalOut, type Mode } from "../api/client";
import { Card, NoData, PageTitle } from "../components/ui";

const INPUT = "rounded border border-slate-700 bg-slate-950 px-2 py-1 text-xs";
const BTN = "rounded px-3 py-1.5 text-xs font-semibold disabled:opacity-50";
const STATE_TONE: Record<string, string> = {
  FILLED: "text-emerald-300", PARTIAL: "text-amber-300", OPEN: "text-sky-300", UNKNOWN: "text-amber-300",
  REJECTED: "text-rose-300", CANCELLED: "text-slate-400", EXPIRED: "text-slate-500",
};

function errText(e: unknown): string {
  return e instanceof ApiError ? e.message : "failed";
}

/** Readiness: every gate for ASSISTED mode, plus the two things only you can record (static IP, compliance review). */
function Readiness() {
  const qc = useQueryClient();
  const s = useQuery({ queryKey: ["live-status"], queryFn: api.liveStatus, refetchInterval: 30_000 });
  const [ip, setIp] = useState("");
  const [totp, setTotp] = useState("");
  const [msg, setMsg] = useState<string | null>(null);
  const ack = useMutation({
    mutationFn: (v: { kind: "static_ip" | "compliance_review"; value: string }) => api.liveAcknowledge(v.kind, v.value, totp),
    onSuccess: () => { setMsg("Recorded."); setTotp(""); qc.invalidateQueries({ queryKey: ["live-status"] }); },
    onError: (e) => setMsg(errText(e)),
  });
  const recon = useMutation({
    mutationFn: api.liveReconcile,
    onSuccess: (r) => { setMsg(r.ok ? "Reconciled: clean." : `Reconciliation issues: ${r.issues.join("; ")}`); qc.invalidateQueries({ queryKey: ["live-status"] }); },
    onError: (e) => setMsg(errText(e)),
  });
  const d = s.data;
  if (!d) return <Card title="Live readiness"><NoData>loading…</NoData></Card>;
  const acks = d.acknowledgements;
  return (
    <Card title="Live readiness (ASSISTED mode)" right={
      <span className={`rounded px-2 py-0.5 text-xs font-semibold ${d.assisted_unmet.length ? "bg-amber-500/20 text-amber-300" : "bg-emerald-600/20 text-emerald-300"}`}>
        {d.assisted_unmet.length ? `${d.assisted_unmet.length} gate(s) open` : "all gates pass"}
      </span>}>
      <div className="space-y-3 text-xs">
        <p className="text-slate-400">
          Mode <b className="text-slate-200">{d.mode}</b> · live capital cap{" "}
          <b className="text-slate-200">{d.capital_cap ? inr(d.capital_cap) : "not set"}</b>
          {d.equity != null && <> · NEXUS live equity <b className="text-slate-200">{inr(d.equity)}</b></>}
          {" "}· limits: {d.limits.live_risk_per_trade_pct}%/trade, ≤ {d.limits.live_max_open_positions} positions,
          ≤ {d.limits.live_max_entries_per_day} entries/day, loss {d.limits.live_max_daily_loss_pct}% day /
          {" "}{d.limits.live_max_weekly_loss_pct}% week, drawdown {d.limits.live_max_drawdown_pct}% (any breach → PAPER)
        </p>
        {d.assisted_unmet.length > 0 && (
          <ul className="list-disc space-y-0.5 pl-5 text-amber-200">{d.assisted_unmet.map((u) => <li key={u}>{u}</li>)}</ul>
        )}
        <p className="text-slate-500">
          Switch modes in the "Operating mode" card above (your code is required). The capital cap is set in Risk Centre → configuration
          (<code>live_capital_cap_inr</code>). Strategies become LIVE_ELIGIBLE in the Strategy Laboratory once their paper gates pass.
        </p>
        <div className="grid gap-2 md:grid-cols-2">
          <div className="rounded border border-slate-800 p-2">
            <div className="mb-1 text-slate-400">Static IP registered in the Kite developer console</div>
            {acks.static_ip && <div className="mb-1 text-slate-300">Recorded: <b>{acks.static_ip.value}</b> ({fmtIst(acks.static_ip.ts)})</div>}
            <input className={`${INPUT} w-40`} placeholder="e.g. 203.0.113.7" value={ip} onChange={(e) => setIp(e.target.value)} />
            <button className={`${BTN} ml-2 bg-slate-700 hover:bg-slate-600`} disabled={!ip || totp.length < 6 || ack.isPending}
              onClick={() => ack.mutate({ kind: "static_ip", value: ip })}>Record IP</button>
          </div>
          <div className="rounded border border-slate-800 p-2">
            <div className="mb-1 text-slate-400">Compliance checklist (docs/COMPLIANCE_CHECKLIST.md) reviewed</div>
            {acks.compliance_review && <div className="mb-1 text-slate-300">Recorded {fmtIst(acks.compliance_review.ts)} by {acks.compliance_review.actor}</div>}
            <button className={`${BTN} bg-slate-700 hover:bg-slate-600`} disabled={totp.length < 6 || ack.isPending}
              onClick={() => ack.mutate({ kind: "compliance_review", value: "reviewed docs/COMPLIANCE_CHECKLIST.md" })}>I have reviewed it</button>
          </div>
        </div>
        <div className="flex items-center gap-2">
          <input className={`${INPUT} w-28`} placeholder="6-digit code" inputMode="numeric" value={totp} onChange={(e) => setTotp(e.target.value)} />
          <span className="text-slate-500">needed to record either item</span>
          <button className={`${BTN} ml-auto bg-slate-800 hover:bg-slate-700`} disabled={recon.isPending} onClick={() => recon.mutate()}>Reconcile now</button>
        </div>
        {d.reconciliation && (
          <p className={d.reconciliation.ok ? "text-emerald-300" : "text-rose-300"}>
            Last reconciliation {fmtIst(d.reconciliation.ts)}: {d.reconciliation.ok ? "clean" : d.reconciliation.issues.join(" · ")}
          </p>
        )}
        {msg && <p className="text-slate-300">{msg}</p>}
      </div>
    </Card>
  );
}

/** Switching the operating mode: your code + a reason; the server refuses until every gate for that mode passes. */
function ModeSwitch() {
  const qc = useQueryClient();
  const mode = useQuery({ queryKey: ["mode"], queryFn: api.mode, refetchInterval: 30_000 });
  const [target, setTarget] = useState<Mode>("PAPER");
  const [reason, setReason] = useState("");
  const [totp, setTotp] = useState("");
  const [msg, setMsg] = useState<string | null>(null);
  const change = useMutation({
    mutationFn: () => api.setMode(target, reason, totp),
    onSuccess: (r) => { setMsg(`Mode is now ${r.mode}.`); setTotp(""); setReason(""); qc.invalidateQueries({ queryKey: ["mode"] }); qc.invalidateQueries({ queryKey: ["live-status"] }); },
    onError: (e) => setMsg(errText(e)),
  });
  return (
    <Card title="Operating mode" right={<span className="text-xs text-slate-400">now: <b className="text-slate-200">{mode.data?.mode ?? "…"}</b></span>}>
      <div className="flex flex-wrap items-center gap-2 text-xs">
        <select className={INPUT} value={target} onChange={(e) => setTarget(e.target.value as Mode)}>
          <option value="PAPER">PAPER (simulated)</option>
          <option value="ASSISTED">ASSISTED (real money, you approve each trade)</option>
          <option value="AUTO">AUTO (real money, automatic on armed days)</option>
        </select>
        <input className={`${INPUT} w-64`} placeholder="Reason (min 5 characters)" value={reason} onChange={(e) => setReason(e.target.value)} />
        <input className={`${INPUT} w-28`} placeholder="6-digit code" inputMode="numeric" value={totp} onChange={(e) => setTotp(e.target.value)} />
        <button className={`${BTN} ${target === "PAPER" ? "bg-sky-700 hover:bg-sky-600" : "bg-rose-700 hover:bg-rose-600"} text-white`}
          disabled={reason.length < 5 || totp.length < 6 || change.isPending} onClick={() => change.mutate()}>Switch to {target}</button>
      </div>
      <p className="mt-2 text-xs text-slate-500">Going back to PAPER is always allowed. ASSISTED and AUTO are refused until every gate listed below passes.</p>
      {msg && <p className="mt-1 text-xs text-slate-300">{msg}</p>}
    </Card>
  );
}

/** AUTO (Phase 16): automatic approval of cards for strategies you pre-approved, only on days you arm it. */
function Autonomous() {
  const qc = useQueryClient();
  const s = useQuery({ queryKey: ["live-status"], queryFn: api.liveStatus, refetchInterval: 30_000 });
  const [totp, setTotp] = useState("");
  const [sid, setSid] = useState("");
  const [msg, setMsg] = useState<string | null>(null);
  const refresh = () => { setTotp(""); qc.invalidateQueries({ queryKey: ["live-status"] }); };
  const arm = useMutation({ mutationFn: () => api.liveAcknowledge("auto_arm", "today", totp), onSuccess: () => { setMsg("AUTO armed for today."); refresh(); }, onError: (e) => setMsg(errText(e)) });
  const disarm = useMutation({ mutationFn: api.autoDisarm, onSuccess: () => { setMsg("AUTO disarmed for today."); refresh(); }, onError: (e) => setMsg(errText(e)) });
  const approveSid = useMutation({ mutationFn: () => api.liveAcknowledge("auto_strategy", sid, totp), onSuccess: () => { setMsg(`${sid} pre-approved for AUTO.`); setSid(""); refresh(); }, onError: (e) => setMsg(errText(e)) });
  const revoke = useMutation({ mutationFn: (id: string) => api.autoRevoke(id), onSuccess: () => refresh(), onError: (e) => setMsg(errText(e)) });
  const d = s.data;
  if (!d) return null;
  const a = d.auto;
  const tr = a.track_record;
  return (
    <Card title="Autonomous (AUTO)" right={
      <span className={`rounded px-2 py-0.5 text-xs font-semibold ${a.armed_today ? "bg-rose-600 text-white" : "bg-slate-700 text-slate-300"}`}>
        {a.armed_today ? "ARMED today" : "not armed"}
      </span>}>
      <div className="space-y-3 text-xs">
        <p className="text-slate-400">
          In AUTO mode, cards of pre-approved strategies are approved automatically on days you arm it (same live quote and
          Risk Engine checks, at most {a.limits.max_entries_per_day} automatic entry a day and {a.limits.max_open_positions} open
          positions). Unarmed days: cards wait for you. Disarming, revoking and the kill switch need no code.
        </p>
        <p className="text-slate-400">
          Track record: <b className="text-slate-200">{tr.live_mode_days}</b> ASSISTED trading days · <b className="text-slate-200">{tr.live_trades}</b> closed live
          trades · mean R live {tr.live_mean_r ?? "—"} vs paper {tr.paper_mean_r ?? "—"}{tr.z_live_vs_paper != null && ` (z ${tr.z_live_vs_paper})`}
          {" "}· reconciliation issues (28 d): {tr.reconciliation_issue_runs}
        </p>
        {a.unmet.length > 0 ? (
          <ul className="list-disc space-y-0.5 pl-5 text-amber-200">{a.unmet.map((u) => <li key={u}>{u}</li>)}</ul>
        ) : <p className="text-emerald-300">All AUTO gates pass. Switch the mode to AUTO in the "Operating mode" card (your code).</p>}
        <div className="flex flex-wrap items-center gap-2">
          <input className={`${INPUT} w-28`} placeholder="6-digit code" inputMode="numeric" value={totp} onChange={(e) => setTotp(e.target.value)} />
          <button className={`${BTN} bg-rose-700 text-white hover:bg-rose-600`} disabled={totp.length < 6 || arm.isPending || a.armed_today} onClick={() => arm.mutate()}>Arm AUTO for today</button>
          <button className={`${BTN} bg-slate-700 hover:bg-slate-600`} disabled={!a.armed_today || disarm.isPending} onClick={() => disarm.mutate()}>Disarm</button>
        </div>
        <div>
          <div className="mb-1 text-slate-400">Pre-approved strategies (must be in state LIVE)</div>
          {a.pre_approved.length === 0 && <span className="text-slate-500">none</span>}
          {a.pre_approved.map((id) => (
            <span key={id} className="mr-2 inline-flex items-center gap-1 rounded bg-slate-800 px-2 py-0.5">
              {id}<button className="text-rose-300 hover:text-rose-200" onClick={() => revoke.mutate(id)}>revoke</button>
            </span>
          ))}
          <div className="mt-1 flex gap-2">
            <input className={`${INPUT} w-48`} placeholder="strategy id" value={sid} onChange={(e) => setSid(e.target.value)} />
            <button className={`${BTN} bg-slate-700 hover:bg-slate-600`} disabled={!sid || totp.length < 6 || approveSid.isPending} onClick={() => approveSid.mutate()}>Pre-approve</button>
          </div>
        </div>
        {msg && <p className="text-slate-300">{msg}</p>}
      </div>
    </Card>
  );
}

function ApprovalCard({ a }: { a: ApprovalOut }) {
  const qc = useQueryClient();
  const [totp, setTotp] = useState("");
  const [msg, setMsg] = useState<string | null>(null);
  const refresh = () => { setTotp(""); qc.invalidateQueries({ queryKey: ["approvals"] }); qc.invalidateQueries({ queryKey: ["live-orders"] }); };
  const approve = useMutation({ mutationFn: () => api.liveApprove(a.id, totp), onSuccess: (r) => { setMsg(`Approved → order ${r.intent_id ?? "pending"}`); refresh(); }, onError: (e) => { setMsg(errText(e)); refresh(); } });
  const reject = useMutation({ mutationFn: () => api.liveReject(a.id), onSuccess: () => refresh(), onError: (e) => setMsg(errText(e)) });
  const now = Date.now();
  const active = now >= new Date(a.active_from).getTime() && now < new Date(a.expires_at).getTime();
  const rules = (a.card.preview_rules as { id: string; name: string; passed: boolean; applicable: boolean; note: string }[] | undefined) ?? [];
  const failed = rules.filter((r) => r.applicable && !r.passed);
  return (
    <div className="rounded border border-slate-800 bg-slate-950 p-3 text-xs">
      <div className="flex flex-wrap items-baseline gap-x-3">
        <b className={a.kind === "entry" ? "text-emerald-300" : "text-rose-300"}>{a.kind === "entry" ? "BUY" : "SELL"} {a.symbol}</b>
        <span>~{a.qty_preview ?? "?"} sh · limit {inr(a.limit_price)}{a.stop != null && <> · stop {inr(a.stop)}</>}{a.target != null && <> · target {inr(a.target)}</>}</span>
        {a.zone_low != null && a.zone_high != null && <span className="text-slate-400">entry zone {inr(a.zone_low)}–{inr(a.zone_high)}</span>}
        <span className="text-slate-400">{a.strategy_id}</span>
        <span className="ml-auto text-slate-400">{active ? `expires ${fmtTimeIst(a.expires_at)} IST` : `opens ${fmtIst(a.active_from)}`}</span>
      </div>
      {a.kind === "exit" && <p className="mt-1 text-slate-400">Reason: {String(a.card.reason)} · unrealised {inr(Number(a.card.unrealized ?? 0))} · the GTT keeps protecting it until approved.</p>}
      {a.kind === "entry" && (
        <p className="mt-1 text-slate-500">
          Preview: {rules.filter((r) => r.applicable).length} rules evaluated{failed.length ? `, waiting on live quote: ${failed.map((r) => r.id).join(", ")}` : ", all pass"}.
          {" "}The Risk Engine decides again, with Zerodha's live quote, when you approve.
        </p>
      )}
      <div className="mt-2 flex items-center gap-2">
        <input className={`${INPUT} w-28`} placeholder="6-digit code" inputMode="numeric" value={totp} onChange={(e) => setTotp(e.target.value)} />
        <button className={`${BTN} bg-emerald-700 text-white hover:bg-emerald-600`} disabled={!active || totp.length < 6 || approve.isPending} onClick={() => approve.mutate()}>
          Approve (real money)
        </button>
        <button className={`${BTN} bg-slate-700 hover:bg-slate-600`} disabled={reject.isPending} onClick={() => reject.mutate()}>Reject</button>
        {msg && <span className="text-slate-300">{msg}</span>}
      </div>
    </div>
  );
}

export function Approvals() {
  const pending = useQuery({ queryKey: ["approvals", "pending"], queryFn: () => api.liveApprovals("pending"), refetchInterval: 10_000 });
  const history = useQuery({ queryKey: ["approvals", "all"], queryFn: () => api.liveApprovals("all"), refetchInterval: 30_000 });
  const positions = useQuery({ queryKey: ["live-positions"], queryFn: api.livePositions, refetchInterval: 15_000 });
  const orders = useQuery({ queryKey: ["live-orders"], queryFn: api.liveOrders, refetchInterval: 10_000 });
  const trades = useQuery({ queryKey: ["live-trades"], queryFn: api.liveTrades, refetchInterval: 60_000 });
  return (
    <>
      <PageTitle sub="Assisted execution: every live trade waits for your approval (with your code). Approval re-runs the Risk Engine on the live portfolio; orders are LIMIT only; stops and targets sit at Zerodha as GTT orders.">
        Approval Queue
      </PageTitle>
      <div className="grid gap-4">
        <ModeSwitch />
        <Readiness />
        <Autonomous />
        <Card title="Waiting for you">
          {pending.data && pending.data.length === 0 && <NoData>Nothing to approve. Cards appear after the close for LIVE_ELIGIBLE/LIVE strategies (ASSISTED or AUTO mode).</NoData>}
          <div className="space-y-2">{pending.data?.map((a) => <ApprovalCard key={a.id} a={a} />)}</div>
        </Card>
        <Card title="Live positions (NEXUS-opened, at Zerodha)">
          {positions.data && positions.data.length === 0 && <NoData>No live positions.</NoData>}
          {positions.data && positions.data.length > 0 && (
            <table className="w-full text-xs">
              <thead className="text-slate-500"><tr><th className="text-left">Symbol</th><th>Qty</th><th>Avg</th><th>Last</th><th>Stop</th><th>Target</th><th>Unrealised</th><th>Protection</th></tr></thead>
              <tbody>{positions.data.map((p) => (
                <tr key={p.symbol} className="border-t border-slate-800 text-center">
                  <td className="text-left">{p.symbol}</td><td>{p.qty}</td><td>{inr(p.avg_price)}</td><td>{p.last_price ? inr(p.last_price) : "—"}</td>
                  <td>{p.stop ? inr(p.stop) : "—"}</td><td>{p.target ? inr(p.target) : "—"}</td>
                  <td className={p.unrealized >= 0 ? "text-emerald-300" : "text-rose-300"}>{inr(p.unrealized)}</td>
                  <td>{p.pending_exit ? <span className="text-amber-300">exiting ({p.pending_exit})</span> : p.gtt_trigger_id ? `GTT ${p.gtt_trigger_id} (${p.gtt_qty})` : <span className="text-rose-300">NONE</span>}</td>
                </tr>))}</tbody>
            </table>
          )}
        </Card>
        <Card title="Live orders (Zerodha)">
          {orders.data && orders.data.length === 0 && <NoData>No live orders yet.</NoData>}
          {orders.data && orders.data.length > 0 && (
            <table className="w-full text-xs">
              <thead className="text-slate-500"><tr><th className="text-left">Time</th><th>Symbol</th><th>Side</th><th>Qty</th><th>Type</th><th>Limit</th><th>State</th><th>Filled</th><th className="text-left">Reason</th></tr></thead>
              <tbody>{orders.data.map((o) => (
                <tr key={o.intent_id} className="border-t border-slate-800 text-center">
                  <td className="text-left">{fmtIst(o.created_at)}</td><td>{o.symbol}</td><td>{o.side}</td><td>{o.qty}</td><td>{o.order_type}</td>
                  <td>{o.limit_price ? inr(o.limit_price) : "—"}</td><td className={STATE_TONE[o.state] ?? ""}>{o.state}</td>
                  <td>{o.filled_qty}{o.avg_price ? ` @ ${inr(o.avg_price)}` : ""}</td><td className="text-left text-slate-400">{o.reason}</td>
                </tr>))}</tbody>
            </table>
          )}
        </Card>
        <Card title="Closed live trades">
          {trades.data && trades.data.trades.length === 0 && <NoData>No closed live trades.</NoData>}
          {trades.data && trades.data.trades.length > 0 && (
            <table className="w-full text-xs">
              <thead className="text-slate-500"><tr><th className="text-left">Closed</th><th>Symbol</th><th>Qty</th><th>Entry</th><th>Exit</th><th>Reason</th><th>Net P&amp;L</th><th>R</th></tr></thead>
              <tbody>{trades.data.trades.map((t, i) => (
                <tr key={i} className="border-t border-slate-800 text-center">
                  <td className="text-left">{fmtIst(t.closed_at)}</td><td>{t.symbol}</td><td>{t.qty}</td><td>{inr(t.entry)}</td><td>{inr(t.exit)}</td><td>{t.reason}</td>
                  <td className={t.net_pnl >= 0 ? "text-emerald-300" : "text-rose-300"}>{inr(t.net_pnl)}</td><td>{t.r?.toFixed(2) ?? "—"}</td>
                </tr>))}</tbody>
            </table>
          )}
        </Card>
        <Card title="Decision history">
          {history.data && history.data.filter((a) => a.status !== "pending").length === 0 && <NoData>No decisions yet.</NoData>}
          <ul className="space-y-0.5 text-xs text-slate-400">
            {history.data?.filter((a) => a.status !== "pending").map((a) => (
              <li key={a.id}>{fmtIst(a.decided_at ?? a.created_at)} · {a.kind} {a.symbol} · <b className="text-slate-200">{a.status}</b>{a.decided_by ? ` by ${a.decided_by}` : ""}{a.note ? ` · ${a.note}` : ""}</li>
            ))}
          </ul>
        </Card>
      </div>
    </>
  );
}
