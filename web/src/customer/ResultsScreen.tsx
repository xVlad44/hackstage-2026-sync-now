import { useEffect, useReducer, useRef, useState } from 'react'
import { videoUrlOf, type Choice, type ExplainResult } from '../api'
import type { MatchMeta } from './contracts'
import { bpm, clock, secs } from './format'
import { fromModel, type SongView } from './model'
import { Notice, StatusChip } from './ui'
import VideoPlayer from './VideoPlayer'
import BeatDots from './results/BeatDots'
import CategoryBlock from './results/CategoryBlock'
import SongMap from './results/SongMap'
import SoundSwitch, { type SoundMode } from './results/SoundSwitch'
import { createPlayhead } from './results/playhead'
import { readCategory, rememberPick } from './results/read'
import './results/results.css'

function renderStatus(s: SongView, refusal: string | undefined) {
  if (refusal) return <StatusChip tone="accent">Refuzat</StatusChip>
  switch (s.job?.status) {
    case 'done':
      return <StatusChip tone="ok">Video gata</StatusChip>
    case 'failed':
      return <StatusChip tone="accent">Montaj eșuat</StatusChip>
    case 'running':
      return <StatusChip tone="busy">Montăm pe bătăi</StatusChip>
    default:
      return <StatusChip tone="idle">La rând</StatusChip>
  }
}

/** Where the model's text came from, said plainly (no badge). */
function provenance(sawFrames: boolean, hasBrief: boolean): string {
  const clip = sawFrames ? 'cadrele clipului' : 'măsurătorile clipului'
  return `Motive scrise de un model AI (Claude) din ${hasBrief ? `brief și din ${clip}` : clip}.`
}

const SAVED_RUN = 'O rulare salvată din repetiție'
const CATEGORY_HINT = 'Alege mai întâi ce promovezi: licența ține cont de categorie.'

