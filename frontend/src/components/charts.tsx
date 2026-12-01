// Small, dependency-free SVG charts following the dataviz rules: one axis, thin marks, recessive grid,
// hover tooltips, identity never by color alone. Colors validated for the dark surface (validate_palette.js).
import { useState } from "react";

const INK = { primary: "#e2e8f0", secondary: "#94a3b8", muted: "#64748b", grid: "#1e293b" };
const SERIES_1 = "#3987e5";

export const TREND_COLORS: Record<string, string> = {
  strong_bullish: "#3987e5",
  weak_bullish: "#1c5cab",
  sideways: "#5b5b57", // neutral midpoint, lifted from #383835 so it stays visible on the slate surface
  weak_bearish: "#b04545",
  strong_bearish: "#e66767",
};
export const TREND_LABEL: Record<string, string> = {
  strong_bullish: "Strong bullish",
  weak_bullish: "Weak bullish",
  sideways: "Sideways",
  weak_bearish: "Weak bearish",
  strong_bearish: "Strong bearish",
};

function Tooltip({ x, y, lines, width }: { x: number; y: number; lines: string[]; width: number }) {
  const w = Math.max(...lines.map((l) => l.length)) * 6.6 + 16;
  const left = Math.min(Math.max(x + 10, 0), width - w);
  return (
    <g pointerEvents="none">
      <rect x={left} y={Math.max(y - 12 - lines.length * 15, 2)} width={w} height={lines.length * 15 + 8} rx={4}
        fill="#0f172a" stroke="#334155" />
      {lines.map((l, i) => (
        <text key={i} x={left + 8} y={Math.max(y - 12 - lines.length * 15, 2) + 16 + i * 15} fontSize={11}
          fill={i === 0 ? INK.primary : INK.secondary}>{l}</text>
      ))}
    </g>
  );
}

/** Regime history: one cell per session, diverging blue↔red with a gray midpoint. Legend + per-cell tooltip. */
export function RegimeStrip({ rows }: { rows: { date: string; trend: string; volatility: string }[] }) {
  const [hover, setHover] = useState<number | null>(null);
  const W = 900, H = 46, top = 8, h = 24;
  if (!rows.length) return null;
  const cw = W / rows.length;
  return (
    <div>
      <svg viewBox={`0 0 ${W} ${H}`} className="w-full" role="img" aria-label="Regime trend history"
        onMouseLeave={() => setHover(null)}>
        {rows.map((r, i) => (
          <rect key={r.date} x={i * cw} y={top} width={Math.max(cw - (cw > 4 ? 1 : 0), 0.6)} height={h}
            fill={TREND_COLORS[r.trend] ?? "#383835"} onMouseEnter={() => setHover(i)} />
        ))}
        {hover !== null && <rect x={hover * cw} y={top - 2} width={Math.max(cw, 2)} height={h + 4} fill="none" stroke={INK.primary} />}
        <text x={0} y={H - 2} fontSize={10} fill={INK.muted}>{rows[0].date}</text>
        <text x={W} y={H - 2} fontSize={10} fill={INK.muted} textAnchor="end">{rows[rows.length - 1].date}</text>
        {hover !== null && (
          <Tooltip x={hover * cw} y={top + 20} width={W}
            lines={[rows[hover].date, `Trend: ${TREND_LABEL[rows[hover].trend]}`, `Volatility: ${rows[hover].volatility}`]} />
        )}
      </svg>
      <div className="mt-1 flex flex-wrap gap-3 text-xs text-slate-400">
        {Object.keys(TREND_COLORS).map((k) => (
          <span key={k} className="flex items-center gap-1">
            <span className="inline-block h-2.5 w-2.5 rounded-sm" style={{ background: TREND_COLORS[k] }} />
            {TREND_LABEL[k]}
          </span>
        ))}
      </div>
    </div>
  );
}

