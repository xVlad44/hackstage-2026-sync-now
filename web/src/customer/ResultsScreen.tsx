import { useEffect, useId, useLayoutEffect, useReducer, useRef, useState } from 'react'
import { videoUrlOf, type CatalogueSong, type CategoryGroup, type Choice, type ExplainResult } from '../api'
import { liteUrlOf, type MatchMeta } from './contracts'
import { bpm, firstSeconds, secs, span } from './format'
import {
  DEFAULT_STYLE,
  LENGTHS,
  fromModel,
  styleWords,
  type EditAdvice,
  type EditStyle,
  type MoreState,
  type SongRule,
  type SongView,
} from './model'
import { ChipChoice, Notice, StatusChip } from './ui'
import VideoPlayer from './VideoPlayer'
import BeatDots from './results/BeatDots'
import CategoryBlock from './results/CategoryBlock'
import SongMap from './results/SongMap'
import SoundSwitch, { type SoundMode } from './results/SoundSwitch'
import { createPlayhead } from './results/playhead'
import { readCategory, rememberPick, ruleWords } from './results/read'
import SongSearch from './results/SongSearch'
import EditPanel from './results/EditPanel'
import { refusalLine } from './commerce/commerceApi'
import './results/results.css'

function renderStatus(s: SongView, refusal: string | undefined) {
  if (refusal) return <StatusChip tone="accent">Refuzată</StatusChip>
  switch (s.job?.status) {
    case 'done':
      return <StatusChip tone="ok">Montaj gata</StatusChip>
    case 'failed':
      return <StatusChip tone="accent">Montaj eșuat</StatusChip>
    case 'running':
      return <StatusChip tone="busy">Montăm pe ritm</StatusChip>
    default:
      return <StatusChip tone="idle">La rând</StatusChip>
  }
}

/** The artist's rule for the chosen song, one quiet line; nothing for an automatic draft. */
function ruleLine(rule: SongRule | null | undefined): string | null {
  return ruleWords(rule)
}

/**
 * Who picked the songs, said once and plainly. A saved run says it is saved (the engine's words when it has them)
 * and that the cut and the edit are made now; nothing on it reads as picked just now.
 */
function pickedLine(meta: MatchMeta | null, explain: ExplainResult | null, hasBrief: boolean): string | null {
  if (meta?.pinned) return meta.pinnedLabel ?? 'Piese alese de Claude dinainte. Tăierea și montajul se fac acum.'
  const from = [hasBrief ? 'din cuvintele tale' : null, explain?.saw_frames === true ? 'din cadrele clipului' : null].filter(
    (s): s is string => s !== null,
  )
  const tail = from.length ? `, ${from.join(' și ')}` : ''
  if (meta?.pickedBy === 'model') return `Piese alese de Claude${tail}`
  const reasons = fromModel(explain) ? `Motive scrise de Claude${tail}` : null
  if (meta?.pickedBy === 'features') return reasons ? `Piese alese după măsurătorile audio. ${reasons}` : 'Piese alese după măsurătorile audio'
  return reasons
}

/** The one reason a card leads with, and the measured ones shown only inside the opened card. */
function reasonsOf(s: SongView): { main: string; more: string[] } {
  const c = s.candidate
  const text = (v: unknown): string | null => (typeof v === 'string' && v.trim() ? v.trim() : null)
  const engineMain = text(c.reason_main)
  const main = s.modelReason ?? engineMain ?? c.reasons[0] ?? text(c.cut.reason) ?? ''
  // Without the engine's split, a second reason may argue with the first: then the card keeps one line.
  const more =
    engineMain || s.modelReason
      ? (Array.isArray(c.reasons_more) ? c.reasons_more : []).map(text).filter((r): r is string => r !== null && r !== main)
      : []
  return { main, more }
}

/** "42 s": whole seconds for the montage-length line. */
function wholeSecs(n: number): string {
  return `${Math.max(1, Math.round(n))} s`
}

