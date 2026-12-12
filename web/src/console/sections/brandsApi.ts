// The brand list of "Branduri validate și blocate": readers for the engine's answers (the new shape, one row per
// account and artist, and today's shape, one row per typed name and scope), the transport, an example backend for
// ?mock=1 (?mock=1&mockfail=1 makes every write fail, ?mock=1&mockempty=1 starts with no rows) and one hook that
// reads the list every 5 s, the accounts every 30 s and the catalogue every minute.
// A poll that overlapped a save is dropped, so it cannot bring an old row back. While `hold` is on (a confirmation
// is open, someone is in the form) a new list waits and is shown when the hold ends.

import { useCallback, useEffect, useRef, useState } from 'react'
import { apiSource, artistKey, createMockSource } from '../data'
import type { CatalogueSong } from '../data'
import { kindLabel } from '../words'

export type BrandStatus = 'approved' | 'blocked'
export type BrandBy = 'artist' | 'label'

export const STATUS_WORD: Record<BrandStatus, string> = { approved: 'Validat', blocked: 'Blocat' }
export const BY_WORD: Record<BrandBy, string> = { artist: 'artistul', label: 'casa de discuri' }
export const SCOPE_ALL = 'all'

export const ROWS_MS = 5000
const ACCOUNTS_MS = 30_000
const CATALOGUE_MS = 60_000

export interface Account {
  account_id: string
  name: string
  customer_kind: string | null
  kind_label: string
}

export interface BrandRow {
  /** Stable key: the account (or typed name) and the artist; for today's shape, the name and the scope. */
  key: string
  account_id: string | null
  /** The name the engine stored with the row (today's shape: the typed name). */
  brand: string | null
  status: BrandStatus
  /** The artist the row belongs to; null on a row in today's shape. */
  artist: string | null
  by: BrandBy | null
  by_label: string | null
  updated_at: string | null
  from_sale_id: string | null
  /** Set only on a row in today's shape: "all" or a song id. */
  legacyScope: string | null
}

export type SaveBody =
  | { account_id: string; artist: string; status: BrandStatus | 'none'; by: 'label' }
  | { brand: string; artist: string; status: 'none'; by: 'label' }
  | { brand: string; status: 'none'; scope: string }

// ---------- readers ----------

type Obj = Record<string, unknown>

function obj(v: unknown): Obj | null {
  return v !== null && typeof v === 'object' && !Array.isArray(v) ? (v as Obj) : null
}

function text(v: unknown): string | null {
  if (typeof v === 'string') {
    const t = v.trim()
    return t ? t : null
  }
  if (typeof v === 'number' && Number.isFinite(v)) return String(v)
  return null
}

function listOf(raw: unknown, field: string): unknown[] | null {
  if (Array.isArray(raw)) return raw
  const o = obj(raw)
  return o && Array.isArray(o[field]) ? (o[field] as unknown[]) : null
}

export function readAccounts(raw: unknown): Account[] {
  const out: Account[] = []
  const seen = new Set<string>()
  for (const item of listOf(raw, 'accounts') ?? []) {
    const o = obj(item)
    const id = o ? text(o.account_id) : null
    if (!o || !id || seen.has(id)) continue
    seen.add(id)
    const kind = text(o.customer_kind)
    out.push({
      account_id: id,
      name: text(o.name) ?? id,
      customer_kind: kind,
      kind_label: text(o.kind_label) ?? (kind ? kindLabel(kind) : ''),
    })
  }
  return out
}

export function readBrands(list: unknown[]): BrandRow[] {
  const out: BrandRow[] = []
  const seen = new Set<string>()
  for (const item of list) {
    const o = obj(item)
    if (!o) continue
    const status = o.status
    if (status !== 'approved' && status !== 'blocked') continue
    const account_id = text(o.account_id)
    const brand = text(o.brand) ?? text(o.name)
    if (!account_id && !brand) continue
    const artist = text(o.artist)
    const legacyScope = artist ? null : (text(o.scope) ?? SCOPE_ALL)
    const who = account_id ? `a:${account_id}` : `n:${artistKey(brand ?? '')}`
    const key = artist ? `${who}|${artistKey(artist)}` : `${who}|s:${legacyScope}`
    if (seen.has(key)) continue
    seen.add(key)
    out.push({
      key,
      account_id,
      brand,
      status,
      artist,
      by: o.by === 'artist' || o.by === 'label' ? o.by : null,
      by_label: text(o.by_label),
      updated_at: text(o.updated_at),
      from_sale_id: text(o.from_sale_id),
      legacyScope,
    })
  }
  return out
}

