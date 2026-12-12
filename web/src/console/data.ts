// Typed, defensive readers for the console's three calls (CONTRACTS.md sections 5 and 6),
// plus a built-in example source for ?mock=1. Every field may be missing: readers return null
// and the screen shows "—".

export type CustomerKind = "festival_sponsor" | "creator_brand_deal" | "agency";
export const CUSTOMER_KINDS: CustomerKind[] = ["festival_sponsor", "creator_brand_deal", "agency"];

export type SaleStatus = "draft_issued" | "refused" | "pending_approval";

export interface Money {
  amount: number;
  currency: string;
}

export interface Split {
  master: number;
  composition: number;
  artist: number;
}

export interface SaleUse {
  platforms: string[];
  paid: boolean | null;
  territory: string | null;
  videos: number | null;
  months: number | null;
}

export interface Sale {
  sale_id: string;
  licence_id: string | null;
  created_at: string | null;
  customer_kind: string | null;
  customer_name: string | null;
  category: string | null;
  song_id: string | null;
  song_title: string | null;
  use: SaleUse | null;
  price: Money | null;
  split: Split | null;
  status: string | null;
  refusal_reason: string | null;
}

export interface SongCount {
  issued: number | null;
  refused: number | null;
  total: number | null;
}

export interface Summary {
  issuedToday: number | null;
  requestsToday: number | null;
  exampleTotal: Money | null;
  refused: number | null;
  byKind: Partial<Record<CustomerKind, number>> | null;
  bySong: Record<string, SongCount> | null;
}

export interface CatalogueSong {
  song_id: string;
  title: string | null;
  rights: string | null;
  tier: string | null;
  tempo_bpm: number | null;
  refused_categories: string[] | null;
  artist_share: number | null;
}

// ---------- small readers ----------

type Obj = Record<string, unknown>;

function obj(v: unknown): Obj | null {
  return v !== null && typeof v === "object" && !Array.isArray(v) ? (v as Obj) : null;
}

function str(v: unknown): string | null {
  if (typeof v === "string" && v.trim() !== "") return v;
  if (typeof v === "number" && Number.isFinite(v)) return String(v);
  return null;
}

function num(v: unknown): number | null {
  if (typeof v === "number" && Number.isFinite(v)) return v;
  if (typeof v === "string" && v.trim() !== "" && Number.isFinite(Number(v))) return Number(v);
  return null;
}

function bool(v: unknown): boolean | null {
  return typeof v === "boolean" ? v : null;
}

function strList(v: unknown): string[] | null {
  if (!Array.isArray(v)) return null;
  return v.map(str).filter((s): s is string => s !== null);
}

/** First non-null value among several candidate paths ("a.b" walks into objects). */
function pick<T>(o: Obj | null, paths: string[], read: (v: unknown) => T | null): T | null {
  if (!o) return null;
  for (const p of paths) {
    let cur: unknown = o;
    for (const k of p.split(".")) {
      const c = obj(cur);
      cur = c ? c[k] : undefined;
    }
    const r = read(cur);
    if (r !== null) return r;
  }
  return null;
}

function money(v: unknown, fallbackCurrency = "EUR"): Money | null {
  const n = num(v);
  if (n !== null) return { amount: n, currency: fallbackCurrency };
  const o = obj(v);
  if (!o) return null;
  const amount = num(o.amount) ?? num(o.total) ?? num(o.value);
  if (amount === null) return null;
  return { amount, currency: str(o.currency) ?? fallbackCurrency };
}

function list(v: unknown, key: string): unknown[] {
  if (Array.isArray(v)) return v;
  const o = obj(v);
  if (o && Array.isArray(o[key])) return o[key] as unknown[];
  return [];
}

// ---------- normalisers ----------

