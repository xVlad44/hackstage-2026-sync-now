// The artists' controls (docs/artist-controls-api.md): small fetch helpers, defensive readers for every engine
// answer, and one shared feed of GET /api/rules. The feed polls every 5 s while a section is on screen. A save
// patches the feed in place; a poll that overlapped a save is dropped, so it cannot bring an old value back.
// Also: the category groups from GET /api/options (null on an older server: the grid keeps its flat layout), and
// a built-in example backend for ?mock=1 (seven groups, 34 categories; ?mock=1&mockfail=1 makes every save fail).

import { useEffect, useState, useSyncExternalStore } from 'react'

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
  if (mockState) return mockCall(mockState, method, path, body)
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

// ---------- category groups (GET /api/options) ----------

export interface CategoryGroup {
  id: string
  label: string
  sensitive: boolean
  description: string | null
  /** The group's categories, in display order. */
  categoryIds: string[]
}

export interface CategoryGroups {
  /** In display order. A category in none of them ("Altele") is shown on its own, last. */
  groups: CategoryGroup[]
  /** Every category the engine offers, in its order (labels for categories the rules list names by id only). */
  categories: Category[]
}

/** `category_groups` of GET /api/options, or null when the server does not send them (an older server). */
export function readCategoryGroups(raw: unknown): CategoryGroups | null {
  const o = obj(raw)
  if (!o || !Array.isArray(o.category_groups)) return null
  const groups: CategoryGroup[] = []
  for (const item of o.category_groups) {
    const g = obj(item)
    const id = g ? (text(g.id) ?? '').trim() : ''
    if (!g || !id) continue
    const ids: string[] = []
    if (Array.isArray(g.categories)) {
      for (const c of g.categories) {
        const cid = (typeof c === 'string' ? c : text(obj(c)?.id) ?? '').trim()
        if (cid && !ids.includes(cid)) ids.push(cid)
      }
    }
    groups.push({
      id,
      label: (text(g.label) ?? '').trim() || id,
      sensitive: g.sensitive === true,
      description: (text(g.description) ?? '').trim() || null,
      categoryIds: ids,
    })
  }
  if (!groups.length) return null
  const categories: Category[] = []
  if (Array.isArray(o.categories)) {
    for (const item of o.categories) {
      const c = obj(item)
      const id = c ? (text(c.id) ?? '').trim() : ''
      if (!c || !id) continue
      categories.push({ id, label: (text(c.label) ?? '').trim() || id })
      // A category that names its group but is missing from the group's own list still belongs to it.
      const gid = (text(c.group) ?? '').trim()
      const g = gid ? groups.find((x) => x.id === gid) : undefined
      if (g && !g.categoryIds.includes(id)) g.categoryIds.push(id)
    }
  }
  return { groups, categories }
}

let groupsLoad: Promise<CategoryGroups | null> | null = null

/** Read once per page; a failure is not remembered, so the next section that mounts asks again. */
export function loadCategoryGroups(): Promise<CategoryGroups | null> {
  if (mockState) return Promise.resolve(MOCK_GROUPS)
  if (!groupsLoad) {
    groupsLoad = call('GET', '/api/options')
      .then(readCategoryGroups)
      .catch(() => {
        groupsLoad = null
        return null
      })
  }
  return groupsLoad
}

/** undefined while it is being read; null when the server has no groups (keep the flat layout). */
export function useCategoryGroups(mock: boolean): CategoryGroups | null | undefined {
  const [groups, setGroups] = useState<CategoryGroups | null | undefined>(mock ? MOCK_GROUPS : undefined)
  useEffect(() => {
    if (mock) return
    let alive = true
    void loadCategoryGroups().then((g) => {
      if (alive) setGroups(g)
    })
    return () => {
      alive = false
    }
  }, [mock])
  return groups
}

// ---------- the example backend (?mock=1) ----------
// Fictional songs and artists only. Seven groups and 34 categories, as the engine's GET /api/options.