/** The lengths worth offering: "Cât clipul", and 15 or 30 s only when shorter than the clip (once its length is known). */
function lengthChoices(clipLength: number | null): { value: string; label: string }[] {
  return LENGTHS.filter((l) => l.seconds === null || clipLength === null || l.seconds < clipLength - 0.05).map((l) => ({
    value: l.value,
    label: l.label,
  }))
}

/** The end card's lines as one sentence, or null when the montage has none (no lines, or the job says it has none). */
function endCardLine(s: SongView | null): string | null {
  if (!s || s.job?.end_card === false) return null
  const raw: unknown = s.candidate.end_card_lines
  if (!Array.isArray(raw)) return null
  const lines = raw
    .filter((l): l is string => typeof l === 'string')
    .map((l) => l.trim())
    .filter(Boolean)
    .slice(0, 2)
  return lines.length ? `Montajul se încheie cu un carton: ${lines.join(', ')}` : null
}

const CATEGORY_HINT = 'Alege mai întâi categoria: regulile artistului țin cont de ea.'
const MAX_NUDGE = 120

/** What "Editează montajul" works on: the selected song, its style in force, Claude's recommendations for it. */
export interface EditInput {
  songId: string
  title: string
  style: EditStyle
  advice: EditAdvice | null
  adviceOff: boolean
  onAdvice: () => void
  onApply: (style: EditStyle) => void
  /** The panel holds changes that were not applied. */
  onDirty: (dirty: boolean) => void
}

type Panel = 'search' | 'length' | 'edit'

/**
 * "Arată alte 3 piese" with its optional words and the model's directions, then three quiet actions that each open
 * one panel under the songs (in the scrolling part, so the video above stays in view): "Caută o piesă anume",
 * "Altă durată", "Editează montajul". Each is off with its sentence when it cannot help; a failure says the
 * server's words and the set in view stays.
 */
