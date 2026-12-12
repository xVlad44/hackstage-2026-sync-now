import { useEffect, useState } from 'react'
import { megabytes, percent } from './format'
import type { Run, SongView } from './model'
import { Notice, StatusChip, type Tone } from './ui'

type StepState = 'done' | 'now' | 'next'

const STATE_WORD: Record<StepState, string> = { done: 'gata', now: 'acum', next: 'urmează' }
const STATE_TONE: Record<StepState, Tone> = { done: 'ok', now: 'busy', next: 'idle' }

function useElapsed(since: number, running: boolean): number {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    if (!running) return
    const t = setInterval(() => setNow(Date.now()), 500)
    return () => clearInterval(t)
  }, [running])
  return Math.max(0, Math.floor((now - since) / 1000))
}

export default function WorkingScreen({
  run,
  songs,
  onRetry,
  onPreloaded,
  onCancel,
}: {
  run: Run
  songs: SongView[]
  onRetry: () => void
  onPreloaded: () => void
  onCancel: () => void
}) {
  const failed = run.phase === 'failed'
  const elapsed = useElapsed(run.startedAt, !failed)
  const doneCount = songs.filter((s) => s.job?.status === 'done').length
  const total = run.candidates.length

  // Stages are marked by what the API has actually answered: the match call reads the clip, picks the songs and
  // chooses each cut; the render jobs do the montage.
  const matched = run.phase === 'rendering'
  const matching = run.phase === 'matching'
  const pinned = run.meta?.pinned === true
  const detected = matched ? (run.meta?.detected?.label ?? null) : null
  const stages: { label: string; state: StepState; detail?: string }[] = [
    { label: 'Citim clipul', state: matched ? 'done' : matching ? 'now' : 'next', detail: detected ?? undefined },
    {
      label: pinned ? 'Piesele din repetiție' : 'Alegem piesele',
      state: matched ? 'done' : matching ? 'now' : 'next',
      detail: matched ? `${total} ${total === 1 ? 'piesă' : 'piese'}` : undefined,
    },
    { label: 'Tăiem pe frază', state: matched ? 'done' : 'next', detail: matched ? `${total} ${total === 1 ? 'tăietură' : 'tăieturi'}` : undefined },
    {
      label: 'Montăm pe bătăi',
      state: matched ? 'now' : 'next',
      detail: matched ? `${doneCount} din ${total} gata` : undefined,
    },
  ]
  if (failed) {
    // Freeze the stage that broke as "now" so the error reads against it.
    for (const s of stages) if (s.state === 'now') s.state = 'next'
  }

  const up = run.upload
  const uploading = run.phase === 'uploading'
  const uploadDone = up !== null && !uploading

  return (
    <main className="screen" aria-busy={!failed}>
      <header className="intro">
        <h1>{failed ? 'Nu am putut termina' : 'Lucrăm la clipul tău'}</h1>
        {!failed && (
          <p className="lead">
            Pornit acum <span className="num">{elapsed} s</span>. Vezi mai jos ce facem în acest moment.
          </p>
        )}
      </header>

      <div className="pane">
        {up && (
          <section className="panel" aria-label="Încărcarea clipului">
            <p className="row-between">
              <span>{uploading ? 'Încărcăm clipul' : 'Clip încărcat'}</span>
              <span className="num">{uploadDone ? '100 %' : percent(up.loaded, up.total)}</span>
            </p>
            <div
              className="bar"
              role="progressbar"
              aria-label="Încărcarea clipului"
              aria-valuemin={0}
              aria-valuemax={100}
              aria-valuenow={uploadDone ? 100 : Math.floor((up.loaded / Math.max(1, up.total)) * 100)}
            >
              <span style={{ width: uploadDone ? '100%' : `${Math.min(100, (up.loaded / Math.max(1, up.total)) * 100)}%` }} />
            </div>
            <p className="label num">
              {megabytes(uploadDone ? up.total : up.loaded)} din {megabytes(up.total)}
            </p>
          </section>
        )}

        <ol className="stages" aria-live="polite">
          {stages.map((s) => (
            <li key={s.label} className={`stage is-${s.state}`}>
              <span className="stage-label">{s.label}</span>
              <span className="stage-side">
                {s.detail && <span className="label num">{s.detail}</span>}
                <StatusChip tone={STATE_TONE[s.state]}>{STATE_WORD[s.state]}</StatusChip>
              </span>
            </li>
          ))}
        </ol>

        {pinned && matched && (
          <p className="label">Rulare salvată din repetiție: piesele și motivele vin dintr-o rulare de dinainte.</p>
        )}

        {failed && (
          <Notice tone="accent" title="Ce nu a mers">
            <p>{run.error ?? 'Eroare necunoscută.'}</p>
          </Notice>
        )}

        <div className="actions">
          {failed ? (
            <>
              <button type="button" className="btn btn-primary" onClick={onRetry}>
                Încearcă din nou
              </button>
              <button type="button" className="btn btn-secondary" onClick={onPreloaded}>
                Folosește un clip pregătit
              </button>
              <button type="button" className="btn btn-quiet" onClick={onCancel}>
                Înapoi la început
              </button>
            </>
          ) : (
            <button type="button" className="btn btn-secondary" onClick={onCancel}>
              Renunță
            </button>
          )}
        </div>
      </div>
    </main>
  )
}
