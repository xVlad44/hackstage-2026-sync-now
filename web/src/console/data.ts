// Typed, defensive readers for the console's calls (CONTRACTS.md sections 5 and 6,
// docs/artist-controls-api.md, docs/api-notes/sale-lifecycle.md), plus a built-in example source for
// ?mock=1. Every field may be missing: readers return null and the screen shows "—".

export type CustomerKind = "local_brand" | "festival_sponsor" | "creator_brand_deal" | "agency";
export const CUSTOMER_KINDS: CustomerKind[] = ["local_brand", "festival_sponsor", "creator_brand_deal", "agency"];

export type SaleStatus = "draft_issued" | "refused" | "pending_approval" | "revoked" | "lead";
export type Decision = "approve" | "refuse";

export interface Money {
  amount: number;
  currency: string;
}

export type SplitKey = "master" | "composition" | "artist";

/** The parts the engine sent with a value above zero: master and composition now; an older sale may also carry
 *  artist. A part that is missing is not there. */
export type Split = Partial<Record<SplitKey, number>>;

export interface SaleUse {
  platforms: string[];
  paid: boolean | null;
  territory: string | null;
  videos: number | null;
  months: number | null;
}

export interface SaleDecision {
  by: string | null; // "rules" | "label" | "artist"
  /** The engine's Romanian words for who decided, when it sends them. */
  by_label: string | null;
  rule: string | null; // "auto" | "approval" | "refused" | "brand_approved" | "brand_blocked" | "rights" | "handoff"
  at: string | null;
  /** The engine's line for a draft issued because the brand is validated (rule "brand_approved"). */
  customer_line: string | null;
}

export interface Sale {
  sale_id: string;
  licence_id: string | null;
  created_at: string | null;
  customer_kind: string | null;
  customer_name: string | null;
  category: string | null;
  /** The engine's Romanian name of the category, when it sends one. */
  category_label: string | null;
  song_id: string | null;
  song_title: string | null;
  /** The song's credited artists as the catalogue writes them ("INNA x Sean Paul"). */
  artist: string | null;
  use: SaleUse | null;
  price: Money | null;
  split: Split | null;
  /** The engine's sentence beside every split ("Artistul este plătit din partea de master…"); null on an older server. */
  split_note: string | null;
  status: string | null;
  refusal_reason: string | null;
  // Added 12 Dec (artist controls, sale lifecycle); older rows may lack any of them.
  pending_reason: string | null;
  decision: SaleDecision | null;
  /** The artist's rule for this request's category as it is now ("refused" once it was set to "Niciodată"). */
  rule_now: string | null;
  decided_at: string | null;
  /** "account" when the request came from a signed-in account; only then can the brand be remembered. */
  identity: string | null;
  /** The engine's line about the brand after a decision with remember_brand. */
  brand_note: string | null;
  clearance: Clearance | null;
  lead_reasons: string[];
  seconds_to_draft: number | null;
  seed: boolean | null;
  video_path: string | null;
  video_url: string | null;
  issued_at: string | null;
  revoked_at: string | null;
  revoked_by: string | null;
}

/** One platform step of a draft: which brand account goes on which platform's allow list, or which proof to give. */
export interface ClearanceItem {
  platform: string;
  platformLabel: string;
  account: string | null;
  kind: string | null; // "allowlist" | "proof"
  title: string | null;
  what: string | null;
  who: string | null;
  caution: string | null;
  status: string | null; // "missing_account" | "prepared" | "done"
  statusLabel: string | null;
  doneAt: string | null;
  source: string | null;
}

/** The label's checklist for a draft (sale "clearance"; null on a refused sale or an older server). Nothing is
 *  sent anywhere by the product. */
export interface Clearance {
  from: string | null;
  to: string | null;
  items: ClearanceItem[];
  note: string | null;
}

/** One step of a sale's decision trail (GET /api/sales/{sale_id} -> events). */
export interface SaleEvent {
  at: string | null;
  kind: string;
  label: string | null;
  by: string | null;
  text: string | null;
}

