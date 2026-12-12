// The path for a device with no camera (and the way out after a failed render): a pre-loaded clip, plus the
// customer's optional words. The engine works out what is promoted from the clip and the words.

import { useId, useMemo, useState } from 'react'
import type { PreloadedClip } from '../api'
import { secs } from './format'
import { isDevMode } from './model'
import { BackButton, CheckIcon, Notice } from './ui'

const MAX_BRIEF = 400

export default function BriefScreen({
  fallback,
  preloaded,
  initialBrief = '',
  onRetryClips,
  onBack,
  onSubmit,
}: {
  /** Entered after a failed render: the pre-loaded clip is the point. */
  fallback: boolean
  preloaded: { state: 'loading' | 'ready' | 'error'; clips: PreloadedClip[]; error?: string }
  /** The words typed on the start screen, if any. */
  initialBrief?: string
  onRetryClips: () => void
  onBack: () => void
  onSubmit: (clipId: string, brief: string) => void
}) {
  const [brief, setBrief] = useState(initialBrief)
  const [clipId, setClipId] = useState<string | null>(null)
  const [tried, setTried] = useState(false)
  const briefId = useId()
  const listLabelId = useId()
  const ok = clipId !== null
  // The engineers' test patterns stand in for real clips: only an address with ?dev=1 shows them.
  const clips = useMemo(() => {
    const dev = isDevMode()
    return preloaded.clips.filter((c) => dev || c.stand_in !== true)
  }, [preloaded.clips])

  return (
    <main className="screen">
      <header className="intro">
        <BackButton onClick={onBack} />
        <h1>Alege un clip pregătit</h1>
        <p className="lead">
          {fallback
            ? 'Montăm piesele pe un clip pregătit de noi. Cuvintele sunt opționale.'
            : 'Fără cameră, montăm piesele pe un clip pregătit de noi. Dacă vrei, spune în câteva cuvinte ce promovezi.'}
        </p>
      </header>

      <div className="pane">
        <div className="field">
          <span className="label" id={listLabelId}>
            Clip pregătit
          </span>
          {preloaded.state === 'loading' && (
            <p className="label" role="status">
              Încărcăm clipurile pregătite
            </p>
          )}
          {preloaded.state === 'error' && (
            <>
              <Notice tone="accent" title="Nu am putut încărca clipurile pregătite">
                {preloaded.error && <p className="label">{preloaded.error}</p>}
              </Notice>
              <button type="button" className="btn btn-secondary" onClick={onRetryClips}>
                Încearcă din nou
              </button>
            </>
          )}
          {preloaded.state === 'ready' && clips.length === 0 && (
            <Notice title="Nu există clipuri pregătite pe server">
              <p className="label">Întoarce-te și filmează un clip scurt.</p>
            </Notice>
          )}
          {preloaded.state === 'ready' && clips.length > 0 && (
            <div className="list" role="radiogroup" aria-labelledby={listLabelId}>
              {clips.map((c) => {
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
          {tried && clipId === null && clips.length > 0 && (
            <p className="label" role="alert">
              Alege un clip.
            </p>
          )}
        </div>

        <div className="field">
          <label className="label" htmlFor={briefId}>
            Câteva cuvinte despre ce promovezi, opțional
          </label>
          <textarea
            id={briefId}
            className="input textarea"
            rows={3}
            maxLength={MAX_BRIEF}
            value={brief}
            placeholder="ex. promo de toamnă pentru o cafenea, cadre lente, dimineața"
            onChange={(e) => setBrief(e.target.value)}
          />
          <p className="label row-between">
            <span>Aplicația recunoaște singură ce promovezi.</span>
            <span className="num">
              {brief.length} / {MAX_BRIEF}
            </span>
          </p>
        </div>

        <div className="actions">
          <button
            type="button"
            className="btn btn-primary"
            aria-disabled={!ok}
            onClick={() => {
              setTried(true)
              if (clipId) onSubmit(clipId, brief)
            }}
          >
            Caută piesele
          </button>
        </div>
      </div>
    </main>
  )
}
