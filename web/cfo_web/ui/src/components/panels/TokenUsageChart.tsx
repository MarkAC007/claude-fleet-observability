import { useQuery } from "@tanstack/react-query";
import { fetchPanel, FilterSpec } from "../../lib/api";

type DailyRow = {
  date: string;
  // Per-type fields are dynamic; we look them up by name below.
  [k: string]: string | number;
};

type Resp = {
  daily: { date: string; tokens: number }[];
  daily_by_type?: DailyRow[];
  totals: {
    total_tokens: number;
    by_type?: Record<string, number>;
  };
};

// Render order + color for the four known Anthropic token types. cacheRead
// goes on the bottom (largest in practice, dominates the stack) so the
// cacheCreation/input/output thin stripes sit visibly on top.
const TYPES: { key: string; label: string; cls: string }[] = [
  { key: "cacheRead", label: "Cache read", cls: "bg-emerald-700/70" },
  { key: "cacheCreation", label: "Cache create", cls: "bg-emerald-500/70" },
  { key: "input", label: "Input", cls: "bg-cyan-500/70" },
  { key: "output", label: "Output", cls: "bg-amber-400/80" },
  { key: "unknown", label: "Other", cls: "bg-zinc-500/60" },
];

const fmt = new Intl.NumberFormat("en-US");

export function TokenUsageChart({ spec }: { spec: FilterSpec }) {
  const q = useQuery({
    queryKey: ["usage_tokens", spec],
    queryFn: () => fetchPanel<Resp>("usage/tokens", spec),
  });
  const data = q.data;

  // Prefer the typed breakdown; fall back to the flat daily array if the
  // backend hasn't returned it (older API shape).
  const rows: DailyRow[] = data?.daily_by_type ?? data?.daily ?? [];
  const totals = data?.totals?.by_type ?? {};

  const max = rows.length
    ? Math.max(
        1,
        ...rows.map((r) =>
          TYPES.reduce(
            (acc, t) => acc + ((r as Record<string, number>)[t.key] ?? 0),
            0,
          ),
        ),
      )
    : 1;

  return (
    <div className="rounded-lg border border-zinc-800 p-4">
      <div className="flex items-center justify-between">
        <div className="text-xs uppercase tracking-wider text-zinc-500">
          Token usage
        </div>
        <div className="text-sm font-mono">
          {data ? fmt.format(data.totals.total_tokens) : ""}
        </div>
      </div>

      <div className="mt-3 flex items-end gap-1 h-24">
        {rows.map((r) => {
          const total = TYPES.reduce(
            (acc, t) => acc + ((r as Record<string, number>)[t.key] ?? 0),
            0,
          );
          const heightPct = (total / max) * 100;
          return (
            <div
              key={r.date}
              className="flex-1 flex flex-col-reverse rounded-sm overflow-hidden"
              style={{ height: `${heightPct}%` }}
              title={`${r.date}: ${fmt.format(total)} tokens`}
            >
              {TYPES.map((t) => {
                const v = (r as Record<string, number>)[t.key] ?? 0;
                if (!v) return null;
                const slicePct = (v / total) * 100;
                return (
                  <div
                    key={t.key}
                    className={t.cls}
                    style={{ height: `${slicePct}%` }}
                    title={`${t.label}: ${fmt.format(v)}`}
                  />
                );
              })}
            </div>
          );
        })}
      </div>

      <div className="mt-3 flex flex-wrap gap-x-3 gap-y-1 text-xs text-zinc-400">
        {TYPES.filter((t) => (totals[t.key] ?? 0) > 0).map((t) => (
          <span key={t.key} className="inline-flex items-center gap-1">
            <span className={`inline-block w-2 h-2 rounded-sm ${t.cls}`} />
            <span>{t.label}</span>
            <span className="text-zinc-500 font-mono">
              {fmt.format(totals[t.key] ?? 0)}
            </span>
          </span>
        ))}
      </div>
    </div>
  );
}
