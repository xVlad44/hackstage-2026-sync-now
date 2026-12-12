// Shared flow types and helpers (kept apart from CustomerFlow to avoid import cycles).

import type { CatalogueSong, ExplainResult, MatchAndRenderRequest, RenderResult, RenderedCandidate, UploadProgress } from '../api'
import type { Account, MatchMeta } from './contracts'

/** The account the phone opens as. When the accounts cannot be read it is the built-in account
 *  (FALLBACK_ACCOUNT) and `state` is 'error', so the flow never waits on them. */
export interface AccountState {
  state: 'loading' | 'ready' | 'error'
  account: Account | null
}

/** What a run plays the songs over. A filmed clip may carry the customer's optional words. A rehearsed scene is a
 *  pre-loaded clip that carries the exact request body the engine built for it (`request`), sent unchanged. */
export type Source =
  | {
      type: 'clip'
      /** The clip, or the first of several. */
      file: File
      /** Two to six clips the server joins into one, in the order chosen; absent for one clip. */
      files?: File[]
      brief?: string
      /** length read on the phone before upload (the total for several); null when unknown */
      seconds?: number | null
    }
  | {
      type: 'preloaded'
      clipId: string
      brief: string
      request?: MatchAndRenderRequest | null
      sceneId?: string
      sceneLabel?: string
      /** The scene replays a saved rehearsal pick. */
      pinned?: boolean
    }

export type RunPhase = 'uploading' | 'matching' | 'rendering' | 'failed'

/** One set of songs in a run: the first pick, then each "Arată alte 3 piese". */
export interface RunSet {
  candidates: RenderedCandidate[]
  explainId: string | null
  explain: ExplainResult | null
  /** Who picked a set asked for with "Arată alte 3 piese" (the answer's own words); null for the first pick. */
  label: string | null
  /** Asked for with "Arată alte 3 piese": a fresh pick, never a saved run. */
  fresh: boolean
  /** The montage length asked for (15 or 30 s); null: as long as the clip allows. */
  target?: number | null
  /** The clip's length as the answer gave it; null when unknown. */
  clipLength?: number | null
  /** What the set is, in words, for "Setul 3 din 3: aceleași piese, 30 s"; null for a set of new songs. */
  note?: string | null
  /** Songs of this set rendered again with the customer's edits: the first render and the style in force. */
  edited?: Record<string, { original: RenderedCandidate; style: EditStyle }>
  /** Directions the model wrote for this clip (`nudge_suggestions`), offered under "Arată alte 3 piese". */
  nudges?: string[]
}

// ---- "Editează montajul": the style a montage is rendered with ----

export type Pace = 'calm' | 'normal' | 'fast'
export type Zoom = 'off' | 'soft' | 'strong'
export type Look = 'natural' | 'warm' | 'cool' | 'contrast' | 'mono'
export type Format = '9:16' | '4:5' | '1:1'

export interface EditStyle {
  pace: Pace
  zoom: Zoom
  look: Look
  format: Format
  /** A short title at the start; '' for none. */
  title: string
}

export const DEFAULT_STYLE: EditStyle = { pace: 'normal', zoom: 'soft', look: 'natural', format: '9:16', title: '' }

export const MAX_TITLE = 40

export const PACES: { value: Pace; label: string; words: string }[] = [
  { value: 'calm', label: 'Calm', words: 'ritm calm' },
  { value: 'normal', label: 'Normal', words: 'ritm normal' },
  { value: 'fast', label: 'Alert', words: 'ritm alert' },
]
export const ZOOMS: { value: Zoom; label: string; words: string }[] = [
  { value: 'off', label: 'Fără', words: 'fără zoom' },
  { value: 'soft', label: 'Ușor', words: 'zoom ușor' },
  { value: 'strong', label: 'Puternic', words: 'zoom puternic' },
]
export const LOOKS: { value: Look; label: string; words: string }[] = [
  { value: 'natural', label: 'Naturală', words: 'culoare naturală' },
  { value: 'warm', label: 'Caldă', words: 'culoare caldă' },
  { value: 'cool', label: 'Rece', words: 'culoare rece' },
  { value: 'contrast', label: 'Contrast', words: 'contrast' },
  { value: 'mono', label: 'Alb-negru', words: 'alb-negru' },
]
export const FORMATS: { value: Format; label: string; words: string }[] = [
  { value: '9:16', label: '9:16 Reels și TikTok', words: 'format 9:16' },
  { value: '4:5', label: '4:5 Feed', words: 'format 4:5' },
  { value: '1:1', label: '1:1 Pătrat', words: 'format 1:1' },
]

