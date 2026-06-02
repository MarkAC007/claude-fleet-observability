import { useQuery } from "@tanstack/react-query";
import { fetchPanel, FilterSpec } from "../../lib/api";

type Resp = { commits: number; pull_requests: number; lines_of_code: number };

const TILES: { key: keyof Resp; label: string }[] = [
  { key: "commits", label: "Commits" },
  { key: "pull_requests", label: "PRs" },
  { key: "lines_of_code", label: "LoC" },
];

export function Productivity({ spec }: { spec: FilterSpec }) {
  const q = useQuery({
    queryKey: ["productivity", spec],
    queryFn: () => fetchPanel<Resp>("productivity", spec),
  });
  return (
    <div className="rounded-lg border border-zinc-800 p-4 grid grid-cols-3 gap-3">
      {TILES.map((t) => (
        <div key={t.key}>
          <div className="text-xs uppercase text-zinc-500">{t.label}</div>
          <div className="text-xl font-mono">
            {q.data ? String(q.data[t.key] ?? 0) : "—"}
          </div>
        </div>
      ))}
    </div>
  );
}
