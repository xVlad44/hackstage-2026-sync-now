// "Regulile artiștilor": per song and category, a draft is issued at once (Automat), waits for agreement (Doar cu
// acord) or is refused (Niciodată); plus the artist's own price per song. The label administers these rules here on
// the artists' behalf; the artist changes them from the artist console. Reads and writes /api/rules
// (docs/artist-controls-api.md) through the shared feed in rulesApi.ts.
// The grid: songs down, one column per category group (GET /api/options -> category_groups; "Altele" for the
// categories in none). A cell is one button with the group's state for the song: one rule's tinted pill, or "Mixt"
// over a bar of the counts. Pressing it opens an editor row under the song: "Tot grupul" sets every category of the
// group at once, then each category on its own. One editor at a time; the cell again, "Închide" or Escape close it
// and give the focus back to the cell. An older server without groups gets two columns: the sensitive categories
// and "Altele". At 760 px and below each song is a card.
// A control or price field that is being used or saved keeps what the person sees until they leave it. Every rule
// change says what changed for 8 seconds with "Anulează", which writes the old values back; the bulk change asks
// first, says how many songs lose a different rule, and its undo restores the snapshot it replaced.
// ?mock=1 reads and writes the example backend in rulesApi.ts.

import { Fragment, useCallback, useEffect, useId, useMemo, useRef, useState } from 'react'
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
import { Busy, Note, Shape, Toast, omit, useFlash } from './rulesParts'
import './rules.css'

// The categories a label looks at first: betting, alcohol, tobacco, politics (ids from GET /api/rules).
const SENSITIVE = ['betting', 'alcohol', 'tobacco', 'politics']
const OTHER_ID = '__altele'
const FIRST_SONGS = 12
const UNDO_MS = 8000
const RESULT_MS = 5000

const nf = new Intl.NumberFormat('ro-RO')
const songsWord = (n: number) => `${nf.format(n)} ${plural(n, 'piesă', 'piese', 'de piese')}`
const categoriesWord = (n: number) => `${nf.format(n)} ${plural(n, 'categorie', 'categorii', 'de categorii')}`
const groupsWord = (n: number) => `${nf.format(n)} ${plural(n, 'grupă', 'grupe', 'de grupe')}`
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

/** The word on a cell's pill, and the one in a count ("3 automat, 1 cu acord"). */
const SHORT: Record<Mode, string> = { auto: 'Automat', approval: 'Cu acord', refused: 'Niciodată' }
const COUNT_WORD: Record<Mode, string> = { auto: 'automat', approval: 'cu acord', refused: 'niciodată' }

type SongRef = Pick<SongRules, 'song_id' | 'title'>

/** A column of the grid: a group and its categories that the rules list carries, in the group's order. */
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

/** One rule to write back on "Anulează": the song, the category, and the rule it had before. */
interface Restore {
  songId: string
  title: string
  catId: string
  catLabel: string
  from: Mode
}

