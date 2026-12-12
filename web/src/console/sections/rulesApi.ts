// The artists' controls (docs/artist-controls-api.md): small fetch helpers, defensive readers for every engine
// answer, and one shared feed of GET /api/rules that the rules and brands sections both read. The feed polls every
// 5 s while at least one section is on screen. A save patches the feed in place; a poll that overlapped a save is
// dropped, so it cannot bring an old value back.

import { useSyncExternalStore } from 'react'

export type Mode = 'auto' | 'approval' | 'refused'
export const MODES: Mode[] = ['auto', 'approval', 'refused']
export const MODE_LABEL: Record<Mode, string> = { auto: 'Automat', approval: 'Doar cu acord', refused: 'Niciodată' }

export type BrandStatus = 'approved' | 'blocked'
export const BRAND_LABEL: Record<BrandStatus, string> = { approved: 'Validat', blocked: 'Blocat' }
export const SCOPE_ALL = 'all'

export const POLL_MS = 5000
// pricing.ARTIST_PRICE_MIN / MAX in the engine; the server checks again.
export const PRICE_MIN = 20
export const PRICE_MAX = 20000

export interface Category {
  id: string
  label: string
}

export interface SongPrice {
  base: number | null
  currency: string
  source: 'artist' | 'grid'
}

export interface SongRules {
  song_id: string
  title: string
  artist: string
  rights: string | null
  categories: Record<string, Mode>
  price: SongPrice
}

export interface BrandEntry {
  brand: string
  status: BrandStatus
  scope: string
  updated_at: string | null
}

export interface RulesData {
  example: boolean
  categories: Category[]
  modeLabels: Record<Mode, string>
  songs: SongRules[]
  brands: BrandEntry[]
}

// ---------- readers ----------

function obj(v: unknown): Record<string, unknown> | null {
  return v && typeof v === 'object' && !Array.isArray(v) ? (v as Record<string, unknown>) : null
}

function text(v: unknown): string | null {
  return typeof v === 'string' ? v : null
}

function isMode(v: unknown): v is Mode {
  return v === 'auto' || v === 'approval' || v === 'refused'
}

/** Casefold, strip accents, collapse spaces: the engine matches brands and artists the same way. */
export function textKey(s: string): string {
  return s
    .normalize('NFKD')
    .replace(/[̀-ͯ]/g, '')
    .toLowerCase()
    .split(/\s+/)
    .filter(Boolean)
    .join(' ')
}

export function normaliseSong(raw: unknown): SongRules | null {
  const o = obj(raw)
  if (!o) return null
  const id = (text(o.song_id) ?? '').trim()
  if (!id) return null
  const categories: Record<string, Mode> = {}
  const c = obj(o.categories)
  if (c) {
    for (const [k, v] of Object.entries(c)) if (isMode(v)) categories[k] = v
  }
  const p = obj(o.price)
  const base = p && typeof p.base === 'number' && Number.isFinite(p.base) ? p.base : null
  return {
    song_id: id,
    title: (text(o.title) ?? '').trim() || id,
    artist: (text(o.artist) ?? '').trim(),
    rights: text(o.rights),
    categories,
    price: {
      base,
      currency: (p && text(p.currency)) || 'EUR',
      source: p && p.source === 'artist' ? 'artist' : 'grid',
    },
  }
}

function brandList(raw: unknown): unknown[] | null {
  if (Array.isArray(raw)) return raw
  const o = obj(raw)
  return o && Array.isArray(o.brands) ? o.brands : null
}

export function normaliseBrands(list: unknown[]): BrandEntry[] {
  const out: BrandEntry[] = []
  for (const item of list) {
    const o = obj(item)
    if (!o) continue
    const brand = (text(o.brand) ?? '').trim()
    const status = o.status
    if (!brand || (status !== 'approved' && status !== 'blocked')) continue
    out.push({
      brand,
      status,
      scope: (text(o.scope) ?? '').trim() || SCOPE_ALL,
      updated_at: text(o.updated_at),
    })
  }
  return out
}

