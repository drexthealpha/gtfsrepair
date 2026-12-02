import { Bar, BarChart, CartesianGrid, XAxis, YAxis } from "recharts";

import {
  ChartContainer,
  ChartLegend,
  ChartLegendContent,
  ChartTooltip,
  ChartTooltipContent,
  type ChartConfig,
} from "@/components/ui/chart";

const config = {
  before: { label: "Before", color: "var(--chart-1)" },
  after: { label: "After", color: "var(--chart-2)" },
} satisfies ChartConfig;

/** Errors before and after, one pair of bars per notice code. */
export default function ErrorsChart({ rows }: { rows: { code: string; before: number; after: number }[] }) {
  return (
    <ChartContainer
      config={config}
      className="aspect-auto w-full"
      style={{ height: Math.max(160, rows.length * 44 + 60) }}
      role="img"
      aria-label="Errors before and after, per notice code"
    >
      <BarChart data={rows} layout="vertical" margin={{ left: 8, right: 16 }}>
        <CartesianGrid horizontal={false} />
        <XAxis type="number" allowDecimals={false} tickLine={false} axisLine={false} />
        <YAxis
          type="category"
          dataKey="code"
          width={Math.min(220, Math.max(...rows.map((row) => row.code.length)) * 7 + 8)}
          tickLine={false}
          axisLine={false}
          tick={{ fontFamily: "var(--font-mono)", fontSize: 11 }}
        />
        <ChartTooltip cursor={false} content={<ChartTooltipContent />} />
        <ChartLegend content={<ChartLegendContent />} itemSorter={null} />
        <Bar dataKey="before" fill="var(--color-before)" radius={3} isAnimationActive={false} />
        <Bar dataKey="after" fill="var(--color-after)" radius={3} isAnimationActive={false} />
      </BarChart>
    </ChartContainer>
  );
}
