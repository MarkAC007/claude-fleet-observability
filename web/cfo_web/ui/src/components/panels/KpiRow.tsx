import { useQuery } from "@tanstack/react-query";
import { fetchPanel, FilterSpec } from "../../lib/api";

type Summary = {
  sessions: number;
  tokens: number;
  tools: number;
  errors: number;
  cost_usd: number;
  scope?: string;
};

type TokenUsageResp = {
  daily?: { date: string; tokens: number }[];
};

type CostResp = {
  daily?: { ts: string; usd: number }[];
};

const fmt = new Intl.NumberFormat("en-US");
const fmtUsd = new Intl.NumberFormat("en-US", {
  style: "currency",
  currency: "USD",
  maximumFractionDigits: 2,
});

function Sparkline({ values }: { values: number[] }) {
  if (!values.length) {
    return <div className="h-5 mt-2" />;
  }
  const w = 80;
  const h = 20;
  const max = Math.max(...values, 1);
  const min = Math.min(...values, 0);
  const range = max - min || 1;
  const step = values.length > 1 ? w / (values.length - 1) : 0;
  const pts = values
    .map((v, i) =>
      `${(i * step).toFixed(1)},${(h - ((v - min) / range) * h).toFixed(1)}`,
    )
    .join(" ");
  return (
    <svg
      className="mt-2 text-zinc-500"
      width={w}
      height={h}
      viewBox={`0 0 ${w} ${h}`}
      aria-hidden="true"
    >
      <polyline
        fill="none"
        stroke="currentColor"
        strokeWidth="1.25"
        points={pts}
      />
    </svg>
  );
}

export function KpiRow({ spec }: { spec: FilterSpec }) {
  const sum = useQuery({
    queryKey: ["summary", spec],
    queryFn: () => fetchPanel<Summary>("summary", spec),
  });
  const tokensTrend = useQuery({
    queryKey: ["usage/tokens", spec],
    queryFn: () => fetchPanel<TokenUsageResp>("usage/tokens", spec),
  });
  const costTrend = useQuery({
    queryKey: ["cost", spec],
    queryFn: () => fetchPanel<CostResp>("cost", spec),
  });

  const data = sum.data;
  const tokenSeries = (tokensTrend.data?.daily ?? []).map((d) => d.tokens);
  const costSeries = (costTrend.data?.daily ?? []).map((d) => d.usd);

  const tiles: { label: string; value: string; series: number[] }[] = [
    {
      label: "Sessions",
      value: data ? fmt.format(data.sessions) : "—",
      series: [],
    },
    {
      label: "Tokens",
      value: data ? fmt.format(data.tokens) : "—",
      series: tokenSeries,
    },
    {
      label: "Cost",
      value: data ? fmtUsd.format(data.cost_usd) : "—",
      series: costSeries,
    },
    {
      label: "Tool calls",
      value: data ? fmt.format(data.tools) : "—",
      series: [],
    },
    {
      label: "Errors",
      value: data ? fmt.format(data.errors) : "—",
      series: [],
    },
  ];

  const errored = sum.isError;
  return (
    <div className="grid grid-cols-2 md:grid-cols-5 gap-3">
      {tiles.map((t) => (
        <div key={t.label} className="rounded-lg border border-zinc-800 p-4">
          <div className="text-xs uppercase tracking-wider text-zinc-500">
            {t.label}
          </div>
          <div className="mt-1 text-2xl font-semibold font-mono">
            {sum.isLoading ? (
              "…"
            ) : errored ? (
              <span className="text-rose-400 text-base">err</span>
            ) : (
              t.value
            )}
          </div>
          <Sparkline values={t.series} />
        </div>
      ))}
    </div>
  );
}