const MOCK_GROUP_DEFS: [string, string, boolean, [string, string][]][] = [
  ['food_drinks', 'Mâncare și băuturi', false, [
    ['coffee', 'Cafea'], ['food', 'Mâncare și restaurante'], ['snacks', 'Dulciuri și snacks'],
    ['soft_drinks', 'Băuturi răcoritoare'], ['energy_drinks', 'Băuturi energizante'],
  ]],
  ['style_sport', 'Modă, frumusețe și sport', false, [['fashion', 'Modă'], ['beauty', 'Cosmetice'], ['fitness', 'Sport și fitness']]],
  ['home_shopping', 'Casă și cumpărături', false, [
    ['retail', 'Magazine și supermarketuri'], ['home', 'Casă și decorațiuni'], ['kids', 'Produse pentru copii'],
    ['pets', 'Animale de companie'],
  ]],
  ['tech_services', 'Tehnologie și servicii', false, [
    ['tech', 'Tehnologie'], ['telecom', 'Telefonie și internet'], ['finance', 'Bănci și finanțe'],
    ['gaming', 'Jocuri video'], ['education', 'Educație și cursuri'], ['apps', 'Aplicații și servicii online'],
  ]],
  ['travel_auto_events', 'Călătorii, auto și evenimente', false, [
    ['travel', 'Turism'], ['automotive', 'Auto'], ['events', 'Evenimente și festivaluri'],
  ]],
  ['health_care', 'Sănătate', false, [
    ['health', 'Sănătate și farmacie'], ['wellness', 'Wellness și suplimente'], ['medical', 'Clinici și servicii medicale'],
  ]],
  ['sensitive', 'Categorii sensibile', true, [
    ['alcohol', 'Alcool'], ['tobacco', 'Tutun și vape'], ['betting', 'Pariuri și jocuri de noroc'], ['politics', 'Politică'],
    ['adult', 'Conținut pentru adulți'], ['weapons', 'Arme'], ['religion', 'Religie'],
    ['causes', 'Cauze sociale și ONG-uri'], ['crypto', 'Criptomonede și investiții'],
  ]],
]

export const MOCK_CATEGORIES: Category[] = [
  ...MOCK_GROUP_DEFS.flatMap(([, , , cats]) => cats.map(([id, label]) => ({ id, label }))),
  { id: 'other', label: 'Altele' },
]

export const MOCK_GROUPS: CategoryGroups = {
  groups: MOCK_GROUP_DEFS.map(([id, label, sensitive, cats]) => ({
    id,
    label,
    sensitive,
    description: sensitive ? 'Categoriile la care o casă de discuri se uită întâi.' : null,
    categoryIds: cats.map(([cid]) => cid),
  })),
  categories: MOCK_CATEGORIES,
}

const SENSITIVE_START: Record<string, Mode> = {
  alcohol: 'approval', tobacco: 'refused', betting: 'approval', politics: 'refused', adult: 'refused',
  weapons: 'refused', religion: 'approval', causes: 'auto', crypto: 'approval',
}

const MOCK_SONG_DEFS: [string, string, string, string][] = [
  ['demo-01', 'Demo 1', 'Ana Exemplu', 'clear'],
  ['demo-02', 'Demo 2', 'Trupa Demo x Ana Exemplu', 'clear'],
  ['demo-03', 'Demo 3', 'DJ Probă', 'to_check'],
  ['demo-04', 'Demo 4', 'Trupa Demo', 'excluded'],
  ['demo-05', 'Vară de probă', 'Ana Exemplu', 'clear'],
  ['demo-06', 'Ritm de test', 'DJ Probă feat. Corul Exemplu', 'clear'],
  ['demo-07', 'Seară fictivă', 'Trupa Demo', 'clear'],
  ['demo-08', 'Cântec de exemplu', 'Corul Exemplu', 'clear'],
  ['demo-09', 'Probă de sunet', 'Ana Exemplu x DJ Probă', 'clear'],
  ['demo-10', 'Refren inventat', 'Trupa Demo', 'clear'],
  ['demo-11', 'Melodie de test', 'Corul Exemplu', 'clear'],
  ['demo-12', 'Noapte de demo', 'DJ Probă', 'clear'],
  ['demo-13', 'Zori de exemplu', 'Ana Exemplu', 'clear'],
  ['demo-14', 'Ultima probă', 'Trupa Demo x Corul Exemplu', 'clear'],
]

