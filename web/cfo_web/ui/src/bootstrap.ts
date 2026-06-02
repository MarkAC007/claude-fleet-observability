// M7 — SPA bootstrap. Fetch the resolved brand from /api/brand and apply
// CSS variables + favicon + document title BEFORE React mounts, so the
// first paint is already branded (no flash-of-unbranded-content per
// DESIGN §8).
//
// If the fetch fails (DB down, network glitch), fall through to defaults
// already declared in index.css — the SPA still loads, just unbranded.

interface BrandResponse {
  org_name: string;
  logo_url: string;
  favicon_url: string;
  primary_hex: string;
  accent_hex: string;
  domain: string;
  login_tagline: string;
  assets_dir: string;
}

function applyBrand(brand: BrandResponse): void {
  const root = document.documentElement;
  root.style.setProperty("--brand-primary", brand.primary_hex);
  root.style.setProperty("--brand-accent", brand.accent_hex);

  document.title = brand.org_name;

  // Replace any existing favicon <link>; create one if absent.
  let link = document.querySelector<HTMLLinkElement>('link[rel="icon"]');
  if (!link) {
    link = document.createElement("link");
    link.rel = "icon";
    document.head.appendChild(link);
  }
  link.href = brand.favicon_url;
}

async function loadBrand(): Promise<void> {
  try {
    const resp = await fetch("/api/brand");
    if (!resp.ok) return;
    const brand = (await resp.json()) as BrandResponse;
    applyBrand(brand);
  } catch {
    // Silent fallthrough — CSS-var defaults in index.css take over.
  }
}

await loadBrand();
await import("./main");

export {};
