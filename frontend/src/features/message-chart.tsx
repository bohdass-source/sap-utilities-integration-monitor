"use client";

import { Bar, BarChart, CartesianGrid, Tooltip, type TooltipContentProps, XAxis, YAxis } from "recharts";

import { Empty } from "@/components/ui";
import type { Schemas } from "@/lib/api";
import { formatDateTime, formatDay, formatNumber, formatTime } from "@/lib/format";

type Point = { at: string; failed: number; other: number };

/** Total messages per period, split into failed and all others. A table carries the same numbers. */
export function MessageChart({ series }: { series: Schemas["Series"] }) {
  if (series.points.length === 0) return <Empty title="Keine Daten für diesen Zeitraum" />;
  const hourly = series.unit === "hour";
  const tick = (value: string) => (hourly ? formatTime(value) : formatDay(value));
  const data: Point[] = series.points.map((point) => ({
    at: point.at,
    failed: point.failed,
    other: point.messages - point.failed,
  }));
  return (
    <figure>
      <figcaption className="mb-2 flex gap-4 text-xs text-muted">
        <Key color="var(--chart-main)" text="Nicht fehlgeschlagen" />
        <Key color="var(--chart-bad)" text="Fehlgeschlagen" />
      </figcaption>
      <BarChart
        data={data}
        responsive
        style={{ width: "100%", height: 240 }}
        margin={{ top: 8, right: 0, bottom: 0, left: 0 }}
        title="Nachrichten im Zeitverlauf"
      >
        <CartesianGrid vertical={false} stroke="var(--line)" />
        <XAxis
          dataKey="at"
          tickFormatter={tick}
          tick={{ fill: "var(--muted)", fontSize: 12 }}
          axisLine={{ stroke: "var(--field)" }}
          tickLine={false}
          minTickGap={16}
        />
        <YAxis
          width={44}
          allowDecimals={false}
          tickFormatter={formatNumber}
          tick={{ fill: "var(--muted)", fontSize: 12 }}
          axisLine={false}
          tickLine={false}
        />
        <Tooltip cursor={{ fill: "var(--raised)" }} content={(props) => <Tip {...props} />} />
        {/* The surface-coloured outline leaves the 2 px gap between touching segments. */}
        <Bar dataKey="failed" stackId="all" fill="var(--chart-bad)" stroke="var(--surface)" maxBarSize={24} isAnimationActive={false} />
        <Bar
          dataKey="other"
          stackId="all"
          fill="var(--chart-main)"
          stroke="var(--surface)"
          radius={[4, 4, 0, 0]}
          maxBarSize={24}
          isAnimationActive={false}
        />
      </BarChart>
      <details className="mt-2 text-xs">
        <summary className="text-muted hover:text-ink">Als Tabelle anzeigen</summary>
        <div className="mt-2 max-h-64 overflow-auto">
          <table className="w-full text-left tabular-nums">
            <thead>
              <tr className="text-muted">
                <th scope="col" className="py-1 font-medium">
                  Beginn
                </th>
                <th scope="col" className="py-1 text-right font-medium">
                  Nachrichten
                </th>
                <th scope="col" className="py-1 text-right font-medium">
                  Fehlgeschlagen
                </th>
              </tr>
            </thead>
            <tbody>
              {series.points.map((point) => (
                <tr key={point.at} className="border-t border-line">
                  <td className="py-1">{formatDateTime(point.at)}</td>
                  <td className="py-1 text-right">{formatNumber(point.messages)}</td>
                  <td className="py-1 text-right">{formatNumber(point.failed)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </details>
    </figure>
  );
}

const Key = ({ color, text }: { color: string; text: string }) => (
  <span className="inline-flex items-center gap-1">
    <span aria-hidden className="size-2.5 rounded-xs" style={{ background: color }} />
    {text}
  </span>
);

function Tip({ active, payload }: TooltipContentProps) {
  const point = payload[0]?.payload as Point | undefined;
  if (!active || !point) return null;
  return (
    <div className="rounded-md border border-line bg-surface px-3 py-2 text-xs">
      <p className="font-medium">{formatDateTime(point.at)}</p>
      <p>{formatNumber(point.failed + point.other)} Nachrichten</p>
      <p>{formatNumber(point.failed)} fehlgeschlagen</p>
    </div>
  );
}
