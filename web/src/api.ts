// Typed client for the SYNC NOW API (CONTRACTS.md section 7 plus the extra calls from the API seat).
// Every call goes through `request`; mock mode (VITE_MOCK=1, `vite --mode mock` or ?mock=1) answers from ./mock.

import { mockFetch } from './mock'

// ---- Shapes (CONTRACTS.md) ----

export type SectionLabel = 'intro' | 'verse' | 'chorus' | 'bridge' | 'outro' | 'unknown'
export type CustomerKind = 'local_brand' | 'festival_sponsor' | 'creator_brand_deal' | 'agency'
export type JobStatus = 'queued' | 'running' | 'done' | 'failed'
export type SaleStatus = 'draft_issued' | 'refused' | 'pending_approval' | 'revoked' | 'lead'
export type Rights = 'clear' | 'to_check' | 'excluded'

/** Shape 2. `beats` and `downbeats` are relative to the cut's start. */
export interface CutSpec {
  song_id: string
  start: number
  end: number
  length: number
  fade_in: number
  fade_out: number
  beats: number[]
  downbeats: number[]
  reason: string
  audio_path?: string | null
}

/** Shape 3, request. */
export interface RenderRequest {
  job_id?: string
  clip_path: string
  cut: CutSpec
  output?: { width: number; height: number; fps: number }
}

export interface Shot {
  src_start: number
  src_end: number
  dst_start: number
  dst_end: number
}

/** Shape 3, result. `video_url` is added by the API when the render is served. */
export interface RenderResult {
  job_id: string
  status: JobStatus
  video_path?: string | null
  video_url?: string | null
  duration?: number | null
  shots?: Shot[]
  elapsed_s?: number | null
  error: string | null
  /** How the edit was made: "onetake" (cuts from the liveliest parts of one take) or "multishot" (the clip's own
   *  shot changes moved onto beats). */
  mode?: string | null
  /** False when the montage was rendered without its end card. */
  end_card?: boolean | null
}

/** Shape 4. */
export interface MatchRequest {
  brief?: string | null
  clip_path?: string | null
  customer_kind: CustomerKind
}

export interface MatchCandidate {
  song_id: string
  score: number
  reasons: string[]
  cut: CutSpec
  /** The one reason to show first (added 12 Dec); `reasons_more` are the measured ones, shown on demand. */
  reason_main?: string | null
  reasons_more?: string[] | null
  /** The end card's two lines (the brand; "Muzică: artist, piesă"); null when the montage has none. */
  end_card_lines?: string[] | null
}

export interface MatchResult {
  candidates: MatchCandidate[]
}

/** POST /api/match-and-render: the match plus one render job per candidate, started together. */
export interface MatchAndRenderRequest {
  brief?: string | null
  clip_id?: string | null
  preloaded?: string | null
  customer_kind: CustomerKind
  /** Normally absent: the engine works the industry out from the clip or the brief. */
  category?: string | null
  /** True when the customer corrected the industry: then `category` wins over the clip. */
  category_confirmed?: boolean
  /** "Arată alte 3 piese": the account, every song shown so far in the run, and the customer's optional words. */
  account_id?: string | null
  exclude_song_ids?: string[]
  nudge?: string | null
  /** "Caută o piesă anume": the song the customer chose, cut and rendered as it is. */
  song_ids?: string[]
  /** The montage's length (15 or 30 s); absent: as long as the clip allows. */
  target_length_s?: number
  /** "Editează montajul": only the keys that differ from the default (pace, zoom, look, format, title). */
  style?: Record<string, string>
}

export interface RenderedCandidate extends MatchCandidate {
  job_id: string
}

export interface MatchAndRenderResult {
  candidates: RenderedCandidate[]
  /** Poll GET /api/explain/{explain_id} for the model's reasons; null when there is nothing to explain. */
  explain_id?: string | null
  /** The clip the renders play over (relative to data/ or a URL); the detected category and the pin are read with
   *  readMatchMeta in customer/contracts.ts. */
  clip_url?: string | null
  clip_path?: string | null
}

