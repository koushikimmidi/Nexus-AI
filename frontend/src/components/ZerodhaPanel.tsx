import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, ApiError, fmtIst } from "../api/client";
import { Card, NoData, StatusBadge } from "./ui";

const BTN = "rounded px-3 py-1.5 text-xs font-semibold disabled:opacity-50";

export function ZerodhaPanel() {
  const qc = useQueryClient();
  const st = useQuery({ queryKey: ["kite"], queryFn: api.kiteStatus, refetchInterval: 15_000 });
  const [msg, setMsg] = useState<string | null>(null);
  const params = new URLSearchParams(window.location.search);
  const callback = params.get("kite");

  const connect = useMutation({
    mutationFn: api.kiteLoginUrl,
    onSuccess: ({ url }) => window.location.assign(url),
    onError: (e) => setMsg(e instanceof ApiError ? e.message : "Could not start Kite login"),
  });
  const logout = useMutation({ mutationFn: api.kiteLogout, onSuccess: () => qc.invalidateQueries({ queryKey: ["kite"] }) });
  const sync = useMutation({
    mutationFn: api.syncInstruments,
    onSuccess: () => {
      setMsg("Instrument master synced.");
      qc.invalidateQueries({ queryKey: ["kite"] });
    },
    onError: (e) => setMsg(e instanceof ApiError ? e.message : "Sync failed"),
  });
  const backfill = useMutation({
    mutationFn: (v: { index: string; interval: string; years: number }) => api.requestBackfill(v.index, v.interval, v.years),
    onSuccess: () => setMsg("Backfill queued. The worker processes it in the background; watch Data Health for coverage."),
    onError: (e) => setMsg(e instanceof ApiError ? e.message : "Backfill request failed"),
  });

  const s = st.data;
  return (
    <Card
      title="Zerodha (Kite Connect) · read-only"
      right={s && <StatusBadge status={!s.configured ? "not_configured" : s.connected ? "ok" : "degraded"} />}
    >
      {callback === "connected" && <p className="mb-3 text-xs text-emerald-400">Kite login successful.</p>}
      {callback === "error" && (
        <p className="mb-3 text-xs text-rose-400">Kite login failed ({params.get("reason")}). Try again.</p>
      )}
      {st.isError && <NoData>Status unavailable.</NoData>}
      {s && !s.configured && (
        <div className="space-y-2 text-xs text-slate-400">
          <p>Add your Kite Connect app credentials to <code className="text-slate-300">.env</code>:</p>
          <pre className="rounded bg-slate-950 p-2 text-slate-300">NEXUS_KITE_API_KEY=…{"\n"}NEXUS_KITE_API_SECRET=…</pre>
          <p>
            In the Kite developer console set the redirect URL to{" "}
            <code className="text-slate-300">{s.redirect_url}</code>, then run{" "}
            <code className="text-slate-300">docker compose up -d</code>.
          </p>
        </div>
      )}
      {s && s.configured && (
        <div className="space-y-4">
          <dl className="grid grid-cols-2 gap-y-1.5 text-sm">
            <dt className="text-slate-500">Session</dt>
            <dd>{s.connected ? `${s.kite_user_id} · expires ${fmtIst(s.expires_at!)}` : "Not logged in today"}</dd>
            <dt className="text-slate-500">Live feed</dt>
            <dd>
              {s.feed ? `${s.feed.status} · ${s.feed.subscribed} instruments · ${s.feed.ticks_received} ticks` : "not reporting"}
            </dd>
            <dt className="text-slate-500">Instruments</dt>
            <dd>
              {Object.keys(s.instruments).length
                ? Object.entries(s.instruments).map(([k, v]) => `${k} ${v.toLocaleString("en-IN")}`).join(" · ")
                : "none synced"}
            </dd>
            <dt className="text-slate-500">Universes</dt>
            <dd>
              {Object.keys(s.universes).length
                ? Object.entries(s.universes).map(([k, v]) => `${k}: ${v}`).join(" · ")
                : "none imported (see README → Phase 2)"}
            </dd>
            <dt className="text-slate-500">Backfill jobs</dt>
            <dd>
              {Object.keys(s.backfill).length ? Object.entries(s.backfill).map(([k, v]) => `${k} ${v}`).join(" · ") : "none yet"}
            </dd>
            <dt className="text-slate-500">Measured limits</dt>
            <dd>
              {Object.keys(s.interval_limits).length
                ? Object.entries(s.interval_limits).map(([k, v]) => `${k} ≤${v}d`).join(" · ")
                : "none measured yet"}
            </dd>
          </dl>
          <div className="flex flex-wrap gap-2">
            {!s.connected ? (
              <button className={`${BTN} bg-sky-600 text-white hover:bg-sky-500`} disabled={connect.isPending} onClick={() => connect.mutate()}>
                Connect Zerodha
              </button>
            ) : (
              <>
                <button className={`${BTN} bg-slate-700 hover:bg-slate-600`} disabled={sync.isPending} onClick={() => sync.mutate()}>
                  {sync.isPending ? "Syncing…" : "Sync instruments"}
                </button>
                <button
                  className={`${BTN} bg-slate-700 hover:bg-slate-600`}
                  disabled={backfill.isPending}
                  onClick={() => backfill.mutate({ index: "NIFTY 500", interval: "day", years: 5 })}
                >
                  Backfill NIFTY 500 daily (5y)
                </button>
                <button
                  className={`${BTN} bg-slate-700 hover:bg-slate-600`}
                  disabled={backfill.isPending}
                  onClick={() => backfill.mutate({ index: "NIFTY 100", interval: "15minute", years: 2 })}
                >
                  Backfill NIFTY 100 15-min (2y)
                </button>
                <button className={`${BTN} text-slate-400 hover:text-slate-200`} onClick={() => logout.mutate()}>
                  Disconnect
                </button>
              </>
            )}
          </div>
          <p className="text-xs text-slate-500">Read-only: NEXUS cannot place, modify or cancel orders in this phase.</p>
        </div>
      )}
      {msg && <p className="mt-3 text-xs text-slate-300">{msg}</p>}
    </Card>
  );
}
