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
  decision?: { by?: string | null; rule?: string | null; at?: string | null } | null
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
}

/** Shape 6, plus the display fields the API may add (title, artist, tempo). */
export interface CatalogueSong {
  song_id: string
  rights: Rights
  tier: string
  rules: { refused_categories: string[]; artist_share: number }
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
}

export interface QuoteRequest {
  song_id: string
  customer_kind: CustomerKind
  category: string
  use: SaleUse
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
}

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

function errorMessage(body: unknown, fallback: string): string {
  if (body && typeof body === 'object') {
    const b = body as Record<string, unknown>
    if (typeof b.detail === 'string') return b.detail
    if (b.detail && typeof b.detail === 'object' && !Array.isArray(b.detail)) {
      const d = b.detail as Record<string, unknown>
      if (typeof d.message === 'string') return d.message
    }
    if (Array.isArray(b.detail) && b.detail.length) return 'Cererea nu are forma așteptată de server.'
    if (typeof b.error === 'string') return b.error
    if (typeof b.message === 'string') return b.message
  }
  if (typeof body === 'string' && body.trim()) return body.trim().slice(0, 200)
  return fallback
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
  if (!res.ok) throw new ApiError(res.status, errorMessage(parsed, `Eroare ${res.status}`), parsed)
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
    { value: 'other', label: 'Alt domeniu' },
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
      }
    : undefined
  return {
    customer_kinds: pick('customer_kinds', 'kinds'),
    categories: pick('categories'),
    platforms: pick('platforms'),
    territories: pick('territories'),
    months: months.length ? months : DEFAULT_OPTIONS.months,
    defaults,
  }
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
  file: File | Blob,
  onProgress?: (p: UploadProgress) => void,
  signal?: AbortSignal,
): Promise<ClipUpload> {
  const name = file instanceof File ? file.name : 'clip.mp4'
  if (fetcher || isMock() || typeof XMLHttpRequest === 'undefined') {
    const form = new FormData()
    form.append('file', file, name)
    // The mock (and tests) report progress themselves through this hook.
    return withProgress(form, file.size, onProgress, signal)
  }
  return new Promise<ClipUpload>((resolve, reject) => {
    const xhr = new XMLHttpRequest()
    xhr.open('POST', '/api/clips')
    xhr.responseType = 'text'
    xhr.upload.onprogress = (e) => {
      if (onProgress) onProgress({ loaded: e.loaded, total: e.lengthComputable ? e.total : file.size })
    }
    xhr.onload = () => {
      let body: unknown = xhr.responseText
      try {
        body = JSON.parse(xhr.responseText)
      } catch {
        // keep text
      }
      if (xhr.status >= 200 && xhr.status < 300) resolve(body as ClipUpload)
      else reject(new ApiError(xhr.status, errorMessage(body, `Eroare ${xhr.status}`), body))
    }
    xhr.onerror = () => reject(new ApiError(0, 'Încărcarea s-a întrerupt. Verifică legătura.', null))
    xhr.onabort = () => reject(new DOMException('Aborted', 'AbortError'))
    if (signal) signal.addEventListener('abort', () => xhr.abort(), { once: true })
    const form = new FormData()
    form.append('file', file, name)
    xhr.send(form)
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
  const body: unknown = text ? JSON.parse(text) : null
  if (!res.ok) throw new ApiError(res.status, errorMessage(body, `Eroare ${res.status}`), body)
  onProgress?.({ loaded: size, total: size })
  return body as ClipUpload
}

export const api = {
  uploadClip,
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
