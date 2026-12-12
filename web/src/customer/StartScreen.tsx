// The first screen: the account the phone opens as, an optional line about the product, and the camera.
// Who the customer is comes from the account (it is the brand); what they promote is worked out by the engine from
// the clip and the words, so the screen asks for neither.

import { useId, useMemo, useState, type ChangeEvent } from 'react'
import { MAX_UPLOAD_BYTES, MIN_CLIP_SECONDS, initialsOf, type AccountState } from './model'
import { Notice } from './ui'

const MAX_WORDS = 140

/** A phone or a tablet films; a laptop picks a file. */
function hasTouch(): boolean {
  try {
    return window.matchMedia('(pointer: coarse)').matches || navigator.maxTouchPoints > 0
  } catch {
    return true
  }
}

/** The clip's length read on the device before upload; null when the browser cannot tell (the server decides). */
function readSeconds(file: File): Promise<number | null> {
  return new Promise((resolve) => {
    let url: string
    try {
      url = URL.createObjectURL(file)
    } catch {
      resolve(null)
      return
    }
    const v = document.createElement('video')
    let settled = false
    const done = (s: number | null) => {
      if (settled) return
      settled = true
      clearTimeout(timer)
      v.removeAttribute('src')
      URL.revokeObjectURL(url)
      resolve(s)
    }
    const timer = setTimeout(() => done(null), 4000)
    v.preload = 'metadata'
    v.muted = true
    v.onloadedmetadata = () => done(Number.isFinite(v.duration) && v.duration > 0 ? v.duration : null)
    v.onerror = () => done(null)
    v.src = url
  })
}

export default function StartScreen({
  account,
  words,
  onWords,
  notice,
  onFile,
  onPreloaded,
}: {
  account: AccountState
  words: string
  onWords: (v: string) => void
  /** A short line from the flow, e.g. a scene that could not start. */
  notice: string | null
  /** A clip that passed the checks, with its length when the browser could read it. */
  onFile: (file: File, seconds: number | null) => void
  onPreloaded: () => void
}) {
  const [error, setError] = useState<string | null>(null)
  const [checking, setChecking] = useState(false)
  const touch = useMemo(hasTouch, [])
  const headId = useId()
  const wordsId = useId()
  const helpId = useId()
  const fileHelpId = useId()
  const who = account.account

  const picked = async (e: ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0]
    e.target.value = ''
    if (!file || checking) return
    if (file.type && !file.type.startsWith('video/')) {
      setError(touch ? 'Fișierul ales nu este un clip. Filmează din nou.' : 'Fișierul ales nu este un clip. Alege un fișier filmat.')
      return
    }
    if (file.size > MAX_UPLOAD_BYTES) {
      setError('Clipul are peste 200 MB. Alege unul mai scurt, de cel mult un minut.')
      return
    }
    if (file.size === 0) {
      setError(touch ? 'Clipul este gol. Filmează din nou.' : 'Clipul este gol. Alege alt fișier.')
      return
    }
    setError(null)
    setChecking(true)
    const seconds = await readSeconds(file)
    setChecking(false)
    if (seconds !== null && seconds < MIN_CLIP_SECONDS) {
      setError(
        touch
          ? `Clipul are sub ${MIN_CLIP_SECONDS} secunde. Filmează cel puțin ${MIN_CLIP_SECONDS} secunde.`
          : `Clipul are sub ${MIN_CLIP_SECONDS} secunde. Alege unul de cel puțin ${MIN_CLIP_SECONDS} secunde.`,
      )
      return
    }
    onFile(file, seconds)
  }

  return (
    <main className="screen">
      <header className="intro">
        <h1>Un hit pe clipul produsului tău</h1>
        <p className="lead">
          Filmezi un clip scurt, de la câteva secunde până la un minut. Primești o piesă din catalogul casei de discuri, tăiată pe frază și montată pe bătăi, cu
          un preț exemplu și, dacă regulile artistului permit, un draft de licență.
        </p>
        <ol className="how">
          <li>
            <span className="how-n num">1</span>Filmezi produsul, până la un minut, cu câteva cuvinte dacă vrei
          </li>
          <li>
            <span className="how-n num">2</span>Recunoaștem ce promovezi și alegem piesa din catalog
          </li>
          <li>
            <span className="how-n num">3</span>Primești montajul pe bătăi și, dacă regulile permit, draftul de licență
          </li>
        </ol>
      </header>

      <div className="pane">
        {notice && <Notice tone="accent" title={notice} />}

        <section className="panel account" aria-labelledby={headId} aria-busy={account.state === 'loading'}>
          <p className="label" id={headId}>
            Contul tău
          </p>
          {who && account.state !== 'loading' ? (
            <div className="account-who">
              <span className="account-mark" aria-hidden="true">
                {initialsOf(who.name)}
              </span>
              <span className="account-text">
                <span className="account-name">{who.name}</span>
                <span className="label">{who.kind_label}</span>
              </span>
            </div>
          ) : (
            <p className="label" role="status">
              Deschidem contul
            </p>
          )}
          {account.state === 'error' && who && (
            <p className="label" role="status">
              Contul nu s-a încărcat. Continuăm ca {who.name}.
            </p>
          )}
        </section>

        <div className="field">
          <label className="label" htmlFor={wordsId}>
            Câteva cuvinte despre ce promovezi, opțional
          </label>
          <input
            id={wordsId}
            className="input"
            type="text"
            maxLength={MAX_WORDS}
            autoComplete="off"
            enterKeyHint="done"
            value={words}
            placeholder="ex. suc de mere la doză, rece, vara"
            aria-describedby={helpId}
            onChange={(e) => onWords(e.target.value)}
          />
          <p className="label" id={helpId}>
            Aplicația recunoaște singură ce promovezi, din clip și din cuvintele tale.
          </p>
        </div>

        {error && <Notice tone="accent" title={error} />}

        <div className="actions">
          <label className={checking ? 'btn btn-primary file-btn is-waiting' : 'btn btn-primary file-btn'}>
            <input
              className="visually-hidden"
              type="file"
              accept="video/*"
              capture="environment"
              aria-describedby={touch ? undefined : fileHelpId}
              disabled={checking}
              onChange={(e) => void picked(e)}
            />
            {checking ? 'Citim clipul' : touch ? 'Filmează clipul' : 'Alege un clip de pe laptop'}
          </label>
          {!touch && (
            <p className="label hint" id={fileHelpId}>
              Se deschide lista de fișiere a laptopului.
            </p>
          )}
          <button type="button" className="btn btn-secondary" onClick={onPreloaded}>
            Alege un clip pregătit
          </button>
        </div>
      </div>
    </main>
  )
}
