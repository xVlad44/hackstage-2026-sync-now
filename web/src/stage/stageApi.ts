// Small readers for the stage page and the team launcher. Every field is read defensively: the engine halves are
// written in parallel and older answers can miss a field. Callers check isMock() first; nothing here calls the
// server in mock mode.

import { isMock } from '../api'

type Obj = Record<string, unknown>
const isObj = (v: unknown): v is Obj => typeof v === 'object' && v !== null && !Array.isArray(v)
const str = (v: unknown): string | null => (typeof v === 'string' && v.trim() ? v : null)
const num = (v: unknown): number | null => (typeof v === 'number' && Number.isFinite(v) ? v : null)

/** The one sentence for a run whose songs come from a saved rehearsal pick (stage strip and launcher alike). */
export const SAVED_RUN = 'Piese alese de Claude dinainte, montaj făcut acum'

export class StageHttpError extends Error {
  readonly status: number
  constructor(status: number, message: string) {
    super(message)
    this.name = 'StageHttpError'
    this.status = status
  }
}

/** The server's own Romanian sentence from an error body ({"detail": {"message": "..."}}), when it sent one. */
async function errorMessage(res: Response): Promise<string | null> {
  try {
    const body: unknown = await res.json()
    if (isObj(body) && isObj(body.detail)) return str(body.detail.message)
  } catch {
    // not JSON: the status line will do
  }
  return null
}

async function getJson(path: string, signal?: AbortSignal): Promise<unknown> {
  let res: Response
  try {
    res = await fetch(path, { signal, headers: { Accept: 'application/json' } })
  } catch (e) {
    if (e instanceof DOMException && e.name === 'AbortError') throw e
    throw new StageHttpError(0, 'Serverul nu răspunde.')
  }
  if (!res.ok) throw new StageHttpError(res.status, (await errorMessage(res)) ?? `Serverul a răspuns ${res.status}.`)
  try {
    return await res.json()
  } catch {
    throw new StageHttpError(res.status, 'Răspunsul serverului nu se poate citi.')
  }
}

// ---- GET /api/insights/today?since= ----

export interface Today {
  requests: number | null
  waiting: number | null
  refusedByRules: number | null
  medianSecondsToDraft: number | null
  measuredDrafts: number | null
  /** The start of the window the server really counted, ISO with offset. */
  since: string | null
}

export function readToday(raw: unknown): Today {
  const o: Obj = isObj(raw) ? raw : {}
  return {
    requests: num(o.requests),
    waiting: num(o.waiting),
    refusedByRules: num(o.refused_by_rules),
    medianSecondsToDraft: num(o.median_seconds_to_draft),
    measuredDrafts: num(o.measured_drafts),
    since: str(o.since),
  }
}

/** Throws StageHttpError; a 404 means the insights router is not loaded yet. `since` as the address gave it. */
export async function fetchToday(signal?: AbortSignal, since?: string | null): Promise<Today> {
  // the pre-loaded rows count too (include_seed=1), as in the label console's fetchToday
  const q = since ? `&since=${encodeURIComponent(since)}` : ''
  return readToday(await getJson(`/api/insights/today?include_seed=1${q}`, signal))
}

// ---- GET /api/sales?limit=1 (the newest sale, for a visitor who films on their own phone) ----

export interface NewestSale {
  saleId: string
  secondsToDraft: number | null
  status: string | null
  seed: boolean
}

function listOf(raw: unknown): unknown[] {
  return Array.isArray(raw) ? raw : isObj(raw) && Array.isArray(raw.sales) ? raw.sales : []
}

export async function fetchNewestSale(signal?: AbortSignal): Promise<NewestSale | null> {
  const first: unknown = listOf(await getJson('/api/sales?limit=1', signal))[0]
  if (!isObj(first)) return null
  const id = str(first.sale_id)
  if (!id) return null
  const secs = num(first.seconds_to_draft)
  return {
    saleId: id,
    secondsToDraft: secs !== null && secs >= 0 ? secs : null,
    status: str(first.status),
    seed: first.seed === true,
  }
}

// ---- GET /api/sales/{sale_id} (the request the phone made in this run) ----

export interface SaleState {
  saleId: string
  status: string | null
  secondsToDraft: number | null
}

export async function fetchSale(saleId: string, signal?: AbortSignal): Promise<SaleState | null> {
  const raw = await getJson(`/api/sales/${encodeURIComponent(saleId)}`, signal)
  if (!isObj(raw)) return null
  const secs = num(raw.seconds_to_draft)
  return {
    saleId: str(raw.sale_id) ?? saleId,
    status: str(raw.status),
    secondsToDraft: secs !== null && secs >= 0 ? secs : null,
  }
}

// ---- GET /api/sales?status=pending_approval (the console's queue, for the launcher) ----

export async function fetchPendingCount(signal?: AbortSignal): Promise<number> {
  const list = listOf(await getJson('/api/sales?status=pending_approval', signal))
  return list.filter((s) => isObj(s) && (s.status === undefined || s.status === 'pending_approval')).length
}

// ---- GET /api/scenes, the top-level lines fetchScenes() leaves out (team page only) ----

export interface ScenesMeta {
  note: string | null
  problems: string[]
  pinsOn: boolean | null
  fromFile: boolean
}