export interface SaleDetail {
  sale: Sale | null;
  events: SaleEvent[];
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

/** POST /api/assist/lead-brief/{sale_id}: a summary of a big campaign for the partnerships team. */
export interface LeadBrief {
  summary: string | null;
  points: string[];
  questions: string[];
  note: string | null;
  writtenBy: string | null;
}

/** POST /api/assist/screen/{sale_id}: what the model sees in the ad's frames. */
export interface AdScreen {
  summary: string | null;
  /** Sensitive categories seen in the frames: an id, a Romanian label, or both. */
  seen: { id: string | null; label: string | null }[];
  warning: string | null;
  /** false: the frames were not looked at (`note` says why). */
  checked: boolean | null;
  note: string | null;
}

export interface CatalogueSong {
  song_id: string;
  title: string | null;
  artist: string | null;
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

function readDecision(v: unknown): SaleDecision | null {
  const o = obj(v);
  if (!o) return null;
  const d = { by: str(o.by), by_label: str(o.by_label), rule: str(o.rule), at: str(o.at), customer_line: str(o.customer_line) };
  return d.by || d.by_label || d.rule || d.at || d.customer_line ? d : null;
}

/** One sale object, or null when it is not an object. `i` names a row that has no id. */
export function readSale(item: unknown, i = 0): Sale | null {
  const o = obj(item);
  if (!o) return null;
  const u = obj(o.use);
  const sp = obj(o.split);
  let split: Split | null = null;
  if (sp) {
    for (const k of ["master", "composition", "artist"] as const) {
      const v = num(sp[k]);
      if (v !== null && v > 0) split = { ...(split ?? {}), [k]: v };
    }
  }
  return {
    sale_id: str(o.sale_id) ?? str(o.licence_id) ?? `rand-${i}`,
    licence_id: str(o.licence_id),
    created_at: str(o.created_at),
    customer_kind: str(o.customer_kind),
    customer_name: str(o.customer_name),
    category: str(o.category),
    category_label: str(o.category_label),
    song_id: str(o.song_id),
    song_title: str(o.song_title) ?? str(o.title),
    artist: typeof o.artist === "string" ? str(o.artist) : null,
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
    split,
    split_note: str(o.split_note) ?? (sp ? str(sp.note) : null),
    status: str(o.status),
    refusal_reason: str(o.refusal_reason),
    pending_reason: str(o.pending_reason),
    decision: readDecision(o.decision),
    rule_now: str(o.rule_now),
    decided_at: str(o.decided_at),
    identity: str(o.identity),
    brand_note: pick(o, ["brand_note", "decision.brand_note"], str),
    clearance: readClearance(o.clearance),
    lead_reasons: strList(o.lead_reasons) ?? [],
    seconds_to_draft: num(o.seconds_to_draft),
    seed: bool(o.seed),
    video_path: str(o.video_path),
    video_url: str(o.video_url),
    issued_at: str(o.issued_at),
    revoked_at: str(o.revoked_at),
    revoked_by: str(o.revoked_by),
  };
}

export function readClearance(v: unknown): Clearance | null {
  const o = obj(v);
  if (!o) return null;
  const w = obj(o.window);
  const items: ClearanceItem[] = [];
  for (const it of Array.isArray(o.items) ? (o.items as unknown[]) : []) {
    const i = obj(it);
    const platform = i ? str(i.platform) : null;
    if (!i || !platform) continue;
    items.push({
      platform,
      platformLabel: str(i.platform_label) ?? platform,
      account: str(i.account),
      kind: str(i.kind),
      title: str(i.title),
      what: str(i.what),
      who: str(i.who),
      caution: str(i.caution),
      status: str(i.status),
      statusLabel: str(i.status_label),
      doneAt: str(i.done_at),
      source: str(i.source),
    });
  }
  return { from: w ? str(w.from) : null, to: w ? str(w.to) : null, items, note: str(o.note) };
}

/** The answer of POST /api/sales/{sale_id}/clearance: the sale with its clearance, or the clearance itself. */
export function readClearanceAnswer(raw: unknown): Clearance | null {
  const o = obj(raw);
  if (!o) return null;
  return o.clearance !== undefined ? readClearance(o.clearance) : Array.isArray(o.items) ? readClearance(o) : null;
}

export function readSales(raw: unknown): Sale[] {
  const out: Sale[] = [];
  list(raw, "sales").forEach((item, i) => {
    const s = readSale(item, i);
    if (s) out.push(s);
  });
  // Newest first, whatever order arrived.
  return out.sort((a, b) => (b.created_at ?? "").localeCompare(a.created_at ?? ""));
}

function timeOf(iso: string | null): number {
  if (!iso) return Number.NaN;
  return new Date(iso).getTime();
}

/** The trail, oldest first. Events in the same second keep the order they arrived in (the real order). */
export function readEvents(raw: unknown): SaleEvent[] {
  const out: { e: SaleEvent; i: number }[] = [];
  list(raw, "events").forEach((item, i) => {
    const o = obj(item);
    const kind = o ? str(o.kind) : null;
    if (!o || !kind) return;
    const detail = obj(o.detail);
    out.push({
      e: {
        at: str(o.at),
        kind,
        label: str(o.label),
        by: str(o.by) ?? str(o.actor),
        text: (detail ? str(detail.text) : null) ?? str(o.text),
      },
      i,
    });
  });
  return out
    .sort((a, b) => {
      const ta = timeOf(a.e.at);
      const tb = timeOf(b.e.at);
      if (Number.isNaN(ta) || Number.isNaN(tb) || ta === tb) return a.i - b.i;
      return ta - tb;
    })
    .map((x) => x.e);
}

/** A short trail built from what a row itself knows, for when the server sends no events. Oldest first. */
export function eventsFromSale(s: Sale): SaleEvent[] {
  const out: SaleEvent[] = [];
  const at = s.created_at;
  const d = s.decision;
  // A person decided: the label in this console or the artist in theirs (decision.by says which).
  const person = d?.by === "label" || d?.by === "artist" ? d.by : null;
  const decidedAt = s.decided_at ?? d?.at ?? null;
  out.push({ at, kind: "requested", label: "Cerere primită", by: "brand", text: null });
  if (s.status === "pending_approval") {
    out.push({ at, kind: "waiting", label: "Așteaptă acordul", by: "rules", text: s.pending_reason });
  }
  if (person) {
    out.push({ at, kind: "waiting", label: "Așteaptă acordul", by: "rules", text: null });
    if (s.licence_id) out.push({ at: decidedAt, kind: "approved", label: "Aprobată", by: person, text: null });
    else if (s.status === "refused") {
      out.push({ at: decidedAt, kind: "refused", label: "Refuzată", by: person, text: s.refusal_reason });
    }
  } else if (s.status === "refused") {
    out.push({ at: d?.at ?? at, kind: "refused", label: "Refuzată", by: "rules", text: s.refusal_reason });
  }
  if (s.status === "lead") {
    out.push({
      at,
      kind: "lead_prepared",
      label: "Pregătită pentru parteneriate",
      by: "rules",
      text: s.lead_reasons.length ? s.lead_reasons.join("; ") : null,
    });
  }
  if (s.licence_id) {
    out.push({
      at: s.issued_at ?? (person ? decidedAt : at),
      kind: "draft_issued",
      label: "Draft emis",
      by: person ?? "rules",
      text: `Draft ${s.licence_id}.`,
    });
  }
  if (s.status === "revoked" || s.revoked_at) {
    out.push({ at: s.revoked_at, kind: "revoked", label: "Draft retras", by: s.revoked_by ?? "label", text: null });
  }
  return out;
}

/** GET /api/sales/{sale_id}: the sale with its trail. Either part may be missing. */
export function readSaleDetail(raw: unknown): SaleDetail {
  const o = obj(raw);
  const sale = o && (str(o.sale_id) || str(o.status)) ? readSale(o) : null;
  return { sale, events: o ? readEvents(o.events) : [] };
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
      artist: typeof o.artist === "string" ? str(o.artist) : null,
      rights: str(o.rights),
      tier: str(o.tier),
      tempo_bpm: num(o.tempo_bpm) ?? num(o.tempo) ?? num(obj(o.analysis)?.tempo_bpm),
      refused_categories: rules ? strList(rules.refused_categories) : strList(o.refused_categories),
      artist_share: rules ? num(rules.artist_share) : num(o.artist_share),
    });
  }
  return out;
}