export function readSales(raw: unknown): Sale[] {
  const out: Sale[] = [];
  list(raw, "sales").forEach((item, i) => {
    const o = obj(item);
    if (!o) return;
    const u = obj(o.use);
    const sp = obj(o.split);
    const master = sp ? num(sp.master) : null;
    const composition = sp ? num(sp.composition) : null;
    const artist = sp ? num(sp.artist) : null;
    out.push({
      sale_id: str(o.sale_id) ?? str(o.licence_id) ?? `rand-${i}`,
      licence_id: str(o.licence_id),
      created_at: str(o.created_at),
      customer_kind: str(o.customer_kind),
      customer_name: str(o.customer_name),
      category: str(o.category),
      song_id: str(o.song_id),
      song_title: str(o.song_title) ?? str(o.title),
      use: u
        ? {
            platforms: strList(u.platforms) ?? [],
            paid: bool(u.paid),
            territory: str(u.territory),
            videos: num(u.videos),
            months: num(u.months),
          }
        : null,
      price: money(o.price),
      split:
        master !== null && composition !== null && artist !== null
          ? { master, composition, artist }
          : null,
      status: str(o.status),
      refusal_reason: str(o.refusal_reason),
    });
  });
  // Newest first, whatever order arrived.
  return out.sort((a, b) => (b.created_at ?? "").localeCompare(a.created_at ?? ""));
}

function countMap(v: unknown): Record<string, number> | null {
  const o = obj(v);
  if (o) {
    const m: Record<string, number> = {};
    for (const [k, val] of Object.entries(o)) {
      const n = num(val) ?? pick(obj(val), ["count", "total", "issued"], num);
      if (n !== null) m[k] = n;
    }
    return m;
  }
  if (Array.isArray(v)) {
    const m: Record<string, number> = {};
    for (const it of v) {
      const io = obj(it);
      const k = io ? str(io.customer_kind) ?? str(io.kind) ?? str(io.key) : null;
      const n = io ? num(io.count) ?? num(io.total) : null;
      if (k && n !== null) m[k] = n;
    }
    return m;
  }
  return null;
}

function songCounts(v: unknown): Record<string, SongCount> | null {
  const entries: [string, unknown][] = [];
  const o = obj(v);
  if (o) entries.push(...Object.entries(o));
  else if (Array.isArray(v)) {
    for (const it of v) {
      const io = obj(it);
      const id = io ? str(io.song_id) : null;
      if (id) entries.push([id, it]);
    }
  } else return null;
  const m: Record<string, SongCount> = {};
  for (const [id, val] of entries) {
    const n = num(val);
    const io = obj(val);
    m[id] = n !== null
      ? { issued: null, refused: null, total: n }
      : {
          issued: pick(io, ["issued", "draft_issued", "licences", "licenses"], num),
          refused: pick(io, ["refused", "refused_count"], num),
          total: pick(io, ["total", "count", "requests"], num),
        };
  }
  return m;
}

export function readSummary(raw: unknown): Summary {
  const o = obj(raw);
  const byKindRaw = countMap(
    pick(o, ["by_customer_kind", "by_kind", "customer_kinds"], (v) => (v === undefined || v === null ? null : v)),
  );
  let byKind: Summary["byKind"] = null;
  if (byKindRaw) {
    byKind = {};
    for (const k of CUSTOMER_KINDS) if (byKindRaw[k] !== undefined) byKind[k] = byKindRaw[k];
  }
  return {
    issuedToday: pick(
      o,
      ["issued_today", "licences_today", "licenses_today", "today.issued", "counts.issued_today", "counts.draft_issued", "counts.issued", "issued"],
      num,
    ),
    requestsToday: pick(o, ["requests_today", "today.total", "counts.total", "total_requests", "count"], num),
    exampleTotal:
      pick(o, ["example_total", "total_example", "today.example_total", "totals.example"], (v) => money(v)) ?? null,
    refused: pick(o, ["refused_today", "refused", "refused_count", "today.refused", "counts.refused"], num),
    byKind,
    bySong: songCounts(pick(o, ["by_song", "songs"], (v) => (v === undefined || v === null ? null : v))),
  };
}

export function readCatalogue(raw: unknown): CatalogueSong[] {
  const out: CatalogueSong[] = [];
  for (const item of list(raw, "songs")) {
    const o = obj(item);
    const id = o ? str(o.song_id) : null;
    if (!o || !id) continue;
    const rules = obj(o.rules);
    out.push({
      song_id: id,
      title: str(o.title),
      rights: str(o.rights),
      tier: str(o.tier),
      tempo_bpm: num(o.tempo_bpm) ?? num(o.tempo) ?? num(obj(o.analysis)?.tempo_bpm),
      refused_categories: rules ? strList(rules.refused_categories) : strList(o.refused_categories),
      artist_share: rules ? num(rules.artist_share) : num(o.artist_share),
    });
  }
  return out;
}