// ---------- transport ----------

export class BrandsError extends Error {
  readonly status: number
  constructor(status: number, message: string) {
    super(message)
    this.name = 'BrandsError'
    this.status = status
  }
}

function messageOf(body: unknown, status: number, missing: string): string {
  const o = obj(body)
  if (o) {
    const d = obj(o.detail)
    const dm = d ? text(d.message) : null
    if (dm) return dm
    // FastAPI's own "Not Found" or "Method Not Allowed" are English and say nothing to the label.
    if (typeof o.detail === 'string' && o.detail.trim() && status !== 404 && status !== 405) return o.detail.trim()
    if (Array.isArray(o.detail)) return 'Serverul nu a înțeles cererea.'
    const m = text(o.message)
    if (m) return m
  }
  if (status === 404 || status === 405) return missing
  return `Serverul a răspuns cu eroarea ${status}.`
}

async function call(
  method: 'GET' | 'PUT',
  path: string,
  opts: { body?: unknown; signal?: AbortSignal; timeoutMs: number; missing: string },
): Promise<unknown> {
  const ctl = new AbortController()
  const outer = opts.signal
  const stop = () => ctl.abort()
  outer?.addEventListener('abort', stop)
  const timer = window.setTimeout(stop, opts.timeoutMs)
  const headers: Record<string, string> = { Accept: 'application/json' }
  const init: RequestInit = { method, headers, signal: ctl.signal }
  if (opts.body !== undefined) {
    headers['Content-Type'] = 'application/json'
    init.body = JSON.stringify(opts.body)
  }
  try {
    let res: Response
    try {
      res = await fetch(path, init)
    } catch {
      if (outer?.aborted) throw new DOMException('aborted', 'AbortError')
      throw new BrandsError(0, 'Serverul nu răspunde.')
    }
    const raw = await res.text()
    let parsed: unknown = raw
    try {
      parsed = raw ? JSON.parse(raw) : null
    } catch {
      // not JSON; keep the text
    }
    if (!res.ok) throw new BrandsError(res.status, messageOf(parsed, res.status, opts.missing))
    return parsed
  } finally {
    window.clearTimeout(timer)
    outer?.removeEventListener('abort', stop)
  }
}

export function errorText(e: unknown): string {
  if (e instanceof BrandsError) return e.message
  return 'Serverul nu răspunde.'
}

function isAbort(e: unknown): boolean {
  return e instanceof DOMException && e.name === 'AbortError'
}

// ---------- backends ----------

export interface BrandsBackend {
  rows(artist: string | null, signal: AbortSignal): Promise<BrandRow[]>
  accounts(): Promise<Account[]>
  catalogue(): Promise<CatalogueSong[]>
  /** The list after the write, or null when the answer had none (the caller reads it again). */
  save(body: SaveBody): Promise<BrandRow[] | null>
}

export const liveBackend: BrandsBackend = {
  rows: async (artist, signal) => {
    const path = artist ? `/api/rules?artist=${encodeURIComponent(artist)}` : '/api/rules'
    const raw = await call('GET', path, { signal, timeoutMs: 6000, missing: 'Serverul nu are încă lista de branduri.' })
    const list = listOf(obj(raw)?.brands ?? raw, 'brands')
    if (!list) throw new BrandsError(200, 'Serverul a răspuns fără lista de branduri.')
    return readBrands(list)
  },
  accounts: async () =>
    readAccounts(await call('GET', '/api/accounts', { timeoutMs: 6000, missing: 'Serverul nu are încă lista de conturi.' })),
  catalogue: () => apiSource.catalogue(),
  save: async (body) => {
    const raw = await call('PUT', '/api/brands', { body, timeoutMs: 8000, missing: 'Serverul nu are încă lista de branduri.' })
    const list = listOf(raw, 'brands')
    return list ? readBrands(list) : null
  },
}

const MOCK_ACCOUNTS: [string, string, string][] = [
  ['bauturi_exemplu', 'Băuturi Exemplu', 'local_brand'],
  ['cafeneaua_exemplu', 'Cafeneaua Exemplu', 'local_brand'],
  ['cote_exemplu', 'Cote Exemplu', 'local_brand'],
  ['pariuri_exemplu', 'Pariuri Exemplu', 'local_brand'],
  ['agentia_exemplu', 'Agenția Exemplu', 'agency'],
  ['festival_exemplu', 'Festival Exemplu', 'festival_sponsor'],
  ['creator_exemplu', 'Creator Exemplu', 'creator_brand_deal'],
]

