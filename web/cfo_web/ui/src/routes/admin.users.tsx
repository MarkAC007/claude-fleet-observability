import { createRoute } from "@tanstack/react-router";
import { Route as RootRoute } from "./__root";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";

type UserRow = {
  id: number;
  account_uuid: string | null;
  enduser_id: string | null;
  email: string | null;
  email_normalized: string | null;
  display_name: string | null;
  role: string;
};

type UsersResp = { rows: UserRow[]; total: number };

const ROLES = ["admin", "member", "viewer"] as const;
type Role = (typeof ROLES)[number];

async function fetchUsers(): Promise<UsersResp> {
  const res = await fetch("/api/users", { credentials: "same-origin" });
  if (!res.ok) throw new Error(`/api/users → ${res.status}`);
  return res.json();
}

async function fetchSelf(): Promise<number | null> {
  // /auth/forward bounces with X-Auth-User-Id when authenticated. We
  // don't have a dedicated /api/me endpoint yet — fall back to reading
  // the same header on a no-op admin probe.
  try {
    const res = await fetch("/auth/forward", { credentials: "same-origin" });
    const raw = res.headers.get("x-auth-user-id");
    return raw ? Number(raw) : null;
  } catch {
    return null;
  }
}

async function patchRole(userId: number, role: Role): Promise<UserRow> {
  const res = await fetch(`/api/users/${userId}/role`, {
    method: "PATCH",
    credentials: "same-origin",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ role }),
  });
  if (!res.ok) throw new Error(`/api/users/${userId}/role → ${res.status}`);
  return res.json();
}

export const Route = createRoute({
  getParentRoute: () => RootRoute,
  path: "/admin/users",
  component: UsersPage,
});

function UsersPage() {
  const qc = useQueryClient();
  const { data, isLoading, error } = useQuery({
    queryKey: ["admin-users"],
    queryFn: fetchUsers,
  });
  const [selfId, setSelfId] = useState<number | null>(null);
  useEffect(() => {
    void fetchSelf().then(setSelfId);
  }, []);

  const change = useMutation({
    mutationFn: ({ id, role }: { id: number; role: Role }) => patchRole(id, role),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["admin-users"] }),
  });

  return (
    <div className="p-4 space-y-4">
      <h1 className="text-2xl font-semibold">Users</h1>
      <p className="text-sm text-gray-600">
        Admin can change any other user's role. Role changes are audited and
        retained forever (DESIGN §9). You cannot change your own role — ask
        another admin to act if needed.
      </p>
      {isLoading && <p>Loading…</p>}
      {error && <p className="text-red-600">{String(error)}</p>}
      {data && (
        <table className="text-sm border w-full max-w-3xl">
          <thead className="bg-gray-100">
            <tr>
              <th className="border px-2 py-1">id</th>
              <th className="border px-2 py-1">display name</th>
              <th className="border px-2 py-1">email</th>
              <th className="border px-2 py-1">role</th>
            </tr>
          </thead>
          <tbody>
            {data.rows.map((u) => {
              const isSelf = selfId === u.id;
              return (
                <tr key={u.id}>
                  <td className="border px-2 py-1 font-mono">{u.id}</td>
                  <td className="border px-2 py-1">{u.display_name ?? "—"}</td>
                  <td className="border px-2 py-1 font-mono">{u.email ?? "—"}</td>
                  <td className="border px-2 py-1">
                    <select
                      className="border rounded px-1 py-0.5"
                      value={u.role}
                      disabled={isSelf || change.isPending}
                      onChange={(e) =>
                        change.mutate({ id: u.id, role: e.target.value as Role })
                      }
                    >
                      {ROLES.map((r) => (
                        <option key={r} value={r}>
                          {r}
                        </option>
                      ))}
                    </select>
                    {isSelf && (
                      <span className="ml-2 text-xs text-gray-500">(you)</span>
                    )}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      )}
    </div>
  );
}
