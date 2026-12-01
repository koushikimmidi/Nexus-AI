import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { api } from "../api/client";
import { Card, NoData, PageTitle } from "../components/ui";
import { ZerodhaPanel } from "../components/ZerodhaPanel";
import { useMutation } from "@tanstack/react-query";
import { useState } from "react";
import { ApiError } from "../api/client";

function NotificationsCard() {
  const st = useQuery({ queryKey: ["notif"], queryFn: api.notifStatus });
  const [msg, setMsg] = useState<string | null>(null);
  const test = useMutation({ mutationFn: api.notifTest, onSuccess: () => setMsg("Test message sent to your Telegram."),
    onError: (e) => setMsg(e instanceof ApiError ? e.message : "failed") });
  return (
    <Card title="Notifications (Telegram)">
      {st.data && !st.data.telegram_configured && (
        <NoData>Not configured. Add NEXUS_TELEGRAM_BOT_TOKEN and NEXUS_TELEGRAM_CHAT_ID to .env and restart. Alerts are still recorded and shown on Paper Trading.</NoData>
      )}
      {st.data?.telegram_configured && (
        <div className="space-y-2 text-sm">
          <p className="text-slate-400">Alerts go to your chat. Commands accepted from that chat only: /status, /kill.</p>
          <button className="rounded bg-slate-700 px-2.5 py-1 text-xs font-semibold hover:bg-slate-600" onClick={() => test.mutate()}>Send test message</button>
        </div>
      )}
      {msg && <p className="mt-2 text-xs text-slate-300">{msg}</p>}
    </Card>
  );
}

export function Settings() {
  const mode = useQuery({ queryKey: ["mode"], queryFn: api.mode });
  return (
    <>
      <PageTitle sub="Every change here will be confirmed with your authenticator code and recorded in the audit log.">Settings</PageTitle>
      <div className="grid gap-4 lg:grid-cols-2">
        <Card title="Operating mode">
          {mode.data && (
            <div className="space-y-3">
              <p>
                Current mode: <span className="font-semibold text-sky-300">{mode.data.mode}</span>
              </p>
              {mode.data.live_locked && (
                <div className="rounded border border-slate-700 bg-slate-950 p-3 text-xs text-slate-400">
                  <p className="mb-1 font-semibold text-slate-300">Assisted and Autonomous execution are locked</p>
                  <ul className="list-disc space-y-1 pl-4">
                    {mode.data.lock_reasons.map((r) => (
                      <li key={r}>{r}</li>
                    ))}
                  </ul>
                </div>
              )}
            </div>
          )}
        </Card>
        <ZerodhaPanel />
        <Card title="Capital & risk preferences">
          <p className="text-sm text-slate-400">
            Risk limits live in the <Link to="/risk" className="text-sky-400 hover:underline">Risk Centre</Link>. Changes need a reason and your authenticator code, and are versioned.
          </p>
        </Card>
        <NotificationsCard />
      </div>
    </>
  );
}
