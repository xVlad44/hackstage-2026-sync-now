// "Regulile artiștilor": per song and category, a draft is issued at once (Automat), waits for agreement (Doar cu
// acord) or is refused (Niciodată); plus the artist's own example price per song. The label administers these rules
// here on the artists' behalf; the artist changes them from the artist console. Reads and writes /api/rules
// (docs/artist-controls-api.md) through the shared feed in rulesApi.ts. A cell or price field that is being used or
// saved keeps what the person sees until they leave it. Every rule change says what changed, old and new, for 8
// seconds with "Anulează", which writes the old value back; the bulk change asks first, says how many songs lose a
// different rule, and its undo restores the snapshot it replaced.
// With category groups (GET /api/options -> category_groups) the columns are the groups: a closed group is one
// column whose cell sums up the song's rules in it (a shape and a count per rule), and its header button opens it
// in place into its category columns, which are compact (the three choices stacked) so that the grid fits 1440
// with "Categorii sensibile" open. Without groups (an older server) the grid is the flat one, unchanged.
// ?mock=1 reads and writes the example backend in rulesApi.ts.

import { useCallback, useEffect, useId, useMemo, useRef, useState } from 'react'
import type { FocusEvent, KeyboardEvent } from 'react'
import { isMock } from '../../api'
import { plural } from '../words'
import type { SectionProps } from './types'
import {
  MODES,
  MODE_LABEL,
  PRICE_MAX,
  PRICE_MIN,
  currentRules,
  errorText,
  retryRules,
  saveAllRules,
  saveSongRules,
  startMockRules,
  textKey,
  useCategoryGroups,
  useRulesFeed,
} from './rulesApi'
import type { Category, Mode, SongRules } from './rulesApi'
import { Busy, Note, Shape, ShapeRadios, Toast, omit, useFlash } from './rulesParts'
import type { RadioOption } from './rulesParts'
import './rules.css'

// The categories a label looks at first: betting, alcohol, tobacco, politics (ids from GET /api/rules).
const SENSITIVE = ['betting', 'alcohol', 'tobacco', 'politics']
const FIRST_SONGS = 12
const UNDO_MS = 8000
const RESULT_MS = 5000

const nf = new Intl.NumberFormat('ro-RO')
const songsWord = (n: number) => `${nf.format(n)} ${plural(n, 'piesă', 'piese', 'de piese')}`
const categoriesWord = (n: number) => `${nf.format(n)} ${plural(n, 'categorie', 'categorii', 'de categorii')}`
const cellKey = (songId: string, cat: string) => `${songId}|${cat}`

const RIGHTS_LINE: Record<string, string> = {
  to_check: 'Drepturi de verificat',
  excluded: 'Scoasă din catalog',
}

const MEANING: Record<Mode, string> = {
  auto: 'draftul de licență se emite pe loc',
  approval: 'cererea așteaptă acordul în consolă',
  refused: 'cererea e refuzată pe loc, cu regula numită',
}

type SongRef = Pick<SongRules, 'song_id' | 'title'>

/** A group as the grid shows it: its categories that the rules list carries, in the group's order. */
interface GroupCols {
  id: string
  label: string
  sensitive: boolean
  description: string | null
  cats: Category[]
}

function readMockFail(): boolean {
  try {
    return new URLSearchParams(window.location.search).get('mockfail') === '1'
  } catch {
    return false
  }
}

/** One cell to write back on "Anulează": the song, and the rule it had before. */
interface Restore {
  songId: string
  title: string
  from: Mode
}

interface ToastState {
  /** A new change makes a new toast; the result of its undo keeps the same one. */
  id: number
  text: string
  cat: Category | null
  /** Cells to write back; empty: nothing to undo. */
  restore: Restore[]
  phase: 'offer' | 'undoing' | 'result'
}

function priceText(s: SongRules): string {
  return s.price.source === 'artist' && s.price.base !== null ? String(s.price.base) : ''
}

function parsePrice(t: string): number | null | 'bad' {
  const v = t.replace(/\s+/g, '')
  if (!v) return null
  if (!/^\d+$/.test(v)) return 'bad'
  const n = Number(v)
  return n >= PRICE_MIN && n <= PRICE_MAX ? n : 'bad'
}

/** Ctrl+Z on a Mac is Cmd+Z. */
const undoKeys = typeof navigator !== 'undefined' && /Mac|iPhone|iPad/.test(navigator.platform || navigator.userAgent) ? '⌘Z' : 'Ctrl+Z'