/** A style from anything: the known keys with known values over `base`; the rest ignored. */
export function readStyle(raw: unknown, base: EditStyle = DEFAULT_STYLE): EditStyle {
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return base
  const o = raw as Record<string, unknown>
  const one = <T extends string>(v: unknown, list: { value: T }[], fallback: T): T =>
    typeof v === 'string' && list.some((x) => x.value === v) ? (v as T) : fallback
  const title = typeof o.title === 'string' ? o.title.trim().slice(0, MAX_TITLE) : base.title
  return {
    pace: one(o.pace, PACES, base.pace),
    zoom: one(o.zoom, ZOOMS, base.zoom),
    look: one(o.look, LOOKS, base.look),
    format: one(o.format, FORMATS, base.format),
    title,
  }
}

/** Only the keys that differ from the default: what `style` sends. */
export function styleDiff(s: EditStyle): Record<string, string> {
  const out: Record<string, string> = {}
  if (s.pace !== DEFAULT_STYLE.pace) out.pace = s.pace
  if (s.zoom !== DEFAULT_STYLE.zoom) out.zoom = s.zoom
  if (s.look !== DEFAULT_STYLE.look) out.look = s.look
  if (s.format !== DEFAULT_STYLE.format) out.format = s.format
  if (s.title.trim()) out.title = s.title.trim()
  return out
}

export function sameStyle(a: EditStyle, b: EditStyle): boolean {
  return a.pace === b.pace && a.zoom === b.zoom && a.look === b.look && a.format === b.format && a.title.trim() === b.title.trim()
}

/** "ritm alert, culoare caldă, format 4:5": what differs from the default, in words; '' for none. */
export function styleWords(s: EditStyle): string {
  const parts: string[] = []
  const words = <T extends string>(v: T, list: { value: T; words: string }[]) => list.find((x) => x.value === v)?.words
  if (s.pace !== DEFAULT_STYLE.pace) parts.push(words(s.pace, PACES) ?? '')
  if (s.zoom !== DEFAULT_STYLE.zoom) parts.push(words(s.zoom, ZOOMS) ?? '')
  if (s.look !== DEFAULT_STYLE.look) parts.push(words(s.look, LOOKS) ?? '')
  if (s.format !== DEFAULT_STYLE.format) parts.push(words(s.format, FORMATS) ?? '')
  if (s.title.trim()) parts.push(`titlu „${s.title.trim()}”`)
  return parts.filter(Boolean).join(', ')
}

/** "Ce ar schimba Claude" for one song: the cards, or why there are none. */
export interface EditAdvice {
  state: 'idle' | 'loading' | 'error' | 'done'
  edits: { id: string; label: string; reason: string | null; style: Record<string, unknown> }[]
  /** False when the model could not look at the clip's frames; then `note` says what it used. */
  framesUsed: boolean | null
  note: string | null
  writtenBy: string | null
  /** The server's words: an empty list, or a failure. */
  message: string | null
}

/** The "Arată alte 3 piese" action: idle, asking, failed (the set in view stays), or off with its sentence. */
export interface MoreState {
  state: 'idle' | 'loading' | 'error' | 'done'
  message: string | null
  /** What is being done while it loads ("Tăiem și montăm piesa aleasă"); null for the usual words. */
  label?: string | null
}

/** "Durata montajului": as long as the clip, or 15 or 30 seconds. */
export const LENGTHS: { value: string; label: string; seconds: number | null }[] = [
  { value: 'clip', label: 'Cât clipul', seconds: null },
  { value: '15', label: '15 s', seconds: 15 },
  { value: '30', label: '30 s', seconds: 30 },
]

/** At most this many clips are joined into one montage. */
export const MAX_CLIPS = 6

