// Calls for "Ce piesă e în acest clip?" (api/routes_detect.py, examples in docs/api-notes/detect.md):
//   POST /api/detect          multipart field "file", up to 200 MB, with real upload progress (XHR, like uploadClip)
//   GET  /api/detect/status   {"songs_indexed", "built_at", "building", "songs_available"}
//   POST /api/detect/rebuild  starts a refresh of the index in the background
// Every field is read defensively. A 404 or 405 means the server runs without these routes yet (not restarted).

export const MAX_BYTES = 200 * 1024 * 1024

export interface DetectMatch {
  songId: string
  title: string
  artist: string | null
  songStart: number | null
  songEnd: number | null
  clipStart: number | null
  clipEnd: number | null
  confidence: number | null
}

export interface DetectDraft {
  saleId: string | null
  licenceId: string | null
  customerName: string | null
  createdAt: string | null
}

export interface DetectOffer {
  songId: string | null
  customerKind: string | null
  total: number
  currency: string
}

export interface DetectResult {
  found: boolean
  song: DetectMatch | null
  drafts: DetectDraft[]
  hasDraft: boolean
  /** False when the server could not read the sales, so "no draft" is not known. */
  draftsChecked: boolean
  offer: DetectOffer | null
  /** False when the song is not on offer (rights not clear, or not in the catalogue): no offer is prepared. */
  offerable: boolean
  /** The song's rights state: clear, to_check, excluded, not_in_catalogue, unknown; null when nothing was found. */
  rights: string | null
  /** The same in words, as the server labels it (the screen prefers its own words for `rights`). */
  rightsLabel: string | null
  clipSeconds: number | null
  songsIndexed: number | null
}

export interface DetectStatus {
  songsIndexed: number | null
  songsAvailable: number | null
  builtAt: string | null
  building: boolean
}

export class DetectFailure extends Error {
  readonly status: number
  readonly code: string | null
  constructor(status: number, code: string | null, message: string) {
    super(message)
    this.name = 'DetectFailure'
    this.status = status
    this.code = code
  }
}

/** The server answers without these routes: it has not been restarted with them yet. */
export function isUnavailable(e: unknown): boolean {
  return e instanceof DetectFailure && (e.status === 404 || e.status === 405)
}

export function isAbort(e: unknown): boolean {
  return e instanceof DOMException && e.name === 'AbortError'
}

export function asFailure(e: unknown): DetectFailure {
  if (e instanceof DetectFailure) return e
  return new DetectFailure(0, null, 'Verificarea nu a mers. Încearcă din nou.')
}

// ---- readers ----

type Obj = Record<string, unknown>

const obj = (v: unknown): Obj | null => (v && typeof v === 'object' && !Array.isArray(v) ? (v as Obj) : null)
const str = (v: unknown): string | null => (typeof v === 'string' && v.trim() ? v : null)
const num = (v: unknown): number | null => (typeof v === 'number' && Number.isFinite(v) ? v : null)

function readMatch(raw: unknown): DetectMatch | null {
  const o = obj(raw)
  const songId = o ? str(o.song_id) : null
  if (!o || !songId) return null
  const c = num(o.confidence)
  return {
    songId,
    title: str(o.title) ?? songId,
    artist: str(o.artist),
    songStart: num(o.song_start_s),
    songEnd: num(o.song_end_s),
    clipStart: num(o.clip_start_s),
    clipEnd: num(o.clip_end_s),
    confidence: c === null ? null : Math.min(1, Math.max(0, c)),
  }
}

function readDraft(raw: unknown): DetectDraft | null {
  const o = obj(raw)
  if (!o) return null
  return {
    saleId: str(o.sale_id),
    licenceId: str(o.licence_id),
    customerName: str(o.customer_name),
    createdAt: str(o.created_at),
  }
}

function readOffer(raw: unknown): DetectOffer | null {
  const o = obj(raw)
  if (!o) return null
  const price = obj(o.price)
  const total = num(o.total) ?? num(o.amount) ?? (price ? num(price.amount) : null)
  if (total === null) return null
  return {
    songId: str(o.song_id),
    customerKind: str(o.customer_kind),
    total,
    currency: str(o.currency) ?? (price ? str(price.currency) : null) ?? 'EUR',
  }
}

