import { createRoute } from "@tanstack/react-router";
import { Route as RootRoute } from "./__root";
import { useQuery } from "@tanstack/react-query";

type Brand = {
  org_name: string;
  logo_url: string;
  favicon_url: string;
  primary_hex: string;
  accent_hex: string;
  domain: string;
  login_tagline: string;
};

type Paths = { logo: string; favicon: string };

type AdminBrand = {
  brand: Brand;
  env_locked: Record<keyof Brand, boolean>;
  assets_dir: string;
  paths: Paths;
  db_row: Partial<Brand> | null;
};

const ENDPOINT = "/api/admin/brand";

async function fetchAdminBrand(): Promise<AdminBrand> {
  const res = await fetch(ENDPOINT, { credentials: "same-origin" });
  if (!res.ok) throw new Error(`${ENDPOINT} → ${res.status}`);
  return res.json();
}

export const Route = createRoute({
  getParentRoute: () => RootRoute,
  path: "/admin/brand",
  component: BrandPage,
});

function Field({
  label,
  value,
  envLocked,
}: {
  label: string;
  value: string;
  envLocked: boolean;
}) {
  return (
    <div className="space-y-1">
      <div className="text-xs uppercase text-zinc-500 flex items-center gap-2">
        <span>{label}</span>
        {envLocked && (
          <span
            className="text-[10px] uppercase tracking-wider border border-zinc-800 rounded px-1.5 py-[1px] text-zinc-400"
            title="Pinned by env var; admin-UI override is shadowed at resolve time"
          >
            env-pinned
          </span>
        )}
      </div>
      <code className="block bg-zinc-900 rounded px-3 py-2 text-xs font-mono break-all">
        {value || "(unset)"}
      </code>
    </div>
  );
}

function BrandPage() {
  const { data, isLoading, error } = useQuery({
    queryKey: ["admin-brand"],
    queryFn: fetchAdminBrand,
  });
  if (isLoading || !data) return <div>loading…</div>;
  if (error) return <div className="text-red-400">{(error as Error).message}</div>;
  const { brand, env_locked, assets_dir, paths } = data;
  return (
    <div className="space-y-6 max-w-3xl">
      <div className="space-y-1">
        <h2 className="text-lg font-semibold">Brand — configured values</h2>
        <p className="text-sm text-zinc-400">
          DESIGN §8: env vars are authoritative at deploy time; the brand table
          fills any field the operator did not pin. Admin UI is read-only in
          v1 — operators drop logo + favicon files into <code>{assets_dir}</code>.
        </p>
      </div>

      <section className="border border-zinc-800 rounded p-4 space-y-3">
        <Field label="Org name" value={brand.org_name} envLocked={env_locked.org_name} />
        <Field label="Login tagline" value={brand.login_tagline} envLocked={env_locked.login_tagline} />
        <Field label="Domain" value={brand.domain} envLocked={env_locked.domain} />
        <Field label="Primary colour" value={brand.primary_hex} envLocked={env_locked.primary_hex} />
        <Field label="Accent colour" value={brand.accent_hex} envLocked={env_locked.accent_hex} />
      </section>

      <section className="border border-zinc-800 rounded p-4 space-y-3">
        <div className="text-xs uppercase text-zinc-500">Brand asset files (drop on disk)</div>
        <Field label="Logo URL" value={brand.logo_url} envLocked={env_locked.logo_url} />
        <Field label="Logo path on disk" value={paths.logo} envLocked={false} />
        <Field label="Favicon URL" value={brand.favicon_url} envLocked={env_locked.favicon_url} />
        <Field label="Favicon path on disk" value={paths.favicon} envLocked={false} />
        <p className="text-xs text-zinc-500">
          No upload-via-admin-UI in v1 (DESIGN §15 #10). Ship assets to{" "}
          <code>{assets_dir}</code> via rsync / git / next compose rebuild, then
          point the env URL at the new filename.
        </p>
      </section>
    </div>
  );
}