/** An account's `customer_kind` as the request type wants it. Unknown kinds go through unchanged: the server
 *  accepts every kind it lists, and the phone does not decide which ones exist. */
export function asCustomerKind(kind: string | null | undefined): CustomerKind {
  const k = (kind ?? '').trim()
  return (k || 'local_brand') as CustomerKind
}

/** GET /api/explain/{explain_id}: the model's text for a match, arriving a few seconds after the first video. */
export type ExplainStatus = 'running' | 'done' | 'off' | 'failed'

export interface ExplainSong {
  song_id: string
  fit: number
  reason: string
}

export interface ExplainResult {
  explain_id?: string
  status: ExplainStatus
  source?: 'model' | 'features'
  backend?: 'api' | 'cli' | null
  model?: string | null
  saw_frames?: boolean
  /** One Romanian sentence on what the clip shows; only when frames were sent. */
  clip_summary?: string | null
  songs?: ExplainSong[]
  note?: string | null
  elapsed_s?: number
  error?: string | null
}

export interface ClipUpload {
  clip_id: string
  clip_path: string
}

/** Shape 5. */
export interface SaleUse {
  platforms: string[]
  paid: boolean
  territory: string
  videos: number
  months: number
  /** 'promo' is the launch offer. */
  mode?: string
  artist_appears?: boolean
  /** A paid campaign's budget band (an id from GET /api/options `paid_budgets`); sent only when `paid`. */
  paid_budget?: string
}

export interface Price {
  amount: number
  currency: string
  example: true
}

export interface Split {
  master: number
  composition: number
  artist: number
}

export interface Sale {
  sale_id: string
  licence_id: string | null
  created_at: string
  customer_kind: CustomerKind
  customer_name: string
  category: string
  song_id: string
  use: SaleUse
  price: Price
  split: Split
  status: SaleStatus
  refusal_reason: string | null
  video_path: string | null
  // Added 12 Dec; any of them can be missing on older rows.
  pending_reason?: string | null
  /** Steps prepared so the sound is not muted on the brand's accounts (added 12 Dec); read with readClearance. */
  clearance?: unknown
  /** `by`: rules, label or artist; `by_label`: the same in Romanian, lower case ("casa de discuri", "artistul"). */
  decision?: {
    by?: string | null
    by_label?: string | null
    rule?: string | null
    at?: string | null
    /** One calm Romanian line for the customer (brand validated and issued on the spot, or blocked for the song). */
    customer_line?: string | null
  } | null
  lead_reasons?: string[]
  events?: { at: string; kind: string; label?: string; by?: string | null; detail?: unknown }[]
  flow_started_at?: string | null
  issued_at?: string | null
  decided_at?: string | null
  revoked_at?: string | null
  seconds_to_draft?: number | null
  status_label?: string
}

export interface SaleRequest {
  customer_kind: CustomerKind
  customer_name: string
  category: string
  song_id: string
  use: SaleUse
  video_path?: string | null
  job_id?: string | null
  /** ISO time the customer started filming; the engine measures the time to the draft from it. */
  flow_started_at?: string | null
  /** The demo account the phone opens as: the brand is the account (name and kind are still sent for older servers). */
  account_id?: string | null
  /** The total the price bar showed; the server answers 409 `price_changed` when it no longer holds. */
  quoted_total?: number | null
  /** The accounts the brand posts from, only the filled ones; noted in the request, nothing is sent anywhere. */
  accounts?: Partial<Record<'instagram' | 'facebook' | 'youtube' | 'tiktok', string>>
}

/** Shape 6, plus the display fields the API may add (title, artist, tempo). */
export interface CatalogueSong {
  song_id: string
  rights: Rights
  tier: string
  rules: {
    refused_categories: string[]
    artist_share: number
    /** The artist's setting per category: 'auto', 'approval' or 'refused' (GET /api/catalogue). */
    categories?: Record<string, string>
    approval_categories?: string[]
  }
  title?: string
  artist?: string
  tempo_bpm?: number
  duration?: number
}

