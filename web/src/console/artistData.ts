// The artist's console: typed, defensive readers and the calls behind it (docs/artist-controls-api.md):
// GET /api/rules, PUT /api/rules/{song_id}, PUT /api/rules, PUT /api/brands, GET /api/sales?status=pending_approval,
// POST /api/sales/{sale_id}/decision and GET /api/summary. Plus an example source for ?mock=1 with test songs
// and fictional brands only. Every price is an example; every licence a draft.

import { readSummary } from "./data";
import type { Money, SaleUse, Summary } from "./data";

export type Mode = "auto" | "approval" | "refused";
export const MODES: { id: Mode; label: string; short: string }[] = [
  { id: "auto", label: "Automat", short: "Auto" },
  { id: "approval", label: "Doar cu acord", short: "Acord" },
  { id: "refused", label: "Niciodată", short: "Nu" },
];
export const MODE_LABEL: Record<Mode, string> = { auto: "Automat", approval: "Doar cu acord", refused: "Niciodată" };

export interface Category {
  id: string;
  label: string;
}

export interface RulesSong {
  song_id: string;
  title: string;
  artist: string | null;
  rights: string | null;
  categories: Record<string, Mode>;
  price: { base: number | null; currency: string; source: "grid" | "artist" };
}

export interface BrandRule {
  brand: string;
  status: "approved" | "blocked";
  scope: string; // "all" or a song_id
}

export interface Rules {
  categories: Category[];
  songs: RulesSong[];
  brands: BrandRule[];
}

export interface PendingSale {
  sale_id: string;
  created_at: string | null;
  customer_kind: string | null;
  customer_name: string | null;
  category: string | null;
  song_id: string | null;
  use: SaleUse | null;
  price: Money | null;
  pending_reason: string | null;
  video_path: string | null;
}

export interface Decided {
  sale_id: string;
  status: string | null;
  licence_id: string | null;
}

// ---------- small readers ----------

type Obj = Record<string, unknown>;
const obj = (v: unknown): Obj | null => (v !== null && typeof v === "object" && !Array.isArray(v) ? (v as Obj) : null);
const str = (v: unknown): string | null => (typeof v === "string" && v.trim() !== "" ? v : null);
const num = (v: unknown): number | null => (typeof v === "number" && Number.isFinite(v) ? v : null);
const list = (v: unknown, key: string): unknown[] => (Array.isArray(v) ? v : Array.isArray(obj(v)?.[key]) ? (obj(v)?.[key] as unknown[]) : []);
const isMode = (v: unknown): v is Mode => v === "auto" || v === "approval" || v === "refused";

export function readRules(raw: unknown): Rules {
  const o = obj(raw) ?? {};
  const categories: Category[] = [];
  for (const c of list(o.categories, "categories")) {
    const co = obj(c);
    const id = str(co?.id);
    if (id) categories.push({ id, label: str(co?.label) ?? id });
  }
  const songs: RulesSong[] = [];
  for (const s of list(o.songs, "songs")) {
    const so = obj(s);
    const id = str(so?.song_id);
    if (!so || !id) continue;
    const modes: Record<string, Mode> = {};
    const cats = obj(so.categories) ?? {};
    for (const [k, v] of Object.entries(cats)) if (isMode(v)) modes[k] = v;
    const p = obj(so.price);
    songs.push({
      song_id: id,
      title: str(so.title) ?? id,
      artist: str(so.artist),
      rights: str(so.rights),
      categories: modes,
      price: {
        base: num(p?.base),
        currency: str(p?.currency) ?? "EUR",
        source: p?.source === "artist" ? "artist" : "grid",
      },
    });
  }
  const brands: BrandRule[] = [];
  for (const b of list(o.brands, "brands")) {
    const bo = obj(b);
    const name = str(bo?.brand);
    const status = bo?.status;
    if (name && (status === "approved" || status === "blocked")) brands.push({ brand: name, status, scope: str(bo?.scope) ?? "all" });
  }
  return { categories, songs, brands };
}

