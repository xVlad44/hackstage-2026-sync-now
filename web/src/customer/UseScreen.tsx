import { useEffect, useId, useRef, useState } from 'react'
import { ApiError, api, type CustomerKind, type Options, type Quote, type SaleUse } from '../api'
import { clock, money } from './format'
import type { SongView } from './model'
import { BackButton, ChipMulti, Notice, Segmented, Stepper } from './ui'

type QuoteState = { state: 'idle' } | { state: 'loading'; last: Quote | null } | { state: 'ready'; quote: Quote } | { state: 'error'; message: string }

export default function UseScreen({
  song,
  kind,
  category,
  categoryLabel,
  options,
  use,
  onUse,
  customerName,
  onCustomerName,
  onBack,
  onSubmit,
}: {
  song: SongView
  kind: CustomerKind
  category: string
  categoryLabel: string
  options: Options
  use: SaleUse
  onUse: (u: SaleUse) => void
  customerName: string
  onCustomerName: (v: string) => void
  onBack: () => void
  onSubmit: (signal: AbortSignal) => Promise<void>
}) {
  const [quote, setQuote] = useState<QuoteState>({ state: 'idle' })
  const [retry, setRetry] = useState(0)
  const [sending, setSending] = useState(false)
  const [sendError, setSendError] = useState<string | null>(null)
  const sendAbort = useRef<AbortController | null>(null)
  const nameId = useId()
  const nameRef = useRef<HTMLInputElement>(null)
  const [nameMissing, setNameMissing] = useState(false)
  const songId = song.candidate.song_id
  const noPlatform = use.platforms.length === 0

  // Ask for the example price whenever the use changes (debounced, the older answer is dropped).
  useEffect(() => {
    if (noPlatform) {
      setQuote({ state: 'idle' })
      return
    }
    const ac = new AbortController()
    setQuote((q) => ({ state: 'loading', last: q.state === 'ready' ? q.quote : q.state === 'loading' ? q.last : null }))
    const t = setTimeout(() => {
      api.quote({ song_id: songId, customer_kind: kind, category, use }, ac.signal).then(
        (q) => setQuote({ state: 'ready', quote: q }),
        (e: unknown) => {
          if (e instanceof DOMException && e.name === 'AbortError') return
          setQuote({ state: 'error', message: e instanceof ApiError ? e.message : 'Eroare necunoscută' })
        },
      )
    }, 250)
    return () => {
      clearTimeout(t)
      ac.abort()
    }
  }, [songId, kind, category, use, noPlatform, retry])

  useEffect(() => () => sendAbort.current?.abort(), [])

  const set = (patch: Partial<SaleUse>) => onUse({ ...use, ...patch })
  const shown = quote.state === 'ready' ? quote.quote : quote.state === 'loading' ? quote.last : null

  const submit = async () => {
    if (noPlatform || sending) return
    if (!customerName.trim()) {
      setNameMissing(true)
      nameRef.current?.focus({ preventScroll: true })
      nameRef.current?.scrollIntoView({ block: 'center' })
      return
    }
    setSending(true)
    setSendError(null)
    const ac = new AbortController()
    sendAbort.current = ac
    try {
      await onSubmit(ac.signal)
    } catch (e) {
      if (e instanceof DOMException && e.name === 'AbortError') return
      setSendError(e instanceof ApiError ? e.message : 'Eroare necunoscută')
    } finally {
      setSending(false)
    }
  }

  return (
    <main className="screen">
      <header className="intro">
        <BackButton onClick={onBack}>Înapoi la piese</BackButton>
        <h1>Unde îl folosești</h1>
        <p className="lead">
          {song.title}, <span className="num">{clock(song.candidate.cut.start)}–{clock(song.candidate.cut.end)}</span>,
          pentru {categoryLabel.toLowerCase()}.
        </p>
      </header>

      <div className="pane pane--form">
        <div className="field">
          <label className="label" htmlFor={nameId}>
            Numele mărcii
          </label>
          <input
            id={nameId}
            ref={nameRef}
            aria-invalid={nameMissing}
            className="input"
            type="text"
            autoComplete="organization"
            maxLength={80}
            value={customerName}
            placeholder="ex. Cafea Exemplu"
            onChange={(e) => {
              setNameMissing(false)
              onCustomerName(e.target.value)
            }}
          />
          {nameMissing && (
            <p className="label" role="alert">
              Scrie numele mărcii. Apare pe licența draft.
            </p>
          )}
        </div>

        <ChipMulti legend="Platforme" options={options.platforms} values={use.platforms} onChange={(platforms) => set({ platforms })} />
        {noPlatform && <p className="label">Alege cel puțin o platformă.</p>}

        <Segmented
          legend="Distribuire"
          options={[
            { value: 'organic', label: 'Organic' },
            { value: 'paid', label: 'Promovat plătit' },
          ]}
          value={use.paid ? 'paid' : 'organic'}
          onChange={(v) => set({ paid: v === 'paid' })}
        />

        <Segmented legend="Teritoriu" options={options.territories} value={use.territory} onChange={(territory) => set({ territory })} />

        <Stepper
          label="Număr de videoclipuri"
          value={use.videos}
          min={1}
          max={20}
          unit={(n) => (n === 1 ? 'videoclip' : 'videoclipuri')}
          onChange={(videos) => set({ videos })}
        />

        <Segmented
          legend="Perioadă"
          options={options.months.map((m) => ({ value: String(m), label: `${m} ${m === 1 ? 'lună' : 'luni'}` }))}
          value={String(use.months)}
          onChange={(m) => set({ months: Number(m) })}
        />
        {sendError && (
          <Notice tone="accent" title="Cererea nu a ajuns la casa de discuri.">
            <p className="label">{sendError}</p>
          </Notice>
        )}

        <div className="actions">
          <section className="price-row" aria-live="polite" aria-label="Preț exemplu">
            {quote.state === 'error' ? (
              <>
                <span className="label">Nu am putut calcula prețul exemplu: {quote.message}</span>
                <button type="button" className="btn btn-secondary" onClick={() => setRetry((n) => n + 1)}>
                  Încearcă din nou
                </button>
              </>
            ) : noPlatform ? (
              <span className="label">Alege o platformă ca să vezi un preț exemplu.</span>
            ) : shown ? (
              <>
                <span className="label">{quote.state === 'loading' ? 'Recalculăm prețul exemplu' : 'Preț exemplu'}</span>
                <span className="price-amount num">{money(shown.price.amount, shown.price.currency)}</span>
              </>
            ) : (
              <span className="label" role="status">
                Calculăm prețul exemplu
              </span>
            )}
          </section>
          <button
            type="button"
            className="btn btn-primary"
            aria-disabled={noPlatform || sending}
            onClick={() => void submit()}
          >
            {sending ? 'Trimitem cererea' : 'Cere licența'}
          </button>
          <p className="label hint">Primești o licență draft, nu o ofertă. Prețul este un exemplu.</p>
        </div>
      </div>
    </main>
  )
}