interface ToastState {
  /** A new change makes a new toast; the result of its undo keeps the same one. */
  id: number
  text: string
  /** What changed, for the undo's sentence: a category or a group. */
  what: string
  /** Rules to write back; empty: nothing to undo. */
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

/** How a song's rules sit in a group: the count per rule, the one rule they all share, and the counts in words. */
function summarise(modes: (Mode | null)[]): { n: Record<Mode, number>; none: number; only: Mode | null; words: string } {
  const n: Record<Mode, number> = { auto: 0, approval: 0, refused: 0 }
  let none = 0
  for (const m of modes) {
    if (m) n[m] += 1
    else none += 1
  }
  const on = MODES.filter((m) => n[m] > 0)
  const only = on.length === 1 && !none ? on[0] ?? null : null
  const words = [
    ...on.map((m) => `${nf.format(n[m])} ${COUNT_WORD[m]}`),
    ...(none ? [`${nf.format(none)} fără regulă`] : []),
  ].join(', ')
  return { n, none, only, words }
}

/** Ctrl+Z on a Mac is Cmd+Z. */
const undoKeys = typeof navigator !== 'undefined' && /Mac|iPhone|iPad/.test(navigator.platform || navigator.userAgent) ? '⌘Z' : 'Ctrl+Z'

/**
 * The three rules as native radios (arrow keys, Tab and Space are the browser's), drawn as a pill of segments, each
 * with its shape in its colour. The chosen one gets a soft tint of its colour and ink words. `fit`: the words hide
 * below 1100 px and stay as each radio's name and tooltip.
 */
function RuleSeg({
  name,
  label,
  value,
  labels,
  onChange,
  words = 'always',
  busy = false,
  onFocus,
  onBlur,
}: {
  name: string
  label: string
  value: Mode | null
  labels: Record<Mode, string>
  onChange: (m: Mode) => void
  words?: 'always' | 'fit'
  busy?: boolean
  onFocus?: () => void
  onBlur?: (e: FocusEvent<HTMLDivElement>) => void
}) {
  return (
    <div
      role="radiogroup"
      aria-label={label}
      aria-busy={busy || undefined}
      className={`rg-seg rg-seg--${words}`}
      onFocus={onFocus}
      onBlur={onBlur}
    >
      {MODES.map((m) => (
        <label key={m} className={`rg-opt rg-opt--${m}`} title={labels[m]}>
          <input
            type="radio"
            className="rg-opt__input"
            name={name}
            value={m}
            checked={value === m}
            onChange={() => onChange(m)}
          />
          <span className="rg-opt__face">
            <Shape kind={m} />
            <span className="rg-opt__word">{labels[m]}</span>
          </span>
        </label>
      ))}
    </div>
  )
}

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
  const [allSongs, setAllSongs] = useState(false)
  // Rules being saved, and the one category control in use (its value is held while it has focus).
  const [pending, setPending] = useState<Record<string, { mode: Mode; token: number }>>({})
  const [held, setHeld] = useState<{ key: string; mode: Mode | null } | null>(null)
  const [cellMsgs, showCellMsg] = useFlash()
  const [groupMsgs, showGroupMsg] = useFlash()
  // The one editor open: a song and a group.
  const [edit, setEdit] = useState<{ songId: string; groupId: string } | null>(null)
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
  const editorHead = useRef<HTMLHeadingElement>(null)

  useEffect(() => {
    if (bulkAsk) confirmRef.current?.focus()
  }, [bulkAsk])

  // An editor that opens takes the focus to its heading, so a screen reader says which group and song.
  useEffect(() => {
    if (edit) editorHead.current?.focus()
  }, [edit])

  const modeLabels = data?.modeLabels
  const modeLabel = useCallback((m: Mode | null) => (m ? modeLabels?.[m] ?? MODE_LABEL[m] : 'fără regulă'), [modeLabels])
  const labels = useMemo<Record<Mode, string>>(
    () => ({
      auto: modeLabels?.auto ?? MODE_LABEL.auto,
      approval: modeLabels?.approval ?? MODE_LABEL.approval,
      refused: modeLabels?.refused ?? MODE_LABEL.refused,
    }),
    [modeLabels],
  )