export async function fetchScenesMeta(signal?: AbortSignal): Promise<ScenesMeta> {
  const raw = await getJson('/api/scenes', signal)
  const o: Obj = isObj(raw) ? raw : {}
  return {
    note: str(o.note),
    problems: Array.isArray(o.problems) ? o.problems.filter((p): p is string => typeof p === 'string' && !!p.trim()) : [],
    pinsOn: typeof o.pins_on === 'boolean' ? o.pins_on : null,
    fromFile: o.source === 'file',
  }
}

// ---- the address ----

/** One parameter of this page's address, trimmed; null when missing or empty. */
export function readParam(name: string): string | null {
  try {
    const v = new URLSearchParams(window.location.search).get(name)
    return v && v.trim() ? v.trim() : null
  } catch {
    return null
  }
}

/** Takes one parameter out of the address without a reload, so a reload does not repeat what it did. */
export function dropParam(name: string): void {
  try {
    const u = new URL(window.location.href)
    if (!u.searchParams.has(name)) return
    u.searchParams.delete(name)
    window.history.replaceState(window.history.state, '', `${u.pathname}${u.search}${u.hash}`)
  } catch {
    // the address stays as it is
  }
}

// ---- links ----

/** Keeps ?mock=1 on the frames and links when this page itself was opened with it. */
export function withMock(path: string): string {
  if (!isMock()) return path
  if (readParam('mock') !== '1') return path
  return path + (path.includes('?') ? '&' : '?') + 'mock=1'
}

function query(pairs: Array<[string, string | null | undefined]>): string {
  const q = pairs
    .filter((p): p is [string, string] => typeof p[1] === 'string' && p[1] !== '')
    .map(([k, v]) => `${k}=${encodeURIComponent(v)}`)
    .join('&')
  return q ? `?${q}` : ''
}

export function sceneFlowUrl(sceneId: string, stamp?: number): string {
  return withMock(`/${query([['scene', sceneId], ['t', stamp !== undefined ? String(stamp) : null]])}`)
}

/** The phone flow with no scene, opened as one demo account (or the server's default). */
export function phoneUrl(accountId?: string | null): string {
  return withMock(`/${query([['account', accountId]])}`)
}

export function stageUrl(opts: { scene?: string | null; account?: string | null; since?: string | null }): string {
  return withMock(`/stage${query([['scene', opts.scene], ['account', opts.account], ['since', opts.since]])}`)
}

/** Both launcher links that open the projector page reuse this one tab. */
export const STAGE_TAB = 'sync-now-stage'
export const PHONE_TAB = 'sync-now-phone'

// ---- words and numbers ----

/** Romanian count with its noun: 1 cerere, 2 cereri, 20 de cereri. */
export function countOf(n: number, one: string, many: string): string {
  const whole = Math.round(n)
  if (whole === 1) return `1 ${one}`
  const rest = Math.abs(whole) % 100
  const de = whole !== 0 && (rest === 0 || rest >= 20)
  return `${whole} ${de ? 'de ' : ''}${many}`
}

/** The noun alone, for a big number with its unit set smaller next to it. */
export function unitOf(n: number, one: string, many: string): string {
  return countOf(n, one, many).replace(/^-?\d+\s/, '')
}

const nf1 = new Intl.NumberFormat('ro-RO', { minimumFractionDigits: 1, maximumFractionDigits: 1 })

/** 47,3 s, 47 s, 1 min 07 s. Past a minute the tenths go: they only add noise on the projector. */
export function formatDuration(seconds: number, decimals: 0 | 1): string {
  const s = Math.max(0, seconds)
  const shown = decimals === 1 ? Math.floor(s * 10) / 10 : Math.round(s)
  if (shown < 60) return `${decimals === 1 ? nf1.format(shown) : String(shown)} s`
  const total = Math.floor(shown)
  const m = Math.floor(total / 60)
  const r = total % 60
  return `${m} min ${String(r).padStart(2, '0')} s`
}

const pad = (n: number) => String(n).padStart(2, '0')

/** 10:30, the laptop's local time. */
export function clockOf(d: Date): string {
  return `${pad(d.getHours())}:${pad(d.getMinutes())}`
}

/** 2026-12-13, the laptop's local date. */
export function dateOf(d: Date): string {
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`
}

function windowWords(y: number, mo: number, d: number, time: string | null, now: Date): string {
  const today = y === now.getFullYear() && mo === now.getMonth() + 1 && d === now.getDate()
  const midnight = time === null || time === '00:00'
  if (today) return midnight ? 'de azi-noapte' : `de la ${time}`
  return midnight ? `din ${pad(d)}.${pad(mo)}` : `de la ${pad(d)}.${pad(mo)}, ${time}`
}

/**
 * What the counters cover: "de la 10:30", "de azi-noapte". The server's own start wins (it is the window it really
 * counted); before its first answer, the address's `since`.
 */
export function sinceWords(serverSince: string | null, addressSince: string | null, now: Date = new Date()): string {
  const t = serverSince ? Date.parse(serverSince) : NaN
  if (Number.isFinite(t)) {
    const d = new Date(t)
    return windowWords(d.getFullYear(), d.getMonth() + 1, d.getDate(), clockOf(d), now)
  }
  if (!addressSince) return 'de azi-noapte'
  const m = /^(\d{4})-(\d{2})-(\d{2})(?:[T ](\d{2}):(\d{2}))?/.exec(addressSince)
  if (!m) return `de la ${addressSince}`
  return windowWords(Number(m[1]), Number(m[2]), Number(m[3]), m[4] && m[5] ? `${m[4]}:${m[5]}` : null, now)
}