export interface Run {
  source: Source
  phase: RunPhase
  upload: UploadProgress | null
  error: string | null
  /** Where a failed run stopped: while uploading the clip, or while picking the songs. */
  failedAt?: 'upload' | 'match' | null
  candidates: RenderedCandidate[]
  jobs: Record<string, RenderResult>
  startedAt: number
  /** The model's reasons, polled after the match; null until the match answers or when there is none. */
  explainId: string | null
  explain: ExplainResult | null
  /** The industry the engine detected and who picked; set when the match answers. */
  meta?: MatchMeta | null
  /** The clip the renders play over, as the match answered it (`clip_url`); null until then or when not sent. */
  clipUrl?: string | null
  /** Every set of songs so far; `candidates`, `explainId` and `explain` above mirror the one in view. */
  sets: RunSet[]
  /** The set in view: the one "Alege piesa" uses. */
  view: number
  more: MoreState
  /** "Caută o piesă anume": the customer's own song being cut, or why it could not be. */
  pick: MoreState
  /** The body of the first pick, sent again (with the songs to leave out) for other songs. */
  request: MatchAndRenderRequest | null
  /** The server kept only the first N seconds of the uploaded clip (said on the upload); null otherwise. */
  uploadTrimmedTo?: number | null
  /** Several clips: how many the server joined (`parts` on the upload answer); null when it did not say. */
  parts?: number | null
  /** The clip the renders use, as the match answered it (`clip_path`), for "Ce ar schimba Claude". */
  clipPath?: string | null
  /** The light copy of `clipUrl` for slow links (`clip_lite_url`); null when the answer has none. */
  clipLiteUrl?: string | null
}

/** A run of several clips (two to six chosen together). */
export function isJoined(source: Source): boolean {
  return source.type === 'clip' && Array.isArray(source.files) && source.files.length > 1
}

/** The run with set `i` in view. */
export function withView(r: Run, i: number): Run {
  const s = r.sets[i]
  if (!s) return r
  return { ...r, view: i, candidates: s.candidates, explainId: s.explainId, explain: s.explain }
}

/** The words that went with a run, trimmed; '' when there were none. */
export function briefOf(source: Source): string {
  return (source.brief ?? '').trim()
}

/** Where a run's clip came from: filmed on this device, a prepared clip, or words only (a scene with no clip). */
export type Origin = 'filmed' | 'prepared' | 'words'

export function originOf(source: Source): Origin {
  if (source.type === 'clip') return 'filmed'
  const req = source.request as Record<string, unknown> | null | undefined
  const fromReq = req && (req.preloaded || req.clip_id || req.clip_path)
  return source.clipId || fromReq ? 'prepared' : 'words'
}

/** Below this the phone refuses a clip; above MAX the server uses the first seconds only. */
export const MIN_CLIP_SECONDS = 3
// The server's default limit (SYNC_NOW_MAX_CLIP_S can lower it): a longer clip is used up to here. What was really
// used comes back from the server as clip_trimmed_to_s, and the results screen shows that.
export const MAX_CLIP_SECONDS = 60

/** "Ștefan Bănică" and "stefan banica" match: lower case, no diacritics. */
export function fold(s: string): string {
  return s.normalize('NFD').replace(/[̀-ͯ]/g, '').toLocaleLowerCase('ro-RO')
}

// ---- The artist's rule for a song in a category (GET /api/catalogue) ----

export type SongRule = 'auto' | 'approval' | 'refused'

/** The setting for this category, from the song's `rules.categories`, else its two lists; null when unknown. */
export function ruleFor(song: CatalogueSong | null | undefined, category: string | null): SongRule | null {
  if (!song || !category || typeof song !== 'object') return null
  const rules = (song as { rules?: unknown }).rules
  if (!rules || typeof rules !== 'object') return null
  const r = rules as Record<string, unknown>
  const map = r.categories && typeof r.categories === 'object' ? (r.categories as Record<string, unknown>) : null
  const mode = map ? map[category] : undefined
  if (mode === 'auto' || mode === 'approval' || mode === 'refused') return mode
  const has = (v: unknown) => Array.isArray(v) && v.includes(category)
  if (has(r.refused_categories)) return 'refused'
  if (has(r.approval_categories)) return 'approval'
  return map || Array.isArray(r.refused_categories) ? 'auto' : null
}

// ---- The accounts the brand posts from (price screen), sent with the request as `accounts` ----

export type AccountKey = 'instagram' | 'facebook' | 'youtube' | 'tiktok'
export type BrandAccounts = Partial<Record<AccountKey, string>>

export const MAX_ACCOUNT = 80

export const ACCOUNT_FIELDS: { key: AccountKey; label: string }[] = [
  { key: 'instagram', label: 'Contul de Instagram' },
  { key: 'facebook', label: 'Pagina de Facebook' },
  { key: 'youtube', label: 'Canalul de YouTube' },
  { key: 'tiktok', label: 'Contul de TikTok' },
]