export function readDetect(raw: unknown): DetectResult {
  const o = obj(raw)
  if (!o) throw new DetectFailure(200, 'bad_shape', 'Serverul a răspuns într-o formă neașteptată. Încearcă din nou.')
  const matches = Array.isArray(o.matches) ? o.matches.map(readMatch).filter((m): m is DetectMatch => m !== null) : []
  const song = readMatch(o.song) ?? (o.found === true ? matches[0] ?? null : null)
  const drafts = Array.isArray(o.drafts)
    ? o.drafts
        .map(readDraft)
        .filter((d): d is DetectDraft => d !== null)
        .sort((a, b) => (b.createdAt ?? '').localeCompare(a.createdAt ?? ''))
    : []
  const found = o.found === true && song !== null
  return {
    found,
    song: found ? song : null,
    drafts,
    hasDraft: drafts.length > 0,
    draftsChecked: o.drafts_checked !== false,
    offer: found ? readOffer(o.offer) : null,
    offerable: found && o.offerable !== false,
    rights: str(o.rights),
    rightsLabel: str(o.rights_label),
    clipSeconds: num(o.clip_seconds),
    songsIndexed: num(o.songs_indexed),
  }
}

export function readStatus(raw: unknown): DetectStatus {
  const o = obj(raw)
  // a page instead of JSON means the route is not there
  if (!o) throw new DetectFailure(404, 'not_json', 'Verificarea nu este disponibilă încă.')
  return {
    songsIndexed: num(o.songs_indexed),
    songsAvailable: num(o.songs_available),
    builtAt: str(o.built_at),
    building: o.building === true,
  }
}

// ---- transport ----

function parse(text: string): unknown {
  if (!text) return null
  try {
    return JSON.parse(text)
  } catch {
    return text
  }
}

function messageOf(body: unknown, status: number): string {
  const o = obj(body)
  if (o) {
    const d = o.detail
    if (typeof d === 'string' && d.trim()) return d
    const dd = obj(d)
    if (dd && typeof dd.message === 'string') return dd.message
    if (typeof o.message === 'string' && o.message.trim()) return o.message
  }
  if (status === 0) return 'Serverul nu răspunde. Verifică legătura cu laptopul serverului.'
  if (status === 413) return 'Fișierul este mai mare de 200 MB.'
  if (status >= 500) return 'Serverul nu a putut verifica fișierul acum. Încearcă din nou.'
  return 'Verificarea nu a mers. Încearcă alt fișier.'
}

function failure(status: number, body: unknown): DetectFailure {
  const o = obj(body)
  const code = o ? str(o.code) : null
  return new DetectFailure(status, code, messageOf(body, status))
}

async function call(method: 'GET' | 'POST', path: string, signal?: AbortSignal): Promise<unknown> {
  let res: Response
  try {
    res = await fetch(path, { method, signal, headers: { Accept: 'application/json' } })
  } catch (e) {
    if (isAbort(e)) throw e
    throw new DetectFailure(0, null, messageOf(null, 0))
  }
  const body = parse(await res.text())
  if (!res.ok) throw failure(res.status, body)
  return body
}

export async function getDetectStatus(signal?: AbortSignal): Promise<DetectStatus> {
  return readStatus(await call('GET', '/api/detect/status', signal))
}

/** Starts the rebuild; the answer carries the status with `building: true` while it runs. */
export async function rebuildIndex(signal?: AbortSignal): Promise<DetectStatus> {
  const s = readStatus(await call('POST', '/api/detect/rebuild', signal))
  return { ...s, building: true }
}

export interface DetectHooks {
  onProgress?: (loaded: number, total: number) => void
  /** The whole file has reached the server; the comparison runs now. */
  onUploaded?: () => void
}

/** POST /api/detect with the file in the multipart field "file", reporting upload progress. */
export function detectFile(file: File, hooks: DetectHooks, signal?: AbortSignal): Promise<DetectResult> {
  return new Promise<DetectResult>((resolve, reject) => {
    if (signal?.aborted) {
      reject(new DOMException('Aborted', 'AbortError'))
      return
    }
    const xhr = new XMLHttpRequest()
    xhr.open('POST', '/api/detect')
    xhr.responseType = 'text'
    xhr.setRequestHeader('Accept', 'application/json')
    xhr.upload.onprogress = (e) => {
      hooks.onProgress?.(e.loaded, e.lengthComputable && e.total > 0 ? e.total : file.size)
    }
    xhr.upload.onload = () => hooks.onUploaded?.()
    xhr.onload = () => {
      const body = parse(xhr.responseText)
      if (xhr.status >= 200 && xhr.status < 300) {
        try {
          resolve(readDetect(body))
        } catch (e) {
          reject(asFailure(e))
        }
      } else {
        reject(failure(xhr.status, body))
      }
    }
    xhr.onerror = () => reject(new DetectFailure(0, null, 'Încărcarea s-a întrerupt. Verifică legătura cu laptopul serverului.'))
    xhr.onabort = () => reject(new DOMException('Aborted', 'AbortError'))
    signal?.addEventListener('abort', () => xhr.abort(), { once: true })
    const form = new FormData()
    form.append('file', file, file.name || 'fisier')
    xhr.send(form)
  })
}