function readUse(v: unknown): SaleUse | null {
  const u = obj(v);
  if (!u) return null;
  return {
    platforms: list(u.platforms, "platforms").filter((p): p is string => typeof p === "string"),
    paid: typeof u.paid === "boolean" ? u.paid : null,
    territory: str(u.territory),
    videos: num(u.videos),
    months: num(u.months),
  };
}

export function readPending(raw: unknown): PendingSale[] {
  const out: PendingSale[] = [];
  for (const s of list(raw, "sales")) {
    const o = obj(s);
    const id = str(o?.sale_id);
    if (!o || !id || (o.status !== undefined && o.status !== "pending_approval")) continue;
    const p = obj(o.price);
    out.push({
      sale_id: id,
      created_at: str(o.created_at),
      customer_kind: str(o.customer_kind),
      customer_name: str(o.customer_name),
      category: str(o.category),
      song_id: str(o.song_id),
      use: readUse(o.use),
      price: p && num(p.amount) !== null ? { amount: num(p.amount) ?? 0, currency: str(p.currency) ?? "EUR" } : null,
      pending_reason: str(o.pending_reason),
      video_path: str(o.video_path),
    });
  }
  // the oldest request first: it has waited longest
  return out.sort((a, b) => (a.created_at ?? "").localeCompare(b.created_at ?? ""));
}

// ---------- helpers the page and the tests share ----------

/** One industry across every song: the common mode, or "mixed" when the songs differ. */
export function modeForAll(songs: RulesSong[], cat: string): Mode | "mixed" {
  const seen = new Set(songs.map((s) => s.categories[cat] ?? "auto"));
  if (seen.size !== 1) return seen.size === 0 ? "auto" : "mixed";
  return [...seen][0] as Mode;
}

export function countModes(song: RulesSong, cats: Category[]): Record<Mode, number> {
  const c: Record<Mode, number> = { auto: 0, approval: 0, refused: 0 };
  for (const k of cats) c[song.categories[k.id] ?? "auto"] += 1;
  return c;
}

/** "de 4 min", "de 2 h", "acum" */
export function waitingFor(iso: string | null, now = Date.now()): string | null {
  if (!iso) return null;
  const t = Date.parse(iso);
  if (Number.isNaN(t)) return null;
  const min = Math.floor((now - t) / 60_000);
  if (min < 1) return "acum";
  if (min < 60) return `de ${min} min`;
  return `de ${Math.floor(min / 60)} h`;
}

/** A whole price in EUR from what the artist typed, or null for "back to the grid". Undefined when it is not a price. */
export function parsePrice(text: string): number | null | undefined {
  const t = text.trim();
  if (t === "") return null;
  if (!/^\d{1,6}$/.test(t)) return undefined;
  const n = Number(t);
  return n > 0 ? n : undefined;
}

// ---------- HTTP (same origin) ----------

export class ArtistApiError extends Error {
  constructor(
    public readonly status: number | null,
    message: string,
  ) {
    super(message);
  }
}

