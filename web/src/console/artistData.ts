// The artist's console: typed, defensive readers and the calls behind it (docs/artist-controls-api.md):
// GET /api/rules, PUT /api/rules/{song_id}, PUT /api/rules (with "artist"), PUT /api/brands,
// GET /api/sales?status=pending_approval, POST /api/sales/{sale_id}/decision (with by: "artist") and
// GET /api/insights/today?include_seed=1&artist=<name>. Plus an example source for ?mock=1 with test songs and fictional brands
// only. Every price is an example; every licence a draft. Fields the engine is still adding (decision.by_label,
// rule_now, refused_by_decision, issued_total, the artist filter) are read defensively: missing means null.

import { catalogueArtists, creditsInclude } from "./data";
import type { CatalogueSong, Money, SaleUse } from "./data";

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

/** A group of categories (GET /api/options -> category_groups), in display order. */
export interface CategoryGroup {
  id: string;
  label: string;
  sensitive: boolean;
  description: string | null;
  /** Category ids, in the group's order. */
  categories: string[];
}

export interface RulesSong {
  song_id: string;
  title: string;
  artist: string | null;
  rights: string | null;
  categories: Record<string, Mode>;
  price: { base: number | null; currency: string; source: "grid" | "artist" };
}

/** A brand the artist validated or blocked. Since 12 Dec evening a row belongs to one artist (all their songs);
 *  older rows carry only `scope` ("all" or a song_id) and none of the other fields. */
export interface BrandRule {
  brand: string;
  status: "approved" | "blocked";
  scope: string | null;
  account_id: string | null;
  artist: string | null;
  /** "artist" or "label", and the engine's words for it. */
  by: string | null;
  by_label: string | null;
  updated_at: string | null;
  from_sale_id: string | null;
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
  /** The song's credit as the sale carries it ("INNA x Sean Paul"), when it does. */
  artist: string | null;
  use: SaleUse | null;
  price: Money | null;
  pending_reason: string | null;
  video_path: string | null;
  video_url: string | null;
  /** The song's rule for this category now (it may have changed since the request came in). */
  rule_now: Mode | null;
  /** "account" when a signed-in brand account sent it; only then can its brand be remembered. */
  identity: string | null;
  /** Why the rules held it: "approval" (the category) or "rights" (the rights are being checked). */
  wait_rule: string | null;
}

export interface Decided {
  sale_id: string;
  status: string | null;
  licence_id: string | null;
  /** Who the engine says decided ("artist", "label") and its own words for it, when it sends them. */
  by: string | null;
  by_label: string | null;
}

/** Today's figures for one artist (GET /api/insights/today?artist=). Null when the engine did not send it. */
export interface Today {
  issued: number | null;
  waiting: number | null;
  refused_by_rules: number | null;
  refused_by_decision: number | null;
  issued_total: Money | null;
  /** False while the engine does not filter by artist yet: then the figures are the label's, not this artist's. */
  forArtist: boolean;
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
    if (!name || (status !== "approved" && status !== "blocked")) continue;
    const artist = str(bo?.artist);
    brands.push({
      brand: name,
      status,
      scope: str(bo?.scope) ?? (artist ? null : "all"),
      account_id: str(bo?.account_id),
      artist,
      by: str(bo?.by),
      by_label: str(bo?.by_label),
      updated_at: str(bo?.updated_at),
      from_sale_id: str(bo?.from_sale_id),
    });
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
      artist: str(o.artist),
      use: readUse(o.use),
      price: p && num(p.amount) !== null ? { amount: num(p.amount) ?? 0, currency: str(p.currency) ?? "EUR" } : null,
      pending_reason: str(o.pending_reason),
      video_path: str(o.video_path),
      video_url: str(o.video_url),
      rule_now: isMode(o.rule_now) ? o.rule_now : null,
      identity: str(o.identity),
      wait_rule: str(obj(o.decision)?.rule),
    });
  }
  // the oldest request first: it has waited longest
  return out.sort((a, b) => (a.created_at ?? "").localeCompare(b.created_at ?? ""));
}

function readMoney(v: unknown): Money | null {
  const o = obj(v);
  const amount = num(o?.amount);
  return amount === null ? null : { amount, currency: str(o?.currency) ?? "EUR" };
}

