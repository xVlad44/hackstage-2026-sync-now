import { useEffect, useState } from 'react'
import { clips, firstSeconds, megabytes, percent } from './format'
import { MAX_CLIP_SECONDS, isJoined, type Run, type SongView } from './model'
import { Notice, StatusChip, type Tone } from './ui'

type StepState = 'done' | 'now' | 'next' | 'failed'

const STATE_WORD: Record<StepState, string> = { done: 'gata', now: 'acum', next: 'urmează', failed: 'a eșuat' }
const STATE_TONE: Record<StepState, Tone> = { done: 'ok', now: 'busy', next: 'idle', failed: 'accent' }

function useElapsed(since: number, running: boolean): number {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    if (!running) return
    const t = setInterval(() => setNow(Date.now()), 500)
    return () => clearInterval(t)
  }, [running])
  return Math.max(0, Math.floor((now - since) / 1000))
}

/** After this many seconds with no result the screen says it takes longer than usual. */
const SLOW_AFTER_S = 45

interface Stage {
  label: string
  state: StepState
  detail?: string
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
  // Past this many seconds with no result, the screen says so and offers a prepared clip.
  const slow = !failed && elapsed >= SLOW_AFTER_S
  const doneCount = songs.filter((s) => s.job?.status === 'done').length
  const total = run.candidates.length
  const filmed = run.source.type === 'clip'

  // Stages are marked by what the API has actually answered: the match call reads the clip, picks the songs and
  // chooses each cut; the render jobs do the montage. A saved run loads the songs picked at the rehearsal (no
  // analysis is pretended), then cuts and edits for real.
  const matched = run.phase === 'rendering'
  // Where the run stood when it failed: the upload, or the match (a failed render never comes back here).
  const failedAt: 'upload' | 'match' | null = failed ? (run.failedAt ?? 'match') : null
  const reached = matched || failedAt === 'match' || (!failed && run.phase === 'matching')
  // A saved run: the match says so; before it answers, a rehearsed scene that replays one says so.
  const pinned = run.meta ? run.meta.pinned === true : run.source.type === 'preloaded' && run.source.pinned === true
  const detected = matched ? (run.meta?.detected?.label ?? null) : null
  const matchState: StepState = matched ? 'done' : failedAt === 'match' ? 'failed' : reached ? 'now' : 'next'
  const count = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`
  const stages: Stage[] = pinned
    ? [{ label: 'Încărcăm piesele alese dinainte', state: matchState, detail: matched ? count(total, 'piesă', 'piese') : undefined }]
    : [
        { label: 'Citim clipul', state: matchState, detail: detected ?? undefined },
        { label: 'Alegem piesele', state: matchState, detail: matched ? count(total, 'piesă', 'piese') : undefined },
      ]
  const up = run.upload
  const uploading = run.phase === 'uploading'
  const uploadDone = up !== null && !uploading && failedAt !== 'upload'
  // Several clips: the server joins them once every byte has arrived, before it answers the upload.
  const joined = isJoined(run.source)
  if (joined) {
    const sent = up !== null && up.total > 0 && up.loaded >= up.total
    const joinState: StepState =
      failedAt === 'upload' ? (sent ? 'failed' : 'next') : uploadDone ? 'done' : uploading && sent ? 'now' : 'next'
    const parts = typeof run.parts === 'number' && run.parts > 1 ? run.parts : null
    stages.unshift({ label: 'Lipim clipurile', state: joinState, detail: joinState === 'done' && parts ? clips(parts) : undefined })
  }
  stages.push(
    { label: 'Tăiem pe frază', state: matched ? 'done' : 'next', detail: matched ? count(total, 'tăietură', 'tăieturi') : undefined },
    { label: 'Montăm pe ritm', state: matched ? 'now' : 'next', detail: matched ? `${doneCount} din ${total} gata` : undefined },
  )
  // After a failure, only what was done and the step that failed are shown: nothing reads as still coming.
  const shown = failed ? stages.filter((s) => s.state === 'done' || s.state === 'failed') : stages

  const seconds = run.source.type === 'clip' ? (run.source.seconds ?? null) : null
  // The server's word wins (said on the upload); before it, the length read on the phone against the default limit.
  const keptSeconds =
    typeof run.uploadTrimmedTo === 'number' ? run.uploadTrimmedTo : seconds !== null && seconds > MAX_CLIP_SECONDS + 0.5 ? MAX_CLIP_SECONDS : null

  return (
    <main className="screen">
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
          <section className="panel" aria-label={joined ? 'Încărcarea clipurilor' : 'Încărcarea clipului'}>
            <p className="row-between">
              <span>
                {failedAt === 'upload'
                  ? 'Încărcarea s-a oprit'
                  : uploading
                    ? joined
                      ? 'Încărcăm clipurile'
                      : 'Încărcăm clipul'
                    : joined
                      ? 'Clipuri încărcate'
                      : 'Clip încărcat'}
              </span>
              <span className="num">{uploadDone ? '100%' : percent(up.loaded, up.total)}</span>
            </p>
            <div
              className="bar"
              role="progressbar"
              aria-label={joined ? 'Încărcarea clipurilor' : 'Încărcarea clipului'}
              aria-valuemin={0}
              aria-valuemax={100}
              aria-valuenow={uploadDone ? 100 : Math.floor((up.loaded / Math.max(1, up.total)) * 100)}
            >
              <span style={{ width: uploadDone ? '100%' : `${Math.min(100, (up.loaded / Math.max(1, up.total)) * 100)}%` }} />
            </div>
            <p className="label num">
              {megabytes(uploadDone ? up.total : up.loaded)} din {megabytes(up.total)}
            </p>
            {filmed && keptSeconds !== null && <p className="label">Folosim {firstSeconds(keptSeconds)}</p>}
          </section>
        )}

        {shown.length > 0 && (
          <ol className="stages" aria-live="polite">
            {shown.map((s) => (
              <li key={s.label} className={`stage is-${s.state}`}>
                <span className="stage-label">{s.label}</span>
                <span className="stage-side">
                  {s.detail && <span className="label num">{s.detail}</span>}
                  <StatusChip tone={STATE_TONE[s.state]}>{STATE_WORD[s.state]}</StatusChip>
                </span>
              </li>
            ))}
          </ol>
        )}

        {slow && (
          <p className="label work-slow" role="status">
            Durează mai mult decât de obicei. Poți aștepta sau alege un clip pregătit.
          </p>
        )}

        {failed && (
          <Notice
            tone="accent"
            title={failedAt === 'upload' ? (joined ? 'Clipurile nu s-au încărcat' : 'Clipul nu s-a încărcat') : 'Nu am putut alege piesele'}
          >
            <p>{run.error ?? 'Serverul a răspuns cu o eroare. Încearcă din nou.'}</p>
          </Notice>
        )}

        <div className="actions">
          {failed ? (
            <>
              <button type="button" className="btn btn-primary" onClick={onRetry}>
                Încearcă din nou
              </button>
              {filmed && (
                <button type="button" className="btn btn-secondary" onClick={onPreloaded}>
                  Alege un clip pregătit
                </button>
              )}
            </>
          ) : (
            <>
              {slow && (
                <button type="button" className="btn btn-secondary" onClick={onPreloaded}>
                  Alege un clip pregătit
                </button>
              )}
              <button type="button" className="btn btn-secondary" onClick={onCancel}>
                Renunță
              </button>
            </>
          )}
        </div>
      </div>
    </main>
  )
}