interface MockSong {
  song_id: string
  title: string
  artist: string
  rights: string
  categories: Record<string, Mode>
  price: SongPrice
  grid: number
}

interface MockState {
  songs: MockSong[]
  fail: boolean
}

let mockState: MockState | null = null

function mockSongs(): MockSong[] {
  return MOCK_SONG_DEFS.map(([song_id, title, artist, rights], i) => {
    const categories: Record<string, Mode> = {}
    for (const c of MOCK_CATEGORIES) categories[c.id] = SENSITIVE_START[c.id] ?? 'auto'
    // Some songs differ, so closed groups show mixed and uniform cells.
    if (i % 3 === 1) categories.betting = 'refused'
    if (i % 4 === 2) categories.alcohol = 'auto'
    if (i % 5 === 3) categories.snacks = 'approval'
    if (i % 6 === 0) categories.finance = 'approval'
    if (i % 7 === 4) categories.events = 'refused'
    if (i % 4 === 0) categories.crypto = 'refused'
    const grid = 140 + i * 10
    const artistPrice = i % 5 === 1 ? 300 + i * 10 : null
    return {
      song_id, title, artist, rights, categories, grid,
      price: artistPrice !== null
        ? { base: artistPrice, currency: 'EUR', source: 'artist' }
        : { base: grid, currency: 'EUR', source: 'grid' },
    }
  })
}

/** Turns the example backend on for this page (idempotent). */
export function startMockRules(fail: boolean): void {
  if (!mockState) mockState = { songs: mockSongs(), fail }
}

const clone = <T,>(v: T): T => JSON.parse(JSON.stringify(v)) as T

async function mockCall(m: MockState, method: string, path: string, body: unknown): Promise<unknown> {
  await new Promise((r) => setTimeout(r, method === 'GET' ? 120 : 450))
  if (method === 'GET' && path === '/api/rules') {
    return clone({ example: true, categories: MOCK_CATEGORIES, songs: m.songs })
  }
  if (m.fail) throw new RulesError(503, 'Serverul nu a răspuns. (exemplu de eroare)')
  const b = obj(body) ?? {}
  const modes: Record<string, Mode> = {}
  const cats = obj(b.categories)
  if (cats) for (const [k, v] of Object.entries(cats)) if (isMode(v)) modes[k] = v
  if (method === 'PUT' && path.startsWith('/api/rules/')) {
    const id = decodeURIComponent(path.slice('/api/rules/'.length))
    const song = m.songs.find((x) => x.song_id === id)
    if (!song) throw new RulesError(404, `Piesa ${id} nu este în catalog.`)
    song.categories = { ...song.categories, ...modes }
    if ('price_base' in b) {
      song.price =
        typeof b.price_base === 'number'
          ? { base: b.price_base, currency: 'EUR', source: 'artist' }
          : { base: song.grid, currency: 'EUR', source: 'grid' }
    }
    return clone(song)
  }
  if (method === 'PUT' && path === '/api/rules') {
    const needle = textKey(text(b.artist) ?? '')
    let changed = 0
    for (const song of m.songs) {
      if (needle && !textKey(song.artist).includes(needle)) continue
      song.categories = { ...song.categories, ...modes }
      changed += 1
    }
    return { changed }
  }
  throw new RulesError(404, 'Modul exemplu nu are această cerere.')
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
