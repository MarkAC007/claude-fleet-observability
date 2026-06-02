import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { fetchPanel, FilterSpec } from "../../lib/api";

type Row = {
  tool_name: string;
  calls: number;
  p50_ms: number;
  p95_ms: number;
  max_ms: number;
};
type Resp = { tools: Row[] };

type SortKey = keyof Row;
type SortDir = "asc" | "desc";

const fmt = new Intl.NumberFormat("en-US");

function sortRows(rows: Row[], key: SortKey, dir: SortDir): Row[] {
  const sign = dir === "asc" ? 1 : -1;
  return [...rows].sort((a, b) => {
    const va = a[key];
    const vb = b[key];
    if (typeof va === "string" && typeof vb === "string") {
      return va.localeCompare(vb) * sign;
    }
    return ((va as number) - (vb as number)) * sign;
  });
}

function HeaderCell({
  label,
  active,
  dir,
  onClick,
  align = "left",
}: {
  label: string;
  active: boolean;
  dir: SortDir;
  onClick: () => void;
  align?: "left" | "right";
}) {
  return (
    <th
      className={`px-4 py-2 text-xs text-${align} text-zinc-500 cursor-pointer select-none hover:text-zinc-300`}
      onClick={onClick}
    >
      <span>{label}</span>
      <span className="ml-1 text-zinc-600">
        {active ? (dir === "asc" ? "↑" : "↓") : "↕"}
      </span>
    </th>
  );
}

export function ToolLatency({ spec }: { spec: FilterSpec }) {
  const q = useQuery({
    queryKey: ["tools_latency", spec],
    queryFn: () => fetchPanel<Resp>("tools/latency", spec),
  });
  // Default: sort by p95 desc — "show me what's slowest first" is the
  // operationally-interesting view for this panel.
  const [sortKey, setSortKey] = useState<SortKey>("p95_ms");
  const [sortDir, setSortDir] = useState<SortDir>("desc");

  const handleSort = (k: SortKey) => {
    if (k === sortKey) {
      setSortDir(sortDir === "asc" ? "desc" : "asc");
    } else {
      setSortKey(k);
      // Numeric defaults: descending (biggest first). Tool name: ascending.
      setSortDir(k === "tool_name" ? "asc" : "desc");
    }
  };

  const rows = q.data?.tools ?? [];
  const sorted = sortRows(rows, sortKey, sortDir);

  return (
    <div className="rounded-lg border border-zinc-800">
      <div className="px-4 py-2 text-xs uppercase tracking-wider text-zinc-500 border-b border-zinc-800">
        Tool latency (ms)
      </div>
      <table className="w-full text-sm font-mono">
        <thead>
          <tr className="text-left text-xs">
            <HeaderCell
              label="Tool"
              active={sortKey === "tool_name"}
              dir={sortDir}
              onClick={() => handleSort("tool_name")}
            />
            <HeaderCell
              label="calls"
              align="right"
              active={sortKey === "calls"}
              dir={sortDir}
              onClick={() => handleSort("calls")}
            />
            <HeaderCell
              label="p50"
              align="right"
              active={sortKey === "p50_ms"}
              dir={sortDir}
              onClick={() => handleSort("p50_ms")}
            />
            <HeaderCell
              label="p95"
              align="right"
              active={sortKey === "p95_ms"}
              dir={sortDir}
              onClick={() => handleSort("p95_ms")}
            />
            <HeaderCell
              label="max"
              align="right"
              active={sortKey === "max_ms"}
              dir={sortDir}
              onClick={() => handleSort("max_ms")}
            />
          </tr>
        </thead>
        <tbody>
          {sorted.map((r) => (
            <tr key={r.tool_name} className="border-t border-zinc-900">
              <td className="px-4 py-2">{r.tool_name}</td>
              <td className="px-4 py-2 text-right">{fmt.format(r.calls)}</td>
              <td className="px-4 py-2 text-right">{fmt.format(r.p50_ms)}</td>
              <td className="px-4 py-2 text-right">{fmt.format(r.p95_ms)}</td>
              <td className="px-4 py-2 text-right">{fmt.format(r.max_ms)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