export function normaliseRules(raw: unknown): RulesData {
  const o = obj(raw) ?? {}
  const categories: Category[] = []
  if (Array.isArray(o.categories)) {
    for (const item of o.categories) {
      if (typeof item === 'string' && item) {
        categories.push({ id: item, label: item })
        continue
      }
      const c = obj(item)
      const id = c ? (text(c.id) ?? '').trim() : ''
      if (c && id) categories.push({ id, label: (text(c.label) ?? '').trim() || id })
    }
  }
  const modeLabels: Record<Mode, string> = { ...MODE_LABEL }
  if (Array.isArray(o.modes)) {
    for (const item of o.modes) {
      const m = obj(item)
      const label = m ? (text(m.label) ?? '').trim() : ''
      if (m && isMode(m.id) && label) modeLabels[m.id] = label
    }
  }
  const songs = (Array.isArray(o.songs) ? o.songs : [])
    .map(normaliseSong)
    .filter((s): s is SongRules => s !== null)
  // No industry list from the engine: fall back to the industries the songs carry.
  if (!categories.length && songs[0]) {
    for (const id of Object.keys(songs[0].categories)) categories.push({ id, label: id })
  }
  return {
    example: o.example !== false,
    categories,
    modeLabels,
    songs,
    brands: normaliseBrands(brandList(o.brands) ?? []),
  }
}

// ---------- transport ----------

export class RulesError extends Error {
  readonly status: number
  constructor(status: number, message: string) {
    super(message)
    this.name = 'RulesError'
    this.status = status
  }
}

function messageOf(body: unknown, status: number): string {
  const o = obj(body)
  if (o) {
    const d = obj(o.detail)
    if (d && typeof d.message === 'string' && d.message.trim()) return d.message.trim()
    // FastAPI's own "Not Found" or "Method Not Allowed" are English and say nothing to the label.
    if (typeof o.detail === 'string' && o.detail.trim() && status !== 404 && status !== 405) return o.detail.trim()
    if (Array.isArray(o.detail)) return 'Serverul nu a înțeles cererea.'
    if (typeof o.message === 'string' && o.message.trim()) return o.message.trim()
  }
  if (status === 404 || status === 405) return 'Serverul nu are încă regulile artiștilor.'
  return `Serverul a răspuns cu eroarea ${status}.`
}

async function call(method: string, path: string, body?: unknown, signal?: AbortSignal): Promise<unknown> {
  const headers: Record<string, string> = { Accept: 'application/json' }
  const init: RequestInit = { method, signal, headers }
  if (body !== undefined) {
    headers['Content-Type'] = 'application/json'
    init.body = JSON.stringify(body)
  }
  let res: Response
  try {
    res = await fetch(path, init)
  } catch (e) {
    if (e instanceof DOMException && e.name === 'AbortError') throw e
    throw new RulesError(0, 'Serverul nu răspunde.')
  }
  const raw = await res.text()
  let parsed: unknown = raw
  try {
    parsed = raw ? JSON.parse(raw) : null
  } catch {
    // not JSON; keep the text
  }
  if (!res.ok) throw new RulesError(res.status, messageOf(parsed, res.status))
  return parsed
}

export function errorText(e: unknown): string {
  if (e instanceof RulesError) return e.message
  return 'Serverul nu răspunde.'
}

// ---------- the shared feed ----------

export interface RulesFeed {
  data: RulesData | null
  /** The last poll failed; `data` (when there is some) is from before. */
  error: string | null
  retrying: boolean
}

let feed: RulesFeed = { data: null, error: null, retrying: false }
let lastJson = ''
const listeners = new Set<() => void>()
let timer: ReturnType<typeof setTimeout> | undefined
let inflight: AbortController | null = null
let generation = 0
let writes = 0

function emit(next: Partial<RulesFeed>): void {
  feed = { ...feed, ...next }
  listeners.forEach((l) => l())
}