export default function RulesSection({ artist }: SectionProps) {
  // ?mock=1: the example backend answers instead of the server (turned on before the feed's first read).
  const [mock] = useState(() => {
    const m = isMock()
    if (m) startMockRules(readMockFail())
    return m
  })
  const feed = useRulesFeed(true)
  const data = feed.data
  const groupInfo = useCategoryGroups(mock)
  const uid = useId()

  const [query, setQuery] = useState('')
  const [allCats, setAllCats] = useState(false)
  const [allSongs, setAllSongs] = useState(false)
  // Cells being saved, and the one cell in use (its value is held while it has focus).
  const [pending, setPending] = useState<Record<string, { mode: Mode; token: number }>>({})
  const [held, setHeld] = useState<{ key: string; mode: Mode | null } | null>(null)
  const [cellMsgs, showCellMsg] = useFlash()
  // Price fields being typed in (base: what the field showed when the person started), and being saved.
  const [drafts, setDrafts] = useState<Record<string, { text: string; base: string }>>({})
  const [priceSaving, setPriceSaving] = useState<Record<string, { text: string; token: number }>>({})
  const [priceMsgs, showPriceMsg] = useFlash()
  const [bulkCat, setBulkCat] = useState('')
  const [bulkMode, setBulkMode] = useState<Mode>('approval')
  const [bulkAsk, setBulkAsk] = useState(false)
  const [bulkBusy, setBulkBusy] = useState(false)
  const [bulkMsg, setBulkMsg] = useState('')
  const [announce, setAnnounce] = useState('')
  const [toast, setToast] = useState<ToastState | null>(null)
  const tokens = useRef(0)
  const toastIds = useRef(0)
  const latest = useRef<Record<string, number>>({})
  const confirmRef = useRef<HTMLButtonElement>(null)
  const applyRef = useRef<HTMLButtonElement>(null)

  useEffect(() => {
    if (bulkAsk) confirmRef.current?.focus()
  }, [bulkAsk])

  const modeLabels = data?.modeLabels
  const modeLabel = useCallback((m: Mode | null) => (m ? modeLabels?.[m] ?? MODE_LABEL[m] : 'fără regulă'), [modeLabels])
  const modeOptions = useMemo<RadioOption<Mode>[]>(
    () => MODES.map((id) => ({ id, label: modeLabels?.[id] ?? MODE_LABEL[id], shape: id })),
    [modeLabels],
  )

  const categories = data?.categories
  const { first, rest } = useMemo(() => {
    const cats = categories ?? []
    const sensitive = SENSITIVE.map((id) => cats.find((c) => c.id === id)).filter((c): c is Category => c !== undefined)
    const head = sensitive.length ? sensitive : cats.slice(0, 4)
    return { first: head, rest: cats.filter((c) => !head.includes(c)) }
  }, [categories])
  const allCategories = useMemo(() => [...first, ...rest], [first, rest])
  const columns = allCats ? allCategories : first

  // The grouped layout, when the server sends groups: every group with at least one category the rules carry,
  // then the categories in no group ("Altele"), each a plain column.
  const layout = useMemo(() => {
    if (!groupInfo || !categories?.length) return null
    const optLabel = new Map(groupInfo.categories.map((c) => [c.id, c.label] as const))
    const named = (c: Category): Category => {
      const l = optLabel.get(c.id)
      return c.label === c.id && l ? { id: c.id, label: l } : c
    }
    const byId = new Map(categories.map((c) => [c.id, named(c)] as const))
    const used = new Set<string>()
    const groups: GroupCols[] = []
    for (const g of groupInfo.groups) {
      const cats = g.categoryIds
        .map((id) => byId.get(id))
        .filter((c): c is Category => c !== undefined && !used.has(c.id))
      cats.forEach((c) => used.add(c.id))
      if (cats.length) groups.push({ id: g.id, label: g.label, sensitive: g.sensitive, description: g.description, cats })
    }
    if (!groups.length) return null
    return { groups, loose: categories.filter((c) => !used.has(c.id)).map(named) }
  }, [groupInfo, categories])

  // Open groups: "Categorii sensibile" (every group the server marks sensitive) until the person opens or closes one.
  const [openGroups, setOpenGroups] = useState<Set<string> | null>(null)
  const opened = useMemo(
    () => openGroups ?? new Set((layout?.groups ?? []).filter((g) => g.sensitive).map((g) => g.id)),
    [openGroups, layout],
  )
  const toggleGroup = (id: string) =>
    setOpenGroups((prev) => {
      const next = new Set(prev ?? opened)
      if (next.has(id)) next.delete(id)
      else next.add(id)
      return next
    })
  const allOpen = !!layout && layout.groups.every((g) => opened.has(g.id))
  const shownCats = layout
    ? layout.groups.reduce((n, g) => n + (opened.has(g.id) ? g.cats.length : 0), 0) + layout.loose.length
    : columns.length

  const songs = data?.songs
  const artistKey = textKey(artist ?? '')
  const q = textKey(query)
  const ofArtist = useMemo(
    () => (songs ?? []).filter((s) => !artistKey || textKey(s.artist).includes(artistKey)),
    [songs, artistKey],
  )
  const filtered = useMemo(
    () => (q ? ofArtist.filter((s) => textKey(s.title).includes(q) || textKey(s.artist).includes(q)) : ofArtist),
    [ofArtist, q],
  )
  const visible = allSongs ? filtered : filtered.slice(0, FIRST_SONGS)
  const hidden = filtered.length - visible.length
  const bulkCategory =
    allCategories.find((c) => c.id === bulkCat) ?? layout?.groups.find((g) => g.sensitive)?.cats[0] ?? first[0] ?? null

  // Songs the bulk change would move off a different rule, by the rule they have now.
  const losing = useMemo(() => {
    const by: Record<Mode, number> = { auto: 0, approval: 0, refused: 0 }
    let n = 0
    if (bulkCategory) {
      for (const s of filtered) {
        const now = s.categories[bulkCategory.id]
        if (now && now !== bulkMode) {
          by[now] += 1
          n += 1
        }
      }
    }
    return { n, by }
  }, [filtered, bulkCategory, bulkMode])

  // ---------- the toast ----------

  const offer = (text: string, cat: Category | null, restore: Restore[]) => {
    const id = ++toastIds.current
    setToast({ id, text, cat, restore, phase: restore.length ? 'offer' : 'result' })
    setAnnounce(restore.length ? `${text} Poți anula în 8 secunde, cu butonul Anulează sau ${undoKeys}.` : text)
  }

  const settle = (id: number, text: string) => {
    setToast((t) => (t && t.id === id ? { ...t, text, restore: [], phase: 'result' } : t))
    setAnnounce(text)
  }

  const closeToast = useCallback(() => setToast(null), [])

  // ---------- cells ----------

  /** Saves one cell. `from` is what the cell showed before; `undoOf` is the toast this write undoes. */
  const pick = (s: SongRef, c: Category, mode: Mode, from: Mode | null, undoOf: number | null = null) => {
    const k = cellKey(s.song_id, c.id)
    const token = ++tokens.current
    latest.current[k] = token
    setPending((p) => ({ ...p, [k]: { mode, token } }))
    setHeld((h) => (h && h.key === k ? { key: k, mode } : h))
    saveSongRules(s.song_id, { categories: { [c.id]: mode } })
      .then(() => {
        if (latest.current[k] !== token) return
        if (undoOf !== null) {
          settle(undoOf, `Anulat: ${s.title}, ${c.label} e din nou ${modeLabel(mode)}.`)
        } else {
          offer(
            `Regulă schimbată: ${s.title}, ${c.label}: ${modeLabel(from)} → ${modeLabel(mode)}.`,
            c,
            from ? [{ songId: s.song_id, title: s.title, from }] : [],
          )
        }
      })
      .catch((e: unknown) => {
        if (latest.current[k] !== token) return
        const now = currentRules()?.songs.find((x) => x.song_id === s.song_id)?.categories[c.id] ?? null
        setHeld((h) => (h && h.key === k ? { key: k, mode: now } : h))
        const back = now ? modeLabel(now) : 'regula de dinainte'
        showCellMsg(k, `Nu s-a salvat: ${errorText(e)} A rămas ${back}.`)
        if (undoOf !== null) settle(undoOf, `Nu s-a anulat: ${s.title}, ${c.label} a rămas ${back}. ${errorText(e)}`)
        else setAnnounce(`${c.label} pentru ${s.title} nu s-a salvat. A rămas ${back}.`)
      })
      .finally(() => setPending((p) => (p[k]?.token === token ? omit(p, k) : p)))
  }

  /** Writes back what the toast's change replaced: one cell, or the snapshot of a bulk change. */
  const undo = () => {
    const t = toast
    if (!t || t.phase !== 'offer' || !t.cat || !t.restore.length) return
    const cat = t.cat
    const only = t.restore.length === 1 ? t.restore[0] : undefined
    if (only) {
      const r = only
      setToast({ ...t, phase: 'undoing' })
      const now = currentRules()?.songs.find((x) => x.song_id === r.songId)?.categories[cat.id] ?? null
      pick({ song_id: r.songId, title: r.title }, cat, r.from, now, t.id)
      return
    }
    setToast({ ...t, phase: 'undoing' })
    const token = ++tokens.current
    const keys = t.restore.map((r) => cellKey(r.songId, cat.id))
    keys.forEach((k) => {
      latest.current[k] = token
    })
    setPending((p) => {
      const next = { ...p }
      t.restore.forEach((r) => {
        next[cellKey(r.songId, cat.id)] = { mode: r.from, token }
      })
      return next
    })
    void Promise.allSettled(t.restore.map((r) => saveSongRules(r.songId, { categories: { [cat.id]: r.from } }))).then(
      (results) => {
        const failed = results.filter((x): x is PromiseRejectedResult => x.status === 'rejected')
        const done = results.length - failed.length
        settle(
          t.id,
          failed[0]
            ? `Anulat doar pentru ${nf.format(done)} din ${songsWord(results.length)}, ${cat.label}. Celelalte au rămas cum le-ai schimbat. ${errorText(failed[0].reason)}`
            : `Anulat: ${cat.label} are din nou regula de dinainte la ${songsWord(done)}.`,
        )
        setPending((p) => {
          let next = p
          keys.forEach((k) => {
            if (next[k]?.token === token) next = omit(next, k)
          })
          return next
        })
      },
    )
  }

  const onSectionKey = (e: KeyboardEvent<HTMLElement>) => {
    if (e.key.toLowerCase() !== 'z' || !(e.ctrlKey || e.metaKey) || e.shiftKey || e.altKey) return
    const el = e.target
    // A text field keeps its own undo.
    if ((el instanceof HTMLInputElement && el.type !== 'radio') || el instanceof HTMLTextAreaElement) return
    if (!toast || toast.phase !== 'offer') return
    e.preventDefault()
    undo()
  }

  const cellFocus = (k: string, mode: Mode | null) => setHeld((h) => (h && h.key === k ? h : { key: k, mode }))

  const cellBlur = (k: string, e: FocusEvent<HTMLDivElement>) => {
    const next = e.relatedTarget
    if (next instanceof Node && e.currentTarget.contains(next)) return
    setHeld((h) => (h && h.key === k ? null : h))
  }

  /** The mode a cell shows: the one being saved, the one held while the cell has focus, else the feed's. */
  const shownMode = (s: SongRules, c: Category): Mode | null => {
    const k = cellKey(s.song_id, c.id)
    const p = pending[k]
    return p ? p.mode : held && held.key === k ? held.mode : s.categories[c.id] ?? null
  }

  /** `compact`: the grouped grid's narrow cell (the three choices stacked, the word for screen readers, a failure
   *  said above the grid). `start`: the first column of a group. */
  const renderCell = (s: SongRules, c: Category, compact = false, start = false) => {
    const k = cellKey(s.song_id, c.id)
    const p = pending[k]
    const mode = shownMode(s, c)
    const msg = compact ? undefined : cellMsgs[k]
    return (
      <td key={c.id} className={`ru-cell${compact ? ' ru-cell--compact' : ''}${start ? ' ru-gstart' : ''}`}>
        <ShapeRadios
          name={`${uid}-${k}`}
          label={`${c.label}, ${s.title}`}
          options={modeOptions}
          value={mode}
          busy={!!p}
          onChange={(m) => pick(s, c, m, mode)}
          onFocus={() => cellFocus(k, mode)}
          onBlur={(e) => cellBlur(k, e)}
        />
        <span className="ru-cell__word">
          {p && <Busy />}
          <span className={compact ? 'cn-sr' : undefined}>{mode ? modeLabel(mode) : '—'}</span>
          {p && <span className={compact ? 'cn-sr' : 'ru-cell__note'}>se salvează</span>}
        </span>
        {msg && (
          <span className="ru-msg" role="alert">
            {msg}
          </span>
        )}
      </td>
    )
  }

  /** A closed group's cell: how many of its categories are on each rule, as the shapes with a count; when they all
   *  share one rule, that shape and "toate". The words are there for screen readers and as a tooltip. */
  const renderGroupCell = (s: SongRules, g: GroupCols) => {
    const n: Record<Mode, number> = { auto: 0, approval: 0, refused: 0 }
    let none = 0
    let saving = false
    for (const c of g.cats) {
      const m = shownMode(s, c)
      if (m) n[m] += 1
      else none += 1
      if (pending[cellKey(s.song_id, c.id)]) saving = true
    }
    const on = MODES.filter((m) => n[m] > 0)
    const only = on.length === 1 && !none ? on[0] : undefined
    const words = [
      ...on.map((m) => (only ? `toate ${modeLabel(m)}` : `${nf.format(n[m])} ${modeLabel(m)}`)),
      ...(none ? [`${nf.format(none)} fără regulă`] : []),
    ].join(', ')
    return (
      <td key={`g-${g.id}`} className="ru-gcell ru-gstart" title={`${g.label}: ${words}`}>
        <ul className="ru-sum" aria-hidden="true">
          {only ? (
            <li>
              <Shape kind={only} />
              <span>toate</span>
            </li>
          ) : (
            on.map((m) => (
              <li key={m}>
                <Shape kind={m} />
                <span className="cn-num">{nf.format(n[m])}</span>
              </li>
            ))
          )}
        </ul>
        {saving && <Busy />}
        <span className="cn-sr">
          {g.label}, {s.title}: {words}.{saving ? ' Se salvează.' : ''}
        </span>
      </td>
    )
  }

  // ---------- the artist's price ----------

  const shownPrice = (s: SongRules) => drafts[s.song_id]?.text ?? priceSaving[s.song_id]?.text ?? priceText(s)

  const priceFocus = (s: SongRules) => {
    const shown = shownPrice(s)
    setDrafts((d) => (d[s.song_id] ? d : { ...d, [s.song_id]: { text: shown, base: shown } }))
  }

  const priceChange = (s: SongRules, text: string) =>
    setDrafts((d) => ({ ...d, [s.song_id]: { text, base: d[s.song_id]?.base ?? priceText(s) } }))

  const commitPrice = (s: SongRules) => {
    const id = s.song_id
    const d = drafts[id]
    if (!d) return
    setDrafts((x) => omit(x, id))
    if (d.text.trim() === d.base.trim()) return
    const song = currentRules()?.songs.find((x) => x.song_id === id) ?? s
    const before = priceText(song)
    const back = before ? `${nf.format(Number(before))} ${song.price.currency} exemplu` : 'prețul grilei'
    const parsed = parsePrice(d.text)
    if (parsed === 'bad') {
      const text = `Scrie un număr întreg între ${PRICE_MIN} și ${nf.format(PRICE_MAX)}, sau lasă gol. A rămas ${back}.`
      showPriceMsg(id, text)
      setAnnounce(`${s.title}: ${text}`)
      return
    }
    if (parsed === (before ? Number(before) : null)) return
    const key = `price|${id}`
    const token = ++tokens.current
    latest.current[key] = token
    setPriceSaving((x) => ({ ...x, [id]: { text: parsed === null ? '' : String(parsed), token } }))
    saveSongRules(id, { price_base: parsed })
      .then((u) => {
        if (latest.current[key] !== token) return
        setAnnounce(
          parsed === null
            ? `${s.title}: prețul grilei${u.price.base !== null ? `, ${nf.format(u.price.base)} ${u.price.currency} exemplu` : ''}.`
            : `${s.title}: prețul artistului, ${nf.format(parsed)} ${u.price.currency} exemplu.`,
        )
      })
      .catch((e: unknown) => {
        if (latest.current[key] !== token) return
        showPriceMsg(id, `Nu s-a salvat: ${errorText(e)} A rămas ${back}.`)
        setAnnounce(`Prețul pentru ${s.title} nu s-a salvat. A rămas ${back}.`)
      })
      .finally(() => setPriceSaving((x) => (x[id]?.token === token ? omit(x, id) : x)))
  }

  const priceKey = (s: SongRules, e: KeyboardEvent<HTMLInputElement>) => {
    if (e.key === 'Enter') {
      e.preventDefault()
      commitPrice(s)
    } else if (e.key === 'Escape' && drafts[s.song_id]) {
      e.preventDefault()
      setDrafts((d) => omit(d, s.song_id))
    }
  }

  const renderPrice = (s: SongRules) => {
    const id = s.song_id
    const saving = priceSaving[id]
    const msg = priceMsgs[id]
    const inputId = `${uid}-price-${id}`
    const hintId = `${inputId}-hint`
    const { base, currency, source } = s.price
    return (
      <td className="ru-price">
        <label className="cn-sr" htmlFor={inputId}>
          Preț stabilit de artist pentru {s.title}, în {currency}, exemplu
        </label>
        <span className="ru-price__row">
          <input
            id={inputId}
            className="input ru-input ru-input--price"
            type="text"
            inputMode="numeric"
            autoComplete="off"
            placeholder="Grila"
            value={shownPrice(s)}
            aria-describedby={hintId}
            onFocus={() => priceFocus(s)}
            onChange={(e) => priceChange(s, e.target.value)}
            onBlur={() => commitPrice(s)}
            onKeyDown={(e) => priceKey(s, e)}
          />
          <span className="ru-unit">{currency}</span>
        </span>
        <span id={hintId} className={msg && !saving ? 'ru-msg' : 'ru-price__hint'}>
          {saving ? (
            <>
              <Busy /> Se salvează
            </>
          ) : msg ? (
            msg
          ) : source === 'artist' ? (
            'Prețul artistului, exemplu'
          ) : base !== null ? (
            `Gol: grila, ${nf.format(base)} ${currency} exemplu`
          ) : (
            'Gol: prețul grilei, exemplu'
          )}
        </span>
      </td>
    )
  }

  // ---------- one category for every song shown ----------

  const focusApply = () => requestAnimationFrame(() => applyRef.current?.focus())

  const runBulk = async () => {
    const cat = bulkCategory
    if (!cat || !filtered.length || bulkBusy) return
    const mode = bulkMode
    const targets = filtered
    // The snapshot this change replaces: each song's rule for the category now, from the freshest feed.
    const fresh = new Map((currentRules()?.songs ?? []).map((s) => [s.song_id, s] as const))
    const snapshot: Restore[] = []
    for (const s of targets) {
      const from = (fresh.get(s.song_id) ?? s).categories[cat.id]
      if (from && from !== mode) snapshot.push({ songId: s.song_id, title: s.title, from })
    }
    const token = ++tokens.current
    const keys = targets.map((s) => cellKey(s.song_id, cat.id))
    keys.forEach((k) => {
      latest.current[k] = token
    })
    setBulkAsk(false)
    setBulkBusy(true)
    setBulkMsg('')
    setPending((p) => {
      const next = { ...p }
      keys.forEach((k) => {
        next[k] = { mode, token }
      })
      return next
    })
    const label = modeLabel(mode)
    let message: string
    let saved: Restore[] = []
    try {
      if (!q) {
        // No search: the engine's bulk call covers exactly these songs (all, or the artist's).
        const changed = await saveAllRules({ [cat.id]: mode }, artist)
        saved = snapshot
        message = `Gata: ${cat.label}, ${label}, pentru ${songsWord(changed ?? targets.length)}.`
      } else {
        // A search narrows the list below what the bulk call can target, so each song is saved on its own.
        const results = await Promise.allSettled(
          targets.map((s) => saveSongRules(s.song_id, { categories: { [cat.id]: mode } })),
        )
        const failed = results.filter((r): r is PromiseRejectedResult => r.status === 'rejected')
        const ok = new Set(targets.filter((_, i) => results[i]?.status === 'fulfilled').map((s) => s.song_id))
        saved = snapshot.filter((r) => ok.has(r.songId))
        const done = results.length - failed.length
        message = failed[0]
          ? `${cat.label}, ${label}: salvat pentru ${nf.format(done)} din ${songsWord(results.length)}. Celelalte au rămas cum erau. ${errorText(failed[0].reason)}`
          : `Gata: ${cat.label}, ${label}, pentru ${songsWord(done)}.`
      }
    } catch (e) {
      message = `Nu s-a aplicat: ${errorText(e)} Regulile au rămas cum erau.`
    }
    setPending((p) => {
      let next = p
      keys.forEach((k) => {
        if (next[k]?.token === token) next = omit(next, k)
      })
      return next
    })
    setBulkBusy(false)
    setBulkMsg(message)
    if (saved.length) {
      const olds = new Set(saved.map((r) => r.from))
      const one = olds.size === 1 ? [...olds][0] : undefined
      const old = one ? modeLabel(one) : 'reguli diferite'
      offer(`Regulă schimbată: ${songsWord(saved.length)}, ${cat.label}: ${old} → ${label}.`, cat, saved)
    } else {
      setAnnounce(message)
    }
    focusApply()
  }

  const losingText = (() => {
    if (!bulkCategory) return ''
    if (!losing.n) return `Toate au deja ${modeLabel(bulkMode)}: nicio piesă nu își schimbă regula.`
    const parts = MODES.filter((m) => losing.by[m] > 0).map((m) => `${nf.format(losing.by[m])} ${modeLabel(m)}`)
    return `${songsWord(losing.n)} ${plural(losing.n, 'pierde', 'pierd', 'pierd')} o altă regulă (${parts.join(', ')}). Poți anula 8 secunde după aplicare.`
  })()

  const retry = (
    <button type="button" className="cn-btn" onClick={retryRules} disabled={feed.retrying}>
      {feed.retrying ? 'Încercăm din nou' : 'Încearcă din nou'}
    </button>
  )

  // ---------- body ----------

  let body
  if (!data) {
    body = feed.error ? (
      <Note action={retry}>
        <p>Regulile artiștilor nu au putut fi citite de la server.</p>
        <p className="cn-small">{feed.error}</p>
      </Note>
    ) : (
      <Note>
        <p className="ru-loading">
          <Busy /> Încărcăm regulile artiștilor.
        </p>
      </Note>
    )
  } else if (groupInfo === undefined) {
    body = (
      <Note>
        <p className="ru-loading">
          <Busy /> Încărcăm grupele de categorii.
        </p>
      </Note>
    )
  } else if (!data.songs.length) {
    body = (
      <Note>
        <p>Nicio piesă în catalog. Regulile apar aici odată cu piesele.</p>
      </Note>
    )
  } else if (!ofArtist.length) {
    body = (
      <Note>
        <p>Nicio piesă a lui {artist} în catalog.</p>
      </Note>
    )
  } else {
    const counts = `${nf.format(visible.length)} din ${songsWord(filtered.length)} · ${nf.format(shownCats)} din ${categoriesWord(allCategories.length)}`
    // A failed save in the grouped grid is said above it (its cells are too narrow for a sentence).
    const failures = layout
      ? Object.entries(cellMsgs).map(([k, m]) => {
          const [songId, catId] = k.split('|')
          const song = data.songs.find((x) => x.song_id === songId)
          const cat = allCategories.find((c) => c.id === catId)
          return { k, text: `${song?.title ?? songId}, ${cat?.label ?? catId}: ${m}` }
        })
      : []
    body = (
      <>
        {feed.error && (
          <Note action={retry}>
            <p>Regulile nu s-au actualizat la ultima încercare. Arătăm ultimele primite.</p>
            <p className="cn-small">{feed.error}</p>
          </Note>
        )}

        <ul className="ru-legend" aria-label="Ce înseamnă fiecare regulă">
          {modeOptions.map((o) => (
            <li key={o.id}>
              <Shape kind={o.shape} />
              <span>
                <span className="cn-strong">{o.label}:</span> <span className="ru-legend__what">{MEANING[o.id]}</span>
              </span>
            </li>
          ))}
        </ul>

        <div className="ru-tools">
          <label className="ru-field ru-search">
            <span className="cn-label">Caută o piesă</span>
            <input
              type="search"
              className="input ru-input"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Titlu sau artist"
              autoComplete="off"
            />
          </label>
          {layout ? (
            <button
              type="button"
              className="cn-btn"
              aria-controls={`${uid}-grid`}
              onClick={() => setOpenGroups(allOpen ? null : new Set(layout.groups.map((g) => g.id)))}
            >
              {allOpen ? 'Doar categoriile sensibile' : `Toate categoriile (${nf.format(allCategories.length)})`}
            </button>
          ) : (
            rest.length > 0 && (
              <button
                type="button"
                className="cn-btn"
                aria-controls={`${uid}-grid`}
                onClick={() => setAllCats((v) => !v)}
              >
                {allCats ? 'Doar categoriile sensibile' : `Toate categoriile (${nf.format(allCategories.length)})`}
              </button>
            )
          )}
          <p className="ru-count">{counts}</p>
        </div>

        {bulkCategory && filtered.length > 0 && (
          <div className="ru-bulk" role="group" aria-labelledby={`${uid}-bulk`}>
            <div className="ru-bulk__intro">
              <p id={`${uid}-bulk`} className="cn-strong">
                O regulă pentru toate piesele afișate
              </p>
              <p className="cn-small">
                Se aplică la {songsWord(filtered.length)}
                {hidden > 0 ? `, inclusiv cele ${nf.format(hidden)} încă ascunse` : ''}. Înlocuiește regula pusă
                piesă cu piesă.
              </p>
            </div>
            <label className="ru-field">
              <span className="cn-label">Categoria</span>
              <span className="cn-select ru-select">
                <select
                  value={bulkCategory.id}
                  disabled={bulkBusy}
                  onChange={(e) => {
                    setBulkCat(e.target.value)
                    setBulkAsk(false)
                  }}
                >
                  {layout ? (
                    <>
                      {layout.groups.map((g) => (
                        <optgroup key={g.id} label={g.label}>
                          {g.cats.map((c) => (
                            <option key={c.id} value={c.id}>
                              {c.label}
                            </option>
                          ))}
                        </optgroup>
                      ))}
                      {layout.loose.length > 0 && (
                        <optgroup label="Fără grupă">
                          {layout.loose.map((c) => (
                            <option key={c.id} value={c.id}>
                              {c.label}
                            </option>
                          ))}
                        </optgroup>
                      )}
                    </>
                  ) : (
                    <>
                      <optgroup label="Sensibile">
                        {first.map((c) => (
                          <option key={c.id} value={c.id}>
                            {c.label}
                          </option>
                        ))}
                      </optgroup>
                      {rest.length > 0 && (
                        <optgroup label="Celelalte">
                          {rest.map((c) => (
                            <option key={c.id} value={c.id}>
                              {c.label}
                            </option>
                          ))}
                        </optgroup>
                      )}
                    </>
                  )}
                </select>
              </span>
            </label>
            <div className="ru-field">
              <span className="cn-label" aria-hidden="true">
                Regula
              </span>
              <ShapeRadios
                words
                name={`${uid}-bulk-mode`}
                label="Regula pentru categoria aleasă"
                options={modeOptions}
                value={bulkMode}
                onChange={(m) => {
                  setBulkMode(m)
                  setBulkAsk(false)
                }}
              />
            </div>
            {bulkAsk ? (
              <div className="ru-confirm" role="group" aria-labelledby={`${uid}-ask`} aria-describedby={`${uid}-lose`}>
                <div className="ru-confirm__text">
                  <p id={`${uid}-ask`} className="cn-strong">
                    {bulkCategory.label} devine {modeLabel(bulkMode)} pentru {songsWord(filtered.length)}.
                  </p>
                  <p id={`${uid}-lose`} className="ru-confirm__lose">
                    {losingText}
                  </p>
                </div>
                <div className="ru-confirm__btns">
                  <button ref={confirmRef} type="button" className="cn-btn" onClick={() => void runBulk()}>
                    Da, aplică
                  </button>
                  <button
                    type="button"
                    className="cn-btn"
                    onClick={() => {
                      setBulkAsk(false)
                      focusApply()
                    }}
                  >
                    Renunță
                  </button>
                </div>
              </div>
            ) : (
              <button
                ref={applyRef}
                type="button"
                className="cn-btn ru-apply"
                disabled={bulkBusy}
                onClick={() => setBulkAsk(true)}
              >
                {bulkBusy ? (
                  <>
                    <Busy /> Se aplică
                  </>
                ) : (
                  `Aplică la ${songsWord(filtered.length)}`
                )}
              </button>
            )}
            {bulkMsg && <p className="ru-bulk__msg">{bulkMsg}</p>}
          </div>
        )}

        {filtered.length === 0 ? (
          <Note
            action={
              <button type="button" className="cn-btn" onClick={() => setQuery('')}>
                Golește căutarea
              </button>
            }
          >
            <p>Nicio piesă pentru „{query.trim()}”.</p>
          </Note>
        ) : (
          <>
            {failures.length > 0 && (
              <div className="ru-failures" role="alert">
                {failures.map((f) => (
                  <p key={f.k} className="ru-msg">
                    {f.text}
                  </p>
                ))}
              </div>
            )}
            {layout ? (
              <div className="ru-scroll" role="region" aria-labelledby={`${uid}-cap`} tabIndex={0}>
                <table id={`${uid}-grid`} className="ru-grid ru-grid--groups">
                  <caption id={`${uid}-cap`} className="cn-sr">
                    Regulile pe piese și grupe de categorii, {counts}. Butonul din capul unei grupe o deschide în
                    categoriile ei.
                  </caption>
                  <thead>
                    <tr>
                      <th scope="col" rowSpan={2} className="ru-song">
                        Piesa
                      </th>
                      <th scope="col" rowSpan={2} className="ru-price">
                        Preț stabilit de artist, exemplu
                        <span className="ru-th-sub">Gol: prețul grilei</span>
                      </th>
                      {layout.groups.map((g) => {
                        const open = opened.has(g.id)
                        return (
                          <th
                            key={`g-${g.id}`}
                            scope="col"
                            colSpan={open ? g.cats.length : 1}
                            rowSpan={open ? 1 : 2}
                            className={`ru-ghead ru-gstart${open ? ' is-open' : ''}`}
                          >
                            <button
                              type="button"
                              className="ru-gbtn"
                              aria-expanded={open}
                              aria-controls={`${uid}-grid`}
                              title={g.description ?? undefined}
                              onClick={() => toggleGroup(g.id)}
                            >
                              <span className="ru-gbtn__label">{g.label}</span>
                              <span className="ru-gbtn__n">
                                {open ? (
                                  categoriesWord(g.cats.length)
                                ) : (
                                  <>
                                    <span className="cn-num" aria-hidden="true">
                                      {nf.format(g.cats.length)}
                                    </span>
                                    <span className="cn-sr">{categoriesWord(g.cats.length)}</span>
                                  </>
                                )}
                              </span>
                              <span className="ru-gbtn__chev" aria-hidden="true" />
                            </button>
                          </th>
                        )
                      })}
                      {layout.loose.map((c, i) => (
                        <th key={c.id} scope="col" rowSpan={2} className={`ru-cat ru-vert${i === 0 ? ' ru-gstart' : ''}`}>
                          <span className="ru-vert__text">{c.label}</span>
                        </th>
                      ))}
                    </tr>
                    <tr>
                      {layout.groups
                        .filter((g) => opened.has(g.id))
                        .flatMap((g) =>
                          g.cats.map((c, i) => (
                            <th key={c.id} scope="col" className={`ru-cat ru-vert${i === 0 ? ' ru-gstart' : ''}`}>
                              <span className="ru-vert__text">{c.label}</span>
                            </th>
                          )),
                        )}
                    </tr>
                  </thead>
                  <tbody>
                    {visible.map((s) => {
                      const rights = s.rights ? RIGHTS_LINE[s.rights] : undefined
                      return (
                        <tr key={s.song_id}>
                          <th scope="row" className="ru-song">
                            <span className="ru-song__title">{s.title}</span>
                            <span className="cn-small">{s.artist || 'Artist nenumit'}</span>
                            {rights && <span className="ru-song__rights">{rights}</span>}
                          </th>
                          {renderPrice(s)}
                          {layout.groups.map((g) =>
                            opened.has(g.id)
                              ? g.cats.map((c, i) => renderCell(s, c, true, i === 0))
                              : renderGroupCell(s, g),
                          )}
                          {layout.loose.map((c, i) => renderCell(s, c, true, i === 0))}
                        </tr>
                      )
                    })}
                  </tbody>
                </table>
              </div>
            ) : (
            <div className="ru-scroll" role="region" aria-labelledby={`${uid}-cap`} tabIndex={0}>
              <table id={`${uid}-grid`} className={`ru-grid${allCats ? ' ru-grid--wide' : ''}`}>
                <caption id={`${uid}-cap`} className="cn-sr">
                  Regulile pe piese și categorii, {counts}
                </caption>
                <thead>
                  <tr>
                    <th scope="col" className="ru-song">
                      Piesa
                    </th>
                    <th scope="col" className="ru-price">
                      Preț stabilit de artist, exemplu
                      <span className="ru-th-sub">Gol: prețul grilei</span>
                    </th>
                    {columns.map((c, i) => (
                      <th
                        key={c.id}
                        scope="col"
                        className={`ru-cat${allCats && i === first.length ? ' ru-cat--rest' : ''}`}
                      >
                        {c.label}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {visible.map((s) => {
                    const rights = s.rights ? RIGHTS_LINE[s.rights] : undefined
                    return (
                      <tr key={s.song_id}>
                        <th scope="row" className="ru-song">
                          <span className="ru-song__title">{s.title}</span>
                          <span className="cn-small">{s.artist || 'Artist nenumit'}</span>
                          {rights && <span className="ru-song__rights">{rights}</span>}
                        </th>
                        {renderPrice(s)}
                        {columns.map((c) => renderCell(s, c))}
                      </tr>
                    )
                  })}
                </tbody>
              </table>
            </div>
            )}
            {filtered.length > FIRST_SONGS && (
              <button type="button" className="cn-btn ru-more" onClick={() => setAllSongs((v) => !v)}>
                {allSongs ? `Arată doar primele ${FIRST_SONGS}` : `Arată toate cele ${songsWord(filtered.length)}`}
              </button>
            )}
          </>
        )}
      </>
    )
  }

  return (
    <section className="cn-section ru-section" aria-labelledby={`${uid}-h`} onKeyDown={onSectionKey}>
      <div className="cn-section__head">
        <div>
          <h2 id={`${uid}-h`}>Regulile artiștilor</h2>
          <p className="cn-sub">
            Regulile artiștilor, administrate aici de casa de discuri în numele lor. Artistul le schimbă din consola
            lui.{artist ? ` Piesele lui ${artist}.` : ''}
          </p>
        </div>
        <span className="cn-tag">Reguli exemplu</span>
      </div>
      {body}
      <p className="cn-sr" aria-live="polite">
        {announce}
      </p>
      {toast && (
        <Toast
          key={toast.id}
          text={toast.text}
          action={toast.phase === 'result' ? undefined : 'Anulează'}
          busy={toast.phase === 'undoing'}
          hint={toast.phase === 'result' ? undefined : `sau ${undoKeys}`}
          onAction={undo}
          ms={toast.phase === 'undoing' ? null : toast.phase === 'offer' ? UNDO_MS : RESULT_MS}
          onClose={closeToast}
        />
      )}
    </section>
  )
}