export function readLeadBrief(raw: unknown): LeadBrief {
  const o = obj(raw);
  const b = obj(o?.brief) ?? o;
  return {
    summary: b ? str(b.summary) : null,
    points: (b ? strList(b.points) : null) ?? [],
    questions: (b ? strList(b.questions) : null) ?? [],
    note: (o ? str(o.note) : null) ?? (b ? str(b.note) : null),
    writtenBy: o ? str(o.written_by) : null,
  };
}

export function readAdScreen(raw: unknown): AdScreen {
  const o = obj(raw);
  const s = obj(o?.screen) ?? o;
  const seen: AdScreen["seen"] = [];
  const list0 = s && Array.isArray(s.seen_categories) ? (s.seen_categories as unknown[]) : [];
  for (const v of list0) {
    if (typeof v === "string" && v.trim()) seen.push({ id: v, label: null });
    const io = obj(v);
    if (io && (str(io.id) || str(io.label))) seen.push({ id: str(io.id) ?? str(io.category), label: str(io.label) });
  }
  return {
    summary: s ? str(s.summary) : null,
    seen,
    warning: s ? str(s.warning) : null,
    checked: s ? bool(s.checked) : null,
    note: (s ? str(s.note) : null) ?? (o ? str(o.note) : null),
  };
}

// ---------- artists (the console's artist view) ----------
// A song's credit can name several artists ("Carla's Dreams x INNA", "Vanotek feat. Eneli"). The artist view
// lists each name once and keeps a song when its credit names that artist, ignoring case and accents (the same
// idea as PUT /api/rules with "artist").

const CREDIT_SPLIT = /\s+(?:x|feat\.?|ft\.?|featuring|&|și|si|vs\.?)\s+|\s*,\s*/i;

export function artistKey(name: string): string {
  return name
    .normalize("NFD")
    .replace(/[̀-ͯ]/g, "")
    .toLowerCase()
    .replace(/\s+/g, " ")
    .trim();
}

export function splitArtists(credit: string | null | undefined): string[] {
  if (!credit) return [];
  return credit
    .split(CREDIT_SPLIT)
    .map((s) => s.trim())
    .filter((s) => s !== "");
}

/** True when `credit` names `artist`. A null artist (the whole label) matches everything. */
export function creditsInclude(credit: string | null | undefined, artist: string | null): boolean {
  if (!artist) return true;
  const k = artistKey(artist);
  return splitArtists(credit).some((a) => artistKey(a) === k);
}

/** Every artist named in the catalogue, once, in Romanian alphabetical order (the most used spelling wins). */
export function catalogueArtists(songs: CatalogueSong[]): string[] {
  const byKey = new Map<string, Map<string, number>>();
  for (const s of songs) {
    for (const name of splitArtists(s.artist)) {
      const k = artistKey(name);
      if (!k) continue;
      const spellings = byKey.get(k) ?? new Map<string, number>();
      spellings.set(name, (spellings.get(name) ?? 0) + 1);
      byKey.set(k, spellings);
    }
  }
  const names: string[] = [];
  for (const spellings of byKey.values()) {
    let best = "";
    let n = -1;
    for (const [name, c] of spellings) if (c > n) [best, n] = [name, c];
    names.push(best);
  }
  return names.sort((a, b) => a.localeCompare(b, "ro", { sensitivity: "base" }));
}

/** The credit of a sale's song: the sale's own field, else the catalogue's. */
export function saleCredit(sale: Sale, songs: Map<string, CatalogueSong>): string | null {
  return sale.artist ?? (sale.song_id ? songs.get(sale.song_id)?.artist ?? null : null);
}

// ---------- HTTP (same origin) ----------

