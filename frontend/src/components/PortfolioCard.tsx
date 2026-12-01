import { useQuery } from "@tanstack/react-query";
import { api, ApiError, fmtIst, inr } from "../api/client";
import { Card, NoData } from "./ui";

/** Real Zerodha holdings and funds. Shows "no data" with the reason when Kite isn't connected — never placeholders. */
export function PortfolioCard() {
  const kite = useQuery({ queryKey: ["kite"], queryFn: api.kiteStatus });
  const connected = kite.data?.connected ?? false;
  const holdings = useQuery({ queryKey: ["holdings"], queryFn: api.holdings, enabled: connected, refetchInterval: 60_000 });
  const margins = useQuery({ queryKey: ["margins"], queryFn: api.margins, enabled: connected, refetchInterval: 60_000 });

  if (!kite.data) return <Card title="Zerodha portfolio"><NoData>Loading…</NoData></Card>;
  if (!kite.data.configured) {
    return <Card title="Zerodha portfolio"><NoData>Kite not configured. See Settings.</NoData></Card>;
  }
  if (!connected) {
    return <Card title="Zerodha portfolio"><NoData>Not logged in to Kite today. Settings → Connect Zerodha.</NoData></Card>;
  }
  if (holdings.isError) {
    const e = holdings.error;
    return <Card title="Zerodha portfolio"><NoData>{e instanceof ApiError ? e.message : "Could not load holdings."}</NoData></Card>;
  }
  const h = holdings.data?.data ?? [];
  const invested = h.reduce((a, x) => a + x.average_price * (x.quantity + x.t1_quantity), 0);
  const current = h.reduce((a, x) => a + x.last_price * (x.quantity + x.t1_quantity), 0);
  const dayChange = h.reduce((a, x) => a + x.day_change * (x.quantity + x.t1_quantity), 0);
  const eq = margins.data?.data.equity;

  return (
    <Card title="Zerodha portfolio" right={holdings.data && <span className="text-[10px] text-slate-500">as of {fmtIst(holdings.data.as_of)}</span>}>
      {holdings.isLoading ? (
        <NoData>Loading holdings…</NoData>
      ) : h.length === 0 ? (
        <NoData>No holdings in your Zerodha account.</NoData>
      ) : (
        <dl className="grid grid-cols-2 gap-y-1.5">
          <dt className="text-slate-500">Holdings</dt>
          <dd>{h.length}</dd>
          <dt className="text-slate-500">Invested</dt>
          <dd>{inr(invested)}</dd>
          <dt className="text-slate-500">Current value</dt>
          <dd>{inr(current)}</dd>
          <dt className="text-slate-500">Total P&L</dt>
          <dd className={current - invested >= 0 ? "text-emerald-400" : "text-rose-400"}>{inr(current - invested)}</dd>
          <dt className="text-slate-500">Today</dt>
          <dd className={dayChange >= 0 ? "text-emerald-400" : "text-rose-400"}>{inr(dayChange)}</dd>
        </dl>
      )}
      {eq && (
        <dl className="mt-3 grid grid-cols-2 gap-y-1.5 border-t border-slate-800 pt-3">
          <dt className="text-slate-500">Equity available</dt>
          <dd>{inr(eq.available.live_balance)}</dd>
        </dl>
      )}
    </Card>
  );
}
