import { useQuery } from "@tanstack/react-query";
import { fetchPanel, FilterSpec } from "../../lib/api";

type Summary = {
  sessions: number;
  tokens: number;
  tools: number;
  errors: number;
  scope?: string;
};

const TILES: { key: keyof Summary; label: string }[] = [
  { key: "sessions", label: "Sessions" },
  { key: "tokens", label: "Tokens" },
  { key: "tools", label: "Tool calls" },
  { key: "errors", label: "Errors" },
];

export function KpiRow({ spec }: { spec: FilterSpec }) {
  const q = useQuery({
    queryKey: ["summary", spec],
    queryFn: () => fetchPanel<Summary>("summary", spec),
  });
  const data = q.data;
  return (
    <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
      {TILES.map((t) => (
        <div key={t.key} className="rounded-lg border border-zinc-800 p-4">
          <div className="text-xs uppercase tracking-wider text-zinc-500">
            {t.label}
          </div>
          <div className="mt-1 text-2xl font-semibold font-mono">
            {q.isLoading ? "…" : data ? String(data[t.key] ?? 0) : "—"}
          </div>
        </div>
      ))}
    </div>
  );
}