async function call(method: string, path: string, body?: unknown, timeoutMs = 6000): Promise<unknown> {
  const ctrl = new AbortController();
  const t = window.setTimeout(() => ctrl.abort(), timeoutMs);
  try {
    const res = await fetch(path, {
      method,
      signal: ctrl.signal,
      headers: body === undefined ? { Accept: "application/json" } : { Accept: "application/json", "Content-Type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
    const data: unknown = await res.json().catch(() => null);
    if (!res.ok) {
      const detail = obj(data)?.detail;
      const message = str(obj(detail)?.message) ?? str(detail) ?? `Serverul a răspuns ${res.status}.`;
      throw new ArtistApiError(res.status, message);
    }
    return data;
  } catch (e) {
    if (e instanceof ArtistApiError) throw e;
    throw new ArtistApiError(null, "Serverul nu răspunde.");
  } finally {
    window.clearTimeout(t);
  }
}

export interface ArtistSource {
  rules(): Promise<Rules>;
  pending(): Promise<PendingSale[]>;
  summary(): Promise<Summary>;
  setSong(songId: string, change: { categories?: Record<string, Mode>; price_base?: number | null }): Promise<void>;
  setAll(categories: Record<string, Mode>): Promise<void>;
  setBrand(brand: string, status: "approved" | "blocked" | "none", scope: string): Promise<void>;
  decide(saleId: string, decision: "approve" | "refuse", rememberBrand: boolean): Promise<Decided>;
}

function readDecided(raw: unknown, saleId: string): Decided {
  const o = obj(raw) ?? {};
  return { sale_id: str(o.sale_id) ?? saleId, status: str(o.status), licence_id: str(o.licence_id) };
}

export const artistApiSource: ArtistSource = {
  rules: async () => readRules(await call("GET", "/api/rules")),
  pending: async () => readPending(await call("GET", "/api/sales?status=pending_approval")),
  summary: async () => readSummary(await call("GET", "/api/summary")),
  setSong: async (songId, change) => {
    await call("PUT", `/api/rules/${encodeURIComponent(songId)}`, change);
  },
  setAll: async (categories) => {
    await call("PUT", "/api/rules", { categories });
  },
  setBrand: async (brand, status, scope) => {
    await call("PUT", "/api/brands", { brand, status, scope });
  },
  decide: async (saleId, decision, rememberBrand) =>
    readDecided(await call("POST", `/api/sales/${encodeURIComponent(saleId)}/decision`, { decision, remember_brand: rememberBrand }), saleId),
};

// ---------- the example source (?mock=1): test songs and fictional brands only ----------

const MOCK_CATEGORIES: Category[] = [
  { id: "alcohol", label: "Alcool" },
  { id: "tobacco", label: "Tutun și vape" },
  { id: "betting", label: "Pariuri și jocuri de noroc" },
  { id: "politics", label: "Politică" },
  { id: "energy_drinks", label: "Băuturi energizante" },
  { id: "kids", label: "Produse pentru copii" },
  { id: "coffee", label: "Cafea" },
  { id: "food", label: "Mâncare și restaurante" },
  { id: "snacks", label: "Dulciuri și snacks" },
  { id: "fashion", label: "Modă" },
  { id: "beauty", label: "Cosmetice" },
  { id: "fitness", label: "Sport și fitness" },
  { id: "automotive", label: "Auto" },
  { id: "tech", label: "Tehnologie" },
  { id: "telecom", label: "Telefonie și internet" },
  { id: "travel", label: "Turism" },
  { id: "finance", label: "Bănci și finanțe" },
  { id: "retail", label: "Magazine și supermarketuri" },
  { id: "home", label: "Casă și decorațiuni" },
  { id: "health", label: "Sănătate și farmacie" },
  { id: "events", label: "Evenimente și festivaluri" },
  { id: "soft_drinks", label: "Băuturi răcoritoare" },
  { id: "other", label: "Alt domeniu" },
];

function startModes(over: Record<string, Mode> = {}): Record<string, Mode> {
  const m: Record<string, Mode> = {};
  for (const c of MOCK_CATEGORIES) m[c.id] = "auto";
  return { ...m, alcohol: "approval", tobacco: "approval", betting: "approval", politics: "refused", ...over };
}

const GRID: Record<string, number> = { "demo-01": 240, "demo-02": 180, "demo-03": 120, "demo-04": 120 };

export function createArtistMockSource(): ArtistSource {
  const minutesAgo = (m: number) => new Date(Date.now() - m * 60_000).toISOString();
  const songs: RulesSong[] = [
    { song_id: "demo-01", title: "Demo 1", artist: "Test", rights: "clear", categories: startModes({ betting: "refused", alcohol: "refused" }), price: { base: 240, currency: "EUR", source: "grid" } },
    { song_id: "demo-02", title: "Demo 2", artist: "Test", rights: "clear", categories: startModes({ energy_drinks: "approval" }), price: { base: 300, currency: "EUR", source: "artist" } },
    { song_id: "demo-03", title: "Demo 3", artist: "Test", rights: "to_check", categories: startModes(), price: { base: 120, currency: "EUR", source: "grid" } },
    { song_id: "demo-04", title: "Demo 4", artist: "Test", rights: "excluded", categories: startModes({ kids: "approval" }), price: { base: 120, currency: "EUR", source: "grid" } },
  ];
  let brands: BrandRule[] = [
    { brand: "Cafea Exemplu", status: "approved", scope: "all" },
    { brand: "Energizant Fictiv", status: "blocked", scope: "all" },
  ];
  let pending: PendingSale[] = [
    {
      sale_id: "s_101", created_at: minutesAgo(26), customer_kind: "agency", customer_name: "Vape Exemplu", category: "tobacco", song_id: "demo-02",
      use: { platforms: ["tiktok"], paid: true, territory: "CEE", videos: 3, months: 6 }, price: { amount: 690, currency: "EUR" },
      pending_reason: "Așteaptă acordul artistului pentru categoria Tutun și vape", video_path: null,
    },
    {
      sale_id: "s_102", created_at: minutesAgo(11), customer_kind: "creator_brand_deal", customer_name: "Bere Inventată", category: "alcohol", song_id: "demo-02",
      use: { platforms: ["instagram"], paid: false, territory: "RO", videos: 1, months: 12 }, price: { amount: 160, currency: "EUR" },
      pending_reason: "Așteaptă acordul artistului pentru categoria Alcool", video_path: null,
    },
    {
      sale_id: "s_103", created_at: minutesAgo(4), customer_kind: "festival_sponsor", customer_name: "Pariuri Fictive", category: "betting", song_id: "demo-03",
      use: { platforms: ["tiktok", "instagram"], paid: true, territory: "RO", videos: 2, months: 3 }, price: { amount: 420, currency: "EUR" },
      pending_reason: "Așteaptă acordul artistului pentru categoria Pariuri și jocuri de noroc", video_path: null,
    },
  ];
  let issued = 12;
  let refused = 4;
  let licence = 7;
  const delay = <T,>(v: T) => new Promise<T>((r) => setTimeout(() => r(v), 150));
  const copy = (): Rules => ({
    categories: MOCK_CATEGORIES,
    songs: songs.map((s) => ({ ...s, categories: { ...s.categories }, price: { ...s.price } })),
    brands: brands.map((b) => ({ ...b })),
  });
  return {
    rules: () => delay(copy()),
    pending: () => delay(pending.map((p) => ({ ...p }))),
    summary: () => delay(readSummary({ issued_today: issued, refused_today: refused, pending: pending.length })),
    setSong: async (songId, change) => {
      const s = songs.find((x) => x.song_id === songId);
      if (!s) throw new ArtistApiError(404, `Piesa ${songId} nu există.`);
      if (change.categories) Object.assign(s.categories, change.categories);
      if (change.price_base !== undefined) {
        s.price = change.price_base === null ? { base: GRID[songId] ?? 120, currency: "EUR", source: "grid" } : { base: change.price_base, currency: "EUR", source: "artist" };
      }
      await delay(null);
    },
    setAll: async (categories) => {
      for (const s of songs) Object.assign(s.categories, categories);
      await delay(null);
    },
    setBrand: async (brand, status, scope) => {
      const key = brand.trim().toLowerCase();
      brands = brands.filter((b) => !(b.brand.toLowerCase() === key && b.scope === scope));
      if (status !== "none") brands.push({ brand: brand.trim(), status, scope });
      await delay(null);
    },
    decide: async (saleId, decision, rememberBrand) => {
      const sale = pending.find((p) => p.sale_id === saleId);
      if (!sale) throw new ArtistApiError(409, `Cererea ${saleId} nu așteaptă o decizie.`);
      pending = pending.filter((p) => p.sale_id !== saleId);
      if (rememberBrand && sale.customer_name && sale.song_id) {
        brands = brands.filter((b) => !(b.brand === sale.customer_name && b.scope === sale.song_id));
        brands.push({ brand: sale.customer_name, status: decision === "approve" ? "approved" : "blocked", scope: sale.song_id });
      }
      if (decision === "approve") {
        issued += 1;
        const id = `SN-2026-${String(licence++).padStart(4, "0")}`;
        return delay({ sale_id: saleId, status: "draft_issued", licence_id: id });
      }
      refused += 1;
      return delay({ sale_id: saleId, status: "refused", licence_id: null });
    },
  };
}
