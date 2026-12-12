// The commerce answers the two last screens need in full: the whole quote (its steps, the launch offer's credit,
// the hand-off) and one sale (for the waiting screen). api.ts keeps only the total of a quote, so these calls read
// the raw answer here. Every field can be missing on the wire, so every reader fills a safe default.
// Mock mode never reaches the server from here: the quote falls back to api.quote (total only) and the rest stays off.

import { ApiError, api, errorMessage, isMock, type QuoteRequest, type Sale } from '../../api'

type Obj = Record<string, unknown>
const isObj = (v: unknown): v is Obj => typeof v === 'object' && v !== null && !Array.isArray(v)
const str = (v: unknown): string | null => (typeof v === 'string' && v.trim() ? v : null)
const num = (v: unknown): number | null => (typeof v === 'number' && Number.isFinite(v) ? v : null)

export function isAbort(e: unknown): boolean {
  return e instanceof DOMException && e.name === 'AbortError'
}

async function call(method: string, path: string, body: unknown, signal?: AbortSignal): Promise<unknown> {
  const init: RequestInit = { method, signal, headers: { Accept: 'application/json' } }
  if (body !== undefined) {
    init.body = JSON.stringify(body)
    init.headers = { Accept: 'application/json', 'Content-Type': 'application/json' }
  }
  let res: Response
  try {
    res = await fetch(path, init)
  } catch (e) {
    if (isAbort(e)) throw e
    throw new ApiError(0, 'Serverul nu răspunde. Verifică legătura.', null)
  }
  const text = await res.text()
  let parsed: unknown = text
  try {
    parsed = text ? JSON.parse(text) : null
  } catch {
    // not JSON; keep the text
  }
  if (!res.ok) throw new ApiError(res.status, errorMessage(parsed, res.status), parsed)
  return parsed
}

// ---- The quote, in full ----

/** One step of the example price: the base carries an amount, every other step a multiplier. */
export interface QuoteLine {
  key: string
  label: string
  amount: number | null
  multiplier: number | null
  /** The base's description ("1 clip, 1 platformă, organic, România, 3 luni"); null on the multiplier steps. */
  detail: string | null
}

export interface Handoff {
  required: boolean
  reasons: string[]
  team: string
}

export interface FullQuote {
  amount: number
  currency: string
  /** The price without the launch offer; null when the answer has none. */
  standardAmount: number | null
  lines: QuoteLine[]
  promo: boolean
  /** The credit line the post must carry under the launch offer. */
  creditText: string | null
  fromArtist: boolean
  handoff: Handoff
  /** What a request with this use would get, as the server sees it now; null on older answers. */
  preview: OutcomePreview | null
}

export interface OutcomePreview {
  status: 'draft' | 'approval' | 'refused' | 'lead' | 'rights'
  /** One Romanian line for under the main button; null when the server sends none. */
  line: string | null
}

function readPreview(raw: unknown): OutcomePreview | null {
  if (!isObj(raw)) return null
  const s = str(raw.status)
  if (s !== 'draft' && s !== 'approval' && s !== 'refused' && s !== 'lead' && s !== 'rights') return null
  return { status: s, line: str(raw.line)?.trim() ?? null }
}

export const HANDOFF_TEAM = 'echipa de parteneriate a casei de discuri'

const NO_HANDOFF: Handoff = { required: false, reasons: [], team: HANDOFF_TEAM }

function readLines(raw: unknown): QuoteLine[] {
  if (!Array.isArray(raw)) return []
  return raw
    .map((s, i): QuoteLine | null => {
      if (!isObj(s)) return null
      const label = str(s.label)
      if (!label) return null
      const multiplier = num(s.multiplier)
      const amount = num(s.amount)
      const detail = str(s.detail)
      return {
        key: str(s.key) ?? `step-${i}`,
        label,
        amount: multiplier === null ? amount : null,
        multiplier,
        // The server writes "× 1,4" into a multiplier's detail; the line shows its own figure instead.
        detail: multiplier === null && detail && !detail.trim().startsWith('×') ? detail : null,
      }
    })
    .filter((l): l is QuoteLine => l !== null)
}

function readHandoff(raw: unknown): Handoff {
  if (!isObj(raw)) return NO_HANDOFF
  const reasons = Array.isArray(raw.reasons) ? raw.reasons.filter((r): r is string => typeof r === 'string' && r.trim() !== '') : []
  return { required: raw.required === true, reasons, team: str(raw.team) ?? HANDOFF_TEAM }
}