/** Single-series line (0–100 scale) with crosshair + tooltip. */
export function PercentLine({ points, label }: { points: { date: string; value: number | null }[]; label: string }) {
  const [hover, setHover] = useState<number | null>(null);
  const W = 900, H = 200, L = 34, R = 8, T = 10, B = 22;
  const pts = points.filter((p) => p.value != null) as { date: string; value: number }[];
  if (pts.length < 2) return null;
  const x = (i: number) => L + (i * (W - L - R)) / (pts.length - 1);
  const y = (v: number) => T + ((100 - v) * (H - T - B)) / 100;
  const d = pts.map((p, i) => `${i ? "L" : "M"}${x(i).toFixed(1)},${y(p.value).toFixed(1)}`).join("");
  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="w-full" role="img" aria-label={label}
      onMouseMove={(e) => {
        const r = (e.currentTarget as SVGSVGElement).getBoundingClientRect();
        const px = ((e.clientX - r.left) / r.width) * W;
        setHover(Math.min(pts.length - 1, Math.max(0, Math.round(((px - L) / (W - L - R)) * (pts.length - 1)))));
      }}
      onMouseLeave={() => setHover(null)}>
      {[0, 25, 50, 75, 100].map((g) => (
        <g key={g}>
          <line x1={L} x2={W - R} y1={y(g)} y2={y(g)} stroke={INK.grid} />
          <text x={L - 6} y={y(g) + 3} fontSize={10} fill={INK.muted} textAnchor="end">{g}%</text>
        </g>
      ))}
      <path d={d} fill="none" stroke={SERIES_1} strokeWidth={2} />
      <text x={L} y={H - 4} fontSize={10} fill={INK.muted}>{pts[0].date}</text>
      <text x={W - R} y={H - 4} fontSize={10} fill={INK.muted} textAnchor="end">{pts[pts.length - 1].date}</text>
      {hover !== null && (
        <>
          <line x1={x(hover)} x2={x(hover)} y1={T} y2={H - B} stroke={INK.muted} strokeDasharray="3 3" />
          <circle cx={x(hover)} cy={y(pts[hover].value)} r={4} fill={SERIES_1} stroke="#0f172a" strokeWidth={2} />
          <Tooltip x={x(hover)} y={y(pts[hover].value)} width={W} lines={[pts[hover].date, `${label}: ${pts[hover].value.toFixed(1)}%`]} />
        </>
      )}
    </svg>
  );
}

export interface RrgPoint {
  sector: string;
  x: number;
  y: number;
  quadrant: string | null;
  tail: { x: number; y: number; date: string }[];
}

/** RRG-style scatter: position carries the quadrant; every point is direct-labeled; one hue (no color identity). */
export function RrgScatter({ points }: { points: RrgPoint[] }) {
  const [hover, setHover] = useState<string | null>(null);
  const W = 900, H = 520, P = 40;
  const all = points.flatMap((p) => [{ x: p.x, y: p.y }, ...p.tail]);
  if (!all.length) return null;
  const span = (vals: number[]) => Math.max(1.5, ...vals.map((v) => Math.abs(v - 100))) * 1.15;
  const sx = span(all.map((a) => a.x)), sy = span(all.map((a) => a.y));
  const X = (v: number) => P + ((v - (100 - sx)) / (2 * sx)) * (W - 2 * P);
  const Y = (v: number) => H - P - ((v - (100 - sy)) / (2 * sy)) * (H - 2 * P);
  const q = [
    { label: "Improving", x: P + 6, y: P + 14, anchor: "start" },
    { label: "Leading", x: W - P - 6, y: P + 14, anchor: "end" },
    { label: "Lagging", x: P + 6, y: H - P - 8, anchor: "start" },
    { label: "Weakening", x: W - P - 6, y: H - P - 8, anchor: "end" },
  ] as const;
  const hp = points.find((p) => p.sector === hover);
  // Greedy label placement: nudge labels down when they would overlap one already placed.
  const placed: { x: number; y: number; w: number }[] = [];
  const labelPos = new Map<string, { x: number; y: number }>();
  for (const p of [...points].sort((a, b) => Y(a.y) - Y(b.y))) {
    const text = p.sector.replace(/^NIFTY /, "");
    const w = text.length * 6.4;
    let lx = X(p.x) + 8, ly = Y(p.y) - 7;
    for (let k = 0; k < 6 && placed.some((q) => Math.abs(q.y - ly) < 13 && lx < q.x + q.w && q.x < lx + w); k++) ly += 13;
    if (lx + w > W - P) lx = X(p.x) - 8 - w;
    placed.push({ x: lx, y: ly, w });
    labelPos.set(p.sector, { x: lx, y: ly });
  }
  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="w-full" role="img" aria-label="Sector rotation (RRG-style)">
      <rect x={P} y={P} width={W - 2 * P} height={H - 2 * P} fill="none" stroke={INK.grid} />
      <line x1={X(100)} x2={X(100)} y1={P} y2={H - P} stroke="#334155" />
      <line x1={P} x2={W - P} y1={Y(100)} y2={Y(100)} stroke="#334155" />
      {q.map((t) => (
        <text key={t.label} x={t.x} y={t.y} fontSize={12} fill={INK.muted} textAnchor={t.anchor}>{t.label}</text>
      ))}
      <text x={W / 2} y={H - 8} fontSize={11} fill={INK.secondary} textAnchor="middle">RS-ratio (relative trend) →</text>
      <text x={12} y={H / 2} fontSize={11} fill={INK.secondary} textAnchor="middle" transform={`rotate(-90 12 ${H / 2})`}>
        RS-momentum →
      </text>
      {points.map((p) => {
        const dim = hover !== null && hover !== p.sector;
        const tail = [...p.tail.map((t) => [X(t.x), Y(t.y)]), [X(p.x), Y(p.y)]];
        return (
          <g key={p.sector} opacity={dim ? 0.25 : 1} onMouseEnter={() => setHover(p.sector)} onMouseLeave={() => setHover(null)}>
            {tail.length > 1 && (
              <polyline points={tail.map((t) => t.join(",")).join(" ")} fill="none" stroke={SERIES_1}
                strokeOpacity={hover === p.sector ? 0.9 : 0.3} strokeWidth={1.5} strokeLinejoin="round" />
            )}
            <circle cx={X(p.x)} cy={Y(p.y)} r={12} fill="transparent" />
            <circle cx={X(p.x)} cy={Y(p.y)} r={5} fill={SERIES_1} stroke="#0f172a" strokeWidth={2} />
            <text x={labelPos.get(p.sector)!.x} y={labelPos.get(p.sector)!.y} fontSize={11} fill={INK.primary}>
              {p.sector.replace(/^NIFTY /, "")}
            </text>
          </g>
        );
      })}
      {hp && (
        <Tooltip x={X(hp.x)} y={Y(hp.y)} width={W}
          lines={[hp.sector, `RS-ratio ${hp.x.toFixed(2)} · momentum ${hp.y.toFixed(2)}`, `Quadrant: ${hp.quadrant ?? "—"}`]} />
      )}
    </svg>
  );
}