function MoreSongs({
  more,
  onMore,
  pick,
  canPick,
  catalogue,
  category,
  onPickSong,
  lengths,
  length,
  onLength,
  nudges,
  edit,
}: {
  more: MoreState
  onMore: (nudge: string) => void
  pick: MoreState
  canPick: boolean
  catalogue: CatalogueSong[]
  category: string | null
  onPickSong: (songId: string) => void
  /** "Altă durată": the lengths worth offering for this clip, and the one the set in view has. */
  lengths: { value: string; label: string }[]
  length: string
  onLength: (seconds: number | null) => void
  /** Directions the model wrote for this clip; [] for none. */
  nudges: string[]
  /** null when the selected song has no montage to edit. */
  edit: EditInput | null
}) {
  const [nudge, setNudge] = useState('')
  const [panel, setPanel] = useState<Panel | null>(null)
  const toggles = useRef<Record<Panel, HTMLButtonElement | null>>({ search: null, length: null, edit: null })
  const refocus = useRef<Panel | null>(null)
  const nudgeId = useId()
  const noteId = useId()
  const nudgesId = useId()
  const panelId = useId()
  const busy = more.state === 'loading' || pick.state === 'loading'
  const off = busy || more.state === 'done'
  const ask = () => {
    if (!off) onMore(nudge)
  }
  const canLength = lengths.length > 1
  const shown: Panel | null =
    panel === 'search' && !canPick ? null : panel === 'length' && !canLength ? null : panel === 'edit' && !edit ? null : panel

  // Closing a panel (Escape, "Închide", a choice) puts the keyboard back on its action.
  useEffect(() => {
    if (panel !== null || refocus.current === null) return
    const back = refocus.current
    refocus.current = null
    toggles.current[back]?.focus()
  }, [panel])
  const close = () => {
    refocus.current = panel
    setPanel(null)
  }
  const toggle = (p: Panel) => {
    if (busy) return
    if (shown === p) close()
    else setPanel(p)
  }

  const toggleButton = (p: Panel, words: string) => (
    <button
      ref={(el) => {
        toggles.current[p] = el
      }}
      type="button"
      className="btn btn-quiet rs-search-open"
      aria-expanded={shown === p}
      aria-controls={shown === p ? panelId : undefined}
      aria-disabled={busy}
      onClick={() => toggle(p)}
    >
      {words}
    </button>
  )

  return (
    <div className="rs-more-songs">
      <div className="field">
        <label className="label" htmlFor={nudgeId}>
          Ce ai vrea altfel, opțional
        </label>
        <input
          id={nudgeId}
          className="input"
          type="text"
          maxLength={MAX_NUDGE}
          autoComplete="off"
          enterKeyHint="search"
          value={nudge}
          onChange={(e) => setNudge(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter') {
              e.preventDefault()
              ask()
            }
          }}
        />
      </div>
      <div className="rs-more-actions">
        <button
          type="button"
          className="btn btn-secondary"
          aria-disabled={off}
          aria-describedby={more.state === 'done' && more.message ? noteId : undefined}
          onClick={ask}
        >
          {more.state === 'loading' ? 'Căutăm alte piese' : 'Arată alte 3 piese'}
        </button>
        {canPick && toggleButton('search', 'Caută o piesă anume')}
        {canLength && toggleButton('length', 'Altă durată')}
        {edit && toggleButton('edit', 'Editează montajul')}
      </div>
      {nudges.length > 0 && more.state !== 'done' && (
        <div className="field rs-nudges" role="group" aria-labelledby={nudgesId}>
          <span className="label" id={nudgesId}>
            Sau spune direcția
          </span>
          <div className="chips">
            {nudges.map((n) => (
              <button key={n} type="button" className="chip" aria-disabled={off} onClick={() => !off && onMore(n)}>
                {n}
              </button>
            ))}
          </div>
        </div>
      )}
      {more.state === 'done' && more.message && (
        <p className="label" id={noteId}>
          {more.message}
        </p>
      )}
      {more.state === 'error' && (
        <Notice tone="accent" title="Nu am putut aduce alte piese">
          {more.message && <p className="label">{more.message}</p>}
        </Notice>
      )}
      {pick.state === 'error' && pick.message && <Notice tone="accent" title={pick.message.replace(/[.\s]+$/, '')} />}
      {shown === 'search' && (
        <div id={panelId}>
          <SongSearch
            catalogue={catalogue}
            category={category}
            onClose={close}
            onChoose={(id) => {
              close()
              onPickSong(id)
            }}
          />
        </div>
      )}
      {shown === 'length' && (
        <div
          id={panelId}
          className="rs-length"
          onKeyDown={(e) => {
            if (e.key === 'Escape') {
              e.stopPropagation()
              close()
            }
          }}
        >
          <ChipChoice
            legend="Durata montajului"
            name="montage-length-again"
            options={lengths}
            value={length}
            onChange={(v) => {
              close()
              if (v === length) return
              onLength(LENGTHS.find((l) => l.value === v)?.seconds ?? null)
            }}
          />
        </div>
      )}
      {shown === 'edit' && edit && (
        <div id={panelId}>
          <EditPanel
            key={edit.songId}
            title={edit.title}
            style={edit.style}
            busy={busy}
            advice={edit.advice}
            adviceOff={edit.adviceOff}
            onAdvice={edit.onAdvice}
            onApply={(style) => {
              // Applied: the panel closes and the screen takes the person back to the player.
              refocus.current = null
              setPanel(null)
              edit.onApply(style)
            }}
            onDirty={edit.onDirty}
            onClose={close}
          />
        </div>
      )}
    </div>
  )
}
/** The smallest video height on a short screen; under it the video may reach under the bar. */
const MIN_VIDEO_H = 220