  // The columns: every group with at least one category the rules carry, then "Altele" for the categories in no
  // group. Without groups from the server: the sensitive categories, then "Altele".
  const categories = data?.categories
  const layout = useMemo<GroupCols[]>(() => {
    const cats = categories ?? []
    if (!cats.length) return []
    if (groupInfo) {
      const optLabel = new Map(groupInfo.categories.map((c) => [c.id, c.label] as const))
      const named = (c: Category): Category => {
        const l = optLabel.get(c.id)
        return c.label === c.id && l ? { id: c.id, label: l } : c
      }
      const byId = new Map(cats.map((c) => [c.id, named(c)] as const))
      const used = new Set<string>()
      const groups: GroupCols[] = []
      for (const g of groupInfo.groups) {
        const inGroup = g.categoryIds
          .map((id) => byId.get(id))
          .filter((c): c is Category => c !== undefined && !used.has(c.id))
        inGroup.forEach((c) => used.add(c.id))
        if (inGroup.length) groups.push({ id: g.id, label: g.label, sensitive: g.sensitive, description: g.description, cats: inGroup })
      }
      if (groups.length) {
        const loose = cats.filter((c) => !used.has(c.id)).map(named)
        if (loose.length) groups.push({ id: OTHER_ID, label: 'Altele', sensitive: false, description: null, cats: loose })
        return groups
      }
    }
    const sensitive = SENSITIVE.map((id) => cats.find((c) => c.id === id)).filter((c): c is Category => c !== undefined)
    const head = sensitive.length ? sensitive : cats.slice(0, 4)
    const rest = cats.filter((c) => !head.includes(c))
    return [
      { id: 'sensitive', label: 'Categorii sensibile', sensitive: true, description: null, cats: head },
      ...(rest.length ? [{ id: OTHER_ID, label: 'Altele', sensitive: false, description: null, cats: rest }] : []),
    ]
  }, [groupInfo, categories])
  const allCategories = useMemo(() => layout.flatMap((g) => g.cats), [layout])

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
    allCategories.find((c) => c.id === bulkCat) ?? layout.find((g) => g.sensitive)?.cats[0] ?? allCategories[0] ?? null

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

  const offer = (text: string, what: string, restore: Restore[]) => {
    const id = ++toastIds.current
    setToast({ id, text, what, restore, phase: restore.length ? 'offer' : 'result' })
    setAnnounce(restore.length ? `${text} Poți anula în 8 secunde, cu butonul Anulează sau ${undoKeys}.` : text)
  }

  const settle = (id: number, text: string) => {
    setToast((t) => (t && t.id === id ? { ...t, text, restore: [], phase: 'result' } : t))
    setAnnounce(text)
  }

  const closeToast = useCallback(() => setToast(null), [])

  const clearPending = (keys: string[], token: number) =>
    setPending((p) => {
      let next = p
      keys.forEach((k) => {
        if (next[k]?.token === token) next = omit(next, k)
      })
      return next
    })

  // ---------- rules ----------

  /** Saves one category of one song. `from` is what its control showed before. */
  const pick = (s: SongRef, c: Category, mode: Mode, from: Mode | null) => {
    const k = cellKey(s.song_id, c.id)
    const token = ++tokens.current
    latest.current[k] = token
    setPending((p) => ({ ...p, [k]: { mode, token } }))
    setHeld((h) => (h && h.key === k ? { key: k, mode } : h))
    saveSongRules(s.song_id, { categories: { [c.id]: mode } })
      .then(() => {
        if (latest.current[k] !== token) return
        offer(
          `Regulă schimbată: ${s.title}, ${c.label}: ${modeLabel(from)} → ${modeLabel(mode)}.`,
          c.label,
          from ? [{ songId: s.song_id, title: s.title, catId: c.id, catLabel: c.label, from }] : [],
        )
      })
      .catch((e: unknown) => {
        if (latest.current[k] !== token) return
        const now = currentRules()?.songs.find((x) => x.song_id === s.song_id)?.categories[c.id] ?? null
        setHeld((h) => (h && h.key === k ? { key: k, mode: now } : h))
        const back = now ? modeLabel(now) : 'regula de dinainte'
        showCellMsg(k, `Nu s-a salvat: ${errorText(e)} A rămas ${back}.`)
        setAnnounce(`${c.label} pentru ${s.title} nu s-a salvat. A rămas ${back}.`)
      })
      .finally(() => clearPending([k], token))
  }

