import { createRoute } from "@tanstack/react-router";
import { Route as RootRoute } from "./__root";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

type Skill = {
  id: number;
  name: string;
  version: string;
  status: string;
  requirement: string;
  description: string;
};

type ListResp = { skills: Skill[] };
type OptinResp = { opted_in: string[] };

async function fetchApprovedSkills(): Promise<Skill[]> {
  const res = await fetch("/api/skills/registry?status=approved", {
    credentials: "same-origin",
  });
  if (!res.ok) throw new Error(`/api/skills/registry → ${res.status}`);
  const doc: ListResp = await res.json();
  return doc.skills;
}

async function fetchOptins(): Promise<string[]> {
  const res = await fetch("/api/skills/optin", { credentials: "same-origin" });
  if (!res.ok) throw new Error(`/api/skills/optin → ${res.status}`);
  const doc: OptinResp = await res.json();
  return doc.opted_in;
}

async function postOptin(name: string): Promise<string[]> {
  const res = await fetch(`/api/skills/optin/${encodeURIComponent(name)}`, {
    method: "POST",
    credentials: "same-origin",
  });
  if (!res.ok) throw new Error(`/api/skills/optin/${name} POST → ${res.status}`);
  const doc: OptinResp = await res.json();
  return doc.opted_in;
}

async function deleteOptin(name: string): Promise<string[]> {
  const res = await fetch(`/api/skills/optin/${encodeURIComponent(name)}`, {
    method: "DELETE",
    credentials: "same-origin",
  });
  if (!res.ok) throw new Error(`/api/skills/optin/${name} DELETE → ${res.status}`);
  const doc: OptinResp = await res.json();
  return doc.opted_in;
}

export const Route = createRoute({
  getParentRoute: () => RootRoute,
  path: "/me/skills",
  component: MySkillsPage,
});

function MySkillsPage() {
  const qc = useQueryClient();
  const skillsQ = useQuery({ queryKey: ["my-skills"], queryFn: fetchApprovedSkills });
  const optinQ = useQuery({ queryKey: ["my-optins"], queryFn: fetchOptins });

  const optin = useMutation({
    mutationFn: postOptin,
    onSuccess: (opted_in) => qc.setQueryData(["my-optins"], opted_in),
  });
  const optout = useMutation({
    mutationFn: deleteOptin,
    onSuccess: (opted_in) => qc.setQueryData(["my-optins"], opted_in),
  });

  if (skillsQ.isLoading || optinQ.isLoading) return <div>loading…</div>;
  if (skillsQ.error) return <div className="text-red-400">{(skillsQ.error as Error).message}</div>;

  const skills = skillsQ.data ?? [];
  const opted = new Set(optinQ.data ?? []);
  const mandatory = skills.filter((s) => s.requirement === "mandatory");
  const recommended = skills.filter((s) => s.requirement === "recommended");

  return (
    <div className="space-y-6 max-w-4xl">
      <h2 className="text-lg font-semibold">My skills</h2>

      <section>
        <h3 className="text-sm uppercase text-zinc-500 mb-2">Required</h3>
        <ul className="space-y-1">
          {mandatory.map((s) => (
            <li key={s.id} className="border border-zinc-900 rounded px-3 py-2 text-sm">
              <span className="font-mono">{s.name}</span>
              <span className="text-zinc-500"> · v{s.version}</span>
              <span className="ml-2 text-xs px-2 py-0.5 rounded bg-zinc-900 text-zinc-300">
                Required
              </span>
              {s.description ? (
                <div className="text-zinc-400 mt-1">{s.description}</div>
              ) : null}
            </li>
          ))}
        </ul>
      </section>

      <section>
        <h3 className="text-sm uppercase text-zinc-500 mb-2">Recommended catalog</h3>
        <ul className="space-y-1">
          {recommended.map((s) => {
            const isIn = opted.has(s.name);
            return (
              <li
                key={s.id}
                className="flex items-start justify-between border border-zinc-900 rounded px-3 py-2 text-sm"
              >
                <div>
                  <span className="font-mono">{s.name}</span>
                  <span className="text-zinc-500"> · v{s.version}</span>
                  {s.description ? (
                    <div className="text-zinc-400 mt-1">{s.description}</div>
                  ) : null}
                </div>
                <button
                  className={`px-2 py-1 rounded text-xs ${
                    isIn
                      ? "bg-emerald-800 hover:bg-emerald-700"
                      : "bg-zinc-800 hover:bg-zinc-700"
                  }`}
                  onClick={() =>
                    (isIn ? optout : optin).mutate(s.name)
                  }
                >
                  {isIn ? "Opted in" : "Opt in"}
                </button>
              </li>
            );
          })}
          {recommended.length === 0 ? (
            <li className="text-zinc-500 text-sm">no recommended skills yet</li>
          ) : null}
        </ul>
      </section>
    </div>
  );
}
