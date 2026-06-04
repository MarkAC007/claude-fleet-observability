import { useQuery } from "@tanstack/react-query";
import { fetchPanel, FilterSpec } from "../../lib/api";

type Item = {
  plugin: string;
  version: string;
  marketplace: string;
  scope: string;
  has_hooks: boolean;
  has_mcp: boolean;
  skill_path_count: number;
  loads: number;
  users: number;
  sessions: number;
};

type Resp = {
  items: Item[];
  total_pairs: number;
  total_plugins: number;
};

const fmt = new Intl.NumberFormat("en-US");

function Badge({ on, label }: { on: boolean; label: string }) {
  return (
    <span
      className={
        "inline-block px-1.5 py-0.5 rounded text-[10px] font-mono mr-1 " +
        (on
          ? "bg-emerald-700/40 text-emerald-200"
          : "bg-zinc-800 text-zinc-500")
      }
    >
      {label}
    </span>
  );
}

export function PluginsPanel({ spec }: { spec: FilterSpec }) {
  const q = useQuery({
    queryKey: ["plugins/deployed", spec],
    queryFn: () => fetchPanel<Resp>("plugins/deployed", spec),
  });

  const data = q.data;
  const items = data?.items ?? [];

  return (
    <div className="rounded-lg border border-zinc-800 col-span-1 md:col-span-2">
      <div className="flex items-baseline justify-between px-4 py-2 border-b border-zinc-800">
        <div className="text-xs uppercase tracking-wider text-zinc-500">
          Plugins deployed
        </div>
        <div className="text-sm font-mono text-zinc-300">
          {q.isLoading
            ? "…"
            : q.isError
              ? <span className="text-rose-400">err</span>
              : data
                ? `${data.total_plugins} plugins · ${data.total_pairs} versions`
                : "—"}
        </div>
      </div>

      {q.isError && (
        <div className="px-4 py-3 text-sm text-rose-400">
          Failed to load plugins.
        </div>
      )}

      {!q.isLoading && !q.isError && items.length === 0 && (
        <div className="px-4 py-3 text-sm text-zinc-500">
          No plugin_loaded events in this scope.
        </div>
      )}

      {items.length > 0 && (
        <div className="overflow-x-auto">
          <table className="w-full text-sm font-mono min-w-[720px]">
            <thead>
              <tr className="text-left text-xs text-zinc-500">
                <th className="px-4 py-2">Plugin</th>
                <th className="px-4 py-2">Version</th>
                <th className="px-4 py-2">Marketplace</th>
                <th className="px-4 py-2">Capabilities</th>
                <th className="px-4 py-2 text-right">Users</th>
                <th className="px-4 py-2 text-right">Sessions</th>
                <th className="px-4 py-2 text-right">Loads</th>
              </tr>
            </thead>
            <tbody>
              {items.map((i) => (
                <tr
                  key={`${i.plugin}-${i.version}-${i.marketplace}-${i.scope}`}
                  className="border-t border-zinc-900"
                >
                  <td
                    className="px-4 py-2 max-w-[200px] truncate"
                    title={i.plugin}
                  >
                    {i.plugin}
                  </td>
                  <td className="px-4 py-2 text-zinc-400">{i.version || "—"}</td>
                  <td
                    className="px-4 py-2 text-zinc-500 max-w-[200px] truncate"
                    title={i.marketplace}
                  >
                    {i.marketplace || "—"}
                  </td>
                  <td className="px-4 py-2 whitespace-nowrap">
                    <Badge on={i.has_hooks} label="hooks" />
                    <Badge on={i.has_mcp} label="mcp" />
                    {i.skill_path_count > 0 && (
                      <Badge
                        on={true}
                        label={`${i.skill_path_count} skill${
                          i.skill_path_count === 1 ? "" : "s"
                        }`}
                      />
                    )}
                  </td>
                  <td className="px-4 py-2 text-right">{fmt.format(i.users)}</td>
                  <td className="px-4 py-2 text-right">
                    {fmt.format(i.sessions)}
                  </td>
                  <td className="px-4 py-2 text-right">{fmt.format(i.loads)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