  /** "Tot grupul": every category of the group on one rule, in one write for the song. */
  const pickGroup = (s: SongRules, g: GroupCols, mode: Mode) => {
    const moving = g.cats.map((c) => ({ c, from: shownMode(s, c) })).filter((x) => x.from !== mode)
    if (!moving.length) return
    const token = ++tokens.current
    const keys = moving.map((x) => cellKey(s.song_id, x.c.id))
    keys.forEach((k) => {
      latest.current[k] = token
    })
    setPending((p) => {
      const next = { ...p }
      keys.forEach((k) => {
        next[k] = { mode, token }
      })
      return next
    })
    saveSongRules(s.song_id, { categories: Object.fromEntries(moving.map((x) => [x.c.id, mode])) })
      .then(() => {
        if (keys.some((k) => latest.current[k] !== token)) return
        const restore = moving.flatMap((x) =>
          x.from ? [{ songId: s.song_id, title: s.title, catId: x.c.id, catLabel: x.c.label, from: x.from }] : [],
        )
        const changed = `${categoriesWord(moving.length)} ${plural(moving.length, 'schimbată', 'schimbate', 'schimbate')}`
        offer(`Regulă schimbată: ${s.title}, ${g.label}: toate pe ${modeLabel(mode)} (${changed}).`, g.label, restore)
      })
      .catch((e: unknown) => {
        if (keys.some((k) => latest.current[k] !== token)) return
        showGroupMsg(`${s.song_id}|${g.id}`, `Nu s-a salvat: ${errorText(e)} Regulile grupei au rămas cum erau.`)
        setAnnounce(`${g.label} pentru ${s.title} nu s-a salvat. Regulile au rămas cum erau.`)
      })
      .finally(() => clearPending(keys, token))
  }