/** Single-series value line (auto-scaled y) with crosshair + tooltip — used for equity curves. */
export function ValueLine({ points, label, fmt }: { points: { date: string; value: number }[]; label: string;
  fmt: (v: number) => string }) {
  const [hover, setHover] = useState<number | null>(null);
  const W = 900, H = 220, L = 70, R = 8, T = 10, B = 22;
  if (points.length < 2) return null;
  const vals = points.map((p) => p.value);
  let lo = Math.min(...vals), hi = Math.max(...vals);
  if (hi === lo) { hi += 1; lo -= 1; }
  const pad = (hi - lo) * 0.05;
  lo -= pad; hi += pad;
  const x = (i: number) => L + (i * (W - L - R)) / (points.length - 1);
  const y = (v: number) => T + ((hi - v) * (H - T - B)) / (hi - lo);
  const ticks = [0, 0.25, 0.5, 0.75, 1].map((f) => lo + f * (hi - lo));
  const d = points.map((p, i) => `${i ? "L" : "M"}${x(i).toFixed(1)},${y(p.value).toFixed(1)}`).join("");
  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="w-full" role="img" aria-label={label}
      onMouseMove={(e) => {
        const r = (e.currentTarget as SVGSVGElement).getBoundingClientRect();
        const px = ((e.clientX - r.left) / r.width) * W;
        setHover(Math.min(points.length - 1, Math.max(0, Math.round(((px - L) / (W - L - R)) * (points.length - 1)))));
      }}
      onMouseLeave={() => setHover(null)}>
      {ticks.map((t, k) => (
        <g key={k}>
          <line x1={L} x2={W - R} y1={y(t)} y2={y(t)} stroke={INK.grid} />
          <text x={L - 6} y={y(t) + 3} fontSize={10} fill={INK.muted} textAnchor="end">{fmt(t)}</text>
        </g>
      ))}
      <path d={d} fill="none" stroke={SERIES_1} strokeWidth={2} />
      <text x={L} y={H - 4} fontSize={10} fill={INK.muted}>{points[0].date}</text>
      <text x={W - R} y={H - 4} fontSize={10} fill={INK.muted} textAnchor="end">{points[points.length - 1].date}</text>
      {hover !== null && (
        <>
          <line x1={x(hover)} x2={x(hover)} y1={T} y2={H - B} stroke={INK.muted} strokeDasharray="3 3" />
          <circle cx={x(hover)} cy={y(points[hover].value)} r={4} fill={SERIES_1} stroke="#0f172a" strokeWidth={2} />
          <Tooltip x={x(hover)} y={y(points[hover].value)} width={W} lines={[points[hover].date, `${label}: ${fmt(points[hover].value)}`]} />
        </>
      )}
    </svg>
  );
}