export default function ResultsScreen({
  songs,
  explain,
  hasBrief,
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
}: {
  songs: SongView[]
  explain: ExplainResult | null
  hasBrief: boolean
  selected: string | null
  refused: Record<string, string>
  userPicked: boolean
  /** Detected industry, confirm, who picked, pinned; null on an older answer (then nothing new is shown). */
  meta: MatchMeta | null
  /** The industry in force for the price and the licence. */
  category: string | null
  /** Every industry, for the correction list. */
  categories: Choice[]
  /** The customer's correction; it does not start a new match. */
  onCategory: (id: string) => void
  /** The customer's own clip with its own sound; null when unknown. */
  clipUrl: string | null
  onSelect: (songId: string) => void
  onChoose: () => void
  onPreloaded: () => void
  onRestart: () => void
}) {
  const current = songs.find((s) => s.candidate.song_id === selected) ?? null
  const songSrc = current?.job?.status === 'done' ? videoUrlOf(current.job) : null
  const currentRefusal = current ? refused[current.candidate.song_id] : undefined

  // Before and after: the edit with the song, or the customer's clip with its own sound. The choice belongs to
  // the song it was made on, so another song (tapped here or chosen by the flow) starts with the song again.
  const [originalFor, setOriginalFor] = useState<string | null>(null)
  const original = typeof clipUrl === 'string' && clipUrl.trim() !== '' ? clipUrl : null
  const canCompare = Boolean(songSrc && original)
  const showing: SoundMode = canCompare && selected !== null && originalFor === selected ? 'original' : 'song'
  const src = showing === 'original' ? original : songSrc

  // The player's time goes straight to the beat dots, not through this screen's state.
  const [playhead] = useState(createPlayhead)

  // The industry: what the engine detected, the customer's correction, or the question when it is not sure.
  const [, rerender] = useReducer((n: number) => n + 1, 0)
  const cat = readCategory(meta, category, categories)
  const askRef = useRef<HTMLHeadingElement>(null)
  const pinned = meta?.pinned === true

  // Try to start the first finished render by itself once; any tap on a song starts that song's render.
  const [autoTry, setAutoTry] = useState(0)
  const triedFirst = useRef(false)
  useEffect(() => {
    if (songSrc && !triedFirst.current && !userPicked) {
      triedFirst.current = true
      setAutoTry((n) => n + 1)
    }
  }, [songSrc, userPicked])

  if (!songs.length) {
    return (
      <main className="screen">
        <header className="intro">
          <h1>Nicio piesă</h1>
        </header>
        <div className="pane">
          <Notice title="Nu am găsit piese potrivite pentru acest clip." />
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
  const canChoose = songReady && !needsCategory
  const placeholder = (() => {
    if (!current) return <p>Alege o piesă din listă.</p>
    if (currentRefusal) return <p>Piesa {current.title} a fost refuzată: {currentRefusal}.</p>
    if (current.job?.status === 'failed') {
      return (
        <>
          <p className="player-title">Montajul pentru {current.title} a eșuat</p>
          <p className="label">{current.job.error ?? 'Motiv necunoscut.'}</p>
          <button type="button" className="btn btn-secondary" onClick={onPreloaded}>
            Încearcă pe un clip pregătit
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

  // Who picked the songs. A saved rehearsal run says so and nothing on it reads as computed now.
  const modelText = !pinned && fromModel(explain) ? provenance(Boolean(explain.saw_frames), hasBrief) : null
  const pickedLabel = typeof meta?.pickedByLabel === 'string' && meta.pickedByLabel.trim() ? meta.pickedByLabel.trim().replace(/\.$/, '') : null
  const pickedLine = pinned
    ? (pickedLabel ?? SAVED_RUN)
    : pickedLabel
      ? modelText
        ? `${pickedLabel}. ${modelText}`
        : pickedLabel
      : modelText

  const lead =
    songs.length === 1
      ? pinned
        ? 'O piesă pentru clipul tău.'
        : 'Am găsit o piesă potrivită.'
      : pinned
        ? `${songs.length} piese pentru clipul tău. Atinge una ca să vezi montajul ei.`
        : `Am găsit ${songs.length} piese. Atinge una ca să vezi montajul ei.`

  const hint = (() => {
    if (canChoose) return null
    if (current && currentRefusal) return 'Piesa aceasta e refuzată pentru categoria ta. Alege alta.'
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
          {!pinned && explain?.status === 'running' && <p className="label">Citim clipul tău pentru motive mai bune</p>}
          {!pinned && fromModel(explain) && explain.saw_frames && explain.clip_summary && (
            <p className="explain-seen">Ce am văzut în clip: {explain.clip_summary}</p>
          )}
          {pickedLine && <p className="label rs-picked">{pickedLine}</p>}
        </div>
      </header>

      <div className="showcase">
        <div className="rs-stage">
          {canCompare && (
            <SoundSwitch
              mode={showing}
              onMode={(m) => {
                setOriginalFor(m === 'original' ? selected : null)
                setAutoTry((n) => n + 1)
              }}
            />
          )}
          <div className="rs-frame">
            <VideoPlayer
              src={src}
              title={current?.title ?? ''}
              autoTry={autoTry}
              placeholder={placeholder}
              ariaLabel={showing === 'original' ? 'Clipul tău, cu sunetul original' : undefined}
              onTime={playhead.emit}
            />
            {showing === 'song' && songSrc && current && (
              <BeatDots
                key={current.candidate.song_id}
                job={current.job}
                cut={current.candidate.cut ?? null}
                playhead={playhead}
              />
            )}
            {showing === 'original' && <p className="label rs-beats-caption rs-original-note">Clipul tău, cu sunetul filmat</p>}
          </div>
        </div>
      </div>

      <div className="list" role="radiogroup" aria-label="Piese găsite">
        {songs.map((s) => {
          const id = s.candidate.song_id
          const on = id === selected
          const cut = s.candidate.cut
          const reasons = s.modelReason
            ? [s.modelReason]
            : s.candidate.reasons.length
              ? s.candidate.reasons
              : [cut.reason]
          return (
            <button
              key={id}
              type="button"
              role="radio"
              aria-checked={on}
              className={on ? 'song is-on' : 'song'}
              onClick={() => {
                onSelect(id)
                setOriginalFor(null)
                setAutoTry((n) => n + 1)
              }}
            >
              <span className="song-head">
                <span className="song-title">{s.title}</span>
                {renderStatus(s, refused[id])}
              </span>
              {s.artist && <span className="label">{s.artist}</span>}
              {on ? (
                <span className="reasons">
                  {reasons.map((r) => (
                    <span key={r} className="reason">
                      {r}
                    </span>
                  ))}
                </span>
              ) : (
                <span className="song-reason">{reasons[0]}</span>
              )}
              {on && <SongMap cut={cut} duration={s.duration} />}
              <span className="song-meta num">
                {s.tempo !== null && <span>{bpm(s.tempo)}</span>}
                {!on && (
                  <span>
                    {clock(cut.start)}–{clock(cut.end)}
                  </span>
                )}
                <span>{secs(cut.length)}</span>
              </span>
            </button>
          )
        })}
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