  /** Writes back what the toast's change replaced: one rule, a group of one song, or a bulk change's snapshot. One
   *  write per song. */
  const undo = () => {
    const t = toast
    if (!t || t.phase !== 'offer' || !t.restore.length) return
    setToast({ ...t, phase: 'undoing' })
    const token = ++tokens.current
    const keys = t.restore.map((r) => cellKey(r.songId, r.catId))
    keys.forEach((k) => {
      latest.current[k] = token
    })
    setPending((p) => {
      const next = { ...p }
      t.restore.forEach((r) => {
        next[cellKey(r.songId, r.catId)] = { mode: r.from, token }
      })
      return next
    })
    const bySong = new Map<string, { title: string; cats: Record<string, Mode> }>()
    for (const r of t.restore) {
      const e = bySong.get(r.songId) ?? { title: r.title, cats: {} }
      e.cats[r.catId] = r.from
      bySong.set(r.songId, e)
    }
    const entries = [...bySong]
    const one = t.restore.length === 1 ? t.restore[0] : undefined
    void Promise.allSettled(entries.map(([id, e]) => saveSongRules(id, { categories: e.cats }))).then((results) => {
      const failed = results.filter((x): x is PromiseRejectedResult => x.status === 'rejected')
      const done = results.length - failed.length
      const title = entries[0]?.[1].title ?? ''
      let text: string
      if (failed[0]) {
        text =
          entries.length === 1
            ? `Nu s-a anulat: ${title}, ${t.what}: regulile au rămas cum le-ai schimbat. ${errorText(failed[0].reason)}`
            : `Anulat doar pentru ${nf.format(done)} din ${songsWord(results.length)}, ${t.what}. Celelalte au rămas cum le-ai schimbat. ${errorText(failed[0].reason)}`
      } else if (one) {
        text = `Anulat: ${one.title}, ${one.catLabel} e din nou ${modeLabel(one.from)}.`
      } else if (entries.length === 1) {
        text = `Anulat: ${title}, ${t.what} are din nou regulile de dinainte.`
      } else {
        text = `Anulat: ${t.what} are din nou regula de dinainte la ${songsWord(done)}.`
      }
      settle(t.id, text)
      clearPending(keys, token)
    })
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

  /** The rule a category shows: the one being saved, the one held while its control has focus, else the feed's. */
  const shownMode = (s: SongRules, c: Category): Mode | null => {
    const k = cellKey(s.song_id, c.id)
    const p = pending[k]
    return p ? p.mode : held && held.key === k ? held.mode : s.categories[c.id] ?? null
  }

  // ---------- cells and the editor ----------

  const cellId = (songId: string, groupId: string) => `${uid}-cell-${songId}-${groupId}`
  const editorId = `${uid}-editor`

  const toggleEdit = (songId: string, groupId: string) =>
    setEdit((e) => (e && e.songId === songId && e.groupId === groupId ? null : { songId, groupId }))

  /** Closes the editor and gives the focus back to the cell that opened it. */
  const closeEdit = () => {
    const e = edit
    setEdit(null)
    if (e) requestAnimationFrame(() => document.getElementById(cellId(e.songId, e.groupId))?.focus())
  }

  /** A song x group cell: one button with the group's state; it opens the editor under the song. */
  const renderGroupCell = (s: SongRules, g: GroupCols) => {
    const sum = summarise(g.cats.map((c) => shownMode(s, c)))
    const saving = g.cats.some((c) => pending[cellKey(s.song_id, c.id)])
    const open = !!edit && edit.songId === s.song_id && edit.groupId === g.id
    const empty = sum.none === g.cats.length
    const state = sum.only
      ? g.cats.length === 1
        ? modeLabel(sum.only)
        : `toate pe ${modeLabel(sum.only)}, ${categoriesWord(g.cats.length)}`
      : empty
        ? 'fără regulă'
        : `mixt, ${sum.words}`
    return (
      <td key={g.id} className="rg-td">
        <span className="rg-td__name" aria-hidden="true">
          {g.label}
        </span>
        <button
          id={cellId(s.song_id, g.id)}
          type="button"
          className={`rg-cell${open ? ' is-open' : ''}`}
          aria-expanded={open}
          aria-controls={open ? editorId : undefined}
          aria-label={`${g.label}, ${s.title}: ${state}.${saving ? ' Se salvează.' : ''}`}
          title={sum.words}
          onClick={() => toggleEdit(s.song_id, g.id)}
          onKeyDown={(e) => {
            if (e.key === 'Escape' && open) {
              e.preventDefault()
              setEdit(null)
            }
          }}
        >
          {sum.only ? (
            <span className={`rg-pill rg-pill--${sum.only}`}>
              <Shape kind={sum.only} />
              <span className="rg-pill__word">{SHORT[sum.only]}</span>
            </span>
          ) : empty ? (
            <span className="rg-pill rg-pill--none">Fără regulă</span>
          ) : (
            <span className="rg-mixed">
              <span className="rg-mixed__word">Mixt</span>
              <span className="rg-bar">
                {MODES.filter((m) => sum.n[m] > 0).map((m) => (
                  <span key={m} className={`rg-bar__${m}`} style={{ flexGrow: sum.n[m] }} />
                ))}
                {sum.none > 0 && <span className="rg-bar__none" style={{ flexGrow: sum.none }} />}
              </span>
            </span>
          )}
          {saving && <Busy />}
        </button>
      </td>
    )
  }

  /** The editor row under a song: the group at once, then each category. A tinted band across the table. */
  const renderEditor = (s: SongRules, g: GroupCols) => {
    const sum = summarise(g.cats.map((c) => shownMode(s, c)))
    const groupBusy = g.cats.some((c) => pending[cellKey(s.song_id, c.id)])
    const msg = groupMsgs[`${s.song_id}|${g.id}`]
    const headId = `${uid}-editor-h`
    return (
      <tr className="rg-editor-row">
        <td colSpan={2 + layout.length}>
          <div
            className="rg-editor"
            id={editorId}
            role="group"
            aria-labelledby={headId}
            onKeyDown={(e) => {
              if (e.key === 'Escape') {
                e.preventDefault()
                closeEdit()
              }
            }}
          >
            <div className="rg-editor__head">
              <h3 id={headId} ref={editorHead} tabIndex={-1}>
                {g.label} pentru {s.title}
              </h3>
              <button type="button" className="cn-btn cn-btn--small" onClick={closeEdit}>
                Închide
              </button>
            </div>
            <div className="rg-editor__all">
              <span className="cn-label" aria-hidden="true">
                Tot grupul
              </span>
              <div className="rg-editor__allrow">
                <RuleSeg
                  name={`${uid}-all-${s.song_id}-${g.id}`}
                  label={`Tot grupul, ${g.label}, ${s.title}`}
                  value={sum.only}
                  labels={labels}
                  busy={groupBusy}
                  onChange={(m) => pickGroup(s, g, m)}
                />
                <span className="rg-editor__sum">
                  {groupBusy && <Busy />}
                  {categoriesWord(g.cats.length)}: {sum.words}
                </span>
              </div>
              {msg && (
                <span className="ru-msg" role="alert">
                  {msg}
                </span>
              )}
            </div>
            <ul className="rg-editor__cats">
              {g.cats.map((c) => {
                const k = cellKey(s.song_id, c.id)
                const p = pending[k]
                const mode = shownMode(s, c)
                const cm = cellMsgs[k]
                return (
                  <li key={c.id} className="rg-editor__cat">
                    <span className="rg-editor__label" aria-hidden="true">
                      {c.label}
                      {p && <Busy />}
                    </span>
                    <RuleSeg
                      words="fit"
                      name={`${uid}-${k}`}
                      label={`${c.label}, ${s.title}`}
                      value={mode}
                      labels={labels}
                      busy={!!p}
                      onChange={(m) => pick(s, c, m, mode)}
                      onFocus={() => cellFocus(k, mode)}
                      onBlur={(e) => cellBlur(k, e)}
                    />
                    {cm && (
                      <span className="ru-msg" role="alert">
                        {cm}
                      </span>
                    )}
                  </li>
                )
              })}
            </ul>
          </div>
        </td>
      </tr>
    )
  }

  // ---------- the artist's price ----------

  const priceHintId = `${uid}-price-hint`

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
    const back = before ? `${nf.format(Number(before))} ${song.price.currency}` : 'prețul grilei'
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
            ? `${s.title}: prețul grilei${u.price.base !== null ? `, ${nf.format(u.price.base)} ${u.price.currency}` : ''}.`
            : `${s.title}: prețul artistului, ${nf.format(parsed)} ${u.price.currency}.`,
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

  /** One field with "EUR" inside it; the grid price is its placeholder. "Gol: prețul din grilă" is said once, in
   *  the column's header. */
  const renderPrice = (s: SongRules) => {
    const id = s.song_id
    const saving = priceSaving[id]
    const msg = priceMsgs[id]
    const inputId = `${uid}-price-${id}`
    const msgId = `${inputId}-msg`
    const { base, currency, source } = s.price
    return (
      <td className="rg-price">
        <span className="rg-price__label" aria-hidden="true">
          Preț, gol: prețul din grilă
        </span>
        <label className="cn-sr" htmlFor={inputId}>
          Preț stabilit de artist pentru {s.title}, în {currency}
        </label>
        <span className="rg-money">
          <input
            id={inputId}
            className="rg-money__input"
            type="text"
            inputMode="numeric"
            autoComplete="off"
            placeholder={source === 'grid' && base !== null ? String(base) : 'grilă'}
            value={shownPrice(s)}
            aria-describedby={`${priceHintId} ${msgId}`}
            onFocus={() => priceFocus(s)}
            onChange={(e) => priceChange(s, e.target.value)}
            onBlur={() => commitPrice(s)}
            onKeyDown={(e) => priceKey(s, e)}
          />
          <span className="rg-money__unit" aria-hidden="true">
            {currency}
          </span>
        </span>
        <span id={msgId} className={saving ? 'rg-price__busy' : msg ? 'ru-msg' : 'rg-price__msg'}>
          {saving ? (
            <>
              <Busy /> Se salvează
            </>
          ) : (
            msg ?? ''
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
      if (from && from !== mode) snapshot.push({ songId: s.song_id, title: s.title, catId: cat.id, catLabel: cat.label, from })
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
    clearPending(keys, token)
    setBulkBusy(false)
    setBulkMsg(message)
    if (saved.length) {
      const olds = new Set(saved.map((r) => r.from))
      const one = olds.size === 1 ? [...olds][0] : undefined
      const old = one ? modeLabel(one) : 'reguli diferite'
      offer(`Regulă schimbată: ${songsWord(saved.length)}, ${cat.label}: ${old} → ${label}.`, cat.label, saved)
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
    const counts = `${nf.format(visible.length)} din ${songsWord(filtered.length)} · ${categoriesWord(allCategories.length)} în ${groupsWord(layout.length)}`
    // A failed save is also said above the grid: a closed cell has no room for a sentence.
    const songTitle = (id: string | undefined) => data.songs.find((x) => x.song_id === id)?.title ?? id ?? ''
    const failures = [
      ...Object.entries(cellMsgs).map(([k, m]) => {
        const [songId, catId] = k.split('|')
        const cat = allCategories.find((c) => c.id === catId)
        return { k, text: `${songTitle(songId)}, ${cat?.label ?? catId}: ${m}` }
      }),
      ...Object.entries(groupMsgs).map(([k, m]) => {
        const [songId, groupId] = k.split('|')
        const g = layout.find((x) => x.id === groupId)
        return { k: `g|${k}`, text: `${songTitle(songId)}, ${g?.label ?? groupId}: ${m}` }
      }),
    ]
    body = (
      <>
        <ul className="rg-legend" aria-label="Ce înseamnă fiecare regulă">
          {MODES.map((m) => (
            <li key={m}>
              <span className={`rg-pill rg-pill--${m}`}>
                <Shape kind={m} />
                <span>{labels[m]}</span>
              </span>
              <span className="rg-legend__what">{MEANING[m]}</span>
            </li>
          ))}
        </ul>

        {feed.error && (
          <Note action={retry}>
            <p>Regulile nu s-au actualizat la ultima încercare. Arătăm ultimele primite.</p>
            <p className="cn-small">{feed.error}</p>
          </Note>
        )}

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
                  {layout.map((g) => (
                    <optgroup key={g.id} label={g.label}>
                      {g.cats.map((c) => (
                        <option key={c.id} value={c.id}>
                          {c.label}
                        </option>
                      ))}
                    </optgroup>
                  ))}
                </select>
              </span>
            </label>
            <div className="ru-field">
              <span className="cn-label" aria-hidden="true">
                Regula
              </span>
              <RuleSeg
                name={`${uid}-bulk-mode`}
                label="Regula pentru categoria aleasă"
                value={bulkMode}
                labels={labels}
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
            <div className="rg-wrap">
              <table className="rg-table">
                <caption className="cn-sr">
                  Regulile pe piese și grupe de categorii, {counts}. Butonul unei grupe deschide sub piesă categoriile
                  ei.
                </caption>
                <colgroup>
                  <col className="rg-col-song" />
                  <col className="rg-col-price" />
                  {layout.map((g) => (
                    <col key={g.id} />
                  ))}
                </colgroup>
                <thead>
                  <tr>
                    <th scope="col" className="rg-song">
                      Piesa
                    </th>
                    <th scope="col" className="rg-price">
                      Preț
                      <span id={priceHintId} className="rg-th__n">
                        Gol: prețul din grilă
                      </span>
                    </th>
                    {layout.map((g) => (
                      <th key={g.id} scope="col" className="rg-gh" title={g.description ?? g.label}>
                        <span className="rg-th__name">{g.label}</span>
                        <span className="rg-th__n">{categoriesWord(g.cats.length)}</span>
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {visible.map((s) => {
                    const rights = s.rights ? RIGHTS_LINE[s.rights] : undefined
                    const openGroup =
                      edit && edit.songId === s.song_id ? layout.find((g) => g.id === edit.groupId) : undefined
                    return (
                      <Fragment key={s.song_id}>
                        <tr className={`rg-row${openGroup ? ' has-editor' : ''}`}>
                          <th scope="row" className="rg-song">
                            <span className="rg-song__title" title={s.title}>
                              {s.title}
                            </span>
                            <span className="rg-song__sub">
                              <span className="rg-song__artist" title={s.artist || undefined}>
                                {s.artist || 'Artist nenumit'}
                              </span>
                              {rights && <span className="rg-song__rights">{rights}</span>}
                            </span>
                          </th>
                          {renderPrice(s)}
                          {layout.map((g) => renderGroupCell(s, g))}
                        </tr>
                        {openGroup && renderEditor(s, openGroup)}
                      </Fragment>
                    )
                  })}
                </tbody>
              </table>
            </div>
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
