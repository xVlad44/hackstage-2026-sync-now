// Read-only calls for three console sections: requests per industry, today's figures and the tagged catalogue
// (docs/api-notes/insights.md). Every field is read defensively: a missing number is null, a missing list is [].
// The fetch is our own: src/api.ts keeps its `request` private.

import { ApiError } from '../../api'

type Obj = Record<string, unknown>

const obj = (v: unknown): Obj | null => (v !== null && typeof v === 'object' && !Array.isArray(v) ? (v as Obj) : null)
const str = (v: unknown): string | null => (typeof v === 'string' && v.trim() !== '' ? v.trim() : null)
const num = (v: unknown): number | null => (typeof v === 'number' && Number.isFinite(v) ? v : null)
/** A count that is never negative; null when the server did not send one. */
const cnt = (v: unknown): number | null => {
  const n = num(v)
  return n === null ? null : Math.max(0, Math.round(n))
}
const strList = (v: unknown): string[] =>
  Array.isArray(v) ? v.map(str).filter((s): s is string => s !== null) : []

/** The server answered but does not have this view yet: a 404, or a page instead of JSON (not restarted yet). */
export class NotAvailableError extends Error {
  constructor() {
    super('Vederea nu există încă pe server.')
    this.name = 'NotAvailableError'
  }
}

async function getJson(path: string, signal?: AbortSignal): Promise<unknown> {
  let res: Response
  try {
    res = await fetch(path, { headers: { Accept: 'application/json' }, signal })
  } catch (e) {
    if (e instanceof DOMException && e.name === 'AbortError') throw e
    throw new ApiError(0, 'Serverul nu răspunde.', null)
  }
  if (res.status === 404) throw new NotAvailableError()
  const text = await res.text()
  let body: unknown = null
  let isJson = true
  try {
    body = text ? JSON.parse(text) : null
  } catch {
    isJson = false
  }
  if (!res.ok) throw new ApiError(res.status, `Eroare ${res.status}`, body)
  if (!isJson) throw new NotAvailableError()
  return body
}

// ---------- GET /api/insights/demand ----------

export interface DemandCounts {
  issued: number
  waiting: number
  refused: number
  revoked: number
  lead: number
  /** Every request, whatever its status; never less than the sum of the parts above. */
  total: number
}

export interface DemandRow extends DemandCounts {
  id: string
  label: string
}

export interface Demand {
  /** Categories with at least one request, largest first. */
  rows: DemandRow[]
  totals: DemandCounts
  note: string | null
  /** Whether the seed script's example rows were counted; the endpoint leaves them out by default. */
  includeSeed: boolean
}

function readCounts(o: Obj | null): DemandCounts {
  const issued = cnt(o?.issued) ?? 0
  const waiting = cnt(o?.waiting) ?? 0
  const refused = cnt(o?.refused) ?? 0
  const revoked = cnt(o?.revoked) ?? 0
  const lead = cnt(o?.lead ?? o?.leads) ?? 0
  const known = issued + waiting + refused + revoked + lead
  return { issued, waiting, refused, revoked, lead, total: Math.max(cnt(o?.total) ?? 0, known) }
}

function sumCounts(rows: DemandCounts[]): DemandCounts {
  const t: DemandCounts = { issued: 0, waiting: 0, refused: 0, revoked: 0, lead: 0, total: 0 }
  for (const r of rows) {
    t.issued += r.issued
    t.waiting += r.waiting
    t.refused += r.refused
    t.revoked += r.revoked
    t.lead += r.lead
    t.total += r.total
  }
  return t
}

export function readDemand(raw: unknown): Demand {
  const o = obj(raw)
  const list: unknown[] = Array.isArray(o?.categories) ? (o.categories as unknown[]) : Array.isArray(raw) ? raw : []
  const rows = list
    .map((item): DemandRow | null => {
      const r = obj(item)
      if (!r) return null
      const id = str(r.id) ?? str(r.category)
      if (!id) return null
      return { id, label: str(r.label) ?? id, ...readCounts(r) }
    })
    .filter((r): r is DemandRow => r !== null && r.total > 0)
  // Array.prototype.sort is stable: ties keep the server's order (the form's industry list).
  rows.sort((a, b) => b.total - a.total)
  const t = obj(o?.totals)
  return {
    rows,
    totals: t ? readCounts(t) : sumCounts(rows),
    note: str(o?.note),
    includeSeed: o?.include_seed === true,
  }
}

// The pre-loaded rows are counted too (include_seed=1), as in the sales table and the customer kinds: nothing on
// screen tells them apart any more, so every figure counts them.
export async function fetchDemand(signal?: AbortSignal): Promise<Demand> {
  return readDemand(await getJson('/api/insights/demand?include_seed=1', signal))
}

// ---------- GET /api/insights/today ----------

export interface LaunchOffer {
  songId: string
  title: string
  count: number
}

export interface ExampleMoney {
  amount: number
  currency: string
}

export interface Timing {
  /** Seconds from filming to the draft, median; null when nothing was measured. */
  medianSecondsToDraft: number | null
  measuredDrafts: number | null
}

export interface Today extends Timing {
  date: string | null
  /** Whether the seed script's example rows were counted; the endpoint leaves them out by default. */
  includeSeed: boolean
  requests: number | null
  issued: number | null
  waiting: number | null
  refusedByRules: number | null
  /** Refused by a person at approval; null until the engine sends it. */
  refusedByDecision: number | null
  revoked: number | null
  leads: number | null
  /** Sum of today's drafts' example prices; null until the engine sends it. Never money received. */
  issuedTotal: ExampleMoney | null
  /** Drafts a person approved by hand: their time includes that person's wait, so it stays out of the main median. */
  approvedByLabel: Timing | null
  launchOffers: LaunchOffer[]
}

