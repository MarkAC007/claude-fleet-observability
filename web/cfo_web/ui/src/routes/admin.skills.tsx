import { createRoute } from "@tanstack/react-router";
import { Route as RootRoute } from "./__root";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

type Skill = {
  id: number;
  name: string;
  version: string;
  status: string;
  source: string;
  requirement: string;
  description: string;
  rejection_reason: string | null;
  deprecated_at: string | null;
  approved_at: string | null;
};

type ListResp = { skills: Skill[] };

async function fetchRegistry(status: string | null): Promise<Skill[]> {
  const qs = status ? `?status=${encodeURIComponent(status)}` : "";
  const res = await fetch(`/api/skills/registry${qs}`, {
    credentials: "same-origin",
  });
  if (!res.ok) throw new Error(`/api/skills/registry → ${res.status}`);
  const doc: ListResp = await res.json();
  return doc.skills;
}

async function transition(id: number, action: string, body?: object): Promise<Skill> {
  const res = await fetch(`/api/skills/registry/${id}/${action}`, {
    method: "POST",
    credentials: "same-origin",
    headers: { "Content-Type": "application/json" },
    body: body ? JSON.stringify(body) : "{}",
  });
  if (!res.ok) throw new Error(`/api/skills/registry/${id}/${action} → ${res.status}`);
  return res.json();
}

export const Route = createRoute({
  getParentRoute: () => RootRoute,
  path: "/admin/skills",
  component: SkillsAdminPage,
});

const TABS: { key: string; label: string }[] = [
  { key: "review", label: "Review queue" },
  { key: "approved", label: "Approved" },
  { key: "deprecated", label: "Deprecated" },
  { key: "all", label: "All" },
];

function SkillsAdminPage() {
  const [tab, setTab] = useState<string>("review");
  const qc = useQueryClient();
  const statusFilter = tab === "all" ? null : tab;

  const { data, isLoading, error } = useQuery({
    queryKey: ["admin-skills-registry", statusFilter],
    queryFn: () => fetchRegistry(statusFilter),
  });

  const approve = useMutation({
    mutationFn: (id: number) => transition(id, "approve"),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["admin-skills-registry"] }),
  });
  const reject = useMutation({
    mutationFn: ({ id, reason }: { id: number; reason: string }) =>
      transition(id, "reject", { reason }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["admin-skills-registry"] }),
  });
  const deprecate = useMutation({
    mutationFn: (id: number) => transition(id, "deprecate"),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["admin-skills-registry"] }),
  });

  return (
    <div className="space-y-4 max-w-5xl">
      <h2 className="text-lg font-semibold">Skills registry</h2>
      <p className="text-sm text-zinc-400">
        Single-click approve / inline reject-with-reason. Patterned on GitHub
        PR review, not a Jira workflow.
      </p>
      <div className="flex gap-2 border-b border-zinc-900">
        {TABS.map((t) => (
          <button
            key={t.key}
            className={`px-3 py-1 text-sm ${
              tab === t.key ? "border-b-2 border-zinc-300" : "text-zinc-500"
            }`}
            onClick={() => setTab(t.key)}
          >
            {t.label}
          </button>
        ))}
      </div>
      {isLoading ? <div>loading…</div> : null}
      {error ? <div className="text-red-400">{(error as Error).message}</div> : null}
      <ul className="space-y-2">
        {(data ?? []).map((s) => (
          <SkillRow
            key={s.id}
            skill={s}
            onApprove={() => approve.mutate(s.id)}
            onReject={(reason) => reject.mutate({ id: s.id, reason })}
            onDeprecate={() => deprecate.mutate(s.id)}
          />
        ))}
      </ul>
    </div>
  );
}

function SkillRow({
  skill,
  onApprove,
  onReject,
  onDeprecate,
}: {
  skill: Skill;
  onApprove: () => void;
  onReject: (reason: string) => void;
  onDeprecate: () => void;
}) {
  const [rejecting, setRejecting] = useState(false);
  const [reason, setReason] = useState("");
  return (
    <li className="border border-zinc-900 rounded p-3 text-sm">
      <div className="flex items-center justify-between">
        <div>
          <span className="font-mono">{skill.name}</span>
          <span className="text-zinc-500"> · v{skill.version}</span>
          <span className="ml-2 inline-block text-xs px-2 py-0.5 rounded bg-zinc-900 text-zinc-300">
            {skill.requirement}
          </span>
          <span className="ml-2 inline-block text-xs px-2 py-0.5 rounded bg-zinc-900 text-zinc-300">
            {skill.status}
          </span>
        </div>
        <div className="flex gap-2">
          {skill.status === "review" ? (
            <>
              <button
                className="px-2 py-1 bg-emerald-700 hover:bg-emerald-600 rounded text-xs"
                onClick={onApprove}
              >
                Approve
              </button>
              <button
                className="px-2 py-1 bg-red-700 hover:bg-red-600 rounded text-xs"
                onClick={() => setRejecting(!rejecting)}
              >
                Reject
              </button>
            </>
          ) : null}
          {skill.status === "approved" ? (
            <button
              className="px-2 py-1 bg-amber-700 hover:bg-amber-600 rounded text-xs"
              onClick={onDeprecate}
            >
              Deprecate
            </button>
          ) : null}
        </div>
      </div>
      {skill.description ? (
        <div className="text-zinc-400 mt-1">{skill.description}</div>
      ) : null}
      {skill.rejection_reason ? (
        <div className="text-amber-400 mt-1">
          Rejected: {skill.rejection_reason}
        </div>
      ) : null}
      {rejecting ? (
        <div className="mt-2 flex gap-2">
          <textarea
            className="flex-1 bg-zinc-950 border border-zinc-900 rounded px-2 py-1 text-xs"
            placeholder="reason"
            rows={2}
            value={reason}
            onChange={(e) => setReason(e.target.value)}
          />
          <button
            className="px-2 py-1 bg-red-700 hover:bg-red-600 rounded text-xs"
            onClick={() => {
              onReject(reason);
              setRejecting(false);
              setReason("");
            }}
          >
            Submit reject
          </button>
        </div>
      ) : null}
    </li>
  );
}
