// Readers for the results screen: what the engine's answers say about the industry, the cut's place in the song
// and the edit's cut points. Every field is read defensively: older answers and saved rehearsal runs lack some.

import type { Choice, CutSpec, RenderResult } from '../../api'
import type { MatchMeta } from '../contracts'
import { clips } from '../format'

type Obj = Record<string, unknown>
const isObj = (v: unknown): v is Obj => typeof v === 'object' && v !== null && !Array.isArray(v)
const num = (v: unknown): number | null => (typeof v === 'number' && Number.isFinite(v) ? v : null)
const str = (v: unknown): string | null => (typeof v === 'string' && v.trim() ? v.trim() : null)

// ---- time and counts ----

/** 63.7 -> "1:03" */
export function mss(seconds: number): string {
  const s = Math.max(0, Math.floor(seconds))
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`
}

/** Romanian counted noun: 1 tăietură, 7 tăieturi, 20 de tăieturi. */
export function countRo(n: number, one: string, many: string): string {
  if (n === 1) return `1 ${one}`
  const tail = n % 100
  return n >= 20 && (tail === 0 || tail >= 20) ? `${n} de ${many}` : `${n} ${many}`
}

// ---- the artist's rule, in words ----

/** The quiet line for a song in the category in force; nothing for an automatic draft. */
export function ruleWords(rule: 'auto' | 'approval' | 'refused' | null | undefined): string | null {
  if (rule === 'approval') return 'Cu acordul artistului'
  if (rule === 'refused') return 'Artistul nu acceptă această categorie'
  return null
}

// ---- the industry ----

export type CategoryWho = 'customer' | 'detected' | 'sent'

export interface CategoryView {
  /** The industry in force for the price and the licence; null when none is known yet. */
  inForce: string | null
  label: string | null
  who: CategoryWho | null
  why: string | null
  /** Label of the industry the customer sent first, when the clip beat it. */
  conflictFrom: string | null
  /** True while the customer has to choose before going on to the price. */
  needsChoice: boolean
  askReason: 'low_confidence' | 'no_signal' | null
  /** What the doubt rests on: the customer's words, the clip, or nothing said. */
  askBasis: 'words' | 'clip' | null
  suggestions: Choice[]
  all: Choice[]
  /** A saved rehearsal run: its words must not read as worked out now. */
  pinned: boolean
}

// The customer's pick per match answer. Kept outside the component so it survives leaving the screen and coming
// back (the flow unmounts the results while the price is shown); a new match is a new object and starts clean.
const picks = new WeakMap<object, string>()

export function rememberPick(meta: MatchMeta | null, id: string): void {
  if (meta && typeof meta === 'object') picks.set(meta, id)
}

export function readCategory(meta: MatchMeta | null, category: string | null, categories: Choice[]): CategoryView | null {
  if (!meta || typeof meta !== 'object') return null
  const all = (Array.isArray(categories) ? categories : []).filter(
    (c): c is Choice => isObj(c) && typeof c.value === 'string' && c.value !== '' && typeof c.label === 'string',
  )
  const detected = isObj(meta.detected) ? meta.detected : null
  const confirm = isObj(meta.confirm) ? meta.confirm : null
  const suggestionsRaw = confirm && Array.isArray(confirm.suggestions) ? confirm.suggestions : []
  const labelOf = (id: string): string => {
    const fromList = all.find((c) => c.value === id)?.label
    if (fromList) return fromList
    for (const s of suggestionsRaw) {
      if (isObj(s) && s.id === id && str(s.label)) return str(s.label) as string
    }
    return (detected && detected.id === id ? str(detected.label) : null) ?? id
  }
  const suggestions: Choice[] = []
  for (const s of suggestionsRaw) {
    const id = isObj(s) ? str(s.id) : null
    if (id && !suggestions.some((c) => c.value === id)) suggestions.push({ value: id, label: labelOf(id) })
  }

  const used = str(meta.categoryUsed)
  const given = str(category)
  const picked = picks.get(meta) ?? null
  const detectedId = detected ? str(detected.id) : null
  // An answer from before the engine detected the industry says nothing about it: show nothing new.
  // (Since 12 Dec the engine always sends category_used, "other" when nothing could be told.)
  if (!used && !picked && !detected && confirm?.needed !== true) return null
  const inForce = picked ?? given ?? used

  let who: CategoryWho | null = null
  if (picked || (given && used && given !== used)) who = 'customer'
  else if (inForce && inForce === detectedId && detected?.source) who = 'detected'
  else if (inForce) who = 'sent'

  const conflict = isObj(meta.categoryConflict) ? meta.categoryConflict : null
  const conflictSent = conflict ? str(conflict.sent) : null
  const conflictFrom =
    who === 'detected' && conflictSent && conflict && str(conflict.detected) === inForce ? labelOf(conflictSent) : null

  // "other" that nobody chose means nothing could be told: ask, even if an answer forgot to say so
  const nothingTold = inForce === 'other' && detectedId !== 'other'
  const needsChoice = who !== 'customer' && (confirm?.needed === true || !inForce || nothingTold)
  const reason = confirm ? confirm.reason : null
  const basis = confirm ? confirm.basis : null

  return {
    askBasis: basis === 'words' || basis === 'clip' ? basis : null,
    inForce,
    label: inForce ? labelOf(inForce) : null,
    who,
    why: who === 'detected' && detected ? str(detected.why) : null,
    conflictFrom,
    needsChoice,
    askReason: reason === 'low_confidence' || reason === 'no_signal' ? reason : null,
    suggestions,
    all,
    pinned: meta.pinned === true,
  }
}

// ---- the cut's place in the song ----

const SECTION_WORD: Record<string, string> = {
  intro: 'Intro',
  verse: 'Strofă',
  strofă: 'Strofă',
  strofa: 'Strofă',
  chorus: 'Refren',
  refren: 'Refren',
  bridge: 'Punte',
  punte: 'Punte',
  outro: 'Final',
  final: 'Final',
}

/**
 * The section(s) the cut lies in, in Romanian: "Refren", "Strofă, apoi refren". CutSpec has no section field
 * today, so this reads one if the engine adds it (`section`, `section_label`, `sections`) and otherwise the start
 * of the cutter's reason ("strofă, apoi refren, 4 măsuri; începe pe timpul unu ...").
 */
export function sectionOf(cut: unknown): string | null {
  if (!isObj(cut)) return null
  const words: string[] = []
  const add = (raw: unknown) => {
    const w = typeof raw === 'string' ? SECTION_WORD[raw.trim().toLowerCase()] : undefined
    if (w && words[words.length - 1] !== w) words.push(w)
  }
  add(cut.section)
  if (!words.length) add(cut.section_label)
  if (!words.length && Array.isArray(cut.sections)) {
    for (const s of cut.sections) add(isObj(s) ? s.label : s)
  }
  if (!words.length && typeof cut.reason === 'string') {
    const head = cut.reason.split(';')[0] ?? ''
    for (const part of head.split(/,\s*apoi\s+/i)) add(part.split(',')[0])
  }
  if (!words.length) return null
  return words.map((w, i) => (i === 0 ? w : w.toLowerCase())).slice(0, 3).join(', apoi ')
}

export interface CutPlace {
  start: number
  end: number
  section: string | null
  /** Seconds of the whole song, or null when unknown. */
  duration: number | null
}

export function cutPlace(cut: CutSpec | null | undefined, duration: number | null | undefined): CutPlace | null {
  if (!isObj(cut)) return null
  const start = num(cut.start)
  const end = num(cut.end)
  if (start === null || end === null || end <= start || start < 0) return null
  const d = num(duration)
  return { start, end, section: sectionOf(cut), duration: d !== null && d > 0 ? Math.max(d, end) : null }
}

// ---- where the edit cuts ----

export type MarkKind = 'shots' | 'beats' | 'downbeats'

export interface Marks {
  times: number[]
  kind: MarkKind
  /** How many there are; more than `times` holds when a dense beat grid was thinned out for the row. */
  total: number
  /** Length of the rendered edit in seconds; 0 when unknown (the player then tells it). */
  length: number
}

const MAX_BEAT_DOTS = 32

function clean(list: unknown, length: number): number[] {
  if (!Array.isArray(list)) return []
  const out: number[] = []
  const sorted = list
    .map(num)
    .filter((t): t is number => t !== null && t > 0.05 && (length <= 0 || t < length - 0.05))
    .sort((a, b) => a - b)
  for (const t of sorted) {
    const last = out[out.length - 1]
    if (last === undefined || t - last > 0.12) out.push(t)
  }
  return out
}

/** The edit's cut points: where one shot of the render ends and the next starts; else the cut's beats. */
export function cutMarks(job: RenderResult | null | undefined, cut: CutSpec | null | undefined): Marks {
  const j: Obj = isObj(job) ? job : {}
  const c: Obj = isObj(cut) ? cut : {}
  const rawLength = num(j.duration) ?? num(c.length) ?? 0
  const length = rawLength > 0 ? rawLength : 0
  const shots = Array.isArray(j.shots) ? j.shots : []
  const fromShots = clean(
    shots.map((s) => (isObj(s) ? s.dst_start : null)),
    length,
  )
  if (fromShots.length) return { times: fromShots, kind: 'shots', total: fromShots.length, length }
  const beats = clean(c.beats, length)
  if (beats.length && beats.length <= MAX_BEAT_DOTS) return { times: beats, kind: 'beats', total: beats.length, length }
  const downbeats = clean(c.downbeats, length)
  if (downbeats.length) return { times: downbeats, kind: 'downbeats', total: downbeats.length, length }
  // a dense grid and no downbeats: every k-th beat, so the dots stay apart
  const step = Math.max(1, Math.ceil(beats.length / MAX_BEAT_DOTS))
  return { times: beats.filter((_, i) => i % step === 0), kind: 'beats', total: beats.length, length }
}

/**
 * The line under the video. The engine's own edit is said plainly: a one-take clip is cut on the beat grid from
 * its liveliest parts; a clip with three or more shots of its own ("multishot") keeps them and moves the changes
 * onto beats.
 */
export function marksCaption(m: Marks, mode?: string | null, parts?: number | null): string {
  const n = m.total
  // Several clips joined into one: their seams are shot changes, moved onto beats like any other.
  if (typeof parts === 'number' && parts > 1) {
    return `Montaj automat din ${clips(parts)}: schimbările de cadru mutate pe bătăi`
  }
  if (mode === 'multishot') return 'Montaj automat: schimbările de cadru mutate pe bătăi'
  if (m.kind === 'shots') {
    const cuts = n === 1 ? 'o tăietură pe bătaie' : `${countRo(n, 'tăietură', 'tăieturi')} pe bătăi`
    return `Montaj automat: ${cuts}, din cele mai vii momente ale clipului`
  }
  if (m.kind === 'downbeats') return `${countRo(n, 'timp tare', 'timpi tari')} ai piesei în clip`
  return n === 1 ? 'O bătaie a piesei în clip' : `${countRo(n, 'bătaie', 'bătăi')} ale piesei în clip`
}