export interface Catalogue {
  songs: CatalogueSong[]
}

export interface PreloadedClip {
  clip_id: string
  title: string
  clip_path?: string
  duration?: number
  video_url?: string
  poster_url?: string
  /** An engineers' test pattern standing in for a real clip: hidden unless the address has ?dev=1. */
  stand_in?: boolean
}

export interface Choice {
  value: string
  label: string
}

export interface Options {
  customer_kinds: Choice[]
  categories: Choice[]
  platforms: Choice[]
  territories: Choice[]
  months: number[]
  /** The server's default use, when it sends one. */
  defaults?: Partial<SaleUse>
  /** The most clips a direct request may have (`handoff_policy`); above it the request is a hand-off. */
  directMaxClips?: number
  /** Budget bands for a paid campaign (`paid_budgets`); absent on an older server, then no budget is asked. */
  paidBudgets?: Choice[]
  /** The categories' groups in display order (`category_groups`); absent on an older server: one flat list. */
  categoryGroups?: CategoryGroup[]
}

export interface CategoryGroup {
  id: string
  label: string
  sensitive: boolean
  /** Category ids, in display order. */
  categories: string[]
}

export interface QuoteRequest {
  song_id: string
  customer_kind: CustomerKind
  category: string
  use: SaleUse
  account_id?: string | null
}

export interface Quote {
  price: Price
  split?: Split
  note?: string
}

// ---- Transport ----

export class ApiError extends Error {
  readonly status: number
  readonly body: unknown
  constructor(status: number, message: string, body: unknown) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.body = body
  }

  /** The server's error code (`error`, e.g. "price_changed"), top level or inside `detail`; null when none. */
  get code(): string | null {
    const b = this.body
    if (!b || typeof b !== 'object') return null
    const o = b as Record<string, unknown>
    if (typeof o.error === 'string' && o.error) return o.error
    const d = o.detail
    if (d && typeof d === 'object' && !Array.isArray(d)) {
      const e = (d as Record<string, unknown>).error
      if (typeof e === 'string' && e) return e
    }
    return null
  }
}

/** The one line a customer reads when the server gave no Romanian message. */
export const SERVER_ERROR = 'Serverul a răspuns cu o eroare. Încearcă din nou.'

export function isMock(): boolean {
  const env = import.meta.env
  if (env.VITE_MOCK === '1' || env.MODE === 'mock') return true
  if (typeof window !== 'undefined') {
    try {
      return new URLSearchParams(window.location.search).get('mock') === '1'
    } catch {
      return false
    }
  }
  return false
}

type Fetcher = (input: string, init?: RequestInit) => Promise<Response>

let fetcher: Fetcher | null = null

/** Tests (or a caller) can swap the transport. */
export function setFetcher(f: Fetcher | null): void {
  fetcher = f
}

function activeFetch(): Fetcher {
  if (fetcher) return fetcher
  if (isMock()) return mockFetch
  return (input, init) => fetch(input, init)
}

/** A status with no Romanian message from the server, said in plain words. */
function statusMessage(status: number): string {
  if (status === 413) return 'Fișierul are peste 200 MB. Alege un clip mai scurt.'
  if (status === 404) return 'Serverul nu găsește ce am cerut. Încearcă din nou.'
  return SERVER_ERROR
}

/**
 * The Romanian line to show for an error answer. The server's shape is `{error, message, detail}` (older answers:
 * `{"detail": {"error", "message"}}`): `message` is for people, `detail` is the engine's own text and is never
 * shown, nor is the `error` code.
 */
export function errorMessage(body: unknown, status: number): string {
  if (body && typeof body === 'object') {
    const b = body as Record<string, unknown>
    if (typeof b.message === 'string' && b.message.trim()) return b.message.trim()
    if (b.detail && typeof b.detail === 'object' && !Array.isArray(b.detail)) {
      const d = b.detail as Record<string, unknown>
      if (typeof d.message === 'string' && d.message.trim()) return d.message.trim()
    }
    if (Array.isArray(b.detail) && b.detail.length) return 'Cererea nu are forma așteptată de server.'
  }
  return statusMessage(status)
}

