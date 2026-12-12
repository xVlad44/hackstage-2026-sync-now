// Small readers for the stage page and the team launcher. Every field is read defensively: the engine halves are
// written in parallel and older answers can miss a field. Callers check isMock() first; nothing here calls the
// server in mock mode.

import { isMock } from '../api'

type Obj = Record<string, unknown>
const isObj = (v: unknown): v is Obj => typeof v === 'object' && v !== null && !Array.isArray(v)
const str = (v: unknown): string | null => (typeof v === 'string' && v.trim() ? v : null)
const num = (v: unknown): number | null => (typeof v === 'number' && Number.isFinite(v) ? v : null)

export class StageHttpError extends Error {
  readonly status: number
  constructor(status: number, message: string) {
    super(message)
    this.name = 'StageHttpError'
    this.status = status
  }
}

async function getJson(path: string, signal?: AbortSignal): Promise<unknown> {
  let res: Response
  try {
    res = await fetch(path, { signal, headers: { Accept: 'application/json' } })
  } catch (e) {
    if (e instanceof DOMException && e.name === 'AbortError') throw e
    throw new StageHttpError(0, 'Serverul nu răspunde.')
  }
  if (!res.ok) throw new StageHttpError(res.status, `Serverul a răspuns ${res.status}.`)
  try {
    return await res.json()
  } catch {
    throw new StageHttpError(res.status, 'Răspunsul serverului nu se poate citi.')
  }
}

// ---- GET /api/insights/today ----

export interface Today {
  requests: number | null
  waiting: number | null
  refusedByRules: number | null
  medianSecondsToDraft: number | null
  measuredDrafts: number | null
}

export function readToday(raw: unknown): Today {
  const o: Obj = isObj(raw) ? raw : {}
  return {
    requests: num(o.requests),
    waiting: num(o.waiting),
    refusedByRules: num(o.refused_by_rules),
    medianSecondsToDraft: num(o.median_seconds_to_draft),
    measuredDrafts: num(o.measured_drafts),
  }
}

/** Throws StageHttpError; a 404 means the insights router is not loaded yet. */
export async function fetchToday(signal?: AbortSignal): Promise<Today> {
  return readToday(await getJson('/api/insights/today', signal))
}

// ---- GET /api/sales?limit=1 (the newest sale, for a visitor who films on their own phone) ----

export interface NewestSale {
  saleId: string
  secondsToDraft: number | null
  status: string | null
  seed: boolean
}

export async function fetchNewestSale(signal?: AbortSignal): Promise<NewestSale | null> {
  const raw = await getJson('/api/sales?limit=1', signal)
  const list = Array.isArray(raw) ? raw : isObj(raw) && Array.isArray(raw.sales) ? raw.sales : []
  const first: unknown = list[0]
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

// ---- links ----

/** Keeps ?mock=1 on the frames and links when this page itself was opened with it. */
export function withMock(path: string): string {
  if (!isMock()) return path
  let pageHasFlag = false
  try {
    pageHasFlag = new URLSearchParams(window.location.search).get('mock') === '1'
  } catch {
    pageHasFlag = false
  }
  if (!pageHasFlag) return path
  return path + (path.includes('?') ? '&' : '?') + 'mock=1'
}

export function sceneFlowUrl(sceneId: string, stamp?: number): string {
  const q = `scene=${encodeURIComponent(sceneId)}` + (stamp !== undefined ? `&t=${stamp}` : '')
  return withMock(`/?${q}`)
}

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
