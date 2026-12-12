// The commerce answers the two last screens need in full: the whole quote (its steps, the launch offer's credit,
// the hand-off) and one sale (for the waiting screen). api.ts keeps only the total of a quote, so these calls read
// the raw answer here. Every field can be missing on the wire, so every reader fills a safe default.
// Mock mode never reaches the server from here: the quote falls back to api.quote (total only) and the rest stays off.

import { ApiError, api, isMock, type QuoteRequest, type Sale } from '../../api'

type Obj = Record<string, unknown>
const isObj = (v: unknown): v is Obj => typeof v === 'object' && v !== null && !Array.isArray(v)
const str = (v: unknown): string | null => (typeof v === 'string' && v.trim() ? v : null)
const num = (v: unknown): number | null => (typeof v === 'number' && Number.isFinite(v) ? v : null)

export function isAbort(e: unknown): boolean {
  return e instanceof DOMException && e.name === 'AbortError'
}

function messageOf(body: unknown, fallback: string): string {
  if (isObj(body)) {
    if (typeof body.detail === 'string') return body.detail
    if (isObj(body.detail) && typeof body.detail.message === 'string') return body.detail.message
    if (Array.isArray(body.detail)) return 'Cererea nu are forma așteptată de server.'
    if (typeof body.message === 'string') return body.message
  }
  return fallback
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
  if (!res.ok) throw new ApiError(res.status, messageOf(parsed, `Eroare ${res.status}`), parsed)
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
export function saleExtras(sale: Sale): { creditText: string | null; revokedBy: string | null } {
  const o = sale as unknown as Obj
  return { creditText: str(o.credit_text), revokedBy: str(o.revoked_by) }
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