function readTiming(o: Obj | null): Timing {
  const median = num(o?.median_seconds_to_draft)
  return {
    medianSecondsToDraft: median !== null && median >= 0 ? median : null,
    measuredDrafts: cnt(o?.measured_drafts),
  }
}

function readMoney(v: unknown): ExampleMoney | null {
  const direct = num(v)
  if (direct !== null) return direct >= 0 ? { amount: direct, currency: 'EUR' } : null
  const o = obj(v)
  const amount = num(o?.amount ?? o?.total)
  if (amount === null || amount < 0) return null
  return { amount, currency: str(o?.currency) ?? 'EUR' }
}

export function readToday(raw: unknown): Today {
  const o = obj(raw)
  const offers = Array.isArray(o?.launch_offer_drafts) ? (o.launch_offer_drafts as unknown[]) : []
  const byLabel = obj(o?.approved_by_label)
  return {
    date: str(o?.date),
    includeSeed: o?.include_seed === true,
    requests: cnt(o?.requests),
    issued: cnt(o?.issued),
    waiting: cnt(o?.waiting),
    refusedByRules: cnt(o?.refused_by_rules),
    refusedByDecision: cnt(o?.refused_by_decision),
    revoked: cnt(o?.revoked),
    leads: cnt(o?.leads ?? o?.lead),
    issuedTotal: readMoney(o?.issued_total),
    ...readTiming(o),
    approvedByLabel: byLabel ? readTiming(byLabel) : null,
    launchOffers: offers
      .map((item): LaunchOffer | null => {
        const r = obj(item)
        if (!r) return null
        const songId = str(r.song_id)
        const count = cnt(r.count) ?? 0
        if (!songId || count <= 0) return null
        return { songId, title: str(r.title) ?? songId, count }
      })
      .filter((x): x is LaunchOffer => x !== null)
      .sort((a, b) => b.count - a.count),
  }
}

export async function fetchToday(signal?: AbortSignal): Promise<Today> {
  return readToday(await getJson('/api/insights/today?include_seed=1', signal))
}

// ---------- GET /api/catalogue, songs[].tags ----------

export interface SongTags {
  /** English mood words from the audio analysis. */
  moods: string[]
  tempoBpm: number | null
  tempoLabel: string | null
  energy: number | null
  energyLabel: string | null
  language: string | null
  genre: string | null
  /** Romanian words for the mood of the lyrics. */
  lyricMood: string[]
  theme: string | null
  flags: string[]
  basis: string | null
  note: string | null
}

export interface TaggedSong {
  songId: string
  title: string
  artist: string | null
  tier: string | null
  /** The server's Romanian tier name ("Lansare nouă"), when it sends one. */
  tierLabel: string | null
  /** null when the server sent no `tags` for this song. */
  tags: SongTags | null
}

export interface TaggedCatalogue {
  songs: TaggedSong[]
  /** False when no song carries `tags`: the server was not restarted with the tagging yet. */
  hasTags: boolean
  note: string | null
}

// The same cuts the engine uses (insights.md, section 5), for a song that has the number but not the label.
function tempoLabelOf(bpm: number | null): string | null {
  if (bpm === null) return null
  return bpm < 95 ? 'lent' : bpm < 120 ? 'mediu' : 'rapid'
}

function energyLabelOf(energy: number | null): string | null {
  if (energy === null) return null
  return energy < 0.65 ? 'calmă' : energy < 0.75 ? 'medie' : 'ridicată'
}

function readTags(raw: unknown): SongTags | null {
  const t = obj(raw)
  if (!t) return null
  const tempoBpm = num(t.tempo_bpm)
  const energy = num(t.energy)
  return {
    moods: strList(t.moods),
    tempoBpm: tempoBpm !== null && tempoBpm > 0 ? tempoBpm : null,
    tempoLabel: str(t.tempo_label) ?? tempoLabelOf(tempoBpm),
    energy,
    energyLabel: str(t.energy_label) ?? energyLabelOf(energy),
    language: str(t.language)?.toLowerCase() ?? null,
    genre: str(t.genre),
    lyricMood: strList(t.lyric_mood),
    theme: str(t.theme),
    flags: strList(t.flags),
    basis: str(t.basis),
    note: str(t.note),
  }
}

export function readTaggedCatalogue(raw: unknown): TaggedCatalogue {
  const o = obj(raw)
  const list: unknown[] = Array.isArray(o?.songs) ? (o.songs as unknown[]) : Array.isArray(raw) ? raw : []
  let hasTags = false
  let note: string | null = null
  const songs = list
    .map((item): TaggedSong | null => {
      const s = obj(item)
      if (!s) return null
      const songId = str(s.song_id)
      if (!songId) return null
      const tags = readTags(s.tags)
      if (tags) {
        hasTags = true
        note = note ?? tags.note
      }
      return { songId, title: str(s.title) ?? songId, artist: str(s.artist), tier: str(s.tier), tierLabel: str(s.tier_label), tags }
    })
    .filter((s): s is TaggedSong => s !== null)
  return { songs, hasTags, note }
}

export async function fetchTaggedCatalogue(signal?: AbortSignal): Promise<TaggedCatalogue> {
  return readTaggedCatalogue(await getJson('/api/catalogue', signal))
}
