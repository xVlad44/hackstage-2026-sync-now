// The first screen: the demo account the phone opens as, an optional line about the product, and the camera.
// Who the customer is comes from the account; what they promote is worked out by the engine from the clip and the
// words, so the screen asks for neither.

import { useId, useRef, useState, type ChangeEvent } from 'react'
import type { Account } from './contracts'
import { MAX_UPLOAD_BYTES, initialsOf, type AccountsState } from './model'
import { CheckIcon, Notice } from './ui'

const MAX_WORDS = 140

export default function StartScreen({
  account,
  accounts,
  onAccount,
  onRetryAccounts,
  words,
  onWords,
  notice,
  onFile,
  onPreloaded,
}: {
  /** The account in force; null only while the first answer is on its way. */
  account: Account | null
  accounts: AccountsState
  onAccount: (a: Account) => void
  onRetryAccounts: () => void
  words: string
  onWords: (v: string) => void
  /** A short line from the flow, e.g. a scene that could not start. */
  notice: string | null
  onFile: (file: File) => void
  onPreloaded: () => void
}) {
  const [error, setError] = useState<string | null>(null)
  const [switching, setSwitching] = useState(false)
  const switchRef = useRef<HTMLButtonElement>(null)
  const headId = useId()
  const listId = useId()
  const wordsId = useId()
  const helpId = useId()

  const picked = (e: ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0]
    e.target.value = ''
    if (!file) return
    if (file.type && !file.type.startsWith('video/')) {
      setError('Fișierul ales nu este un video. Filmează din nou sau alege un clip video.')
      return
    }
    if (file.size > MAX_UPLOAD_BYTES) {
      setError('Clipul are peste 200 MB. Filmează unul mai scurt, de circa 10 secunde.')
      return
    }
    if (file.size === 0) {
      setError('Clipul este gol. Filmează din nou.')
      return
    }
    setError(null)
    onFile(file)
  }

  const choose = (a: Account) => {
    onAccount(a)
    setSwitching(false)
    switchRef.current?.focus({ preventScroll: true })
  }

  return (
    <main className="screen">
      <header className="intro">
        <h1>Un hit pe clipul produsului tău</h1>
        <p className="lead">
          Filmezi 10 secunde. Primești o piesă din catalogul casei de discuri, tăiată pe frază și montată pe bătăi, cu
          un preț exemplu și o licență draft.
        </p>
        <ol className="how">
          <li>
            <span className="how-n num">1</span>Filmezi 10 secunde, cu câteva cuvinte dacă vrei
          </li>
          <li>
            <span className="how-n num">2</span>Recunoaștem ce promovezi și alegem piesa din catalog
          </li>
          <li>
            <span className="how-n num">3</span>Primești montajul pe bătăi și licența draft
          </li>
        </ol>
      </header>

      <div className="pane">
        {notice && <Notice tone="accent" title={notice} />}

        <section className="panel account" aria-labelledby={headId} aria-busy={account === null}>
          <div className="account-head">
            <p className="label" id={headId}>
              Contul tău
            </p>
            <button
              ref={switchRef}
              type="button"
              className="btn btn-quiet account-switch"
              aria-expanded={switching}
              aria-controls={switching ? listId : undefined}
              onClick={() => setSwitching((v) => !v)}
            >
              {switching ? 'Închide lista' : 'Schimbă contul'}
            </button>
          </div>
          {account ? (
            <div className="account-who">
              <span className="account-mark" aria-hidden="true">
                {initialsOf(account.name)}
              </span>
              <span className="account-text">
                <span className="account-name">{account.name}</span>
                <span className="label">
                  {account.kind_label} · Cont demonstrativ
                </span>
              </span>
            </div>
          ) : (
            <p className="label" role="status">
              Deschidem contul demonstrativ
            </p>
          )}
        </section>

        {switching && (
          <fieldset className="field" id={listId}>
            <legend className="label">Alege contul</legend>
            <p className="label">Conturi demonstrative, fără parolă.</p>
            {accounts.state === 'loading' && (
              <p className="label" role="status">
                Încărcăm conturile demonstrative
              </p>
            )}
            {accounts.state === 'error' && (
              <Notice tone="accent" title="Nu am putut încărca toate conturile.">
                <p className="label">
                  Lucrăm cu contul de rezervă.{accounts.error ? ` ${accounts.error}` : ''}
                </p>
                <button type="button" className="btn btn-quiet account-retry" onClick={onRetryAccounts}>
                  Încearcă din nou
                </button>
              </Notice>
            )}
            {accounts.list.length > 0 && (
              <div className="list" role="radiogroup" aria-label="Conturi demonstrative">
                {accounts.list.map((a) => {
                  const on = a.account_id === account?.account_id
                  return (
                    <button
                      key={a.account_id}
                      type="button"
                      role="radio"
                      aria-checked={on}
                      className={on ? 'option account-option is-on' : 'option account-option'}
                      onClick={() => choose(a)}
                    >
                      <span className="account-option-text">
                        <span className="option-title">
                          {on && <CheckIcon />}
                          {a.name}
                        </span>
                        <span className="label">
                          {a.kind_label}
                          {a.about && a.about !== 'Cont demonstrativ' ? `. ${a.about}` : ''}
                        </span>
                      </span>
                    </button>
                  )
                })}
              </div>
            )}
          </fieldset>
        )}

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
          <label className="btn btn-primary file-btn">
            <input className="visually-hidden" type="file" accept="video/*" capture="environment" onChange={picked} />
            Filmează 10 secunde
          </label>
          <button type="button" className="btn btn-secondary" onClick={onPreloaded}>
            Alege un clip pregătit
          </button>
        </div>
      </div>
    </main>
  )
}