export function readQuote(raw: unknown): FullQuote {
  const o: Obj = isObj(raw) ? raw : {}
  const price: Obj = isObj(o.price) ? o.price : {}
  const handoff = readHandoff(o.handoff)
  const amount = num(o.amount) ?? num(price.amount) ?? (handoff.required ? 0 : null)
  if (amount === null) throw new ApiError(200, 'Răspuns fără preț', raw)
  const promo = str(o.mode) === 'promo' || (isObj(o.use) && o.use.mode === 'promo')
  return {
    amount,
    currency: str(o.currency) ?? str(price.currency) ?? 'EUR',
    standardAmount: num(o.standard_amount),
    lines: readLines(o.breakdown ?? o.steps),
    promo,
    creditText: str(o.credit_text),
    fromArtist: str(o.price_source) === 'artist',
    handoff,
    preview: readPreview(o.outcome_preview),
  }
}

/** POST /api/quote, every field. In mock mode: the mock's total, no steps and no hand-off, as before. */
export async function fetchFullQuote(req: QuoteRequest, signal?: AbortSignal): Promise<FullQuote> {
  if (isMock()) {
    const q = await api.quote(req, signal)
    return {
      amount: q.price.amount,
      currency: q.price.currency,
      standardAmount: null,
      lines: [],
      promo: false,
      creditText: null,
      fromArtist: false,
      handoff: NO_HANDOFF,
      preview: null,
    }
  }
  return readQuote(await call('POST', '/api/quote', req, signal))
}

// ---- One sale ----

/** GET /api/sales/{sale_id}. Never called in mock mode (the mock has no such route). */
export async function fetchSale(saleId: string, signal?: AbortSignal): Promise<Sale> {
  const raw = await call('GET', `/api/sales/${encodeURIComponent(saleId)}`, undefined, signal)
  if (!isObj(raw) || !str(raw.sale_id) || !str(raw.status)) throw new ApiError(200, 'Răspuns fără stare', raw)
  return raw as unknown as Sale
}

/** Fields the server adds to a sale that the shared Sale type does not list. */
export function saleExtras(sale: Sale): {
  creditText: string | null
  revokedBy: string | null
  songTitle: string | null
  artist: string | null
  categoryLabel: string | null
} {
  const o = sale as unknown as Obj
  return {
    creditText: str(o.credit_text),
    revokedBy: str(o.revoked_by),
    songTitle: str(o.song_title),
    artist: str(o.artist),
    categoryLabel: str(o.category_label),
  }
}

export type DecidedBy = 'rules' | 'label' | 'artist'

/** Who decided the request and how, read defensively (the engine fills `by` and `by_label` since 12 Dec). */
export interface DecisionView {
  by: DecidedBy | null
  /** Romanian, lower case ("casa de discuri", "artistul", "regulile artistului"); null when the record has none. */
  byLabel: string | null
  rule: string | null
  /** A person decided in a console (the label or the artist), not the rules. */
  byPerson: boolean
  /** The brand is blocked for this song: by the rules, or with this decision. */
  brandBlocked: boolean
  /** The engine's one line for the customer about the brand; null when it sends none. */
  customerLine: string | null
}

export function readDecision(sale: Sale): DecisionView {
  const d: Obj = isObj(sale.decision) ? (sale.decision as Obj) : {}
  const rawBy = str(d.by)
  const by: DecidedBy | null = rawBy === 'rules' || rawBy === 'label' || rawBy === 'artist' ? rawBy : null
  const rule = str(d.rule)
  const events = Array.isArray(sale.events) ? sale.events : []
  const personEvent = events.some((e) => isObj(e) && (e.kind === 'waiting' || e.kind === 'approved'))
  return {
    by,
    byLabel: str(d.by_label)?.trim() ?? null,
    rule,
    byPerson: by === 'label' || by === 'artist' || (by === null && personEvent),
    brandBlocked: rule === 'brand_blocked' || events.some((e) => isObj(e) && e.kind === 'brand_blocked'),
    customerLine: str(d.customer_line)?.trim() ?? null,
  }
}

// ---- "Ca să nu fie oprit sunetul": steps prepared for the label and its distributor (sale.clearance) ----

export interface ClearanceItem {
  key: string
  platformLabel: string | null
  account: string | null
  title: string | null
  status: string | null
  statusLabel: string | null
  /** Only a done step gets the positive mark; anything else stays neutral. */
  done: boolean
  what: string | null
  caution: string | null
}

export interface ClearanceView {
  items: ClearanceItem[]
  note: string | null
}

