// "Scrie textul postării": three short texts for the post, written by the model for the draft in view. The brand
// picks one and copies it with its hashtags and the credit line. Nothing here speaks about the licence.

import { useEffect, useId, useRef, useState } from 'react'
import { ApiError, api, type CaptionRequest, type CaptionResult } from '../../api'
import { CheckIcon, Notice } from '../ui'

type State =
  | { kind: 'idle' }
  | { kind: 'loading' }
  | { kind: 'error'; message: string }
  /** An older server without the endpoint: the action is not offered. */
  | { kind: 'gone' }

/** The text that goes on the clipboard: the caption, its hashtags, the credit, each on its own line. */
function plainText(result: CaptionResult, index: number): string {
  const c = result.captions[index] ?? result.captions[0]
  if (!c) return ''
  return [c.text, c.hashtags.join(' '), result.credit ?? ''].filter((l) => l.trim()).join('\n')
}

function byClaude(writtenBy: string | null): boolean {
  return writtenBy === null || /claude|model|llm/i.test(writtenBy)
}

export default function PostText({ request }: { request: CaptionRequest }) {
  const [state, setState] = useState<State>({ kind: 'idle' })
  const [result, setResult] = useState<CaptionResult | null>(null)
  const [chosen, setChosen] = useState(0)
  const [copied, setCopied] = useState('')
  const [byHand, setByHand] = useState(false)
  const abort = useRef<AbortController | null>(null)
  const handRef = useRef<HTMLTextAreaElement>(null)
  const listRef = useRef<HTMLDivElement>(null)
  const handId = useId()

  useEffect(() => () => abort.current?.abort(), [])

  // "Copiat" fades back to nothing after a moment.
  useEffect(() => {
    if (!copied) return
    const t = window.setTimeout(() => setCopied(''), 2500)
    return () => window.clearTimeout(t)
  }, [copied])

  // When the clipboard cannot be used, the text is shown selected so it can be copied by hand.
  useEffect(() => {
    if (!byHand) return
    const el = handRef.current
    if (!el) return
    el.focus()
    el.select()
  }, [byHand, chosen, result])

  const write = async () => {
    if (state.kind === 'loading') return
    abort.current?.abort()
    const ac = new AbortController()
    abort.current = ac
    setState({ kind: 'loading' })
    setCopied('')
    setByHand(false)
    try {
      const res = await api.caption(request, ac.signal)
      if (ac.signal.aborted) return
      if (!res.captions.length) {
        setState({ kind: 'error', message: 'Serverul nu a trimis niciun text. Încearcă din nou.' })
        return
      }
      setResult(res)
      setChosen(0)
      setState({ kind: 'idle' })
      // the keyboard goes to the first option
      window.requestAnimationFrame(() => listRef.current?.querySelector<HTMLElement>('.cm-post-option')?.focus())
    } catch (e) {
      if (ac.signal.aborted || (e instanceof DOMException && e.name === 'AbortError')) return
      // An older server has no such route (a 404 with no error code); a 404 that names its error is a real answer.
      if (e instanceof ApiError && e.status === 404 && e.code === null) {
        setState({ kind: 'gone' })
        return
      }
      setState({ kind: 'error', message: e instanceof Error && e.message ? e.message : 'Textul nu s-a putut scrie. Încearcă din nou.' })
    }
  }

  const copy = async () => {
    if (!result) return
    const text = plainText(result, chosen)
    try {
      if (!navigator.clipboard || typeof navigator.clipboard.writeText !== 'function') throw new Error('no clipboard')
      await navigator.clipboard.writeText(text)
      setByHand(false)
      setCopied('Copiat')
    } catch {
      setCopied('')
      setByHand(true)
    }
  }

  if (state.kind === 'gone') return null
  const loading = state.kind === 'loading'

  return (
    <section className="cm-post" aria-label="Textul postării">
      {loading && (
        <p className="cm-post-busy tone-busy" role="status">
          <span className="dot" aria-hidden="true" />
          Claude scrie textul postării
        </p>
      )}

      {state.kind === 'error' && (
        <Notice tone="accent" title="Textul nu s-a scris">
          <p className="label">{state.message}</p>
        </Notice>
      )}

      {!result && !loading && (
        <button type="button" className="btn btn-secondary" onClick={() => void write()}>
          Scrie textul postării
        </button>
      )}

      {result && !loading && (
        <>
          <div className="cm-post-list" role="radiogroup" aria-label="Variante de text" ref={listRef}>
            {result.captions.map((c, i) => {
              const on = i === chosen
              return (
                <button
                  key={`${i}-${c.text.slice(0, 24)}`}
                  type="button"
                  role="radio"
                  aria-checked={on}
                  className={on ? 'cm-post-option is-on' : 'cm-post-option'}
                  onClick={() => {
                    setChosen(i)
                    setCopied('')
                  }}
                >
                  <span className="cm-post-text">
                    {on && <CheckIcon />}
                    <span>{c.text}</span>
                  </span>
                  {c.hashtags.length > 0 && <span className="label cm-post-tags">{c.hashtags.join(' ')}</span>}
                </button>
              )
            })}
          </div>
          {result.credit && <p className="cm-post-credit">{result.credit}</p>}
          <p className="label">
            {byClaude(result.writtenBy) ? 'Scris de Claude. Citește-l înainte să postezi.' : 'Citește-l înainte să postezi.'}
          </p>

          <div className="cm-post-actions">
            <button type="button" className="btn btn-secondary" onClick={() => void copy()}>
              Copiază textul
            </button>
            <button type="button" className="btn btn-quiet" onClick={() => void write()}>
              Scrie alte variante
            </button>
          </div>
          <p className="label cm-post-copied" role="status">
            {copied}
          </p>

          {byHand && (
            <div className="field">
              <label className="label" htmlFor={handId}>
                Textul e selectat. Copiază-l de mână.
              </label>
              <textarea
                id={handId}
                ref={handRef}
                className="input cm-post-hand"
                readOnly
                rows={5}
                value={plainText(result, chosen)}
                onFocus={(e) => e.currentTarget.select()}
              />
            </div>
          )}
        </>
      )}
    </section>
  )
}