async function request<T>(method: string, path: string, body?: unknown, signal?: AbortSignal): Promise<T> {
  const init: RequestInit = { method, signal, headers: { Accept: 'application/json' } }
  if (body !== undefined) {
    init.body = JSON.stringify(body)
    init.headers = { ...init.headers, 'Content-Type': 'application/json' }
  }
  let res: Response
  try {
    res = await activeFetch()(path, init)
  } catch (e) {
    if (e instanceof DOMException && e.name === 'AbortError') throw e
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
  return parsed as T
}

// ---- Normalisers for the shapes not fixed in CONTRACTS.md ----

function str(v: unknown): string | undefined {
  return typeof v === 'string' && v ? v : undefined
}

function num(v: unknown): number | undefined {
  return typeof v === 'number' && Number.isFinite(v) ? v : undefined
}

function asList(raw: unknown, key: string): unknown[] {
  if (Array.isArray(raw)) return raw
  if (raw && typeof raw === 'object') {
    const v = (raw as Record<string, unknown>)[key]
    if (Array.isArray(v)) return v
  }
  return []
}

/** "pre_cana-masa" -> "Pre cana masa" for clips that only have a file name. */
function prettyName(name: string): string {
  const t = name.replace(/[_-]+/g, ' ').trim()
  return t ? t.charAt(0).toUpperCase() + t.slice(1) : name
}

export function normalisePreloaded(raw: unknown): PreloadedClip[] {
  return asList(raw, 'clips')
    .map((item): PreloadedClip | null => {
      if (typeof item === 'string') return { clip_id: item, title: item }
      if (!item || typeof item !== 'object') return null
      const o = item as Record<string, unknown>
      const id = str(o.clip_id) ?? str(o.id) ?? str(o.name)
      if (!id) return null
      return {
        clip_id: id,
        title: str(o.title) ?? str(o.label) ?? prettyName(str(o.name) ?? id),
        clip_path: str(o.clip_path),
        duration: num(o.duration),
        video_url: str(o.video_url) ?? str(o.url) ?? (str(o.clip_path) ? mediaUrl(String(o.clip_path)) : undefined),
        poster_url: str(o.poster_url) ?? str(o.thumbnail_url),
        stand_in: o.stand_in === true ? true : undefined,
      }
    })
    .filter((c): c is PreloadedClip => c !== null)
}

function normaliseChoices(raw: unknown): Choice[] {
  if (!Array.isArray(raw)) return []
  return raw
    .map((item): Choice | null => {
      if (typeof item === 'string') return { value: item, label: item }
      if (!item || typeof item !== 'object') return null
      const o = item as Record<string, unknown>
      const value = str(o.value) ?? str(o.id) ?? str(o.code) ?? str(o.key)
      if (!value) return null
      return { value, label: str(o.label) ?? str(o.name) ?? str(o.title) ?? value }
    })
    .filter((c): c is Choice => c !== null)
}

export const DEFAULT_OPTIONS: Options = {
  customer_kinds: [
    { value: 'local_brand', label: 'Brand local' },
    { value: 'festival_sponsor', label: 'Sponsor de festival' },
    { value: 'creator_brand_deal', label: 'Creator cu un brand' },
    { value: 'agency', label: 'Agenție' },
  ],
  categories: [
    { value: 'coffee', label: 'Cafea' },
    { value: 'food', label: 'Mâncare și restaurante' },
    { value: 'snacks', label: 'Dulciuri și snacks' },
    { value: 'soft_drinks', label: 'Băuturi răcoritoare' },
    { value: 'energy_drinks', label: 'Băuturi energizante' },
    { value: 'fashion', label: 'Modă' },
    { value: 'beauty', label: 'Cosmetice' },
    { value: 'fitness', label: 'Sport și fitness' },
    { value: 'tech', label: 'Tehnologie' },
    { value: 'events', label: 'Evenimente și festivaluri' },
    { value: 'alcohol', label: 'Alcool' },
    { value: 'betting', label: 'Pariuri și jocuri de noroc' },
    { value: 'other', label: 'Altă categorie' },
  ],
  platforms: [
    { value: 'tiktok', label: 'TikTok' },
    { value: 'instagram', label: 'Instagram' },
    { value: 'youtube_shorts', label: 'YouTube Shorts' },
    { value: 'facebook', label: 'Facebook' },
  ],
  territories: [
    { value: 'RO', label: 'România' },
    { value: 'CEE', label: 'Europa Centrală și de Est' },
    { value: 'worldwide', label: 'Global' },
  ],
  months: [1, 3, 6, 12],
}

export function normaliseOptions(raw: unknown): Options {
  const o = raw && typeof raw === 'object' ? (raw as Record<string, unknown>) : {}
  const pick = (key: keyof Options, ...alts: string[]): Choice[] => {
    for (const k of [key, ...alts]) {
      const list = normaliseChoices(o[k])
      if (list.length) return list
    }
    return DEFAULT_OPTIONS[key] as Choice[]
  }
  const months = Array.isArray(o.months) ? o.months.filter((m): m is number => typeof m === 'number' && m > 0) : []
  const d = o.defaults && typeof o.defaults === 'object' ? (o.defaults as Record<string, unknown>) : null
  const defaults: Partial<SaleUse> | undefined = d
    ? {
        ...(Array.isArray(d.platforms) ? { platforms: d.platforms.filter((x): x is string => typeof x === 'string') } : {}),
        ...(typeof d.paid === 'boolean' ? { paid: d.paid } : {}),
        ...(str(d.territory) ? { territory: str(d.territory) } : {}),
        ...(num(d.videos) ? { videos: num(d.videos) } : {}),
        ...(num(d.months) ? { months: num(d.months) } : {}),
        ...(typeof d.artist_appears === 'boolean' ? { artist_appears: d.artist_appears } : {}),
        ...(str(d.mode) ? { mode: str(d.mode) } : {}),
      }
    : undefined
  const paidBudgets = normaliseChoices(o.paid_budgets)
  const categoryGroups = normaliseGroups(o.category_groups, o.categories)
  // GET /api/options `handoff_policy`: read whichever name the server uses for the clips limit.
  const hp = o.handoff_policy && typeof o.handoff_policy === 'object' ? (o.handoff_policy as Record<string, unknown>) : null
  let directMaxClips: number | undefined
  for (const k of ['videos_max', 'max_videos', 'direct_max_videos', 'self_service_videos_max', 'videos']) {
    const n = hp ? num(hp[k]) : undefined
    if (n !== undefined && n >= 1) {
      directMaxClips = Math.floor(n)
      break
    }
  }
  return {
    customer_kinds: pick('customer_kinds', 'kinds'),
    categories: pick('categories'),
    platforms: pick('platforms'),
    territories: pick('territories'),
    months: months.length ? months : DEFAULT_OPTIONS.months,
    defaults,
    ...(directMaxClips !== undefined ? { directMaxClips } : {}),
    ...(paidBudgets.length ? { paidBudgets } : {}),
    ...(categoryGroups.length ? { categoryGroups } : {}),
  }
}

/** `category_groups` with their category ids: the ids each group lists, then any category whose own `group` names it. */
function normaliseGroups(raw: unknown, rawCategories: unknown): CategoryGroup[] {
  if (!Array.isArray(raw)) return []
  const ownGroup: { id: string; group: string }[] = []
  if (Array.isArray(rawCategories)) {
    for (const c of rawCategories) {
      if (!c || typeof c !== 'object') continue
      const r = c as Record<string, unknown>
      const id = str(r.value) ?? str(r.id) ?? str(r.code) ?? str(r.key)
      const group = str(r.group)
      if (id && group) ownGroup.push({ id, group })
    }
  }
  const seen = new Set<string>()
  return raw
    .map((g): CategoryGroup | null => {
      if (!g || typeof g !== 'object') return null
      const r = g as Record<string, unknown>
      const id = str(r.id)
      if (!id || seen.has(id)) return null
      seen.add(id)
      const listed = (Array.isArray(r.categories) ? r.categories : []).filter((x): x is string => typeof x === 'string' && x !== '')
      const extra = ownGroup.filter((c) => c.group === id && !listed.includes(c.id)).map((c) => c.id)
      return { id, label: str(r.label)?.trim() || id, sensitive: r.sensitive === true, categories: [...listed, ...extra] }
    })
    .filter((g): g is CategoryGroup => g !== null && g.categories.length > 0)
}

export function normaliseQuote(raw: unknown): Quote {
  const o = raw && typeof raw === 'object' ? (raw as Record<string, unknown>) : {}
  const p = (o.price && typeof o.price === 'object' ? o.price : o) as Record<string, unknown>
  const amount = num(p.amount)
  if (amount === undefined) throw new ApiError(200, 'Răspuns fără preț', raw)
  const split = o.split && typeof o.split === 'object' ? (o.split as Split) : undefined
  return {
    price: { amount, currency: str(p.currency) ?? 'EUR', example: true },
    split,
    note: str(o.note),
  }
}

// ---- Media ----

/** `/media/` + a path relative to data/. Absolute URLs and paths pass through. */
export function mediaUrl(path: string): string {
  if (/^(https?:)?\/\//.test(path) || path.startsWith('/')) return path
  return `/media/${path.replace(/^\.?\/+/, '')}`
}

/** Where a finished render can be fetched, or null while it is not done. */
export function videoUrlOf(job: Pick<RenderResult, 'video_url' | 'video_path'> | null | undefined): string | null {
  if (!job) return null
  if (job.video_url) return job.video_url
  if (job.video_path) return mediaUrl(job.video_path)
  return null
}

export function licencePageUrl(licenceId: string): string {
  return `/licence/${encodeURIComponent(licenceId)}`
}

export function licenceQrUrl(licenceId: string): string {
  return `/api/licences/${encodeURIComponent(licenceId)}/qr.svg`
}

/** Tempo from a cut's beat grid (median beat interval), when the analysis tempo is not at hand. */
export function tempoFromBeats(beats: number[]): number | null {
  if (beats.length < 2) return null
  const gaps: number[] = []
  for (let i = 1; i < beats.length; i++) {
    const a = beats[i - 1]
    const b = beats[i]
    if (a !== undefined && b !== undefined && b > a) gaps.push(b - a)
  }
  if (!gaps.length) return null
  gaps.sort((x, y) => x - y)
  const mid = gaps[Math.floor(gaps.length / 2)] ?? 0
  return mid > 0 ? 60 / mid : null
}

// ---- Calls ----

export interface UploadProgress {
  loaded: number
  total: number
}

/** POST /api/clips (multipart `file`) with real upload progress. */
export function uploadClip(
  file: File | Blob | (File | Blob)[],
  onProgress?: (p: UploadProgress) => void,
  signal?: AbortSignal,
): Promise<ClipUpload> {
  // Several clips go in one request, one `file` part each, in the order chosen; the server joins them.
  const files = Array.isArray(file) ? file : [file]
  const size = files.reduce((n, f) => n + f.size, 0)
  const formOf = (): FormData => {
    const form = new FormData()
    files.forEach((f, i) => form.append('file', f, f instanceof File ? f.name : `clip-${i + 1}.mp4`))
    return form
  }
  if (fetcher || isMock() || typeof XMLHttpRequest === 'undefined') {
    // The mock (and tests) report progress themselves through this hook.
    return withProgress(formOf(), size, onProgress, signal)
  }
  return new Promise<ClipUpload>((resolve, reject) => {
    const xhr = new XMLHttpRequest()
    xhr.open('POST', '/api/clips')
    xhr.responseType = 'text'
    xhr.upload.onprogress = (e) => {
      if (onProgress) onProgress({ loaded: e.loaded, total: e.lengthComputable ? e.total : size })
    }
    xhr.onload = () => {
      let body: unknown = xhr.responseText
      let json = true
      try {
        body = xhr.responseText ? JSON.parse(xhr.responseText) : null
      } catch {
        json = false // keep text
      }
      if (xhr.status >= 200 && xhr.status < 300 && json) resolve(body as ClipUpload)
      else reject(new ApiError(xhr.status, uploadErrorMessage(body, xhr.status, json), body))
    }
    xhr.onerror = () => reject(new ApiError(0, 'Încărcarea s-a întrerupt. Verifică legătura.', null))
    xhr.onabort = () => reject(new DOMException('Aborted', 'AbortError'))
    if (signal) signal.addEventListener('abort', () => xhr.abort(), { once: true })
    xhr.send(formOf())
  })
}

async function withProgress(
  form: FormData,
  size: number,
  onProgress: ((p: UploadProgress) => void) | undefined,
  signal: AbortSignal | undefined,
): Promise<ClipUpload> {
  const f = activeFetch()
  const headers: Record<string, string> = { 'X-Upload-Size': String(size) }
  const init: RequestInit & { onProgress?: (p: UploadProgress) => void } = {
    method: 'POST',
    body: form,
    signal,
    headers,
    onProgress,
  }
  const res = await f('/api/clips', init)
  const text = await res.text()
  let body: unknown = text
  let json = true
  try {
    body = text ? JSON.parse(text) : null
  } catch {
    json = false
  }
  if (!res.ok || !json) throw new ApiError(res.status, uploadErrorMessage(body, res.status, json), body)
  onProgress?.({ loaded: size, total: size })
  return body as ClipUpload
}

/** An upload answer that is not JSON is a proxy's page (the https tunnel answers 413 above 100 MB). */
function uploadErrorMessage(body: unknown, status: number, json: boolean): string {
  // A gateway page means the laptop's server did not answer, not that the clip is too large.
  if (!json && (status === 502 || status === 503 || status === 504)) return 'Serverul nu răspunde. Verifică legătura.'
  if (!json || status === 413) return 'Clipul e prea mare pentru încărcare. Filmează mai scurt sau la o calitate mai mică.'
  return errorMessage(body, status)
}

// ---- The text of the post (POST /api/assist/caption, added 12 Dec) ----

export interface CaptionRequest {
  account_id: string
  song_id: string
  /** The category in force. */
  category: string | null
  /** What the model saw in the clip, when the match said it. */
  clip_summary?: string
  /** The customer's own words, when typed. */
  words?: string
}

export interface CaptionOption {
  text: string
  /** Each with its "#". */
  hashtags: string[]
}

export interface CaptionResult {
  captions: CaptionOption[]
  /** "Muzică: artist, piesă"; null when not sent. */
  credit: string | null
  /** Who wrote the options, as the answer says it; null when not sent. */
  writtenBy: string | null
}

/** Reads the caption answer: at most three options with text, hashtags with their "#", the credit as sent. */
export function normaliseCaptions(raw: unknown): CaptionResult {
  const o = raw && typeof raw === 'object' && !Array.isArray(raw) ? (raw as Record<string, unknown>) : {}
  const list = Array.isArray(o.captions) ? o.captions : []
  const captions = list
    .map((c): CaptionOption | null => {
      if (!c || typeof c !== 'object') return null
      const r = c as Record<string, unknown>
      const text = str(r.text)?.trim()
      if (!text) return null
      const tags = (Array.isArray(r.hashtags) ? r.hashtags : [])
        .map((h) => (typeof h === 'string' ? h.trim().replace(/\s+/g, '') : ''))
        .filter((h) => h && h !== '#')
        .map((h) => (h.startsWith('#') ? h : `#${h}`))
      return { text, hashtags: tags }
    })
    .filter((c): c is CaptionOption => c !== null)
    .slice(0, 3)
  return { captions, credit: str(o.credit)?.trim() || null, writtenBy: str(o.written_by)?.trim() || null }
}

// ---- "Ce ar schimba Claude": edits recommended for a montage (POST /api/assist/edits, added 12 Dec) ----

export interface EditsRequest {
  clip_path: string | null
  song_id: string
  account_id: string
  category: string | null
  target_length_s: number | null
  /** The style in force, every key. */
  current_style: Record<string, string>
}

export interface EditsResult {
  edits: { id: string; label: string; reason: string | null; style: Record<string, unknown> }[]
  framesUsed: boolean | null
  note: string | null
  writtenBy: string | null
  /** Said with an empty list. */
  message: string | null
}

/** Reads the edits answer: at most three cards, each with a label and a style object. */
export function normaliseEdits(raw: unknown): EditsResult {
  const o = raw && typeof raw === 'object' && !Array.isArray(raw) ? (raw as Record<string, unknown>) : {}
  const list = Array.isArray(o.edits) ? o.edits : []
  const edits = list
    .map((e, i) => {
      if (!e || typeof e !== 'object') return null
      const r = e as Record<string, unknown>
      const label = str(r.label)?.trim()
      const style = r.style && typeof r.style === 'object' && !Array.isArray(r.style) ? (r.style as Record<string, unknown>) : null
      if (!label || !style) return null
      return { id: str(r.id) ?? `e${i}`, label, reason: str(r.reason)?.trim() || null, style }
    })
    .filter((e): e is EditsResult['edits'][number] => e !== null)
    .slice(0, 3)
  return {
    edits,
    framesUsed: typeof o.frames_used === 'boolean' ? o.frames_used : null,
    note: str(o.note)?.trim() || null,
    writtenBy: str(o.written_by)?.trim() || null,
    message: str(o.message)?.trim() || null,
  }
}

export const api = {
  uploadClip,
  edits: async (req: EditsRequest, signal?: AbortSignal): Promise<EditsResult> =>
    normaliseEdits(await request<unknown>('POST', '/api/assist/edits', req, signal)),
  caption: async (req: CaptionRequest, signal?: AbortSignal): Promise<CaptionResult> =>
    normaliseCaptions(await request<unknown>('POST', '/api/assist/caption', req, signal)),
  match: (req: MatchRequest, signal?: AbortSignal) => request<MatchResult>('POST', '/api/match', req, signal),
  render: (req: RenderRequest, signal?: AbortSignal) => request<{ job_id: string }>('POST', '/api/render', req, signal),
  job: (jobId: string, signal?: AbortSignal) =>
    request<RenderResult>('GET', `/api/jobs/${encodeURIComponent(jobId)}`, undefined, signal),
  createSale: (req: SaleRequest, signal?: AbortSignal) => request<Sale>('POST', '/api/sales', req, signal),
  sales: async (signal?: AbortSignal): Promise<Sale[]> => asList(await request<unknown>('GET', '/api/sales', undefined, signal), 'sales') as Sale[],
  matchAndRender: (req: MatchAndRenderRequest, signal?: AbortSignal) =>
    request<MatchAndRenderResult>('POST', '/api/match-and-render', req, signal),
  explain: (explainId: string, signal?: AbortSignal) =>
    request<ExplainResult>('GET', `/api/explain/${encodeURIComponent(explainId)}`, undefined, signal),
  preloadedClips: async (signal?: AbortSignal): Promise<PreloadedClip[]> =>
    normalisePreloaded(await request<unknown>('GET', '/api/preloaded-clips', undefined, signal)),
  options: async (signal?: AbortSignal): Promise<Options> =>
    normaliseOptions(await request<unknown>('GET', '/api/options', undefined, signal)),
  quote: async (req: QuoteRequest, signal?: AbortSignal): Promise<Quote> =>
    normaliseQuote(await request<unknown>('POST', '/api/quote', req, signal)),
  catalogue: async (signal?: AbortSignal): Promise<Catalogue> => {
    const raw = await request<unknown>('GET', '/api/catalogue', undefined, signal)
    return { songs: asList(raw, 'songs') as CatalogueSong[] }
  },
  licenceQrUrl,
  licencePageUrl,
}

export type Api = typeof api