/** The figures for `artist`. They count as this artist's only when the engine echoes the artist or sends the
 *  fields that arrived with the filter (refused_by_decision); an older engine answers for the whole label. */
export function readToday(raw: unknown, artist: string): Today {
  const o = obj(raw) ?? {};
  const echo = str(o.artist);
  const refusedByDecision = num(o.refused_by_decision);
  return {
    issued: num(o.issued),
    waiting: num(o.waiting),
    refused_by_rules: num(o.refused_by_rules),
    refused_by_decision: refusedByDecision,
    issued_total: readMoney(o.issued_total),
    forArtist: echo !== null ? creditsInclude(echo, artist) : refusedByDecision !== null,
  };
}

// ---------- helpers the page and the tests share ----------

export const modeOf = (song: RulesSong, cat: string): Mode => song.categories[cat] ?? "auto";

/** This artist's brand rows: by `artist` once the engine sends it; on the older shape, the rows for all songs or
 *  for one of the artist's songs. */
export function brandsOf(brands: BrandRule[], mine: RulesSong[], artist: string): BrandRule[] {
  return brands.filter((b) => (b.artist !== null ? creditsInclude(b.artist, artist) : b.scope === "all" || mine.some((s) => s.song_id === b.scope)));
}

/** A request whose brand can be remembered: it came from an account and waits for more than a rights check. */
export const canRemember = (sale: PendingSale) => sale.identity === "account" && sale.wait_rule !== "rights";

/** The songs one artist is credited on ("Vanotek feat. Eneli" belongs to both). */
export function songsOf(songs: RulesSong[], artist: string): RulesSong[] {
  return songs.filter((s) => creditsInclude(s.artist, artist));
}

/** Every artist named in the rules, once, in Romanian order. */
export function artistsIn(songs: RulesSong[]): string[] {
  const asCatalogue: CatalogueSong[] = songs.map((s) => ({
    song_id: s.song_id,
    title: s.title,
    artist: s.artist,
    rights: s.rights,
    tier: null,
    tempo_bpm: null,
    refused_categories: null,
    artist_share: null,
  }));
  return catalogueArtists(asCatalogue);
}

/** The artist credited on the most songs (the first in Romanian order on a tie), or null for an empty catalogue. */
export function topArtist(songs: RulesSong[]): string | null {
  let best: string | null = null;
  let n = 0;
  for (const a of artistsIn(songs)) {
    const c = songsOf(songs, a).length;
    if (c > n) [best, n] = [a, c];
  }
  return best;
}

/** One category across some songs: the common mode, or "mixed" when the songs differ. */
export function modeForAll(songs: RulesSong[], cat: string): Mode | "mixed" {
  const seen = new Set(songs.map((s) => modeOf(s, cat)));
  if (seen.size !== 1) return seen.size === 0 ? "auto" : "mixed";
  return [...seen][0] as Mode;
}

/** How many songs sit in each mode for one category. */
export function splitFor(songs: RulesSong[], cat: string): Record<Mode, number> {
  const c: Record<Mode, number> = { auto: 0, approval: 0, refused: 0 };
  for (const s of songs) c[modeOf(s, cat)] += 1;
  return c;
}

/** "10 pe Doar cu acord, 2 pe Automat": largest first, empty modes left out. */
export function splitText(split: Record<Mode, number>): string {
  return MODES.map((m) => ({ m, n: split[m.id] }))
    .filter((x) => x.n > 0)
    .sort((a, b) => b.n - a.n)
    .map((x) => `${x.n} pe ${x.m.label}`)
    .join(", ");
}

export function countModes(song: RulesSong, cats: Category[]): Record<Mode, number> {
  const c: Record<Mode, number> = { auto: 0, approval: 0, refused: 0 };
  for (const k of cats) c[modeOf(song, k.id)] += 1;
  return c;
}

/** Per category, the mode most of these songs have (on a tie: Automat, then Doar cu acord). */
export function usualModes(songs: RulesSong[], cats: Category[]): Record<string, Mode> {
  const out: Record<string, Mode> = {};
  for (const c of cats) {
    const s = splitFor(songs, c.id);
    out[c.id] = MODES.reduce<Mode>((best, m) => (s[m.id] > s[best] ? m.id : best), "auto");
  }
  return out;
}