// account, stored name, artist, status, by, minutes ago, request
const MOCK_ROWS: [string, string, string, BrandStatus, BrandBy, number, string | null][] = [
  ['pariuri_exemplu', 'Pariuri Exemplu', 'Ana Exemplu', 'approved', 'label', 3, 'S-0104'],
  ['cote_exemplu', 'Cote Exemplu', 'Ana Exemplu', 'blocked', 'artist', 25, 'S-0101'],
  ['cafeneaua_exemplu', 'Cafeneaua Exemplu', 'Trupa Demo', 'approved', 'artist', 62, 'S-0097'],
  ['festival_exemplu', 'Festival Exemplu', 'DJ Probă', 'approved', 'label', 130, null],
  ['agentia_exemplu', 'Agenția Exemplu', 'Ana Exemplu', 'approved', 'label', 190, 'S-0090'],
  ['bauturi_exemplu', 'Băuturi Exemplu', 'Trupa Demo', 'blocked', 'label', 300, null],
  ['creator_exemplu', 'Creator Exemplu', 'DJ Probă', 'approved', 'artist', 1440, 'S-0071'],
  ['magazinul_exemplu', 'Magazinul Exemplu', 'Trupa Demo', 'blocked', 'label', 1570, null],
  ['pariuri_exemplu', 'Pariuri Exemplu', 'Trupa Demo', 'blocked', 'artist', 1680, 'S-0066'],
  ['cafeneaua_exemplu', 'Cafeneaua Exemplu', 'Ana Exemplu', 'approved', 'label', 1800, null],
  ['bauturi_exemplu', 'Băuturi Exemplu', 'DJ Probă', 'approved', 'artist', 2880, 'S-0052'],
  ['festival_exemplu', 'Festival Exemplu', 'Ana Exemplu', 'approved', 'artist', 3060, 'S-0049'],
  ['creator_exemplu', 'Creator Exemplu', 'Trupa Demo', 'approved', 'label', 4320, null],
  ['cote_exemplu', 'Cote Exemplu', 'DJ Probă', 'blocked', 'label', 5760, 'S-0031'],
]

const delay = <T,>(v: T, ms = 250) => new Promise<T>((r) => window.setTimeout(() => r(v), ms))

/** Example rows kept in memory while the page is open. Nothing is sent anywhere. */
export function createMockBackend(opts: { failWrites?: boolean; empty?: boolean } = {}): BrandsBackend {
  const now = Date.now()
  const accounts: Account[] = MOCK_ACCOUNTS.map(([account_id, name, kind]) => ({
    account_id,
    name,
    customer_kind: kind,
    kind_label: kindLabel(kind),
  }))
  let raw: Obj[] = opts.empty
    ? []
    : MOCK_ROWS.map(([account_id, brand, artist, status, by, ago, sale]) => ({
        account_id,
        brand,
        artist,
        status,
        by,
        updated_at: new Date(now - ago * 60_000).toISOString(),
        from_sale_id: sale,
      }))
  const songs = createMockSource().catalogue()

  return {
    rows: (artist) =>
      delay(readBrands(artist ? raw.filter((r) => artistKey(String(r.artist)) === artistKey(artist)) : raw)),
    accounts: () => delay(accounts),
    catalogue: () => songs,
    save: async (body) => {
      await delay(null, 400)
      if (opts.failWrites) throw new BrandsError(422, 'Exemplu de eroare: serverul nu a salvat schimbarea.')
      if (!('artist' in body)) return readBrands(raw)
      const id = 'account_id' in body ? body.account_id : null
      const same = (r: Obj) =>
        artistKey(String(r.artist)) === artistKey(body.artist) &&
        (id ? r.account_id === id : artistKey(String(r.brand)) === artistKey('brand' in body ? body.brand : ''))
      raw = raw.filter((r) => !same(r))
      if (body.status !== 'none' && id) {
        const acc = accounts.find((a) => a.account_id === id)
        if (!acc) throw new BrandsError(422, 'Contul ales nu mai există. Alege un cont din listă.')
        raw = [
          {
            account_id: id,
            brand: acc.name,
            artist: body.artist,
            status: body.status,
            by: 'label',
            updated_at: new Date().toISOString(),
            from_sale_id: null,
          },
          ...raw,
        ]
      }
      return readBrands(raw)
    },
  }
}