function SongCard({
  s,
  on,
  refusal,
  onPick,
}: {
  s: SongView
  on: boolean
  refusal: string | undefined
  onPick: () => void
}) {
  const id = useId()
  const cut = s.candidate.cut
  const { main, more } = reasonsOf(s)
  const rule = on ? ruleLine(s.rule) : null
  return (
    <button
      type="button"
      role="radio"
      aria-checked={on}
      aria-labelledby={`${id}-t ${id}-s`}
      aria-describedby={`${id}-d`}
      className={on ? 'song is-on' : 'song'}
      onClick={onPick}
    >
      <span className="song-head">
        <span className="song-title" id={`${id}-t`}>
          {s.title}
        </span>
        <span id={`${id}-s`}>{renderStatus(s, refusal)}</span>
      </span>
      <span id={`${id}-d`} className="song-desc">
        {s.artist && <span className="label song-artist">{s.artist}</span>}
        {rule && <span className="rs-rule">{rule}</span>}
        {main && <span className={on ? 'song-reason is-open' : 'song-reason'}>{main}</span>}
        {on && more.length > 0 && (
          <span className="reasons">
            {more.map((r) => (
              <span key={r} className="reason">
                {r}
              </span>
            ))}
          </span>
        )}
      </span>
      {on && <SongMap cut={cut} duration={s.duration} />}
      <span className="song-meta num">
        {/* the tempo once: not here when the reason on the card already gives it */}
        {s.tempo !== null && !/\bbpm\b/i.test(main) && <span>{bpm(s.tempo)}</span>}
        {!on && <span>{span(cut.start, cut.end)}</span>}
        <span>{secs(cut.length)}</span>
      </span>
    </button>
  )
}