export class ApiError extends Error {
  /** `code` is the server's machine word for the failure ("not_waiting", "rule_now_refused"), when it sent one. */
  constructor(
    public readonly status: number | null,
    message: string,
    public readonly code: string | null = null,
  ) {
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

/** The Romanian message the API puts in {"detail": {"message"}}, when it sent one. */
function serverMessage(body: unknown): string | null {
  const o = obj(body);
  if (!o) return null;
  return pick(o, ["detail.message", "message"], str) ?? (typeof o.detail === "string" ? str(o.detail) : null);
}

function serverCode(body: unknown): string | null {
  return pick(obj(body), ["detail.error", "error"], str);
}

/** A POST whose failures carry a message for the screen (the server's own, else a Romanian fallback). */
async function postJson(path: string, body: unknown, timeoutMs = 8000): Promise<unknown> {
  const ctrl = new AbortController();
  const t = window.setTimeout(() => ctrl.abort(), timeoutMs);
  try {
    const res = await fetch(path, {
      method: "POST",
      signal: ctrl.signal,
      headers: { Accept: "application/json", "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    let parsed: unknown = null;
    try {
      parsed = await res.json();
    } catch {
      parsed = null;
    }
    if (!res.ok) {
      throw new ApiError(res.status, serverMessage(parsed) ?? `Serverul a răspuns cu eroarea ${res.status}.`, serverCode(parsed));
    }
    return parsed;
  } catch (e) {
    if (e instanceof ApiError) throw e;
    throw new ApiError(null, "Serverul nu a răspuns.");
  } finally {
    window.clearTimeout(t);
  }
}

/** The live list asks for the newest this many; a status filter asks for up to LIST_MAX (the server's ceiling). */
export const SALES_LIMIT = 200;
export const LIST_MAX = 1000;

export interface Source {
  /** GET /api/sales: the newest SALES_LIMIT rows, or every row with `status` (up to LIST_MAX). */
  sales(status?: SaleStatus): Promise<Sale[]>;
  summary(): Promise<Summary>;
  catalogue(): Promise<CatalogueSong[]>;
  /** GET /api/sales/{sale_id}: the sale and its trail. */
  saleDetail(saleId: string): Promise<SaleDetail>;
  /** POST /api/sales/{sale_id}/decision, as the label (`by: "label"`). Resolves to the updated sale (null when the
   *  answer had none). A 409 carries `code`: "rule_now_refused", or another word when someone decided first. */
  decide(saleId: string, decision: Decision, rememberBrand: boolean): Promise<Sale | null>;
  /** POST /api/sales/{sale_id}/revoke, by the label. */
  revoke(saleId: string): Promise<Sale | null>;
  /** POST /api/assist/lead-brief/{sale_id}. Up to ~20 s. 404 on an older server; 503 with a Romanian message. */
  leadBrief(saleId: string): Promise<LeadBrief>;
  /** POST /api/assist/screen/{sale_id}. Up to ~20 s. 404 on an older server; 503 with a Romanian message. */
  screenAd(saleId: string): Promise<AdScreen>;
  /** POST /api/sales/{sale_id}/clearance {platform, status}: mark a platform step done, or undo the mark. */
  setClearance(saleId: string, platform: string, status: "done" | "prepared"): Promise<Clearance | null>;
  /** GET /api/sales/{sale_id}/clearance/request: the text for the distributor. 409: nothing to ask; 404: older server. */
  clearanceRequest(saleId: string): Promise<{ text: string | null; note: string | null }>;
}

/** The model can take up to 20 seconds; a little more before the console gives up. */
const ASSIST_MS = 25_000;

const salePath = (id: string) => `/api/sales/${encodeURIComponent(id)}`;

export const apiSource: Source = {
  sales: async (status) =>
    readSales(
      await getJson(
        status ? `/api/sales?status=${encodeURIComponent(status)}&limit=${LIST_MAX}` : `/api/sales?limit=${SALES_LIMIT}`,
      ),
    ),
  summary: async () => readSummary(await getJson("/api/summary")),
  catalogue: async () => readCatalogue(await getJson("/api/catalogue")),
  saleDetail: async (id) => readSaleDetail(await getJson(salePath(id), 6000)),
  decide: async (id, decision, rememberBrand) =>
    readSaleDetail(await postJson(`${salePath(id)}/decision`, { decision, remember_brand: rememberBrand, by: "label" }))
      .sale,
  revoke: async (id) => readSaleDetail(await postJson(`${salePath(id)}/revoke`, { by: "label" })).sale,
  leadBrief: async (id) => readLeadBrief(await postJson(`/api/assist/lead-brief/${encodeURIComponent(id)}`, {}, ASSIST_MS)),
  screenAd: async (id) => readAdScreen(await postJson(`/api/assist/screen/${encodeURIComponent(id)}`, {}, ASSIST_MS)),
  setClearance: async (id, platform, status) =>
    readClearanceAnswer(await postJson(`${salePath(id)}/clearance`, { platform, status })),
  clearanceRequest: async (id) => {
    const o = obj(await getJson(`${salePath(id)}/clearance/request`, 6000));
    return { text: o ? str(o.text) : null, note: o ? str(o.note) : null };
  },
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
  // Only issued drafts add to the example total: a withdrawn draft or a lead adds nothing (as GET /api/summary).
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

/** Requests per kind of customer over the rows given (every date, every status). */
export function countKinds(sales: Sale[]): Partial<Record<CustomerKind, number>> {
  const out: Partial<Record<CustomerKind, number>> = {};
  for (const k of CUSTOMER_KINDS) out[k] = sales.filter((s) => s.customer_kind === k).length;
  return out;
}

// ---------- built-in example data (?mock=1) ----------
// Test songs, fictional artists and fictional brands only. Never a real artist or company.

const MOCK_CATALOGUE = {
  songs: [
    { song_id: "demo-01", title: "Demo 1", artist: "Ana Exemplu", rights: "clear", tier: "hit", tempo_bpm: 100,
      rules: { refused_categories: ["politics"] } },
    { song_id: "demo-02", title: "Demo 2", artist: "Trupa Demo x Ana Exemplu", rights: "clear", tier: "new_release",
      tempo_bpm: 124, rules: { refused_categories: ["politics"] } },
    { song_id: "demo-03", title: "Demo 3", artist: "DJ Probă", rights: "to_check", tier: "catalogue", tempo_bpm: 84,
      rules: { refused_categories: [] } },
    { song_id: "demo-04", title: "Demo 4", artist: "Trupa Demo", rights: "excluded", tier: "catalogue", tempo_bpm: 92,
      rules: { refused_categories: ["politics", "tobacco"] } },
  ],
};

const MOCK_SONGS: Record<string, { title: string; artist: string; video: string }> = {
  "demo-01": { title: "Demo 1", artist: "Ana Exemplu", video: "/mock/demo-1.mp4" },
  "demo-02": { title: "Demo 2", artist: "Trupa Demo x Ana Exemplu", video: "/mock/demo-2.mp4" },
  "demo-03": { title: "Demo 3", artist: "DJ Probă", video: "/mock/demo-1.mp4" },
  "demo-04": { title: "Demo 4", artist: "Trupa Demo", video: "/mock/demo-2.mp4" },
};

const MOCK_CATEGORY: Record<string, string> = {
  coffee: "Cafea",
  fashion: "Modă",
  soft_drinks: "Băuturi răcoritoare",
  betting: "Pariuri și jocuri de noroc",
  politics: "Politică",
  events: "Evenimente și festivaluri",
  tech: "Tehnologie",
  food: "Mâncare și restaurante",
  fitness: "Sport și fitness",
  alcohol: "Alcool",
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
  rule?: string;
  leadReasons?: string[];
  noVideo?: boolean;
  /** The detail answer carries no trail, so the screen's fallback is exercised. */
  noTrail?: boolean;
  revoked?: boolean;
  /** The artist has since set the category to "Niciodată": approving answers 409 rule_now_refused. */
  ruleNow?: string;
  /** Not from a signed-in account: the brand cannot be remembered. */
  guest?: boolean;
  customerLine?: string;
  /** The draft's platform steps (fictional handles). */
  clear?: MockClear[];
}

interface MockClear {
  platform: "youtube" | "instagram" | "facebook" | "tiktok";
  account: string | null;
  status: "missing_account" | "prepared" | "done";
}

const PENDING_BETTING = "Așteaptă acordul artistului pentru categoria Pariuri și jocuri de noroc";
const PENDING_RIGHTS = "Așteaptă verificarea drepturilor piesei de către casa de discuri";

const MOCK_TEMPLATES: MockTemplate[] = [
  { kind: "local_brand", name: "Cafeneaua din Colț", category: "coffee", song: "demo-01", platforms: ["tiktok", "instagram"], paid: false, territory: "RO", videos: 1, amount: 149, status: "draft_issued", rule: "auto",
    clear: [
      { platform: "instagram", account: "@cafeneaua.din.colt.demo", status: "done" },
      { platform: "tiktok", account: "@cafeneauadincolt.demo", status: "prepared" },
    ] },
  { kind: "agency", name: "Agenția Model", category: "fashion", song: "demo-02", platforms: ["instagram", "youtube"], paid: true, territory: "RO", videos: 3, amount: 420, status: "draft_issued", rule: "auto",
    clear: [
      { platform: "youtube", account: "@agentiamodel.demo", status: "prepared" },
      { platform: "instagram", account: null, status: "missing_account" },
    ] },
  { kind: "local_brand", name: "Pariuri Fictive", category: "betting", song: "demo-01", platforms: ["tiktok", "instagram"], paid: true, territory: "RO", videos: 2, amount: 310, status: "pending_approval", reason: PENDING_BETTING, rule: "approval" },
  { kind: "creator_brand_deal", name: "Ceai de Probă", category: "soft_drinks", song: "demo-02", platforms: ["tiktok"], paid: false, territory: "RO", videos: 1, amount: 89, status: "draft_issued", rule: "auto", noTrail: true },
  { kind: "festival_sponsor", name: "Festivalul Imaginar", category: "events", song: "demo-03", platforms: ["tiktok", "youtube_shorts"], paid: false, territory: "RO", videos: 2, amount: 240, status: "pending_approval", reason: PENDING_RIGHTS, rule: "rights" },
  { kind: "agency", name: "Studio Imaginar", category: "tech", song: "demo-02", platforms: ["youtube_shorts", "instagram"], paid: true, territory: "worldwide", videos: 2, amount: 0, status: "lead", rule: "handoff", leadReasons: ["Promovare plătită la nivel global"] },
  { kind: "creator_brand_deal", name: "Partidul Exemplu", category: "politics", song: "demo-01", platforms: ["instagram"], paid: false, territory: "RO", videos: 1, amount: 0, status: "refused", reason: "Refuzat: artistul nu acceptă mesaje politice", rule: "refused", noVideo: true },
  { kind: "local_brand", name: "Patiseria Test", category: "food", song: "demo-02", platforms: ["tiktok"], paid: false, territory: "RO", videos: 1, amount: 129, status: "draft_issued", rule: "auto", revoked: true },
  { kind: "agency", name: "Agenția Nord Exemplu", category: "fitness", song: "demo-01", platforms: ["tiktok", "instagram", "facebook"], paid: true, territory: "CEE", videos: 8, amount: 0, status: "lead", rule: "handoff", leadReasons: ["8 clipuri, peste maximul de 5 pentru o cerere directă", "Artistul apare în campanie"] },
  { kind: "agency", name: "Loto Imaginar", category: "betting", song: "demo-02", platforms: ["instagram"], paid: true, territory: "RO", videos: 1, amount: 280, status: "pending_approval", reason: PENDING_BETTING, rule: "approval", ruleNow: "refused", guest: true },
  { kind: "local_brand", name: "Cote Fictive", category: "betting", song: "demo-01", platforms: ["tiktok"], paid: false, territory: "RO", videos: 1, amount: 310, status: "draft_issued", rule: "brand_approved",
    customerLine: "Brand validat pentru piesele lui Ana Exemplu: draftul s-a emis fără așteptare." },
];

// Two parts, as the engine sends them now, with its note.
const MOCK_SPLIT: Split = { master: 0.5, composition: 0.5 };
const MOCK_SPLIT_NOTE =
  "Artistul este plătit din partea de master, după contractul lui cu casa de discuri.";

const pad = (n: number, w: number) => String(n).padStart(w, "0");

/** The example steps, in the engine's shape (one per platform of the use; TikTok is a proof, the others an allow
 *  list). Texts are short examples, not the engine's. */
const CLEAR_STEP: Record<MockClear["platform"], { label: string; kind: string; title: string; what: string; who: string; caution: string; source: string }> = {
  youtube: {
    label: "YouTube",
    kind: "allowlist",
    title: "Lista albă Content ID",
    what: "Canalul brandului intră pe lista albă a celui care ține Content ID pentru catalog, ca clipurile lui să nu fie revendicate automat.",
    who: "Casa de discuri sau distribuitorul ei",
    caution: "Lista ține de canal, nu de piesă: canalul se scoate de pe listă la sfârșitul perioadei.",
    source: "support.google.com/youtube/answer/6070344",
  },
  instagram: {
    label: "Instagram",
    kind: "allowlist",
    title: "Lista albă Meta",
    what: "Contul brandului intră pe lista albă a deținătorului de drepturi, ca sunetul să nu fie oprit automat.",
    who: "Deținătorul de drepturi, de obicei prin distribuitor",
    caution: "De confirmat cu distribuitorul dacă lista acoperă și postările promovate.",
    source: "facebook.com/government-nonprofits/blog/music-for-videos-on-facebook-and-instagram",
  },
  facebook: {
    label: "Facebook",
    kind: "allowlist",
    title: "Lista albă Meta",
    what: "Pagina brandului intră pe lista albă a deținătorului de drepturi, ca sunetul să nu fie oprit automat.",
    who: "Deținătorul de drepturi, de obicei prin distribuitor",
    caution: "De confirmat cu distribuitorul dacă lista acoperă și postările promovate.",
    source: "facebook.com/government-nonprofits/blog/music-for-videos-on-facebook-and-instagram",
  },
  tiktok: {
    label: "TikTok",
    kind: "proof",
    title: "Dovada draftului pentru TikTok",
    what: "TikTok nu are o listă albă publică: brandul urcă clipul cu sunetul inclus și păstrează draftul ca dovadă.",
    who: "Brandul, cu draftul de la casa de discuri",
    caution: "TikTok poate opri sunetul dacă socotește folosirea neautorizată.",
    source: "ads.tiktok.com/help/article/ad-serving-policy",
  },
};
const CLEAR_STATUS: Record<MockClear["status"], string> = {
  missing_account: "Brandul nu a dat contul",
  prepared: "Pregătit, de făcut",
  done: "Marcat ca făcut de casa de discuri",
};
const CLEAR_NOTE = "Pași pregătiți pentru casa de discuri și distribuitorul ei. Nimic nu a fost trimis.";

function mockClearItem(c: MockClear, at: Date): Obj {
  const step = CLEAR_STEP[c.platform];
  return {
    platform: c.platform,
    platform_label: step.label,
    account: c.account,
    kind: step.kind,
    title: step.title,
    what: step.what,
    who: step.who,
    caution: step.caution,
    status: c.status,
    status_label: CLEAR_STATUS[c.status],
    done_at: c.status === "done" ? new Date(at.getTime() + 5 * 60_000).toISOString() : null,
    source: step.source,
  };
}

function mockClearance(t: MockTemplate, at: Date, issued: boolean): Obj | null {
  if (!t.clear) return null;
  const to = new Date(at);
  to.setFullYear(to.getFullYear() + 1);
  const day = (d: Date) => `${d.getFullYear()}-${pad(d.getMonth() + 1, 2)}-${pad(d.getDate(), 2)}`;
  return {
    window: issued ? { from: day(at), to: day(to) } : { from: null, to: null },
    items: t.clear.map((c) => mockClearItem(c, at)),
    note: CLEAR_NOTE,
  };
}

function mockSale(n: number, at: Date, seed: boolean): Obj {
  const t = MOCK_TEMPLATES[n % MOCK_TEMPLATES.length] ?? MOCK_TEMPLATES[0]!;
  const song = MOCK_SONGS[t.song];
  const created = at.toISOString();
  const issued = t.status === "draft_issued";
  const refused = t.status === "refused";
  const revoked = issued && !!t.revoked && seed;
  return {
    sale_id: `s_${pad(n + 1, 3)}`,
    licence_id: issued ? `SN-2026-${pad(n + 1, 4)}` : null,
    created_at: created,
    customer_kind: t.kind,
    customer_name: t.name,
    category: t.category,
    category_label: MOCK_CATEGORY[t.category] ?? null,
    song_id: t.song,
    song_title: song?.title ?? null,
    artist: song?.artist ?? null,
    use: { platforms: t.platforms, paid: t.paid, territory: t.territory, videos: t.videos, months: 12 },
    price: refused ? null : { amount: t.amount, currency: "EUR", example: true },
    split: refused ? null : MOCK_SPLIT,
    split_note: refused ? null : MOCK_SPLIT_NOTE,
    status: revoked ? "revoked" : t.status,
    refusal_reason: refused ? t.reason ?? null : null,
    pending_reason: t.status === "pending_approval" ? t.reason ?? null : null,
    decision: { by: "rules", rule: t.rule ?? "auto", at: created, customer_line: t.customerLine ?? null },
    rule_now: t.ruleNow ?? null,
    identity: t.guest ? "guest" : "account",
    clearance: refused ? null : mockClearance(t, at, issued),
    decided_at: t.status === "pending_approval" || t.status === "lead" ? null : created,
    lead_reasons: t.leadReasons ?? [],
    flow_started_at: issued ? new Date(at.getTime() - (38 + (n % 5) * 7) * 1000).toISOString() : null,
    issued_at: issued ? created : null,
    revoked_at: revoked ? new Date(at.getTime() + 4 * 60_000).toISOString() : null,
    revoked_by: revoked ? "label" : null,
    seconds_to_draft: issued ? 38 + (n % 5) * 7 : null,
    seed,
    video_path: t.noVideo ? null : `renders/r_${pad(n + 1, 3)}.mp4`,
    video_url: t.noVideo ? null : song?.video ?? null,
  };
}

const EVENT_LABEL: Record<string, string> = {
  requested: "Cerere primită",
  rule_applied: "Regula artistului aplicată",
  waiting: "Așteaptă acord",
  approved: "Aprobată",
  refused: "Refuzată",
  brand_validated: "Brand validat",
  draft_issued: "Draft emis",
  revoked: "Draft retras",
  lead_prepared: "Pregătită pentru echipa de parteneriate",
  clearance_done: "Pas de platformă marcat ca făcut",
  clearance_undone: "Marcaj de platformă retras",
};

function mockEvent(kind: string, at: string, by: string, text: string): Obj {
  return { at, kind, label: EVENT_LABEL[kind] ?? kind, by, detail: { text } };
}

function mockTrail(row: Obj): Obj[] {
  const at = String(row.created_at);
  const name = String(row.customer_name);
  const category = String(row.category_label ?? row.category).toLowerCase();
  const rule = String(obj(row.decision)?.rule ?? "auto");
  const ruleText: Record<string, string> = {
    auto: `Categoria ${category} este pe „Automat” la această piesă.`,
    approval: `Categoria ${category} este pe „Doar cu acord” la această piesă.`,
    refused: `Categoria ${category} este pe „Niciodată” la această piesă.`,
    rights: "Drepturile piesei sunt de verificat de casa de discuri.",
    handoff: `Categoria ${category} este pe „Automat” la această piesă.`,
  };
  const out = [
    mockEvent("requested", at, "brand", `${name} cere piesa ${String(row.song_title)} pentru ${category}.`),
    mockEvent("rule_applied", at, "rules", ruleText[rule] ?? "Regulile artistului nu refuză cererea."),
  ];
  const t = MOCK_TEMPLATES.find((x) => x.name === name);
  if (t?.status === "pending_approval") out.push(mockEvent("waiting", at, "rules", String(t.reason)));
  if (t?.status === "refused") out.push(mockEvent("refused", at, "rules", String(t.reason)));
  if (t?.status === "lead") {
    out.push(mockEvent("lead_prepared", at, "rules", "Pregătită pentru echipa de parteneriate a casei de discuri. Nu s-a trimis nimic."));
  }
  if (t?.status === "draft_issued") {
    const amount = num(obj(row.price)?.amount) ?? 0;
    out.push(mockEvent("draft_issued", at, "rules", `Draft ${String(row.licence_id)}, ${amount} EUR.`));
  }
  return out;
}

const firstOf = (row: Obj) => splitArtists(typeof row.artist === "string" ? row.artist : null)[0] ?? "artistului";

export interface MockOptions {
  /** Every write fails, so the error state on a row can be judged (?mock=1&mockfail=1). */
  failWrites?: boolean;
}

/** Example source: ten past requests (two from yesterday), then a new one about every nine seconds. Decisions and
 *  withdrawals are kept in memory for as long as the page is open. */
export function createMockSource(opts: MockOptions = {}): Source {
  const start = Date.now();
  const seed = MOCK_TEMPLATES.length;
  const changes = new Map<string, Obj>(); // sale_id -> fields changed by a decision or a withdrawal
  const later = new Map<string, Obj[]>(); // sale_id -> events written after the request
  let nextLicence = 501;

  const rowsAt = (): Obj[] => {
    const extra = Math.min(40, Math.floor((Date.now() - start) / 9000));
    const rows: Obj[] = [];
    for (let i = 0; i < seed + extra; i++) {
      const when =
        i < seed
          ? new Date(start - (seed - i) * 7 * 60_000 - (i < 2 ? 86_400_000 : 0))
          : new Date(start + (i - seed + 1) * 9000);
      const row = mockSale(i, when, i < seed);
      rows.push({ ...row, ...(changes.get(String(row.sale_id)) ?? {}) });
    }
    return rows.reverse();
  };
  const find = (id: string): Obj => {
    const row = rowsAt().find((r) => r.sale_id === id);
    if (!row) throw new ApiError(404, `Cererea ${id} nu există.`);
    return row;
  };
  const delay = <T,>(v: T, ms = 150) => new Promise<T>((r) => window.setTimeout(() => r(v), ms));
  const fail = () =>
    new Promise<never>((_, reject) =>
      window.setTimeout(() => reject(new ApiError(null, "Serverul nu a răspuns. (exemplu de eroare)")), 700),
    );
  const nowIso = () => new Date().toISOString().replace(/\.\d{3}Z$/, "Z");

  return {
    sales: (status) =>
      delay(readSales(status ? rowsAt().filter((r) => r.status === status) : rowsAt().slice(0, SALES_LIMIT))),
    // The example summary leaves fields out on purpose, so the derived path is exercised too.
    summary: () => delay(readSummary({})),
    catalogue: () => delay(readCatalogue(MOCK_CATALOGUE)),
    saleDetail: async (id) => {
      const row = find(id);
      const t = MOCK_TEMPLATES.find((x) => x.name === row.customer_name);
      const events = t?.noTrail ? [] : [...mockTrail(row), ...(later.get(id) ?? [])];
      if (!t?.noTrail && row.status === "revoked" && !later.get(id)?.length) {
        events.push(mockEvent("revoked", String(row.revoked_at), "label", `Draftul ${String(row.licence_id)} a fost retras de casa de discuri.`));
      }
      return delay(readSaleDetail({ ...row, events }), 350);
    },
    decide: async (id, decision, rememberBrand) => {
      if (opts.failWrites) return fail();
      const row = find(id);
      if (row.status !== "pending_approval") {
        throw new ApiError(409, `Cererea ${id} nu așteaptă o decizie.`, "not_waiting");
      }
      const approve = decision === "approve";
      if (approve && row.rule_now === "refused") {
        throw new ApiError(
          409,
          "Artistul a trecut între timp categoria pe „Niciodată”. Cererea nu mai poate fi aprobată; o poți refuza.",
          "rule_now_refused",
        );
      }
      const at = nowIso();
      const rule = String(obj(row.decision)?.rule ?? "approval");
      const licence = approve ? `SN-2026-${pad(nextLicence++, 4)}` : null;
      const change: Obj = approve
        ? { status: "draft_issued", licence_id: licence, pending_reason: null, issued_at: at, decided_at: at,
            decision: { by: "label", by_label: "Casa de discuri", rule, at },
            seconds_to_draft: Math.round((Date.now() - new Date(String(row.created_at)).getTime()) / 1000) }
        : { status: "refused", pending_reason: null, decided_at: at, decision: { by: "label", by_label: "Casa de discuri", rule, at },
            refusal_reason: rule === "rights" ? "Refuzată de casa de discuri la verificarea drepturilor" : "Refuzată de casa de discuri" };
      changes.set(id, { ...(changes.get(id) ?? {}), ...change });
      const ev: Obj[] = [];
      if (approve) {
        ev.push(mockEvent("approved", at, "label", "Aprobată în consola casei de discuri."));
        if (rememberBrand) ev.push(mockEvent("brand_validated", at, "label", `Brandul ${String(row.customer_name)} este validat pentru piesele lui ${firstOf(row)}.`));
        ev.push(mockEvent("draft_issued", at, "label", `Draft ${licence}, ${num(obj(row.price)?.amount) ?? 0} EUR.`));
      } else {
        ev.push(mockEvent("refused", at, "label", String(change.refusal_reason)));
        if (rememberBrand) ev.push(mockEvent("brand_blocked", at, "label", `Brandul ${String(row.customer_name)} este blocat pentru piesele lui ${firstOf(row)}.`));
      }
      // The note comes only with the decision's answer, as from the server.
      const brandNote = !rememberBrand
        ? null
        : approve
          ? `Cererile viitoare ale brandului ${String(row.customer_name)} pentru piesele lui ${firstOf(row)} primesc draftul fără așteptare în categoriile „Doar cu acord”.`
          : `Cererile viitoare ale brandului ${String(row.customer_name)} pentru piesele lui ${firstOf(row)} sunt refuzate.`;
      later.set(id, [...(later.get(id) ?? []), ...ev]);
      return delay(readSale({ ...find(id), brand_note: brandNote }), 600);
    },
    revoke: async (id) => {
      if (opts.failWrites) return fail();
      const row = find(id);
      if (row.status !== "draft_issued") {
        throw new ApiError(409, `Doar un draft emis se poate retrage. Cererea ${id} nu este un draft emis.`, "not_revocable");
      }
      const at = nowIso();
      changes.set(id, { ...(changes.get(id) ?? {}), status: "revoked", revoked_at: at, revoked_by: "label" });
      later.set(id, [
        ...(later.get(id) ?? []),
        mockEvent("revoked", at, "label", `Draftul ${String(row.licence_id)} a fost retras de casa de discuri.`),
      ]);
      return delay(readSale(find(id)), 600);
    },
    leadBrief: async (id) => {
      if (opts.failWrites) return fail();
      const row = find(id);
      const name = String(row.customer_name);
      const reasons = Array.isArray(row.lead_reasons) ? (row.lead_reasons as unknown[]).map(String) : [];
      return delay(
        readLeadBrief({
          brief: {
            summary: `${name} cere piesa ${String(row.song_title)} pentru o campanie peste pragul unei cereri directe. Echipa stabilește oferta.`,
            points: reasons.length ? reasons : ["Cererea e peste pragul unei cereri directe."],
            questions: ["Pe ce perioadă rulează campania?", "Ce buget de promovare plătită are campania?"],
          },
          note: "Rezumat pregătit pentru echipa de parteneriate. Nimic nu a fost trimis.",
          written_by: "claude",
        }),
        1800,
      );
    },
    setClearance: async (id, platform, status) => {
      if (opts.failWrites) return fail();
      const row = find(id);
      if (row.status !== "draft_issued") {
        throw new ApiError(409, "Pașii pe platforme se marchează doar pe un draft emis.", "not_issued");
      }
      const cl = obj(row.clearance);
      const items = cl && Array.isArray(cl.items) ? (cl.items as Obj[]) : [];
      const item = items.find((i) => i.platform === platform);
      if (!cl || !item) throw new ApiError(404, `Platforma ${platform} nu este în folosirea cererii ${id}.`, "unknown_platform");
      const label = String(item.platform_label);
      if (status === "done" && !item.account) {
        throw new ApiError(409, `Brandul nu a dat contul de ${label}. Pasul nu se poate marca ca făcut fără cont.`, "missing_account");
      }
      if ((item.status === "done") === (status === "done")) return delay(readClearance(cl), 250);
      const back = item.kind === "allowlist" && !item.account ? "missing_account" : "prepared";
      const next = items.map((i) =>
        i.platform === platform
          ? status === "done"
            ? { ...i, status: "done", status_label: CLEAR_STATUS.done, done_at: nowIso() }
            : { ...i, status: back, status_label: CLEAR_STATUS[back], done_at: null }
          : i,
      );
      const clearance = { ...cl, items: next };
      changes.set(id, { ...(changes.get(id) ?? {}), clearance });
      const text =
        status === "done"
          ? `Casa de discuri a marcat ca făcut pasul „${String(item.title)}” pentru ${label} (${String(item.account)}).`
          : `Casa de discuri a retras marcajul pasului „${String(item.title)}” pentru ${label}.`;
      later.set(id, [...(later.get(id) ?? []), mockEvent(status === "done" ? "clearance_done" : "clearance_undone", nowIso(), "label", text)]);
      return delay(readClearance(clearance), 400);
    },
    clearanceRequest: async (id) => {
      const row = find(id);
      const cl = obj(row.clearance);
      const items = cl && Array.isArray(cl.items) ? (cl.items as Obj[]) : [];
      const asked = items.filter((i) => i.kind === "allowlist" && i.account);
      if (row.status !== "draft_issued" || !asked.length) {
        throw new ApiError(409, "Brandul nu a dat niciun cont pentru o listă albă. Nu e nimic de cerut distribuitorului.", "no_accounts");
      }
      const w = obj(cl?.window);
      const lines = asked.map((i) => `${String(i.platform_label)}, ${String(i.account)}: vă rugăm să îl adăugați pe lista albă.`);
      const text = [
        "Bună ziua,",
        "",
        "Pentru draftul de mai jos, vă rugăm să treceți pe lista albă conturile brandului.",
        "",
        `Brand: ${String(row.customer_name)}`,
        `Piesa: „${String(row.song_title)}”`,
        `Draft: ${String(row.licence_id)}`,
        `Perioada: ${String(w?.from ?? "")} – ${String(w?.to ?? "")}`,
        "",
        ...lines,
        "",
        "Mulțumim.",
      ].join("\n");
      return delay({ text, note: "Text pregătit. Nimic nu a fost trimis." }, 250);
    },
    screenAd: async (id) => {
      if (opts.failWrites) return fail();
      const row = find(id);
      const betting = row.category === "betting";
      return delay(
        readAdScreen(
          row.video_url
            ? {
                summary: betting
                  ? "Un ecran cu o ruletă și jetoane, fără persoane; textul din cadru promite câștiguri."
                  : "Un produs pe o masă, în lumină caldă, fără persoane.",
                seen_categories: betting ? [{ id: "betting", label: "Pariuri și jocuri de noroc" }] : [],
                warning: betting ? "Reclama arată jocuri de noroc: verifică regula artistului înainte să aprobi." : null,
                checked: true,
                note: null,
              }
            : { summary: null, seen_categories: [], warning: null, checked: false, note: "Cererea nu are montaj, nu avem cadre de privit." },
        ),
        1600,
      );
    },
  };
}
