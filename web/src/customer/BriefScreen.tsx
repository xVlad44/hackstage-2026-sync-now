import { useId, useState } from 'react'
import type { PreloadedClip } from '../api'
import { secs } from './format'
import { BackButton, CheckIcon, Notice } from './ui'

const MAX_BRIEF = 400

export default function BriefScreen({
  fallback,
  preloaded,
  onRetryClips,
  onBack,
  onSubmit,
}: {
  /** Entered after a failed render: the brief is optional, the pre-loaded clip is the point. */
  fallback: boolean
  preloaded: { state: 'loading' | 'ready' | 'error'; clips: PreloadedClip[]; error?: string }
  onRetryClips: () => void
  onBack: () => void
  onSubmit: (clipId: string, brief: string) => void
}) {
  const [brief, setBrief] = useState('')
  const [clipId, setClipId] = useState<string | null>(null)
  const [tried, setTried] = useState(false)
  const briefId = useId()
  const briefOk = fallback || brief.trim().length >= 3
  const ok = briefOk && clipId !== null

  return (
    <main className="screen">
      <header className="intro">
        <BackButton onClick={onBack} />
        <h1>{fallback ? 'Alege un clip pregătit' : 'Scrie un brief'}</h1>
        <p className="lead">
          {fallback
            ? 'Montăm piesele pe un clip pregătit de noi. Brieful e opțional.'
            : 'Spune în câteva cuvinte ce promovezi și cum vrei să sune. Alegi apoi un clip pregătit, ca să ai mereu un video.'}
        </p>
      </header>

      <div className="pane">
        <div className="field">
          <label className="label" htmlFor={briefId}>
            {fallback ? 'Brief (opțional)' : 'Brief'}
          </label>
          <textarea
            id={briefId}
            className="input textarea"
            rows={4}
            maxLength={MAX_BRIEF}
            value={brief}
            placeholder="ex. promo de toamnă pentru o cafenea, cadre lente, dimineața"
            onChange={(e) => setBrief(e.target.value)}
            aria-invalid={tried && !briefOk}
          />
          <p className="label row-between">
            <span>{tried && !briefOk ? 'Scrie cel puțin câteva cuvinte.' : ' '}</span>
            <span className="num">
              {brief.length} / {MAX_BRIEF}
            </span>
          </p>
        </div>

        <fieldset className="field">
          <legend className="label">Clip pregătit</legend>
          {preloaded.state === 'loading' && (
            <p className="label" role="status">
              Încărcăm clipurile pregătite
            </p>
          )}
          {preloaded.state === 'error' && (
            <Notice tone="accent" title="Nu am putut încărca clipurile pregătite.">
              <p className="label">{preloaded.error}</p>
              <button type="button" className="btn btn-secondary" onClick={onRetryClips}>
                Încearcă din nou
              </button>
            </Notice>
          )}
          {preloaded.state === 'ready' && preloaded.clips.length === 0 && (
            <Notice title="Nu există clipuri pregătite pe server.">
              <p className="label">Întoarce-te și filmează 10 secunde.</p>
            </Notice>
          )}
          {preloaded.state === 'ready' && preloaded.clips.length > 0 && (
            <div className="list" role="radiogroup" aria-label="Clip pregătit">
              {preloaded.clips.map((c) => {
                const on = c.clip_id === clipId
                return (
                  <button
                    key={c.clip_id}
                    type="button"
                    role="radio"
                    aria-checked={on}
                    className={on ? 'option is-on' : 'option'}
                    onClick={() => setClipId(c.clip_id)}
                  >
                    <span className="option-title">
                      {on && <CheckIcon />}
                      {c.title}
                    </span>
                    {c.duration !== undefined && <span className="num label">{secs(c.duration)}</span>}
                  </button>
                )
              })}
            </div>
          )}
          {tried && clipId === null && preloaded.clips.length > 0 && <p className="label">Alege un clip.</p>}
        </fieldset>

        <div className="actions">
          <button
            type="button"
            className="btn btn-primary"
            aria-disabled={!ok}
            onClick={() => {
              setTried(true)
              if (ok && clipId) onSubmit(clipId, brief)
            }}
          >
            Caută piesele
          </button>
        </div>
      </div>
    </main>
  )
}
