// The first screen: the account the phone opens as, an optional line about the product, and the camera.
// Who the customer is comes from the account (it is the brand); what they promote is worked out by the engine from
// the clip and the words, so the screen asks for neither.

import { useEffect, useId, useMemo, useRef, useState, type ChangeEvent } from 'react'
import { clips } from './format'
import { LENGTHS, MAX_CLIPS, MAX_UPLOAD_BYTES, MIN_CLIP_SECONDS, fold, initialsOf, type AccountState } from './model'
import { CheckIcon, ChipChoice, Notice } from './ui'

const MAX_WORDS = 140

/** "Adaugă un ton": words a chip adds to the field, or takes out of it. */
const TONES = ['energic', 'relaxat', 'amuzant', 'premium', 'de vară', 'de sărbători', 'pentru tineri', 'lansare', 'reducere']

/** The placeholder turns between these while the field is empty and not in use (only the first with reduced motion). */
const EXAMPLES = [
  'ex. suc de mere la doză, rece, de vară',
  'ex. cafenea nouă în centru, relaxat, pentru tineri',
  'ex. reducere de sărbători la adidași, energic',
]
const EXAMPLE_MS = 3500

/** A word as compared: no case, no diacritics, no punctuation around it. */
function bare(word: string): string {
  return fold(word).replace(/[^a-z0-9-]/g, '')
}

/** Where the tone's words stand in a part of the field (as whole words, in order), or -1. */
function runIn(tokens: string[], tone: string[]): number {
  for (let i = 0; i + tone.length <= tokens.length; i++) {
    if (tone.every((t, k) => bare(tokens[i + k] ?? '') === t)) return i
  }
  return -1
}

function toneWords(tone: string): string[] {
  return tone.split(/\s+/).map(bare).filter(Boolean)
}

/** True when the tone's words are in the field. */
function hasTone(text: string, tone: string): boolean {
  const words = toneWords(tone)
  return text.split(',').some((part) => runIn(part.trim().split(/\s+/).filter(Boolean), words) >= 0)
}

/** The field with the tone added at the end (comma separated), or taken out where it stands. */
function toggleTone(text: string, tone: string): string {
  const words = toneWords(tone)
  if (!hasTone(text, tone)) {
    const base = text.trim().replace(/[,\s]+$/, '')
    return base ? `${base}, ${tone}` : tone
  }
  let done = false
  const parts = text
    .split(',')
    .map((part) => {
      if (done) return part.trim()
      const tokens = part.trim().split(/\s+/).filter(Boolean)
      const at = runIn(tokens, words)
      if (at < 0) return part.trim()
      done = true
      return [...tokens.slice(0, at), ...tokens.slice(at + words.length)].join(' ')
    })
    .filter(Boolean)
  return parts.join(', ')
}

function reducedMotion(): boolean {
  try {
    return window.matchMedia('(prefers-reduced-motion: reduce)').matches
  } catch {
    return false
  }
}

/** Uploads through the public https tunnel are capped by its provider at 100 MB: check against 95 MB. */
const TUNNEL_MAX_BYTES = 95 * 1024 * 1024

function overHttps(): boolean {
  try {
    return window.location.protocol === 'https:'
  } catch {
    return false
  }
}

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

/** "8 s": a clip's length, whole seconds. */
function secs(n: number): string {
  return `${Math.max(1, Math.round(n))} s`
}

/** Clips chosen together, with the length of each when the browser could read it. */
interface Chosen {
  file: File
  seconds: number | null
}

