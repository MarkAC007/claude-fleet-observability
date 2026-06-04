import { useQuery } from "@tanstack/react-query";
import { fetchPanel, FilterSpec } from "../../lib/api";

type Item = {
  skill: string;
  trigger: string;
  invocations: number;
  sessions: number;
  cost_usd: number;
  tokens: number;
};

type Resp = {
  items: Item[];
  shown: number;
  total_skills_overall: number;
  truncated: boolean;
  attribution_note: string;
};

const fmt = new Intl.NumberFormat("en-US");
const fmtUsd = new Intl.NumberFormat("en-US", {
  style: "currency",
  currency: "USD",
  maximumFractionDigits: 4,
});

export function SkillsPanel({ spec }: { spec: FilterSpec }) {
  const q = useQuery({
    queryKey: ["skills/activity", spec],
    queryFn: () => fetchPanel<Resp>("skills/activity", spec),
  });

  const data = q.data;
  const items = data?.items ?? [];
  const total = data?.total_skills_overall ?? 0;
  const truncated = data?.truncated ?? false;

  // For the bar overlays we scale against the most-invoked skill so even
  // a skill with one activation gets a visible bar.
  const maxInv = items.reduce((m, i) => Math.max(m, i.invocations), 1);

  return (
    <div className="rounded-lg border border-zinc-800 col-span-1 md:col-span-2">
      <div className="flex items-baseline justify-between px-4 py-2 border-b border-zinc-800">
        <div className="text-xs uppercase tracking-wider text-zinc-500">
          Skills
        </div>
        <div className="text-sm font-mono text-zinc-300">
          {q.isLoading ? (
            "…"
          ) : q.isError ? (
            <span className="text-rose-400">err</span>
          ) : truncated ? (
            <span>
              showing {items.length} of {total}
            </span>
          ) : (
            `${total} distinct`
          )}
        </div>
      </div>

      {q.isError && (
        <div className="px-4 py-3 text-sm text-rose-400">
          Failed to load skills.
        </div>
      )}

      {!q.isLoading && !q.isError && items.length === 0 && (
        <div className="px-4 py-3 text-sm text-zinc-500">
          No skill activations in this scope. If you expected some, check
          that <span className="font-mono">OTEL_LOGS_EXPORTER=otlp</span> is
          set on the senders.
        </div>
      )}

      {items.length > 0 && (
        <>
          <div className="overflow-x-auto">
            <table className="w-full text-sm font-mono min-w-[640px]">
              <thead>
                <tr className="text-left text-xs text-zinc-500">
                  <th className="px-4 py-2">Skill</th>
                  <th className="px-4 py-2">Trigger</th>
                  <th className="px-4 py-2 text-right whitespace-nowrap">
                    Invocations
                  </th>
                  <th className="px-4 py-2 text-right">Sessions</th>
                  <th className="px-4 py-2 text-right">Tokens</th>
                  <th className="px-4 py-2 text-right">Cost</th>
                </tr>
              </thead>
              <tbody>
                {items.map((i) => {
                  const pct = (i.invocations / maxInv) * 100;
                  return (
                    <tr
                      key={`${i.skill}-${i.trigger}`}
                      className="border-t border-zinc-900"
                    >
                      <td className="px-4 py-2 relative max-w-[240px]">
                        <div
                          className="absolute inset-y-0 left-0 bg-emerald-500/10 rounded-r"
                          style={{ width: `${pct}%` }}
                          aria-hidden="true"
                        />
                        <span
                          className="relative block truncate"
                          title={i.skill}
                        >
                          {i.skill}
                        </span>
                      </td>
                      <td
                        className="px-4 py-2 text-zinc-500 max-w-[140px] truncate"
                        title={i.trigger}
                      >
                        {i.trigger}
                      </td>
                      <td className="px-4 py-2 text-right">
                        {fmt.format(i.invocations)}
                      </td>
                      <td className="px-4 py-2 text-right">
                        {fmt.format(i.sessions)}
                      </td>
                      <td className="px-4 py-2 text-right">
                        {fmt.format(i.tokens)}
                      </td>
                      <td className="px-4 py-2 text-right whitespace-nowrap">
                        {fmtUsd.format(i.cost_usd)}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          {data?.attribution_note && (
            <div className="px-4 py-2 text-xs text-zinc-500 border-t border-zinc-900">
              {data.attribution_note}
            </div>
          )}
        </>
      )}
    </div>
  );
}
