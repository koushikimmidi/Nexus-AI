import type { ReactNode } from "react";
import type { HealthStatus } from "../api/client";

const STATUS_STYLES: Record<HealthStatus, string> = {
  ok: "bg-emerald-500/15 text-emerald-300 ring-emerald-500/30",
  degraded: "bg-amber-500/15 text-amber-300 ring-amber-500/30",
  down: "bg-rose-500/15 text-rose-300 ring-rose-500/30",
  not_configured: "bg-slate-500/15 text-slate-400 ring-slate-500/30",
};
const STATUS_LABEL: Record<HealthStatus, string> = {
  ok: "OK",
  degraded: "Degraded",
  down: "Down",
  not_configured: "Not configured",
};

export function StatusBadge({ status }: { status: HealthStatus }) {
  return (
    <span className={`inline-flex items-center rounded px-2 py-0.5 text-xs font-medium ring-1 ${STATUS_STYLES[status]}`}>
      {STATUS_LABEL[status]}
    </span>
  );
}

export function Card({ title, children, right }: { title: string; children: ReactNode; right?: ReactNode }) {
  return (
    <section className="rounded-lg border border-slate-800 bg-slate-900/60">
      <header className="flex items-center justify-between border-b border-slate-800 px-4 py-2.5">
        <h2 className="text-sm font-semibold text-slate-300">{title}</h2>
        {right}
      </header>
      <div className="p-4 text-sm">{children}</div>
    </section>
  );
}

/** Honest empty state: says what's missing and when it arrives. Never shows placeholder numbers. */
export function NoData({ children }: { children: ReactNode }) {
  return <p className="text-slate-500 italic">{children}</p>;
}

export function PageTitle({ children, sub }: { children: ReactNode; sub?: ReactNode }) {
  return (
    <div className="mb-5">
      <h1 className="text-xl font-semibold text-slate-100">{children}</h1>
      {sub && <p className="mt-1 text-sm text-slate-500">{sub}</p>}
    </div>
  );
}