export default function StartScreen({
  account,
  words,
  onWords,
  notice,
  onFile,
  onFiles,
  length,
  onLength,
  onPreloaded,
}: {
  account: AccountState
  words: string
  onWords: (v: string) => void
  /** A short line from the flow, e.g. a scene that could not start. */
  notice: string | null
  /** A clip that passed the checks, with its length when the browser could read it. */
  onFile: (file: File, seconds: number | null) => void
  /** Two to six clips to join, in the order chosen, with their total length when every one could be read. */
  onFiles: (files: File[], seconds: number | null) => void
  /** "Durata montajului": null is as long as the clip. */
  length: number | null
  onLength: (seconds: number | null) => void
  onPreloaded: () => void
}) {
  const [error, setError] = useState<string | null>(null)
  /** The length of a chosen clip (or of several) is being read. */
  const [checking, setChecking] = useState<'one' | 'many' | null>(null)
  /** Several clips chosen and checked, waiting for "Montează"; null when none. */
  const [chosen, setChosen] = useState<Chosen[] | null>(null)
  const chosenRef = useRef<HTMLElement | null>(null)
  const chosenId = useId()
  const tonesId = useId()
  const [wordsFocused, setWordsFocused] = useState(false)
  const [example, setExample] = useState(0)
  const turning = !words && !wordsFocused
  useEffect(() => {
    if (!turning || reducedMotion()) return
    const t = window.setInterval(() => setExample((n) => (n + 1) % EXAMPLES.length), EXAMPLE_MS)
    return () => window.clearInterval(t)
  }, [turning])
  const touch = useMemo(hasTouch, [])
  const headId = useId()
  const wordsId = useId()
  const helpId = useId()
  const fileHelpId = useId()
  const who = account.account

  const picked = async (e: ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0]
    e.target.value = ''
    if (!file || checking !== null) return
    if (file.type && !file.type.startsWith('video/')) {
      setError(touch ? 'Fișierul ales nu este un clip. Filmează din nou.' : 'Fișierul ales nu este un clip. Alege un fișier filmat.')
      return
    }
    // Over https the page goes through a tunnel that takes at most 100 MB per upload; the laptop itself takes 200 MB.
    if (overHttps() && file.size > TUNNEL_MAX_BYTES) {
      setError('Clipul are peste 95 MB. Filmează mai scurt sau la o calitate mai mică.')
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
    setChecking('one')
    const seconds = await readSeconds(file)
    setChecking(null)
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

  // ---- Several clips, joined by the server into one ----

  const pickedMany = async (e: ChangeEvent<HTMLInputElement>) => {
    const files = Array.from(e.target.files ?? [])
    e.target.value = ''
    if (!files.length || checking !== null) return
    if (files.length > MAX_CLIPS) {
      setError(`Cel mult ${MAX_CLIPS} clipuri la un montaj.`)
      return
    }
    if (files.some((f) => f.type && !f.type.startsWith('video/'))) {
      setError('Unul dintre fișierele alese nu este un clip. Alege doar clipuri filmate.')
      return
    }
    if (files.some((f) => f.size === 0)) {
      setError('Unul dintre clipuri este gol. Alege alt fișier.')
      return
    }
    // The size limit holds for all the clips together: they go in one upload.
    const total = files.reduce((n, f) => n + f.size, 0)
    if (overHttps() && total > TUNNEL_MAX_BYTES) {
      setError('Clipurile au împreună peste 95 MB. Alege mai puține sau filmează la o calitate mai mică.')
      return
    }
    if (total > MAX_UPLOAD_BYTES) {
      setError('Clipurile au împreună peste 200 MB. Alege mai puține sau mai scurte.')
      return
    }
    setError(null)
    setChecking('many')
    const lengths = await Promise.all(files.map((f) => readSeconds(f)))
    setChecking(null)
    const list = files.map((file, i) => ({ file, seconds: lengths[i] ?? null }))
    if (list.length === 1) {
      const one = list[0]
      if (one) send([one])
      return
    }
    setChosen(list)
  }

  // The list of chosen clips takes the reader there once it appears.
  const shown = chosen !== null
  useEffect(() => {
    if (shown) chosenRef.current?.focus({ preventScroll: false })
  }, [shown])

  const totalSeconds = (list: Chosen[]): number | null =>
    list.every((c) => c.seconds !== null) ? list.reduce((n, c) => n + (c.seconds ?? 0), 0) : null

  const send = (list: Chosen[]) => {
    const total = totalSeconds(list)
    if (total !== null && total < MIN_CLIP_SECONDS) {
      setError(`Clipurile au împreună sub ${MIN_CLIP_SECONDS} secunde. Alege clipuri mai lungi.`)
      return
    }
    setChosen(null)
    const first = list[0]
    if (!first) return
    if (list.length === 1) onFile(first.file, first.seconds)
    else onFiles(list.map((c) => c.file), total)
  }

  const removeAt = (i: number) => {
    setChosen((list) => {
      if (!list) return list
      const next = list.filter((_, j) => j !== i)
      return next.length ? next : null
    })
  }

  const chosenTotal = chosen ? totalSeconds(chosen) : null
  const chosenSummary = chosen
    ? chosenTotal !== null
      ? `${clips(chosen.length)}, ${secs(chosenTotal)} în total`
      : clips(chosen.length)
    : ''

  return (
    <main className="screen">
      <header className="intro">
        <h1>Clipul tău, montat pe muzică, gata de postat</h1>
        <p className="lead">
          Filmezi produsul. Alegem piesa din catalogul casei de discuri sau o alegi tu, o tăiem pe frază, îți montăm clipul
          pe bătăi și pregătim draftul de licență, dacă regulile artistului permit.
        </p>
        <ol className="how">
          <li>
            <span className="how-n num">1</span>Filmezi produsul, până la un minut
          </li>
          <li>
            <span className="how-n num">2</span>Alegem piesa și îți montăm clipul pe bătăi
          </li>
          <li>
            <span className="how-n num">3</span>Primești montajul gata de postat și draftul de licență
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
            placeholder={EXAMPLES[reducedMotion() ? 0 : example] ?? EXAMPLES[0]}
            aria-describedby={helpId}
            onFocus={() => setWordsFocused(true)}
            onBlur={() => setWordsFocused(false)}
            onChange={(e) => onWords(e.target.value)}
          />
          <p className="label" id={helpId}>
            Claude se uită la clip și citește cuvintele tale. Cu cât spui mai clar tonul, cu atât piesele se potrivesc
            mai bine.
          </p>
        </div>

        <div className="field st-tones" role="group" aria-labelledby={tonesId}>
          <span className="label" id={tonesId}>
            Adaugă un ton
          </span>
          <div className="chips">
            {TONES.map((tone) => {
              const on = hasTone(words, tone)
              return (
                <button
                  key={tone}
                  type="button"
                  aria-pressed={on}
                  className={on ? 'chip is-on' : 'chip'}
                  onClick={() => {
                    const next = toggleTone(words, tone)
                    if (next.length <= MAX_WORDS) onWords(next)
                  }}
                >
                  {on && <CheckIcon />}
                  {tone}
                </button>
              )
            })}
          </div>
        </div>

        <ChipChoice
          legend="Durata montajului"
          name="montage-length"
          options={LENGTHS.map((l) => ({ value: l.value, label: l.label }))}
          value={length === null ? 'clip' : String(length)}
          onChange={(v) => onLength(LENGTHS.find((l) => l.value === v)?.seconds ?? null)}
        />

        {chosen && (
          <section
            className="panel st-chosen"
            aria-labelledby={chosenId}
            tabIndex={-1}
            ref={(el) => {
              chosenRef.current = el
            }}
          >
            <p className="label" id={chosenId}>
              Clipurile alese, în ordinea montajului
            </p>
            <p className="st-chosen-sum" role="status">
              {chosenSummary}
            </p>
            <ol className="st-chosen-list">
              {chosen.map((c, i) => (
                <li key={`${c.file.name}-${i}`} className="st-chosen-row">
                  <span className="num st-chosen-n" aria-hidden="true">
                    {i + 1}
                  </span>
                  <span className="st-chosen-name">{c.file.name || `Clipul ${i + 1}`}</span>
                  {c.seconds !== null && <span className="label num">{secs(c.seconds)}</span>}
                  <button
                    type="button"
                    className="btn btn-quiet st-chosen-out"
                    aria-label={`Scoate clipul ${i + 1}`}
                    onClick={() => removeAt(i)}
                  >
                    Scoate
                  </button>
                </li>
              ))}
            </ol>
          </section>
        )}

        {error && <Notice tone="accent" title={error} />}

        {chosen ? (
          <div className="actions">
            <button type="button" className="btn btn-primary" onClick={() => send(chosen)}>
              {chosen.length > 1 ? `Montează cele ${clips(chosen.length)}` : 'Montează clipul'}
            </button>
            <button type="button" className="btn btn-secondary" onClick={() => setChosen(null)}>
              Renunță
            </button>
          </div>
        ) : (
          <div className="actions">
            <label className={checking === 'one' ? 'btn btn-primary file-btn is-waiting' : 'btn btn-primary file-btn'}>
              <input
                className="visually-hidden"
                type="file"
                accept="video/*"
                capture="environment"
                aria-describedby={touch ? undefined : fileHelpId}
                disabled={checking !== null}
                onChange={(e) => void picked(e)}
              />
              {checking === 'one' ? 'Citim clipul' : touch ? 'Filmează clipul' : 'Alege un clip de pe laptop'}
            </label>
            {!touch && (
              <p className="label hint" id={fileHelpId}>
                Se deschide lista de fișiere a laptopului.
              </p>
            )}
            <label
              className={checking === 'many' ? 'btn btn-quiet file-btn st-many is-waiting' : 'btn btn-quiet file-btn st-many'}
            >
              <input
                className="visually-hidden"
                type="file"
                accept="video/*"
                multiple
                disabled={checking !== null}
                onChange={(e) => void pickedMany(e)}
              />
              {checking === 'many' ? 'Citim clipurile' : 'Alege mai multe clipuri'}
            </label>
            <button type="button" className="btn btn-secondary" onClick={onPreloaded}>
              Alege un clip pregătit
            </button>
          </div>
        )}
      </div>
    </main>
  )
}
