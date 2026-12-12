import { useEffect, useRef, useState } from 'react'
import { videoUrlOf, type ExplainResult } from '../api'
import { bpm, clock, secs } from './format'
import { fromModel, type SongView } from './model'
import { Notice, StatusChip } from './ui'
import VideoPlayer from './VideoPlayer'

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

export default function ResultsScreen({
  songs,
  explain,
  hasBrief,
  selected,
  refused,
  userPicked,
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
  onSelect: (songId: string) => void
  onChoose: () => void
  onPreloaded: () => void
  onRestart: () => void
}) {
  const current = songs.find((s) => s.candidate.song_id === selected) ?? null
  const src = current?.job?.status === 'done' ? videoUrlOf(current.job) : null
  const currentRefusal = current ? refused[current.candidate.song_id] : undefined

  // Try to start the first finished render by itself once; any tap on a song starts that song's render.
  const [autoTry, setAutoTry] = useState(0)
  const triedFirst = useRef(false)
  useEffect(() => {
    if (src && !triedFirst.current && !userPicked) {
      triedFirst.current = true
      setAutoTry((n) => n + 1)
    }
  }, [src, userPicked])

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

  const canChoose = Boolean(current && current.job?.status === 'done' && !currentRefusal)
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

  return (
    <main className="screen screen--results">
      <header className="intro">
        <h1>{songs.length === 1 ? 'Piesa pentru clipul tău' : 'Piesele pentru clipul tău'}</h1>
        <p className="lead">
          {songs.length === 1
            ? 'Am găsit o piesă potrivită.'
            : `Am găsit ${songs.length} piese. Atinge una ca să vezi montajul ei.`}
        </p>
        <div className="explain" aria-live="polite">
          {explain?.status === 'running' && <p className="label">Citim clipul tău pentru motive mai bune</p>}
          {fromModel(explain) && (
            <>
              {explain.saw_frames && explain.clip_summary && (
                <p className="explain-seen">Ce am văzut în clip: {explain.clip_summary}</p>
              )}
              <p className="label">{provenance(Boolean(explain.saw_frames), hasBrief)}</p>
            </>
          )}
        </div>
      </header>

      <div className="showcase">
        <VideoPlayer src={src} title={current?.title ?? ''} autoTry={autoTry} placeholder={placeholder} />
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
              <span className="song-meta num">
                {s.tempo !== null && <span>{bpm(s.tempo)}</span>}
                <span>
                  {clock(cut.start)}–{clock(cut.end)}
                </span>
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
          }}
        >
          Alege piesa
        </button>
        {!canChoose && current && (
          <p className="label hint">
            {currentRefusal
              ? 'Piesa aceasta e refuzată pentru categoria ta. Alege alta.'
              : current.job?.status === 'failed'
                ? 'Montajul a eșuat. Alege altă piesă sau un clip pregătit.'
                : 'Așteptăm montajul acestei piese.'}
          </p>
        )}
      </div>
    </main>
  )
}
