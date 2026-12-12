import { useEffect, useId, useRef, useState } from 'react'
import { ApiError, type CustomerKind, type Options, type SaleUse } from '../api'
import { clock, money } from './format'
import type { SongView } from './model'
import { BackButton, ChipMulti, Notice, Segmented, Stepper } from './ui'
import { fetchFullQuote, type FullQuote } from './commerce/commerceApi'
import { CreditLine, HandoffPanel, PriceReceipt, ToggleOption } from './commerce/parts'
import { useSongTier } from './commerce/useSongTier'
import './commerce/commerce.css'

type QuoteState =
  | { state: 'idle' }
  | { state: 'loading'; last: FullQuote | null }
  | { state: 'ready'; quote: FullQuote }
  | { state: 'error'; message: string }

const FREE_WITH_CREDIT = 'Gratuit, cu credit pentru artist'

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
  const tier = useSongTier(song)
  const offerAvailable = tier === 'new_release'
  const promoOn = use.mode === 'promo'

  // The launch offer belongs to a new release only: switch it off once the song is known not to be one.
  useEffect(() => {
    if (tier !== undefined && tier !== 'new_release' && use.mode === 'promo') onUse({ ...use, mode: 'standard' })
  }, [tier, use, onUse])

  // Ask for the example price whenever the use changes (debounced, the older answer is dropped).
  useEffect(() => {
    if (noPlatform) {
      setQuote({ state: 'idle' })
      return
    }
    const ac = new AbortController()
    setQuote((q) => ({ state: 'loading', last: q.state === 'ready' ? q.quote : q.state === 'loading' ? q.last : null }))
    const t = setTimeout(() => {
      fetchFullQuote({ song_id: songId, customer_kind: kind, category, use }, ac.signal).then(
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
  const busy = quote.state === 'loading'
  const handoff = !noPlatform && quote.state !== 'error' && shown?.handoff.required === true
  const credit = promoOn && shown?.promo ? shown.creditText : null
  const was = shown && shown.standardAmount !== null && shown.standardAmount > shown.amount ? shown.standardAmount : null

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

        <fieldset className="field">
          <legend className="label">Ofertă și campanie</legend>
          <div className="cm-toggles">
            {offerAvailable && (
              <ToggleOption
                title="Ofertă de lansare"
                hint="Piesa e lansată de curând: prețul scade, uneori până la gratuit, iar postarea poartă un credit pentru artist."
                on={promoOn}
                onChange={(on) => set({ mode: on ? 'promo' : 'standard' })}
              />
            )}
            {offerAvailable && promoOn && credit && <CreditLine text={credit} />}
            <ToggleOption
              title="Artistul apare în reclamă"
              hint="O campanie cu artistul nu se licențiază direct: cererea se pregătește pentru echipa de parteneriate a casei de discuri."
              on={use.artist_appears === true}
              onChange={(on) => set({ artist_appears: on })}
            />
          </div>
        </fieldset>

        {sendError && (
          <Notice tone="accent" title={handoff ? 'Cererea nu a putut fi pregătită.' : 'Cererea nu a ajuns la casa de discuri.'}>
            <p className="label">{sendError}</p>
          </Notice>
        )}

        <div className="actions cm-actions">
          {handoff && shown ? (
            <HandoffPanel handoff={shown.handoff} />
          ) : (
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
                  <span className="label">{busy ? 'Recalculăm prețul exemplu' : 'Preț exemplu'}</span>
                  <span className="cm-amount">
                    <span className={shown.amount === 0 ? 'price-amount cm-free' : 'price-amount num'}>
                      {shown.amount === 0 ? FREE_WITH_CREDIT : money(shown.amount, shown.currency)}
                    </span>
                    {was !== null && (
                      <s className="cm-was num">
                        <span className="visually-hidden">în loc de </span>
                        {money(was, shown.currency)}
                      </s>
                    )}
                  </span>
                </>
              ) : (
                <span className="label" role="status">
                  Calculăm prețul exemplu
                </span>
              )}
            </section>
          )}
          {!handoff && quote.state !== 'error' && !noPlatform && shown && <PriceReceipt quote={shown} busy={busy} />}
          <button
            type="button"
            className="btn btn-primary"
            aria-disabled={noPlatform || sending}
            onClick={() => void submit()}
          >
            {handoff ? (sending ? 'Pregătim cererea' : 'Pregătește cererea') : sending ? 'Trimitem cererea' : 'Cere licența'}
          </button>
          <p className="label hint">
            {handoff
              ? 'Nu primești o licență draft pe loc. Cererea rămâne pregătită pentru casa de discuri.'
              : 'Primești o licență draft, nu o ofertă. Prețul este un exemplu.'}
          </p>
        </div>
      </div>
    </main>
  )
}