async function poll(): Promise<void> {
  clearTimeout(timer)
  timer = undefined
  inflight?.abort()
  const mine = ++generation
  const ctl = new AbortController()
  inflight = ctl
  const writesAtStart = writes
  try {
    const data = normaliseRules(await call('GET', '/api/rules', undefined, ctl.signal))
    if (mine !== generation) return
    if (writesAtStart !== writes) {
      // A save ran while this was on the way: its answer already patched the feed.
      if (feed.retrying) emit({ retrying: false })
      return
    }
    const json = JSON.stringify(data)
    const changed = json !== lastJson || !feed.data
    if (changed) lastJson = json
    if (changed || feed.error || feed.retrying) emit({ data: changed ? data : feed.data, error: null, retrying: false })
  } catch (e) {
    if (mine !== generation || ctl.signal.aborted) return
    emit({ error: errorText(e), retrying: false })
  } finally {
    if (mine === generation) {
      inflight = null
      if (listeners.size) timer = setTimeout(() => void poll(), POLL_MS)
    }
  }
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener)
  if (listeners.size === 1) void poll()
  return () => {
    listeners.delete(listener)
    if (!listeners.size) {
      clearTimeout(timer)
      timer = undefined
      inflight?.abort()
      inflight = null
      generation++
    }
  }
}

function subscribeNone(): () => void {
  return () => {}
}

function getFeed(): RulesFeed {
  return feed
}

/** The shared feed. `enabled` false (mock mode) never calls the server. */
export function useRulesFeed(enabled: boolean): RulesFeed {
  return useSyncExternalStore(enabled ? subscribe : subscribeNone, getFeed, getFeed)
}

/** The latest rules, for code that runs after an await. */
export function currentRules(): RulesData | null {
  return feed.data
}

export function retryRules(): void {
  emit({ retrying: true })
  void poll()
}

export function refreshRules(): void {
  void poll()
}

function patch(fn: (d: RulesData) => RulesData): void {
  if (!feed.data) return
  const data = fn(feed.data)
  lastJson = JSON.stringify(data)
  emit({ data })
}

async function write<T>(run: () => Promise<T>): Promise<T> {
  writes++
  try {
    return await run()
  } finally {
    writes++
  }
}

// ---------- saves ----------

/** The console's shell reads the catalogue again when a rule or a price changed (it listens for this on window). */
function catalogueChanged(): void {
  try {
    window.dispatchEvent(new Event('sn:catalogue-changed'))
  } catch {
    // No window (a test): nothing listens.
  }
}

/** PUT /api/rules/{song_id}: modes for some industries, the artist's price (null: back to the grid), or both. */
export function saveSongRules(
  songId: string,
  body: { categories?: Record<string, Mode>; price_base?: number | null },
): Promise<SongRules> {
  return write(async () => {
    const song = normaliseSong(await call('PUT', `/api/rules/${encodeURIComponent(songId)}`, body))
    if (!song) throw new RulesError(200, 'Serverul a răspuns fără piesă.')
    patch((d) => ({ ...d, songs: d.songs.map((s) => (s.song_id === song.song_id ? song : s)) }))
    catalogueChanged()
    return song
  })
}

/** PUT /api/rules: the same modes for every song, or for every song whose artist contains `artist`. Returns the
 * number of songs the engine changed, or null when it did not say. */
export async function saveAllRules(categories: Record<string, Mode>, artist: string | null): Promise<number | null> {
  const changed = await write(async () => {
    const raw = await call('PUT', '/api/rules', artist ? { categories, artist } : { categories })
    const needle = textKey(artist ?? '')
    patch((d) => ({
      ...d,
      songs: d.songs.map((s) =>
        !needle || textKey(s.artist).includes(needle) ? { ...s, categories: { ...s.categories, ...categories } } : s,
      ),
    }))
    const n = obj(raw)?.changed
    return typeof n === 'number' && Number.isFinite(n) ? n : null
  })
  refreshRules()
  catalogueChanged()
  return changed
}

/** PUT /api/brands. status "none" removes the entry for that brand and scope. */
export async function saveBrand(body: { brand: string; status: BrandStatus | 'none'; scope: string }): Promise<void> {
  let complete = false
  await write(async () => {
    const list = brandList(await call('PUT', '/api/brands', body))
    if (list) {
      const brands = normaliseBrands(list)
      patch((d) => ({ ...d, brands }))
      complete = true
    }
  })
  // An answer without the list: read it again rather than guess.
  if (!complete) refreshRules()
}