// ---------- HTTP (same origin) ----------

export class ApiError extends Error {
  constructor(public readonly status: number | null, message: string) {
    super(message);
  }
}

async function getJson(path: string, timeoutMs = 4000): Promise<unknown> {
  const ctrl = new AbortController();
  const t = window.setTimeout(() => ctrl.abort(), timeoutMs);
  try {
    const res = await fetch(path, { signal: ctrl.signal, headers: { Accept: "application/json" } });
    if (!res.ok) throw new ApiError(res.status, `${path} -> ${res.status}`);
    return await res.json();
  } catch (e) {
    if (e instanceof ApiError) throw e;
    throw new ApiError(null, `${path} unreachable`);
  } finally {
    window.clearTimeout(t);
  }
}

export interface Source {
  sales(): Promise<Sale[]>;
  summary(): Promise<Summary>;
  catalogue(): Promise<CatalogueSong[]>;
}

export const apiSource: Source = {
  sales: async () => readSales(await getJson("/api/sales")),
  summary: async () => readSummary(await getJson("/api/summary")),
  catalogue: async () => readCatalogue(await getJson("/api/catalogue")),
};

// ---------- derived figures (used when /api/summary leaves a field out) ----------

export function isToday(iso: string | null, now = new Date()): boolean {
  if (!iso) return false;
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return false;
  return d.getFullYear() === now.getFullYear() && d.getMonth() === now.getMonth() && d.getDate() === now.getDate();
}

export function deriveSummary(sales: Sale[]): Summary {
  const today = sales.filter((s) => isToday(s.created_at));
  const issued = today.filter((s) => s.status === "draft_issued");
  const byKind: Partial<Record<CustomerKind, number>> = {};
  for (const k of CUSTOMER_KINDS) byKind[k] = today.filter((s) => s.customer_kind === k).length;
  const bySong: Record<string, SongCount> = {};
  for (const s of today) {
    if (!s.song_id) continue;
    const c = (bySong[s.song_id] ??= { issued: 0, refused: 0, total: 0 });
    c.total = (c.total ?? 0) + 1;
    if (s.status === "draft_issued") c.issued = (c.issued ?? 0) + 1;
    if (s.status === "refused") c.refused = (c.refused ?? 0) + 1;
  }
  const priced = issued.filter((s) => s.price);
  return {
    issuedToday: issued.length,
    requestsToday: today.length,
    exampleTotal: priced.length
      ? { amount: priced.reduce((a, s) => a + (s.price?.amount ?? 0), 0), currency: priced[0]?.price?.currency ?? "EUR" }
      : { amount: 0, currency: "EUR" },
    refused: today.filter((s) => s.status === "refused").length,
    byKind,
    bySong,
  };
}

/** API values win; derived values fill the gaps. */
export function mergeSummary(api: Summary | null, derived: Summary | null): Summary | null {
  if (!api && !derived) return null;
  const a = api, d = derived;
  return {
    issuedToday: a?.issuedToday ?? d?.issuedToday ?? null,
    requestsToday: a?.requestsToday ?? d?.requestsToday ?? null,
    exampleTotal: a?.exampleTotal ?? d?.exampleTotal ?? null,
    refused: a?.refused ?? d?.refused ?? null,
    byKind: a?.byKind && Object.keys(a.byKind).length ? a.byKind : d?.byKind ?? null,
    bySong: a?.bySong && Object.keys(a.bySong).length ? a.bySong : d?.bySong ?? null,
  };
}

// ---------- built-in example data (?mock=1) ----------
// Test songs and fictional brands only. Never a real artist or company.

const MOCK_CATALOGUE = {
  songs: [
    { song_id: "demo-01", title: "Demo 1", rights: "clear", tier: "hit", tempo_bpm: 100,
      rules: { refused_categories: ["betting", "alcohol"], artist_share: 0.2 } },
    { song_id: "demo-02", title: "Demo 2", rights: "clear", tier: "new_release", tempo_bpm: 124,
      rules: { refused_categories: ["betting"], artist_share: 0.25 } },
    { song_id: "demo-03", title: "Demo 3", rights: "to_check", tier: "catalogue", tempo_bpm: 84,
      rules: { refused_categories: [], artist_share: 0.2 } },
    { song_id: "demo-04", title: "Demo 4", rights: "excluded", tier: "catalogue", tempo_bpm: 92,
      rules: { refused_categories: ["politics", "tobacco"], artist_share: 0.3 } },
  ],
};