export default function ResultsScreen({
  songs,
  explain,
  hasBrief,
  filmed,
  selected,
  refused,
  userPicked,
  meta,
  category,
  categories,
  onCategory,
  clipUrl,
  clipLiteUrl = null,
  onSelect,
  onChoose,
  onPreloaded,
  onRestart,
  sets,
  setLabel,
  more,
  onMore,
  onSet,
  pick,
  canPick,
  catalogue,
  onPickSong,
  onLength,
  joined,
  categoryGroups = null,
  edited = {},
  onEdit,
  advice = {},
  adviceGone = false,
  onAdvice,
  nudges = [],
}: {
  /** Songs of the set in view rendered again with the customer's style (the first render kept for going back). */
  edited?: Record<string, { style: EditStyle }>
  /** "Aplică editarea": the song rendered again with this style; the default style puts the first render back. */
  onEdit: (songId: string, style: EditStyle) => void
  /** "Ce ar schimba Claude" per song, and whether the server has the route at all. */
  advice?: Record<string, EditAdvice>
  adviceGone?: boolean
  onAdvice: (songId: string) => void
  /** Directions the model wrote for this clip (`nudge_suggestions`). */
  nudges?: string[]
  /** The categories' groups for the list behind "Schimbă"; null on an older server (one flat list). */
  categoryGroups?: CategoryGroup[] | null
  /** Which set of songs is in view, of how many ("Setul 2 din 2"), what it is in words ("aceleași piese, 30 s"), and
   *  its montage length against the clip's (the answer's word; null when the whole clip is used or unknown). */
  sets: { index: number; count: number; note: string | null; target: number | null; clipLength: number | null }
  /** "Altă durată": the songs in view, cut again at this length (null: as long as the clip). */
  onLength: (seconds: number | null) => void
  /** Several clips chosen together: how many were sent, and how many the server joined (null: it did not say). */
  joined: { asked: number; parts: number | null } | null
  /** Who picked a set asked for with "Arată alte 3 piese" or "Caută o piesă anume"; null for the first pick. */
  setLabel: string | null
  more: MoreState
  onMore: (nudge: string) => void
  onSet: (index: number) => void
  /** "Caută o piesă anume": the customer's own song being cut, or why it could not be. */
  pick: MoreState
  canPick: boolean
  /** The catalogue the flow loaded, searched on the phone. */
  catalogue: CatalogueSong[]
  onPickSong: (songId: string) => void
  songs: SongView[]
  explain: ExplainResult | null
  hasBrief: boolean
  /** The clip was filmed on this device (else a prepared clip). */
  filmed: boolean
  selected: string | null
  refused: Record<string, string>
  userPicked: boolean
  /** Detected category, confirm, who picked, pinned; null on an older answer (then nothing new is shown). */
  meta: MatchMeta | null
  /** The category in force for the price and the draft. */
  category: string | null
  /** Every category, for the correction list. */
  categories: Choice[]
  /** The customer's correction; it does not start a new match. */
  onCategory: (id: string) => void
  /** The clip with its own sound; null when unknown. */
  clipUrl: string | null
  /** Its light copy for slow links; null when there is none. */
  clipLiteUrl?: string | null
  onSelect: (songId: string) => void
  onChoose: () => void
  onPreloaded: () => void
  onRestart: () => void
}) {
  const current = songs.find((s) => s.candidate.song_id === selected) ?? null
  const songSrc = current?.job?.status === 'done' ? videoUrlOf(current.job) : null
  const songLite = songSrc ? liteUrlOf(current?.job) : null
  const currentRefusal = current ? refused[current.candidate.song_id] : undefined

  // Before and after: the edit with the song, or the clip with its own sound. The choice belongs to the song it
  // was made on, so another song (tapped here or chosen by the flow) starts with the song again.
  const [originalFor, setOriginalFor] = useState<string | null>(null)
  const original = typeof clipUrl === 'string' && clipUrl.trim() !== '' ? clipUrl : null
  const canCompare = Boolean(songSrc && original)
  const showing: SoundMode = canCompare && selected !== null && originalFor === selected ? 'original' : 'song'
  const src = showing === 'original' ? original : songSrc
  const liteSrc = showing === 'original' ? clipLiteUrl : songLite
  const originalWords = filmed ? 'Clipul tău, cu sunetul filmat' : 'Clipul pregătit, cu sunetul lui'

  // The player's time goes straight to the beat dots, not through this screen's state.
  const [playhead] = useState(createPlayhead)

  // The category: what the engine detected, the customer's correction, or the question when it is not sure.
  const [, rerender] = useReducer((n: number) => n + 1, 0)
  const cat = readCategory(meta, category, categories)
  const askRef = useRef<HTMLHeadingElement>(null)
  // A set asked for with "Arată alte 3 piese" is a fresh pick, never the saved run.
  const pinned = setLabel === null && meta?.pinned === true

  // Try to start the first finished render by itself once; any tap on a song starts that song's render.
  const [autoTry, setAutoTry] = useState(0)
  const triedFirst = useRef(false)

  // "Editează montajul": changes held in the panel keep "Alege" off; an applied edit takes the person back to the
  // player, and its new montage starts once its render is done (and the player can play it).
  const [editDirty, setEditDirty] = useState(false)
  const [playAfterEdit, setPlayAfterEdit] = useState<{ songId: string; from: string | null } | null>(null)
  const frameRef = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (!playAfterEdit) return
    if (!current || current.candidate.song_id !== playAfterEdit.songId) {
      setPlayAfterEdit(null)
      return
    }
    if (songSrc && songSrc !== playAfterEdit.from) {
      setPlayAfterEdit(null)
      setAutoTry((n) => n + 1)
    }
  }, [playAfterEdit, current, songSrc])
  const backToPlayer = () => {
    const el = frameRef.current
    if (!el) return
    let smooth = true
    try {
      smooth = !window.matchMedia('(prefers-reduced-motion: reduce)').matches
    } catch {
      smooth = false
    }
    el.scrollIntoView({ block: 'start', behavior: smooth ? 'smooth' : 'auto' })
    try {
      el.focus({ preventScroll: true })
    } catch {
      el.focus()
    }
  }

  // When a new set arrives: the keyboard goes to its first card, the screen reader hears how many, and its first
  // finished render may start by itself again.
  const listRef = useRef<HTMLDivElement>(null)
  const [newSaid, setNewSaid] = useState('')
  const seenSets = useRef(sets.count)
  useEffect(() => {
    if (sets.count > seenSets.current) {
      triedFirst.current = false
      const note = sets.note
      setNewSaid(
        note ? note.charAt(0).toLocaleUpperCase('ro-RO') + note.slice(1) : songs.length === 1 ? 'O piesă nouă' : `${songs.length} piese noi`,
      )
      listRef.current?.querySelector<HTMLElement>('.song')?.focus()
    }
    seenSets.current = sets.count
  }, [sets.count, sets.note, songs.length])

  useEffect(() => {
    if (songSrc && !triedFirst.current && !userPicked) {
      triedFirst.current = true
      setAutoTry((n) => n + 1)
    }
  }, [songSrc, userPicked])

  // On the phone the video takes the height left between its top and the docked bar, so its bottom edge and its
  // play button stay in view above "Alege piesa" (also in the 390 x 700 frame on the stage).
  useLayoutEffect(() => {
    const el = frameRef.current
    if (!el) return
    const fit = () => {
      if (window.innerWidth >= 1024) {
        el.style.removeProperty('--rs-video-h')
        return
      }
      const bar = document.querySelector<HTMLElement>('.flow main .actions')
      const dock = bar && getComputedStyle(bar).position === 'sticky' ? bar.getBoundingClientRect().height : 0
      const top = el.getBoundingClientRect().top + window.scrollY
      const h = Math.max(MIN_VIDEO_H, Math.floor(window.innerHeight - top - dock - 12))
      el.style.setProperty('--rs-video-h', `${h}px`)
    }
    fit()
    window.addEventListener('resize', fit)
    const ro = typeof ResizeObserver === 'undefined' ? null : new ResizeObserver(fit)
    const intro = el.closest('main')?.querySelector('.intro')
    const bar = el.closest('main')?.querySelector('.actions')
    if (ro && intro) ro.observe(intro)
    if (ro && bar) ro.observe(bar)
    return () => {
      window.removeEventListener('resize', fit)
      ro?.disconnect()
    }
  }, [songs.length])

  if (!songs.length) {
    return (
      <main className="screen">
        <header className="intro">
          <h1>Nicio piesă</h1>
        </header>
        <div className="pane">
          <Notice title="Nu am găsit piese potrivite pentru acest clip" />
          <div className="actions">
            <button type="button" className="btn btn-primary" onClick={onRestart}>
              Începe din nou
            </button>
          </div>
        </div>
      </main>
    )
  }

  const needsCategory = cat?.needsChoice === true
  const songReady = Boolean(current && current.job?.status === 'done' && !currentRefusal)
  const searching = more.state === 'loading' || pick.state === 'loading'
  const canChoose = songReady && !needsCategory && !searching && !editDirty
  const placeholder = (() => {
    if (!current) return <p>Alege o piesă din listă.</p>
    if (currentRefusal) return <p>{refusalLine(currentRefusal)}</p>
    if (current.job?.status === 'failed') {
      return (
        <>
          <p className="player-title">Montajul pentru {current.title} a eșuat</p>
          <p className="label">Alege altă piesă sau încearcă pe un clip pregătit.</p>
          <button type="button" className="btn btn-secondary" onClick={onPreloaded}>
            Alege un clip pregătit
          </button>
        </>
      )
    }
    return (
      <>
        <p className="player-title">Montăm pe ritm</p>
        <p className="label">
          {current.title}, {current.job?.status === 'running' ? 'în lucru' : 'la rând'}
        </p>
      </>
    )
  })()

  const picked = setLabel ?? pickedLine(meta, explain, hasBrief)
  const trimmed = typeof meta?.clipTrimmedTo === 'number' ? Math.round(meta.clipTrimmedTo) : null
  // A shorter montage than the clip, as the answer says it: the render took the liveliest parts.
  const shorter =
    sets.target !== null && sets.clipLength !== null && sets.target < sets.clipLength - 0.05
      ? `Montaj de ${wholeSecs(sets.target)} din ${filmed ? 'clipul tău' : 'clipul pregătit'} de ${wholeSecs(sets.clipLength)}, din cele mai vii momente`
      : null
  const endCard = showing === 'song' && songSrc ? endCardLine(current) : null
  // Several clips sent, and an older server that kept the first one only.
  const firstOnly = joined !== null && joined.asked > 1 && joined.parts === null
  const parts = joined && joined.parts !== null && joined.parts > 1 ? joined.parts : null
  const lengthValue = sets.target === 15 ? '15' : sets.target === 30 ? '30' : 'clip'
  // The selected song's edits: the style in force and the line that names it.
  const currentEdit = current ? edited[current.candidate.song_id] : undefined
  const editedWords = currentEdit && showing === 'song' ? styleWords(currentEdit.style) : ''
  const editInput: EditInput | null =
    current && !currentRefusal && (current.job?.status === 'done' || currentEdit)
      ? {
          songId: current.candidate.song_id,
          title: current.title,
          style: currentEdit?.style ?? DEFAULT_STYLE,
          advice: advice[current.candidate.song_id] ?? null,
          adviceOff: adviceGone,
          onAdvice: () => onAdvice(current.candidate.song_id),
          onApply: (style) => {
            setPlayAfterEdit({ songId: current.candidate.song_id, from: songSrc })
            onEdit(current.candidate.song_id, style)
            backToPlayer()
          },
          onDirty: setEditDirty,
        }
      : null

  // What is playing, and how many more songs are below.
  const others = songs.length - 1
  const rest = others === 1 ? ' Derulează pentru cealaltă piesă.' : others > 1 ? ` Derulează pentru celelalte ${others} piese.` : ''
  const lead = current
    ? showing === 'original'
      ? `Se aude ${originalWords.charAt(0).toLocaleLowerCase('ro-RO')}${originalWords.slice(1)}.${rest}`
      : `Se aude ${current.title}${current.artist ? `, ${current.artist}` : ''}.${rest}`
    : songs.length === 1
      ? 'O piesă pentru clipul tău.'
      : `${songs.length} piese pentru clipul tău.`

  const hint = (() => {
    if (editDirty) return 'Aplică editarea sau închide panoul.'
    if (canChoose || searching) return null
    if (current && currentRefusal) return 'Cererea pentru această piesă a fost refuzată. Alege alta.'
    if (current?.job?.status === 'failed') return 'Montajul a eșuat. Alege altă piesă sau un clip pregătit.'
    if (needsCategory) return CATEGORY_HINT
    if (current) return 'Așteptăm montajul acestei piese.'
    return null
  })()

  return (
    <main className="screen screen--results">
      <header className="intro">
        <h1>{songs.length === 1 ? 'Piesa pentru clipul tău' : 'Piesele pentru clipul tău'}</h1>
        <p className="lead">{lead}</p>
      </header>

      <div className="showcase">
        <div className="rs-stage">
          <div className="rs-frame" ref={frameRef} tabIndex={-1}>
            <VideoPlayer
              src={src}
              liteSrc={liteSrc}
              title={current?.title ?? ''}
              autoTry={autoTry}
              placeholder={placeholder}
              ariaLabel={showing === 'original' ? originalWords : undefined}
              onTime={playhead.emit}
            />
            {showing === 'song' && songSrc && current && (
              <BeatDots
                key={current.candidate.song_id}
                job={current.job}
                cut={current.candidate.cut ?? null}
                playhead={playhead}
                parts={parts}
              />
            )}
            {showing === 'original' && <p className="label rs-beats-caption rs-original-note">{originalWords}</p>}
          </div>
          {(shorter || endCard || editedWords) && (
            <div className="rs-notes">
              {editedWords && current && (
                <div className="rs-edited">
                  <p className="label">Editat: {editedWords}</p>
                  <button
                    type="button"
                    className="btn btn-quiet rs-revert"
                    aria-disabled={searching}
                    onClick={() => {
                      if (!searching) onEdit(current.candidate.song_id, DEFAULT_STYLE)
                    }}
                  >
                    Revino la montajul inițial
                  </button>
                </div>
              )}
              {shorter && <p className="label">{shorter}</p>}
              {endCard && <p className="label">{endCard}</p>}
            </div>
          )}
          {canCompare && (
            <SoundSwitch
              mode={showing}
              onMode={(m) => {
                setOriginalFor(m === 'original' ? selected : null)
                setAutoTry((n) => n + 1)
              }}
            />
          )}
        </div>
      </div>

      <div className="rs-about">
        {cat && (
          <CategoryBlock
            view={cat}
            groups={categoryGroups}
            askRef={askRef}
            onRestart={onRestart}
            onPick={(id) => {
              rememberPick(meta, id)
              rerender()
              onCategory(id)
            }}
          />
        )}
        <div className="explain" aria-live="polite">
          {!pinned && explain?.status === 'running' && <p className="label">Citim clipul pentru motive mai bune</p>}
          {!pinned && fromModel(explain) && explain.saw_frames && explain.clip_summary && (
            <p className="explain-seen">Ce am văzut în clip: {explain.clip_summary}</p>
          )}
          {picked && <p className="label rs-picked">{picked}</p>}
          {firstOnly && <p className="label">Am folosit doar primul clip</p>}
          {trimmed !== null && <p className="label">Am folosit {firstSeconds(trimmed)} din clip</p>}
        </div>
      </div>

      <div className="rs-songs">
        {sets.count > 1 && !searching && (
          <nav className="rs-sets" aria-label="Seturi de piese">
            {sets.index > 0 && (
              <button type="button" className="btn btn-quiet rs-set-btn" onClick={() => onSet(sets.index - 1)}>
                Înapoi la piesele dinainte
              </button>
            )}
            <span className="label rs-set-count">
              Setul {sets.index + 1} din {sets.count}
              {sets.note ? `: ${sets.note}` : ''}
            </span>
            {sets.index < sets.count - 1 && (
              <button type="button" className="btn btn-quiet rs-set-btn" onClick={() => onSet(sets.index + 1)}>
                Înainte
              </button>
            )}
          </nav>
        )}

        {searching ? (
          <p className="rs-busy tone-busy" role="status">
            <span className="dot" aria-hidden="true" />
            {pick.state === 'loading' ? (pick.label ?? 'Tăiem și montăm piesa aleasă') : 'Căutăm alte piese'}
          </p>
        ) : (
          <div className="list" role="radiogroup" aria-label="Piese găsite" ref={listRef}>
            {songs.map((s) => {
              const id = s.candidate.song_id
              return (
                <SongCard
                  key={id}
                  s={s}
                  on={id === selected}
                  refusal={refused[id]}
                  onPick={() => {
                    onSelect(id)
                    setOriginalFor(null)
                    setAutoTry((n) => n + 1)
                  }}
                />
              )
            })}
          </div>
        )}

        <MoreSongs
          more={more}
          onMore={onMore}
          pick={pick}
          canPick={canPick}
          catalogue={catalogue}
          category={category}
          onPickSong={onPickSong}
          lengths={lengthChoices(sets.clipLength)}
          length={lengthValue}
          onLength={onLength}
          nudges={nudges}
          edit={editInput}
        />
        <p className="visually-hidden" aria-live="polite">
          {newSaid}
        </p>
      </div>

      <div className="actions">
        <button
          type="button"
          className="btn btn-primary"
          aria-disabled={!canChoose}
          onClick={() => {
            if (canChoose) onChoose()
            else if (hint === CATEGORY_HINT) askRef.current?.focus()
          }}
        >
          <span className="btn-clamp">{current ? `Alege ${current.title}` : 'Alege piesa'}</span>
        </button>
        {hint && <p className="label hint">{hint}</p>}
      </div>
    </main>
  )
}