/** The categories where one song is not set like most of the artist's songs. */
export function differences(song: RulesSong, usual: Record<string, Mode>, cats: Category[]): { cat: Category; mode: Mode }[] {
  return cats.filter((c) => modeOf(song, c.id) !== (usual[c.id] ?? "auto")).map((c) => ({ cat: c, mode: modeOf(song, c.id) }));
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

/** The engine's limits for an artist's price (api/commerce/pricing.py: ARTIST_PRICE_MIN, ARTIST_PRICE_MAX). */
export const PRICE_MIN = 20;
export const PRICE_MAX = 20000;

/** A whole price in EUR from what the artist typed ("1500", "1.500" or "1 500"), or null for "back to the grid".
 *  Undefined when it is not a whole number between 20 and 20.000. */
export function parsePrice(text: string): number | null | undefined {
  const t = text.trim().replace(/\s+/g, "");
  if (t === "") return null;
  let digits: string;
  if (/^\d{1,6}$/.test(t)) digits = t;
  else if (/^\d{1,3}\.\d{3}$/.test(t)) digits = t.replace(".", "");
  else return undefined;
  const n = Number(digits);
  return n >= PRICE_MIN && n <= PRICE_MAX ? n : undefined;
}

/** The category groups, or null when the server does not send them (an older engine: the board stays flat).
 *  A group with no `categories` list is filled from the categories that name it in their `group` field. */
export function readGroups(raw: unknown): CategoryGroup[] | null {
  const o = obj(raw);
  if (!o || !Array.isArray(o.category_groups)) return null;
  const byGroup = new Map<string, string[]>();
  for (const c of list(o.categories, "categories")) {
    const co = obj(c);
    const id = str(co?.id);
    const g = str(co?.group);
    if (id && g) byGroup.set(g, [...(byGroup.get(g) ?? []), id]);
  }
  const groups: CategoryGroup[] = [];
  const taken = new Set<string>();
  for (const g of o.category_groups) {
    const go = obj(g);
    const id = str(go?.id);
    if (!go || !id) continue;
    const listed = list(go.categories, "categories").map(str).filter((c): c is string => c !== null);
    // a category belongs to one group only: the first that names it
    const cats = (listed.length ? listed : (byGroup.get(id) ?? [])).filter((c) => !taken.has(c));
    cats.forEach((c) => taken.add(c));
    groups.push({ id, label: str(go.label) ?? id, sensitive: go.sensitive === true, description: str(go.description), categories: cats });
  }
  return groups.length ? groups : null;
}

// ---------- the model's help (POST /api/assist/rules, POST /api/assist/screen/{sale_id}) ----------

/** One change the model proposes for all of an artist's songs. `songs`: how many songs it applies to. */
export interface ProposedChange {
  category: string;
  label: string;
  from: Mode | "mixed";
  to: Mode;
  songs: number | null;
}

/** A proposal read from the artist's own words. Never applied by itself (`applied` is always false). */
export interface RulesProposal {
  changes: ProposedChange[];
  unclear: string[];
  summary: string | null;
  written_by: string | null;
}

/** What the model saw in a request's ad. `checked: false`: no frame was sent (a face was found); `note` says so. */
export interface AdLook {
  checked: boolean;
  summary: string | null;
  seen_categories: string[];
  warning: string | null;
  note: string | null;
  written_by: string | null;
  /** Whether what the frames show fits the category the request declares; null when no frame was looked at. */
  fits_declared: boolean | null;
  /** The declared category's label (the engine sends {id, label}). */
  declared_category: string | null;
}

export function readProposal(raw: unknown, cats: Category[] = []): RulesProposal {
  const o = obj(raw) ?? {};
  const changes: ProposedChange[] = [];
  for (const c of list(o.changes, "changes")) {
    const co = obj(c);
    const category = str(co?.category);
    const to = co?.to;
    if (!co || !category || !isMode(to)) continue;
    const from = co.from === "mixed" ? "mixed" : isMode(co.from) ? co.from : null;
    if (from === to) continue;
    changes.push({
      category,
      label: str(co.label) ?? cats.find((k) => k.id === category)?.label ?? category,
      from: from ?? "mixed",
      to,
      songs: num(co.songs),
    });
  }
  return {
    changes,
    unclear: list(o.unclear, "unclear").map(str).filter((u): u is string => u !== null),
    summary: str(o.summary),
    written_by: str(o.written_by),
  };
}

export function readAdLook(raw: unknown): AdLook {
  const o = obj(raw) ?? {};
  const seen: string[] = [];
  for (const c of list(o.seen_categories, "seen_categories")) {
    const label = str(c) ?? str(obj(c)?.label) ?? str(obj(c)?.id);
    if (label) seen.push(label);
  }
  return {
    checked: o.checked !== false,
    summary: str(o.summary),
    seen_categories: seen,
    warning: str(o.warning),
    note: str(o.note),
    written_by: str(o.written_by),
    fits_declared: typeof o.fits_declared === "boolean" ? o.fits_declared : null,
    declared_category: str(o.declared_category) ?? str(obj(o.declared_category)?.label) ?? str(obj(o.declared_category)?.id),
  };
}

/** Whether the server has the model's help: true or false from GET /api/health (extras.routes_assist), null when
 *  it does not say (then the page offers the help and hides it on a 404). */
export function readAssistHealth(raw: unknown): boolean | null {
  const extras = obj(obj(raw)?.extras);
  if (!extras) return null;
  const assist = obj(extras.routes_assist);
  return assist ? assist.ok === true : false;
}

/** A 404 without an error code: the route itself is missing (an older server), not a missing record. */
export const isMissingRoute = (e: unknown) => e instanceof ArtistApiError && e.status === 404 && e.code === null;

/** The model's help can take up to 20 seconds. */
const ASSIST_TIMEOUT_MS = 25_000;

// ---------- HTTP (same origin) ----------

export class ArtistApiError extends Error {
  constructor(
    public readonly status: number | null,
    message: string,
    /** The engine's error code ("not_waiting", "rule_now_refused", ...), when it sends one. */
    public readonly code: string | null = null,
  ) {
    super(message);
  }
}

async function call(method: string, path: string, body?: unknown, timeoutMs = 8000): Promise<unknown> {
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
      const top = obj(data);
      const detail = obj(top?.detail);
      const message = str(detail?.message) ?? str(top?.detail) ?? str(top?.message) ?? `Serverul a răspuns ${res.status}.`;
      throw new ArtistApiError(res.status, message, str(detail?.error) ?? str(top?.error));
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
  /** The rules; with an artist, the engine adds that artist's brand rows (and may keep only their songs). */
  rules(artist: string | null): Promise<Rules>;
  pending(): Promise<PendingSale[]>;
  today(artist: string): Promise<Today>;
  setSong(songId: string, change: { categories?: Record<string, Mode>; price_base?: number | null }): Promise<void>;
  /** One change for every song credited to `artist`. Resolves to how many songs the engine changed, when it says. */
  setAll(categories: Record<string, Mode>, artist: string): Promise<number | null>;
  /** Takes a brand off the artist's list. */
  removeBrand(row: BrandRule, artist: string): Promise<void>;
  decide(saleId: string, decision: "approve" | "refuse", rememberBrand: boolean, artist: string): Promise<Decided>;
  /** The category groups in display order, or null on an older server. */
  groups(): Promise<CategoryGroup[] | null>;
  /** Whether the server has the model's help (null: it does not say). */
  assistReady(): Promise<boolean | null>;
  /** A proposal from the artist's own words; nothing is changed. */
  proposeRules(artist: string, text: string, cats: Category[]): Promise<RulesProposal>;
  /** What the model sees in a waiting request's ad. */
  lookAtAd(saleId: string): Promise<AdLook>;
}

/** The body that removes a brand row: by account and artist, with the older shape's name and scope alongside. */
export function removeBrandBody(row: BrandRule, artist: string): Record<string, string> {
  const body: Record<string, string> = { brand: row.brand, artist, status: "none" };
  if (row.account_id) body.account_id = row.account_id;
  else if (row.scope) body.scope = row.scope;
  return body;
}

export function readDecided(raw: unknown, saleId: string): Decided {
  const o = obj(raw) ?? {};
  const d = obj(o.decision);
  return {
    sale_id: str(o.sale_id) ?? saleId,
    status: str(o.status),
    licence_id: str(o.licence_id),
    by: str(d?.by),
    by_label: str(d?.by_label),
  };
}

export const artistApiSource: ArtistSource = {
  rules: async (artist) => readRules(await call("GET", artist ? `/api/rules?artist=${encodeURIComponent(artist)}` : "/api/rules")),
  pending: async () => readPending(await call("GET", "/api/sales?status=pending_approval")),
  // the pre-loaded rows count too (include_seed=1), as in the label console's fetchToday (sections/insightsApi.ts)
  today: async (artist) => readToday(await call("GET", `/api/insights/today?include_seed=1&artist=${encodeURIComponent(artist)}`), artist),
  setSong: async (songId, change) => {
    await call("PUT", `/api/rules/${encodeURIComponent(songId)}`, change);
  },
  setAll: async (categories, artist) => num(obj(await call("PUT", "/api/rules", { categories, artist }))?.changed),
  removeBrand: async (row, artist) => {
    await call("PUT", "/api/brands", removeBrandBody(row, artist));
  },
  decide: async (saleId, decision, rememberBrand, artist) =>
    readDecided(
      await call("POST", `/api/sales/${encodeURIComponent(saleId)}/decision`, { decision, remember_brand: rememberBrand, by: "artist", artist }),
      saleId,
    ),
  groups: async () => {
    try {
      return readGroups(await call("GET", "/api/options"));
    } catch {
      return null;
    }
  },
  assistReady: async () => {
    try {
      return readAssistHealth(await call("GET", "/api/health"));
    } catch {
      return null;
    }
  },
  proposeRules: async (artist, text, cats) => readProposal(await call("POST", "/api/assist/rules", { artist, text }, ASSIST_TIMEOUT_MS), cats),
  lookAtAd: async (saleId) => readAdLook(await call("POST", `/api/assist/screen/${encodeURIComponent(saleId)}`, {}, ASSIST_TIMEOUT_MS)),
};

// ---------- the example's stand-in for the model (?mock=1): plain word matching, said so on screen ----------

const fold = (t: string) => t.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();

const MOCK_WORDS: { cat: string; re: RegExp }[] = [
  { cat: "betting", re: /pariu|cazino|jocuri de noroc/ },
  { cat: "politics", re: /politic/ },
  { cat: "alcohol", re: /alcool|bere|vin\b|vinuri/ },
  { cat: "tobacco", re: /tutun|vape|tigar/ },
  { cat: "energy_drinks", re: /energizant/ },
  { cat: "coffee", re: /cafe/ },
  { cat: "fashion", re: /moda|haine/ },
  { cat: "food", re: /mancare|restaurant/ },
];

/** The example's proposal: one sentence at a time, a category word and a rule word. */
export function mockProposal(text: string, mine: RulesSong[], cats: Category[]): RulesProposal {
  const changes: ProposedChange[] = [];
  const unclear: string[] = [];
  for (const sentence of text.split(/[.;\n]+/).map((x) => x.trim()).filter(Boolean)) {
    const f = fold(sentence);
    const to: Mode | null = /fara|niciodata|nu vreau|interzis/.test(f)
      ? "refused"
      : /acord|intreab|aprob/.test(f)
        ? "approval"
        : /orice|liber|automat|pot folosi/.test(f)
          ? "auto"
          : null;
    const found = MOCK_WORDS.filter((w) => w.re.test(f));
    if (!to || found.length === 0) {
      unclear.push(sentence);
      continue;
    }
    for (const w of found) {
      if (changes.some((c) => c.category === w.cat)) continue;
      const from = modeForAll(mine, w.cat);
      if (from === to) continue;
      changes.push({ category: w.cat, label: cats.find((c) => c.id === w.cat)?.label ?? w.cat, from, to, songs: mine.length });
    }
  }
  const n = changes.length;
  return {
    changes,
    unclear,
    summary: n === 0 ? "Regulile tale sunt deja așa; nu e nimic de schimbat." : `Propun ${n} ${n === 1 ? "schimbare" : "schimbări"} pentru toate piesele tale.`,
    written_by: "example",
  };
}

const MOCK_LOOKS: Record<string, AdLook> = {
  s_101: { checked: false, summary: null, seen_categories: [], warning: null, note: "În cadre apare o față, așa că niciun cadru nu a fost trimis.", written_by: "example", fits_declared: null, declared_category: "Tutun și vape" },
  s_102: { checked: true, summary: "O sticlă de bere pe o masă de lemn, în lumină caldă.", seen_categories: ["Alcool"], warning: null, note: null, written_by: "example", fits_declared: true, declared_category: "Alcool" },
  s_103: {
    checked: true,
    summary: "Un telefon cu o aplicație de pariuri pe ecran, pe o masă.",
    seen_categories: ["Pariuri și jocuri de noroc"],
    warning: "Reclama arată o aplicație de pariuri: piesa ar apărea lângă jocuri de noroc.",
    note: null,
    written_by: "example",
    fits_declared: true,
    declared_category: "Pariuri și jocuri de noroc",
  },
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
  { id: "pets", label: "Animale de companie" },
  { id: "education", label: "Educație și cursuri" },
  { id: "gaming", label: "Jocuri video" },
  { id: "media", label: "Media și divertisment" },
  { id: "wellness", label: "Wellness și spa" },
  { id: "clinics", label: "Clinici și servicii medicale" },
  { id: "adult", label: "Conținut pentru adulți" },
  { id: "weapons", label: "Arme" },
  { id: "religion", label: "Religie" },
  { id: "causes", label: "Cauze sociale și ONG-uri" },
  { id: "crypto", label: "Criptomonede și investiții" },
  { id: "other", label: "Altele" },
];

/** The example's groups: the same 7 as the engine's, "Altele" in none. */
export const MOCK_GROUPS: CategoryGroup[] = [
  { id: "food_drink", label: "Mâncare și băuturi", sensitive: false, description: null, categories: ["coffee", "food", "snacks", "soft_drinks", "energy_drinks"] },
  { id: "style_sport", label: "Modă, frumusețe și sport", sensitive: false, description: null, categories: ["fashion", "beauty", "fitness"] },
  { id: "home_shopping", label: "Casă și cumpărături", sensitive: false, description: null, categories: ["retail", "home", "kids", "pets"] },
  { id: "tech_services", label: "Tehnologie și servicii", sensitive: false, description: null, categories: ["tech", "telecom", "finance", "education", "gaming", "media"] },
  { id: "travel_auto_events", label: "Călătorii, auto și evenimente", sensitive: false, description: null, categories: ["travel", "automotive", "events"] },
  { id: "health", label: "Sănătate", sensitive: false, description: null, categories: ["health", "wellness", "clinics"] },
  {
    id: "sensitive",
    label: "Categorii sensibile",
    sensitive: true,
    description: "Aici pui de obicei acordul tău sau refuzul: reclame unde piesa ar putea fi asociată cu ceva ce nu vrei.",
    categories: ["alcohol", "tobacco", "betting", "politics", "adult", "weapons", "religion", "causes", "crypto"],
  },
];

function startModes(over: Record<string, Mode> = {}): Record<string, Mode> {
  const m: Record<string, Mode> = {};
  for (const c of MOCK_CATEGORIES) m[c.id] = "auto";
  return {
    ...m,
    alcohol: "approval",
    tobacco: "approval",
    betting: "approval",
    politics: "refused",
    adult: "refused",
    weapons: "refused",
    religion: "approval",
    causes: "approval",
    crypto: "approval",
    ...over,
  };
}

const GRID: Record<string, number> = { "demo-01": 240, "demo-02": 180, "demo-03": 120, "demo-04": 120, "demo-05": 168 };

/** The example's artists (made up): "Artist Exemplu" has the most songs, so the page opens on it. */
export const MOCK_ARTIST = "Artist Exemplu";
const OTHER_ARTIST = "Voce Inventată";

export function createArtistMockSource(): ArtistSource {
  const minutesAgo = (m: number) => new Date(Date.now() - m * 60_000).toISOString();
  const songs: RulesSong[] = [
    { song_id: "demo-01", title: "Demo 1", artist: MOCK_ARTIST, rights: "clear", categories: startModes({ betting: "refused", alcohol: "refused" }), price: { base: 240, currency: "EUR", source: "grid" } },
    { song_id: "demo-02", title: "Demo 2", artist: `${MOCK_ARTIST} feat. ${OTHER_ARTIST}`, rights: "clear", categories: startModes({ energy_drinks: "approval" }), price: { base: 300, currency: "EUR", source: "artist" } },
    { song_id: "demo-03", title: "Demo 3", artist: MOCK_ARTIST, rights: "to_check", categories: startModes(), price: { base: 120, currency: "EUR", source: "grid" } },
    { song_id: "demo-04", title: "Demo 4", artist: OTHER_ARTIST, rights: "excluded", categories: startModes({ kids: "approval" }), price: { base: 120, currency: "EUR", source: "grid" } },
    { song_id: "demo-05", title: "O piesă cu un titlu destul de lung", artist: MOCK_ARTIST, rights: "clear", categories: startModes(), price: { base: 168, currency: "EUR", source: "grid" } },
  ];
  const row = (brand: string, status: BrandRule["status"], artist: string, by: "artist" | "label", minutes: number): BrandRule => ({
    brand,
    status,
    scope: null,
    account_id: `acc-${brand.toLowerCase().replace(/[^a-z]+/g, "-")}`,
    artist,
    by,
    by_label: by === "artist" ? "Artistul" : "Casa de discuri",
    updated_at: minutesAgo(minutes),
    from_sale_id: null,
  });
  let brands: BrandRule[] = [
    row("Cafea Exemplu", "approved", MOCK_ARTIST, "artist", 95),
    row("Energizant Fictiv", "blocked", MOCK_ARTIST, "label", 60 * 26),
    row("Bere Inventată", "blocked", OTHER_ARTIST, "artist", 30),
  ];
  const credit = (songId: string | null) => songs.find((s) => s.song_id === songId)?.artist ?? null;
  let pending: Omit<PendingSale, "rule_now" | "artist">[] = [
    {
      sale_id: "s_101", created_at: minutesAgo(26), customer_kind: "agency", customer_name: "Vape Exemplu", category: "tobacco", song_id: "demo-02",
      use: { platforms: ["tiktok"], paid: true, territory: "CEE", videos: 3, months: 6 }, price: { amount: 690, currency: "EUR" },
      pending_reason: "Așteaptă acordul artistului pentru categoria Tutun și vape", video_path: null, video_url: null,
      identity: "account", wait_rule: "approval",
    },
    {
      sale_id: "s_102", created_at: minutesAgo(11), customer_kind: "creator_brand_deal", customer_name: "Bere Inventată", category: "alcohol", song_id: "demo-02",
      use: { platforms: ["instagram"], paid: false, territory: "RO", videos: 1, months: 12 }, price: { amount: 1160, currency: "EUR" },
      pending_reason: "Așteaptă acordul artistului pentru categoria Alcool", video_path: null, video_url: null,
      identity: "account", wait_rule: "approval",
    },
    {
      sale_id: "s_103", created_at: minutesAgo(4), customer_kind: "festival_sponsor", customer_name: "Pariuri Fictive", category: "betting", song_id: "demo-03",
      use: { platforms: ["tiktok", "instagram"], paid: true, territory: "RO", videos: 2, months: 3 }, price: { amount: 420, currency: "EUR" },
      pending_reason: "Așteaptă acordul artistului pentru categoria Pariuri și jocuri de noroc", video_path: null, video_url: null,
      identity: null, wait_rule: "approval",
    },
  ];
  // today's example figures: who they belong to (a song credit) and what they are
  const happened: { credit: string; kind: "issued" | "refused_by_rules" | "refused_by_decision"; amount: number }[] = [
    { credit: MOCK_ARTIST, kind: "issued", amount: 240 },
    { credit: MOCK_ARTIST, kind: "issued", amount: 360 },
    { credit: `${MOCK_ARTIST} feat. ${OTHER_ARTIST}`, kind: "issued", amount: 300 },
    { credit: MOCK_ARTIST, kind: "refused_by_rules", amount: 0 },
    { credit: OTHER_ARTIST, kind: "refused_by_rules", amount: 0 },
  ];
  let licence = 7;
  const delay = <T,>(v: T) => new Promise<T>((r) => setTimeout(() => r(v), 150));
  const copy = (artist: string | null): Rules => ({
    categories: MOCK_CATEGORIES,
    songs: songs.map((s) => ({ ...s, categories: { ...s.categories }, price: { ...s.price } })),
    brands: brands.filter((b) => !artist || creditsInclude(b.artist, artist)).map((b) => ({ ...b })),
  });
  const ruleNow = (p: { song_id: string | null; category: string | null }): Mode | null => {
    const s = songs.find((x) => x.song_id === p.song_id);
    return s && p.category ? modeOf(s, p.category) : null;
  };
  return {
    rules: (artist) => delay(copy(artist)),
    pending: () => delay(pending.map((p) => ({ ...p, artist: credit(p.song_id), rule_now: ruleNow(p) }))),
    today: (artist) => {
      const mine = happened.filter((h) => creditsInclude(h.credit, artist));
      const count = (k: (typeof happened)[number]["kind"]) => mine.filter((h) => h.kind === k).length;
      return delay({
        issued: count("issued"),
        waiting: pending.filter((p) => creditsInclude(credit(p.song_id), artist)).length,
        refused_by_rules: count("refused_by_rules"),
        refused_by_decision: count("refused_by_decision"),
        issued_total: { amount: mine.filter((h) => h.kind === "issued").reduce((t, h) => t + h.amount, 0), currency: "EUR" },
        forArtist: true,
      });
    },
    setSong: async (songId, change) => {
      const s = songs.find((x) => x.song_id === songId);
      if (!s) throw new ArtistApiError(404, `Piesa ${songId} nu este în catalog.`, "unknown_song");
      if (change.price_base !== undefined && change.price_base !== null && (change.price_base < PRICE_MIN || change.price_base > PRICE_MAX)) {
        throw new ArtistApiError(422, "Prețul artistului este un număr întreg de euro, între 20 și 20000, sau null pentru grilă.", "bad_request");
      }
      if (change.categories) Object.assign(s.categories, change.categories);
      if (change.price_base !== undefined) {
        s.price = change.price_base === null ? { base: GRID[songId] ?? 120, currency: "EUR", source: "grid" } : { base: change.price_base, currency: "EUR", source: "artist" };
      }
      await delay(null);
    },
    setAll: async (categories, artist) => {
      const mine = songs.filter((s) => creditsInclude(s.artist, artist));
      for (const s of mine) Object.assign(s.categories, categories);
      return delay(mine.length);
    },
    removeBrand: async (gone, artist) => {
      brands = brands.filter((b) => !(b.brand === gone.brand && creditsInclude(b.artist, artist)));
      await delay(null);
    },
    decide: async (saleId, decision, rememberBrand, artist) => {
      const sale = pending.find((p) => p.sale_id === saleId);
      if (!sale) throw new ArtistApiError(409, `Cererea ${saleId} nu așteaptă o decizie.`, "not_waiting");
      if (decision === "approve" && ruleNow(sale) === "refused") {
        const label = MOCK_CATEGORIES.find((c) => c.id === sale.category)?.label ?? sale.category;
        throw new ArtistApiError(409, `Regula pentru ${label} este acum Niciodată. Cererea se poate doar refuza.`, "rule_now_refused");
      }
      pending = pending.filter((p) => p.sale_id !== saleId);
      if (rememberBrand && sale.customer_name && canRemember({ ...sale, artist: null, rule_now: null })) {
        const name = sale.customer_name;
        brands = brands.filter((b) => !(b.brand === name && creditsInclude(b.artist, artist)));
        brands.push({ ...row(name, decision === "approve" ? "approved" : "blocked", artist, "artist", 0), from_sale_id: saleId });
      }
      const who = credit(sale.song_id) ?? "";
      if (decision === "approve") {
        happened.push({ credit: who, kind: "issued", amount: sale.price?.amount ?? 0 });
        const id = `SN-2026-${String(licence++).padStart(4, "0")}`;
        return delay({ sale_id: saleId, status: "draft_issued", licence_id: id, by: "artist", by_label: "Artistul, în consola lui" });
      }
      happened.push({ credit: who, kind: "refused_by_decision", amount: 0 });
      return delay({ sale_id: saleId, status: "refused", licence_id: null, by: "artist", by_label: "Artistul, în consola lui" });
    },
    groups: () => delay(MOCK_GROUPS.map((g) => ({ ...g, categories: [...g.categories] }))),
    assistReady: () => delay(true),
    proposeRules: (artist, text) =>
      new Promise((r) => setTimeout(() => r(mockProposal(text, songs.filter((s) => creditsInclude(s.artist, artist)), MOCK_CATEGORIES)), 1400)),
    lookAtAd: (saleId) =>
      new Promise((r) =>
        setTimeout(
          () => r(MOCK_LOOKS[saleId] ?? { checked: true, summary: "Un produs pe o masă, fără nimic sensibil.", seen_categories: [], warning: null, note: null, written_by: "example", fits_declared: null, declared_category: null }),
          1600,
        ),
      ),
  };
}