interface MockTemplate {
  kind: CustomerKind;
  name: string;
  category: string;
  song: string;
  platforms: string[];
  paid: boolean;
  territory: string;
  videos: number;
  amount: number;
  status: SaleStatus;
  reason?: string;
}

const MOCK_TEMPLATES: MockTemplate[] = [
  { kind: "festival_sponsor", name: "Cafea Exemplu", category: "coffee", song: "demo-01", platforms: ["tiktok", "instagram"], paid: false, territory: "RO", videos: 1, amount: 149, status: "draft_issued" },
  { kind: "agency", name: "Agenția Model", category: "fashion", song: "demo-02", platforms: ["instagram"], paid: true, territory: "RO", videos: 3, amount: 420, status: "draft_issued" },
  { kind: "creator_brand_deal", name: "Ceai de Probă", category: "beverages", song: "demo-02", platforms: ["tiktok"], paid: false, territory: "RO", videos: 1, amount: 89, status: "draft_issued" },
  { kind: "festival_sponsor", name: "Pariuri Fictive", category: "betting", song: "demo-01", platforms: ["tiktok", "instagram"], paid: true, territory: "RO", videos: 2, amount: 0, status: "refused", reason: "artistul nu acceptă pariuri" },
  { kind: "agency", name: "Studio Imaginar", category: "tech", song: "demo-01", platforms: ["youtube", "instagram"], paid: true, territory: "EU", videos: 2, amount: 610, status: "pending_approval" },
  { kind: "creator_brand_deal", name: "Bere Inventată", category: "alcohol", song: "demo-01", platforms: ["instagram"], paid: false, territory: "RO", videos: 1, amount: 0, status: "refused", reason: "artistul nu acceptă alcool" },
  { kind: "festival_sponsor", name: "Patiseria Test", category: "food", song: "demo-02", platforms: ["tiktok"], paid: false, territory: "RO", videos: 1, amount: 129, status: "draft_issued" },
];

const MOCK_SPLIT: Record<string, Split> = {
  "demo-01": { master: 0.5, composition: 0.3, artist: 0.2 },
  "demo-02": { master: 0.45, composition: 0.3, artist: 0.25 },
};

function mockSale(n: number, at: Date): Obj {
  const t = MOCK_TEMPLATES[n % MOCK_TEMPLATES.length] ?? MOCK_TEMPLATES[0]!;
  const refused = t.status === "refused";
  return {
    sale_id: `s_${String(n + 1).padStart(3, "0")}`,
    licence_id: refused ? null : `SN-2026-${String(n + 1).padStart(4, "0")}`,
    created_at: at.toISOString(),
    customer_kind: t.kind,
    customer_name: t.name,
    category: t.category,
    song_id: t.song,
    use: { platforms: t.platforms, paid: t.paid, territory: t.territory, videos: t.videos, months: 12 },
    price: refused ? null : { amount: t.amount, currency: "EUR", example: true },
    split: refused ? null : MOCK_SPLIT[t.song] ?? null,
    status: t.status,
    refusal_reason: refused ? t.reason ?? null : null,
    video_path: null,
  };
}

/** Example source: six past requests, then a new one about every nine seconds. */
export function createMockSource(): Source {
  const start = Date.now();
  const seed = 6;
  const salesAt = (): Obj[] => {
    const extra = Math.min(40, Math.floor((Date.now() - start) / 9000));
    const rows: Obj[] = [];
    for (let i = 0; i < seed + extra; i++) {
      const when = i < seed ? new Date(start - (seed - i) * 7 * 60_000) : new Date(start + (i - seed + 1) * 9000);
      rows.push(mockSale(i, when));
    }
    return rows.reverse();
  };
  const delay = <T,>(v: T) => new Promise<T>((r) => window.setTimeout(() => r(v), 150));
  return {
    sales: () => delay(readSales(salesAt())),
    // The example summary leaves fields out on purpose, so the derived path is exercised too.
    summary: () => delay(readSummary({})),
    catalogue: () => delay(readCatalogue(MOCK_CATALOGUE)),
  };
}