// ---------- the hook ----------

export interface BrandsData {
  rows: BrandRow[] | null
  rowsError: string | null
  accounts: Account[] | null
  accountsError: string | null
  songs: CatalogueSong[] | null
  songsError: string | null
  retrying: boolean
  retry: () => void
  /** Writes, then shows the engine's list; throws with the server's words when it refused. */
  save: (body: SaveBody) => Promise<void>
}

export function useBrandsData(backend: BrandsBackend, artist: string | null, hold: boolean): BrandsData {
  const [rows, setRows] = useState<BrandRow[] | null>(null)
  const [rowsError, setRowsError] = useState<string | null>(null)
  const [accounts, setAccounts] = useState<Account[] | null>(null)
  const [accountsError, setAccountsError] = useState<string | null>(null)
  const [songs, setSongs] = useState<CatalogueSong[] | null>(null)
  const [songsError, setSongsError] = useState<string | null>(null)
  const [attempt, setAttempt] = useState(0)
  const [retrying, setRetrying] = useState(false)

  const writes = useRef(0)
  const lastJson = useRef('')
  const holdRef = useRef(hold)
  const waiting = useRef<BrandRow[] | null>(null)

  const show = useCallback((next: BrandRow[]) => {
    const json = JSON.stringify(next)
    if (json === lastJson.current) return
    lastJson.current = json
    setRows(next)
  }, [])

  // A list that arrived during the hold is shown as soon as it ends.
  useEffect(() => {
    holdRef.current = hold
    if (!hold && waiting.current) {
      const next = waiting.current
      waiting.current = null
      show(next)
    }
  }, [hold, show])

  useEffect(() => {
    let alive = true
    let timer: number | undefined
    let ctl: AbortController | null = null
    const loop = async () => {
      const writesAtStart = writes.current
      ctl = new AbortController()
      try {
        const next = await backend.rows(artist, ctl.signal)
        if (!alive) return
        // A save ran while this was on the way: its answer is newer than this list.
        if (writesAtStart === writes.current) {
          if (holdRef.current) waiting.current = next
          else show(next)
        }
        setRowsError(null)
      } catch (e) {
        if (!alive || isAbort(e)) return
        setRowsError(errorText(e))
      } finally {
        if (alive) {
          setRetrying(false)
          timer = window.setTimeout(() => void loop(), ROWS_MS)
        }
      }
    }
    void loop()
    return () => {
      alive = false
      window.clearTimeout(timer)
      ctl?.abort()
    }
  }, [backend, artist, attempt, show])

  useEffect(() => {
    let alive = true
    let timer: number | undefined
    const loop = async () => {
      try {
        const next = await backend.accounts()
        if (!alive) return
        setAccounts((prev) => (prev && JSON.stringify(prev) === JSON.stringify(next) ? prev : next))
        setAccountsError(null)
      } catch (e) {
        if (alive) setAccountsError(errorText(e))
      } finally {
        if (alive) timer = window.setTimeout(() => void loop(), ACCOUNTS_MS)
      }
    }
    void loop()
    return () => {
      alive = false
      window.clearTimeout(timer)
    }
  }, [backend, attempt])

  useEffect(() => {
    let alive = true
    let timer: number | undefined
    const loop = async () => {
      try {
        const next = await backend.catalogue()
        if (!alive) return
        setSongs((prev) => (prev && JSON.stringify(prev) === JSON.stringify(next) ? prev : next))
        setSongsError(null)
      } catch {
        if (alive) setSongsError('Catalogul nu a putut fi citit de la server.')
      } finally {
        if (alive) timer = window.setTimeout(() => void loop(), CATALOGUE_MS)
      }
    }
    void loop()
    return () => {
      alive = false
      window.clearTimeout(timer)
    }
  }, [backend, attempt])

  const retry = useCallback(() => {
    setRetrying(true)
    setAttempt((n) => n + 1)
  }, [])

  const save = useCallback(
    async (body: SaveBody): Promise<void> => {
      writes.current++
      let next: BrandRow[] | null
      try {
        next = await backend.save(body)
      } finally {
        writes.current++
      }
      if (next) {
        waiting.current = null
        show(next)
      } else {
        // An answer without the list: read it again rather than guess.
        setAttempt((n) => n + 1)
      }
    },
    [backend, show],
  )

  return { rows, rowsError, accounts, accountsError, songs, songsError, retrying, retry, save }
}