/** The phone's own words for a step's status; the console keeps the server's. Unknown codes keep the server's label. */
const PHONE_STATUS: Record<string, string> = {
  missing_account: 'Nu ai adăugat contul',
  prepared: 'Se ocupă casa de discuri',
  done: 'Făcut de casa de discuri',
}

/** "Lista albă …" (the console's title) said to the customer: the sound allowed on their account. */
function phoneTitle(title: string | null, platformLabel: string | null): string | null {
  const folded = (title ?? '').normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase()
  if (folded.startsWith('lista alba') && platformLabel) return `Sunet permis pe contul tău de ${platformLabel}`
  return title
}

/** The sale's clearance as the phone says it, read defensively; null when it carries none or no item can be shown. */
export function readClearance(sale: Sale): ClearanceView | null {
  const c = (sale as unknown as Obj).clearance
  if (!isObj(c)) return null
  const raw = Array.isArray(c.items) ? c.items : []
  const items = raw
    .map((it, i): ClearanceItem | null => {
      if (!isObj(it)) return null
      const platformLabel = str(it.platform_label)?.trim() ?? null
      const title = str(it.title)?.trim() ?? null
      const statusLabel = str(it.status_label)?.trim() ?? null
      if (!platformLabel && !title) return null
      const status = str(it.status)
      return {
        key: str(it.id) ?? str(it.platform) ?? `item-${i}`,
        platformLabel,
        account: str(it.account)?.trim() ?? null,
        title: phoneTitle(title, platformLabel),
        status,
        statusLabel: (status ? PHONE_STATUS[status] : undefined) ?? statusLabel,
        done: status === 'done' || it.done === true,
        what: str(it.what)?.trim() ?? null,
        caution: str(it.caution)?.trim() ?? null,
      }
    })
    .filter((x): x is ClearanceItem => x !== null)
  if (!items.length) return null
  // The phone's own note: nothing done yet, some steps done, or every step done (then nothing more to say).
  const done = items.filter((i) => i.done).length
  const note =
    done === 0
      ? 'Casa de discuri face acești pași după licență. Încă nu s-a făcut nimic pe platforme.'
      : done < items.length
        ? 'Pașii rămași îi face casa de discuri.'
        : null
  return { items, note }
}

/** What changes when a label marks a step: each item's status, in order. */
export function clearanceSignature(sale: Sale): string {
  const v = readClearance(sale)
  return v ? v.items.map((i) => `${i.key}:${i.status ?? ''}:${i.statusLabel ?? ''}`).join('|') : ''
}

/** A refusal reason said once: "artistul nu acceptă pariuri" and "Refuzat: artistul nu acceptă pariuri" both
 *  read "Refuzat: artistul nu acceptă pariuri". */
export function refusalLine(reason: string | null | undefined): string {
  const r = (reason ?? '').trim().replace(/[.\s]+$/, '')
  if (!r) return 'Refuzat de regula artistului'
  return /^refuzat/i.test(r) ? r : `Refuzat: ${r}`
}

/** "casa de discuri" -> "Casa de discuri" */
export function capitalise(s: string): string {
  return s ? s.charAt(0).toLocaleUpperCase('ro-RO') + s.slice(1) : s
}

// ---- The song's tier, when the flow did not pass it ----

/** The tier from GET /api/catalogue ('hit', 'new_release', 'catalogue'), or null. Off in mock mode. */
export async function fetchSongTier(songId: string, signal?: AbortSignal): Promise<string | null> {
  if (isMock()) return null
  const raw = await call('GET', '/api/catalogue', undefined, signal)
  const songs = Array.isArray(raw) ? raw : isObj(raw) && Array.isArray(raw.songs) ? raw.songs : []
  const song = songs.find((s): s is Obj => isObj(s) && s.song_id === songId)
  return song ? str(song.tier) : null
}

// ---- Words ----

const factor = new Intl.NumberFormat('ro-RO', { maximumFractionDigits: 2 })

/** 1.6 -> "× 1,6" */
export function times(m: number): string {
  return `× ${factor.format(m)}`
}

/** Whole seconds as a short Romanian duration: "52 s", "5 min 40 s", "2 h 5 min". */
export function duration(seconds: number): string {
  const t = Math.max(0, Math.round(seconds))
  if (t < 120) return `${t} s`
  const m = Math.floor(t / 60)
  const s = t % 60
  if (m < 120) return s ? `${m} min ${s} s` : `${m} min`
  const h = Math.floor(m / 60)
  const mm = m % 60
  return mm ? `${h} h ${mm} min` : `${h} h`
}
