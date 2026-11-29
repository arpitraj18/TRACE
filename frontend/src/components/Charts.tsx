import { CartesianGrid, Line, LineChart, ReferenceArea, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { fmtTime } from "../hooks/format";

export interface Series { key: string; label: string; color: string }

const AXIS = { stroke: "#30363d", tick: { fill: "#8b949e", fontSize: 11 }, tickLine: false };

/** Compact line chart in the GitHub Insights style: thin lines, muted grid, incident windows shaded. */
export function TimeChart({ data, series, unit = "", height = 160, bands = [] }: {
  data: Record<string, any>[]; series: Series[]; unit?: string; height?: number;
  bands?: { start: string; end: string; color?: string }[];
}) {
  return (
    <ResponsiveContainer width="100%" height={height}>
      <LineChart data={data} margin={{ top: 6, right: 12, bottom: 0, left: 0 }}>
        <CartesianGrid stroke="#21262d" vertical={false} />
        <XAxis dataKey="timestamp" tickFormatter={(v) => fmtTime(v).slice(0, 5)} minTickGap={48} {...AXIS} />
        <YAxis width={48} {...AXIS} axisLine={false} tickFormatter={(v) => `${Math.round(v * 10) / 10}`} />
        {bands.map((b, i) => (
          <ReferenceArea key={i} x1={b.start} x2={b.end} fill={b.color ?? "#f85149"} fillOpacity={0.09} ifOverflow="hidden" />
        ))}
        <Tooltip
          contentStyle={{ background: "#161b22", border: "1px solid #30363d", borderRadius: 6, fontSize: 12 }}
          labelStyle={{ color: "#8b949e", fontFamily: "var(--mono)" }}
          labelFormatter={(v) => `${fmtTime(String(v), true)} UTC`}
          formatter={(v: number, name: string) => [`${typeof v === "number" ? v.toFixed(2) : v}${unit}`, name]}
        />
        {series.map((s) => (
          <Line key={s.key} type="monotone" dataKey={s.key} name={s.label} stroke={s.color} dot={false}
            strokeWidth={1.5} isAnimationActive={false} />
        ))}
      </LineChart>
    </ResponsiveContainer>
  );
}

export function Legend({ series }: { series: Series[] }) {
  return (
    <span className="row" style={{ gap: 12 }}>
      {series.map((s) => (
        <span key={s.key} className="row" style={{ gap: 5 }}>
          <span style={{ width: 10, height: 2, background: s.color, display: "inline-block" }} />{s.label}
        </span>
      ))}
    </span>
  );
}

export const SERVICE_COLORS: Record<string, string> = {
  "auth-service": "#2f81f7", "catalog-service": "#3fb950", "inventory-service": "#d29922",
  "payment-service": "#f85149", "order-service": "#a371f7", "notification-service": "#39c5cf",
};