/** The one place a platform id of the flow ("youtube_shorts", "instagram"…) becomes one of the four account keys. */
export function accountKeyOf(platform: string): AccountKey | null {
  const p = platform.trim().toLowerCase()
  if (p.startsWith('instagram') || p === 'ig') return 'instagram'
  if (p.startsWith('facebook') || p === 'fb') return 'facebook'
  if (p.startsWith('youtube') || p === 'yt') return 'youtube'
  if (p.startsWith('tiktok')) return 'tiktok'
  return null
}

/** The account fields for the platforms switched on, in the order of the platform chips, one per key. */
export function accountFieldsFor(platforms: string[]): { key: AccountKey; label: string }[] {
  const keys: AccountKey[] = []
  for (const p of platforms) {
    const k = accountKeyOf(p)
    if (k && !keys.includes(k)) keys.push(k)
  }
  return keys
    .map((k) => ACCOUNT_FIELDS.find((f) => f.key === k))
    .filter((f): f is { key: AccountKey; label: string } => f !== undefined)
}

/** What `accounts` sends: only the filled fields of the platforms switched on; null when there is none. */
export function accountsToSend(accounts: BrandAccounts, platforms: string[]): BrandAccounts | null {
  const out: BrandAccounts = {}
  for (const f of accountFieldsFor(platforms)) {
    const v = (accounts[f.key] ?? '').trim().slice(0, MAX_ACCOUNT)
    if (v) out[f.key] = v
  }
  return Object.keys(out).length ? out : null
}

// ---- A request that waits, kept for this browser tab so a reload finds it again ----

const SALE_KEY = 'sync-now.waiting-sale'

export interface StoredSale {
  saleId: string
  origin: Origin | null
}

export function readStoredSale(): StoredSale | null {
  try {
    const raw = window.sessionStorage.getItem(SALE_KEY)
    if (!raw) return null
    const v: unknown = JSON.parse(raw)
    if (!v || typeof v !== 'object') return null
    const o = v as Record<string, unknown>
    if (typeof o.saleId !== 'string' || !o.saleId.trim()) return null
    const origin = o.origin === 'filmed' || o.origin === 'prepared' || o.origin === 'words' ? o.origin : null
    return { saleId: o.saleId, origin }
  } catch {
    return null
  }
}

export function storeSale(s: StoredSale | null): void {
  try {
    if (s) window.sessionStorage.setItem(SALE_KEY, JSON.stringify(s))
    else window.sessionStorage.removeItem(SALE_KEY)
  } catch {
    // private window or blocked storage: the request is kept for this page only
  }
}

/** ?dev=1 shows the engineers' stand-in clips. */
export function isDevMode(): boolean {
  try {
    return new URLSearchParams(window.location.search).get('dev') === '1'
  } catch {
    return false
  }
}

// ---- The account the phone opens as: a scene's, else ?account=<id> in the address, else the server's default.
// Nothing is remembered in the browser. ----

export function accountIdFromUrl(): string | null {
  try {
    const v = new URLSearchParams(window.location.search).get('account')
    return v && v.trim() ? v.trim() : null
  } catch {
    return null
  }
}

/** "Băuturi Exemplu" -> "BE": the account's mark. */
export function initialsOf(name: string): string {
  const words = name.trim().split(/\s+/).filter(Boolean)
  const letters = words.slice(0, 2).map((w) => Array.from(w)[0] ?? '')
  return letters.join('').toLocaleUpperCase('ro-RO') || '?'
}

/** The scene asked for in the address (/?scene=<id>), or null. */
export function sceneIdFromUrl(): string | null {
  try {
    const v = new URLSearchParams(window.location.search).get('scene')
    return v && v.trim() ? v.trim() : null
  } catch {
    return null
  }
}

/** A candidate with what the screens show about it. */
export interface SongView {
  candidate: RenderedCandidate
  title: string
  artist: string | null
  tempo: number | null
  job: RenderResult | null
  /** The model's one reason, once it has arrived; replaces the feature reasons. */
  modelReason: string | null
  /** The artist's rule for this song in the category in force; null when the catalogue does not say. */
  rule?: SongRule | null
  /** From the catalogue: 'hit', 'new_release' (the launch offer applies) or 'catalogue'. */
  tier?: string | null
  /** Length of the whole song in seconds, for the song map. */
  duration?: number | null
}

/** True when the explanation came from the model and its text should replace the feature reasons. */
export function fromModel(e: ExplainResult | null | undefined): e is ExplainResult {
  return e?.status === 'done' && e.source === 'model'
}

export const MAX_UPLOAD_BYTES = 200 * 1024 * 1024

export function isFinished(job: RenderResult | undefined | null): boolean {
  return job?.status === 'done' || job?.status === 'failed'
}
