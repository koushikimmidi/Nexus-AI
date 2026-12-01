// Daily candles + volume + EMA 20/50/200 using TradingView Lightweight Charts (v5).
// Colours: categorical slots 1–3 of the validated dark palette for the EMAs (legend shown), muted volume.
import { useEffect, useRef } from "react";
import {
  CandlestickSeries,
  ColorType,
  createChart,
  HistogramSeries,
  LineSeries,
  type IChartApi,
  type Time,
} from "lightweight-charts";

export interface ChartData {
  candles: { time: string; open: number; high: number; low: number; close: number }[];
  volume: { time: string; value: number; up: boolean }[];
  ema20: { time: string; value: number }[];
  ema50: { time: string; value: number }[];
  ema200: { time: string; value: number }[];
}

const EMA = [
  { key: "ema20" as const, label: "EMA 20", color: "#3987e5" },
  { key: "ema50" as const, label: "EMA 50", color: "#d95926" },
  { key: "ema200" as const, label: "EMA 200", color: "#199e70" },
];

export function PriceChart({ data, height = 380 }: { data: ChartData; height?: number }) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!ref.current || data.candles.length === 0) return;
    const chart: IChartApi = createChart(ref.current, {
      height,
      autoSize: true,
      layout: { background: { type: ColorType.Solid, color: "transparent" }, textColor: "#94a3b8", fontSize: 11 },
      grid: { vertLines: { color: "#1e293b" }, horzLines: { color: "#1e293b" } },
      rightPriceScale: { borderColor: "#334155" },
      timeScale: { borderColor: "#334155" },
      crosshair: { mode: 1 },
    });
    const candles = chart.addSeries(CandlestickSeries, {
      upColor: "#1baf7a", downColor: "#e66767", borderVisible: false, wickUpColor: "#1baf7a", wickDownColor: "#e66767",
    });
    candles.setData(data.candles.map((c) => ({ ...c, time: c.time as Time })));
    for (const e of EMA) {
      const s = chart.addSeries(LineSeries, { color: e.color, lineWidth: 2, priceLineVisible: false, lastValueVisible: false });
      s.setData(data[e.key].map((p) => ({ time: p.time as Time, value: p.value })));
    }
    const vol = chart.addSeries(HistogramSeries, { priceScaleId: "vol", priceFormat: { type: "volume" }, lastValueVisible: false });
    chart.priceScale("vol").applyOptions({ scaleMargins: { top: 0.8, bottom: 0 } });
    vol.setData(data.volume.map((v) => ({ time: v.time as Time, value: v.value, color: v.up ? "#1baf7a55" : "#e6676755" })));
    chart.timeScale().fitContent();
    return () => chart.remove();
  }, [data, height]);
  return (
    <div>
      <div className="mb-1 flex flex-wrap gap-3 text-xs text-slate-400">
        {EMA.map((e) => (
          <span key={e.key} className="flex items-center gap-1">
            <span className="inline-block h-0.5 w-4" style={{ background: e.color }} />{e.label}
          </span>
        ))}
        <span className="text-slate-500">· candles: up / down · bars: volume</span>
      </div>
      <div ref={ref} style={{ height }} />
    </div>
  );
}
