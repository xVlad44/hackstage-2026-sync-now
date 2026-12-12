import { useEffect, useId, useLayoutEffect, useReducer, useRef, useState } from 'react'
import { videoUrlOf, type Choice, type ExplainResult } from '../api'
import type { MatchMeta } from './contracts'
import { bpm, secs, span } from './format'
import { fromModel, type MoreState, type SongRule, type SongView } from './model'
import { Notice, StatusChip } from './ui'
import VideoPlayer from './VideoPlayer'
import BeatDots from './results/BeatDots'
import CategoryBlock from './results/CategoryBlock'
import SongMap from './results/SongMap'
import SoundSwitch, { type SoundMode } from './results/SoundSwitch'
import { createPlayhead } from './results/playhead'
import { readCategory, rememberPick } from './results/read'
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
      return <StatusChip tone="busy">Montăm pe bătăi</StatusChip>
    default:
      return <StatusChip tone="idle">La rând</StatusChip>
  }
}

/** The artist's rule for the chosen song, one quiet line; nothing for an automatic draft. */
function ruleLine(rule: SongRule | null | undefined): string | null {
  if (rule === 'approval') return 'Cu acordul artistului'
  if (rule === 'refused') return 'Artistul nu acceptă această categorie'
  return null
}

/**
 * Who picked the songs, said once and plainly. A saved run says it is saved (the engine's words when it has them)
 * and that the cut and the edit are made now; nothing on it reads as picked just now.
 */
function pickedLine(meta: MatchMeta | null, explain: ExplainResult | null, hasBrief: boolean): string | null {
  if (meta?.pinned) return meta.pinnedLabel ?? 'Piese alese de Claude la repetiție. Tăierea și montajul se fac acum.'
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

const CATEGORY_HINT = 'Alege mai întâi categoria: regulile artistului țin cont de ea.'
const MAX_NUDGE = 120

/**
 * "Arată alte 3 piese" and its optional words, after the cards (in the scrolling part, so the video above stays in
 * view). Off with its sentence once the catalogue has nothing more; a failure says the server's words.
 */
function MoreSongs({ more, onMore }: { more: MoreState; onMore: (nudge: string) => void }) {
  const [nudge, setNudge] = useState('')
  const nudgeId = useId()
  const noteId = useId()
  const off = more.state === 'loading' || more.state === 'done'
  const ask = () => {
    if (!off) onMore(nudge)
  }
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
      <button
        type="button"
        className="btn btn-secondary"
        aria-disabled={off}
        aria-describedby={more.state === 'done' && more.message ? noteId : undefined}
        onClick={ask}
      >
        {more.state === 'loading' ? 'Căutăm alte piese' : 'Arată alte 3 piese'}
      </button>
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
        {s.tempo !== null && <span>{bpm(s.tempo)}</span>}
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
  onSelect,
  onChoose,
  onPreloaded,
  onRestart,
  sets,
  setLabel,
  more,
  onMore,
  onSet,
}: {
  /** Which set of songs is in view, of how many ("Setul 2 din 2"). */
  sets: { index: number; count: number }
  /** Who picked a set asked for with "Arată alte 3 piese"; null for the first pick. */
  setLabel: string | null
  more: MoreState
  onMore: (nudge: string) => void
  onSet: (index: number) => void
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
  onSelect: (songId: string) => void
  onChoose: () => void
  onPreloaded: () => void
  onRestart: () => void
}) {
  const current = songs.find((s) => s.candidate.song_id === selected) ?? null
  const songSrc = current?.job?.status === 'done' ? videoUrlOf(current.job) : null
  const currentRefusal = current ? refused[current.candidate.song_id] : undefined

  // Before and after: the edit with the song, or the clip with its own sound. The choice belongs to the song it
  // was made on, so another song (tapped here or chosen by the flow) starts with the song again.
  const [originalFor, setOriginalFor] = useState<string | null>(null)
  const original = typeof clipUrl === 'string' && clipUrl.trim() !== '' ? clipUrl : null
  const canCompare = Boolean(songSrc && original)
  const showing: SoundMode = canCompare && selected !== null && originalFor === selected ? 'original' : 'song'
  const src = showing === 'original' ? original : songSrc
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

  // When a new set arrives: the keyboard goes to its first card, the screen reader hears how many, and its first
  // finished render may start by itself again.
  const listRef = useRef<HTMLDivElement>(null)
  const [newSaid, setNewSaid] = useState('')
  const seenSets = useRef(sets.count)
  useEffect(() => {
    if (sets.count > seenSets.current) {
      triedFirst.current = false
      setNewSaid(songs.length === 1 ? 'O piesă nouă' : `${songs.length} piese noi`)
      listRef.current?.querySelector<HTMLElement>('.song')?.focus()
    }
    seenSets.current = sets.count
  }, [sets.count, songs.length])

  useEffect(() => {
    if (songSrc && !triedFirst.current && !userPicked) {
      triedFirst.current = true
      setAutoTry((n) => n + 1)
    }
  }, [songSrc, userPicked])

  // On the phone the video takes the height left between its top and the docked bar, so its bottom edge and its
  // play button stay in view above "Alege piesa" (also in the 390 x 700 frame on the stage).
  const frameRef = useRef<HTMLDivElement>(null)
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
  const searching = more.state === 'loading'
  const canChoose = songReady && !needsCategory && !searching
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
        <p className="player-title">Montăm pe bătăi</p>
        <p className="label">
          {current.title}, {current.job?.status === 'running' ? 'în lucru' : 'la rând'}
        </p>
      </>
    )
  })()

  const picked = setLabel ?? pickedLine(meta, explain, hasBrief)
  const trimmed = typeof meta?.clipTrimmedTo === 'number' ? Math.round(meta.clipTrimmedTo) : null

  const lead =
    songs.length === 1 ? 'O piesă pentru clipul tău.' : `${songs.length} piese pentru clipul tău. Atinge una ca să vezi montajul ei.`

  const hint = (() => {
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
          <div className="rs-frame" ref={frameRef}>
            <VideoPlayer
              src={src}
              title={current?.title ?? ''}
              autoTry={autoTry}
              placeholder={placeholder}
              ariaLabel={showing === 'original' ? originalWords : undefined}
              onTime={playhead.emit}
            />
            {showing === 'song' && songSrc && current && (
              <BeatDots key={current.candidate.song_id} job={current.job} cut={current.candidate.cut ?? null} playhead={playhead} />
            )}
            {showing === 'original' && <p className="label rs-beats-caption rs-original-note">{originalWords}</p>}
          </div>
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
          {trimmed !== null && <p className="label">Am folosit primele {trimmed} secunde din clip</p>}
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
            Căutăm alte piese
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

        <MoreSongs more={more} onMore={onMore} />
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
          Alege piesa
        </button>
        {hint && <p className="label hint">{hint}</p>}
      </div>
    </main>
  )
}
