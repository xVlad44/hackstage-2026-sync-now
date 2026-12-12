import { useEffect, useId, useRef, useState } from 'react'
import { ApiError, SERVER_ERROR, type CustomerKind, type Options, type SaleUse } from '../api'
import type { Account } from './contracts'
import { clips, money, span } from './format'
import { MAX_ACCOUNT, accountFieldsFor, type AccountKey, type BrandAccounts, type SongRule, type SongView } from './model'
import { BackButton, ChipChoice, ChipMulti, Notice, Segmented, Stepper } from './ui'
import { fetchFullQuote, type FullQuote, type OutcomePreview } from './commerce/commerceApi'
import { CreditLine, HandoffPanel, PriceReceipt, ToggleOption } from './commerce/parts'
import { useSongTier } from './commerce/useSongTier'
import './commerce/commerce.css'

type QuoteState =
  | { state: 'idle' }
  | { state: 'loading'; last: FullQuote | null }
  | { state: 'ready'; quote: FullQuote }
  | { state: 'error'; message: string }

const FREE_WITH_CREDIT = 'Gratuit, cu credit pentru artist'
/** The clips limit of a direct request when GET /api/options has no `handoff_policy` (CONTRACTS.md: 6 is a lead). */
const DIRECT_MAX_CLIPS = 5

/** What will happen on "Cere licența": the server's preview when the quote carries one, else the catalogue rule. */
type Expect = 'draft' | 'approval' | 'refused' | 'unknown'

function expectFrom(preview: OutcomePreview | null | undefined, rule: SongRule | null): Expect {
  if (preview) {
    if (preview.status === 'draft') return 'draft'
    if (preview.status === 'approval' || preview.status === 'rights') return 'approval'
    if (preview.status === 'refused') return 'refused'
  }
  if (rule === 'auto') return 'draft'
  if (rule === 'approval') return 'approval'
  if (rule === 'refused') return 'refused'
  return 'unknown'
}

/** The line under the button promises only what the rules allow; a refusal has none (the button says it). */
function hintFor(handoff: boolean, expect: Expect, preview: OutcomePreview | null | undefined): string | null {
  if (preview?.line && expect !== 'refused') return preview.line
  if (handoff) return 'Nu afișăm un preț. Echipa de parteneriate a casei de discuri vede cererea în consolă.'
  if (expect === 'refused') return null
  if (expect === 'approval') return 'Cererea așteaptă acordul artistului înainte de draft.'
  if (expect === 'draft') return 'Primești un draft de licență, nu o ofertă.'
  return 'Regulile artistului decid dacă primești draftul pe loc.'
}

export default function UseScreen({
  song,
  kind,
  account,
  category,
  categoryLabel,
  options,
  use,
  onUse,
  onBack,
  onSubmit,
  accounts = {},
  onAccounts,
}: {
  /** The accounts the brand posts from, as typed (kept while a platform is off); they do not change the price. */
  accounts?: BrandAccounts
  onAccounts?: (a: BrandAccounts) => void
  song: SongView
  kind: CustomerKind
  /** The brand is the account the phone opens as: nothing to type. */
  account: Account
  category: string
  categoryLabel: string
  options: Options
  use: SaleUse
  onUse: (u: SaleUse) => void
  onBack: () => void
  /** Creates the request with the total the bar shows; rejects with ApiError (409 `price_changed` among them). */
  onSubmit: (signal: AbortSignal, quotedTotal: number | null) => Promise<void>
}) {
  const [quote, setQuote] = useState<QuoteState>({ state: 'idle' })
  const [retry, setRetry] = useState(0)
  const [sending, setSending] = useState(false)
  const [sendError, setSendError] = useState<{ title: string; text: string | null } | null>(null)
  const sendAbort = useRef<AbortController | null>(null)
  const songId = song.candidate.song_id
  const accountId = account.account_id
  const noPlatform = use.platforms.length === 0
  // "12 luni, 2 platforme, 1 clip, România": the chosen use, under the price.
  const useLine = [
    use.months === 1 ? '1 lună' : use.months >= 20 ? `${use.months} de luni` : `${use.months} luni`,
    use.platforms.length === 1 ? '1 platformă' : `${use.platforms.length} platforme`,
    clips(use.videos),
    options.territories.find((t) => t.value === use.territory)?.label ?? null,
  ]
    .filter((x): x is string => Boolean(x))
    .join(', ')
  // "Adaugă conturile tale": closed until asked for, so the screen is no longer for someone who skips it.
  const accountFields = accountFieldsFor(use.platforms)
  const [accountsOpen, setAccountsOpen] = useState(() => Object.values(accounts).some((v) => Boolean(v && v.trim())))
  const accountsHeadId = useId()
  const accountsHelpId = useId()
  const accountIdBase = useId()
  const firstAccount = useRef<HTMLInputElement>(null)
  const focusFirstAccount = useRef(false)
  useEffect(() => {
    if (!accountsOpen || !focusFirstAccount.current) return
    focusFirstAccount.current = false
    firstAccount.current?.focus()
  }, [accountsOpen])
  const setAccount = (key: AccountKey, value: string) => onAccounts?.({ ...accounts, [key]: value.slice(0, MAX_ACCOUNT) })
  const tier = useSongTier(song)
  const offerAvailable = tier === 'new_release'
  const promoOn = use.mode === 'promo'
  const rule = song.rule ?? null

  // The launch offer belongs to a new release only: switch it off once the song is known not to be one.
  useEffect(() => {
    if (tier !== undefined && tier !== 'new_release' && use.mode === 'promo') onUse({ ...use, mode: 'standard' })
  }, [tier, use, onUse])

  // A paid campaign carries a budget band (the first one unless chosen); an organic one carries none.
  const budgets = options.paidBudgets
  useEffect(() => {
    if (use.paid && budgets?.length && !budgets.some((b) => b.value === use.paid_budget)) {
      const first = budgets[0]
      if (first) onUse({ ...use, paid_budget: first.value })
    } else if (!use.paid && use.paid_budget !== undefined) {
      const rest: SaleUse = { ...use }
      delete rest.paid_budget
      onUse(rest)
    }
  }, [use, budgets, onUse])

  // Ask for the example price whenever the use changes (debounced, the older answer is dropped).
  useEffect(() => {
    if (noPlatform) {
      setQuote({ state: 'idle' })
      return
    }
    const ac = new AbortController()
    setQuote((q) => ({ state: 'loading', last: q.state === 'ready' ? q.quote : q.state === 'loading' ? q.last : null }))
    const t = setTimeout(() => {
      fetchFullQuote({ song_id: songId, customer_kind: kind, category, use, account_id: accountId }, ac.signal).then(
        (q) => setQuote({ state: 'ready', quote: q }),
        (e: unknown) => {
          if (e instanceof DOMException && e.name === 'AbortError') return
          setQuote({ state: 'error', message: e instanceof ApiError ? e.message : SERVER_ERROR })
        },
      )
    }, 250)
    return () => {
      clearTimeout(t)
      ac.abort()
    }
  }, [songId, kind, category, use, noPlatform, retry, accountId])

  useEffect(() => () => sendAbort.current?.abort(), [])

  const set = (patch: Partial<SaleUse>) => {
    setSendError(null)
    onUse({ ...use, ...patch })
  }
  const shown = quote.state === 'ready' ? quote.quote : quote.state === 'loading' ? quote.last : null
  const busy = quote.state === 'loading'
  const handoff = !noPlatform && quote.state !== 'error' && shown?.handoff.required === true
  const credit = promoOn && shown?.promo ? shown.creditText : null
  const was = shown && shown.standardAmount !== null && shown.standardAmount > shown.amount ? shown.standardAmount : null
  const preview = quote.state === 'ready' ? quote.quote.preview : null
  const expect = expectFrom(preview, rule)
  const hint = hintFor(handoff, expect, preview)
  const clipsLimit = options.directMaxClips ?? DIRECT_MAX_CLIPS

  const submit = async () => {
    if (noPlatform || sending) return
    setSending(true)
    setSendError(null)
    const ac = new AbortController()
    sendAbort.current = ac
    try {
      await onSubmit(ac.signal, !handoff && shown ? shown.amount : null)
    } catch (e) {
      if (e instanceof DOMException && e.name === 'AbortError') return
      if (e instanceof ApiError && e.code === 'price_changed') {
        // The artist changed the price since the quote: show the new one and let the person press once more.
        setSendError({ title: 'Prețul s-a schimbat', text: e.message })
        setRetry((n) => n + 1)
      } else {
        setSendError({ title: 'Cererea nu s-a salvat. Încearcă din nou.', text: e instanceof ApiError ? e.message : null })
      }
    } finally {
      setSending(false)
    }
  }

  const buttonText = handoff
    ? sending
      ? 'Pregătim cererea'
      : 'Pregătește cererea'
    : sending
      ? 'Verificăm regulile artistului'
      : expect === 'refused'
        ? 'Vezi regula artistului'
        : 'Cere licența'

  return (
    <main className="screen">
      <header className="intro">
        <BackButton onClick={onBack}>Înapoi la piese</BackButton>
        <h1>Cum folosești montajul</h1>
        <p className="lead">
          {song.title}, <span className="num">{span(song.candidate.cut.start, song.candidate.cut.end)}</span>, pentru{' '}
          {categoryLabel.toLowerCase()}.
        </p>
      </header>

      <div className="pane pane--form">
        <div className="field cm-brand">
          <span className="label">Brandul</span>
          <p className="cm-brand-name">{account.name}</p>
          <p className="label">Din contul tău. Apare pe draftul de licență.</p>
        </div>

        <ChipMulti legend="Platforme" options={options.platforms} values={use.platforms} onChange={(platforms) => set({ platforms })} />

        {onAccounts && accountFields.length > 0 &&
          (accountsOpen ? (
            <div className="field cm-accounts" role="group" aria-labelledby={accountsHeadId} aria-describedby={accountsHelpId}>
              <span className="label" id={accountsHeadId}>
                Conturile de pe care postezi, opțional
              </span>
              {accountFields.map((f, i) => (
                <div key={f.key} className="field">
                  <label className="label" htmlFor={`${accountIdBase}-${f.key}`}>
                    {f.label}
                  </label>
                  <input
                    ref={i === 0 ? firstAccount : undefined}
                    id={`${accountIdBase}-${f.key}`}
                    className="input"
                    type="text"
                    maxLength={MAX_ACCOUNT}
                    autoComplete="off"
                    autoCapitalize="none"
                    autoCorrect="off"
                    spellCheck={false}
                    enterKeyHint="next"
                    value={accounts[f.key] ?? ''}
                    onChange={(e) => setAccount(f.key, e.target.value)}
                  />
                </div>
              ))}
              <p className="label" id={accountsHelpId}>
                Casa de discuri le poate trece pe lista albă a platformei, ca sunetul să nu fie oprit automat. Acum doar
                le notăm în cerere; nu se trimite nimic.
              </p>
            </div>
          ) : (
            <button
              type="button"
              className="btn btn-quiet cm-accounts-open"
              aria-expanded={false}
              onClick={() => {
                focusFirstAccount.current = true
                setAccountsOpen(true)
              }}
            >
              Adaugă conturile tale
            </button>
          ))}

        <Segmented
          legend="Difuzare"
          options={[
            { value: 'organic', label: 'Organic' },
            { value: 'paid', label: 'Promovare plătită' },
          ]}
          value={use.paid ? 'paid' : 'organic'}
          onChange={(v) => set({ paid: v === 'paid' })}
        />

        {use.paid && budgets && budgets.length > 0 && (
          <ChipChoice
            legend="Buget de promovare"
            name="cm-paid-budget"
            options={budgets}
            value={use.paid_budget ?? budgets[0]?.value ?? null}
            onChange={(paid_budget) => set({ paid_budget })}
          />
        )}

        <Segmented legend="Teritoriu" options={options.territories} value={use.territory} onChange={(territory) => set({ territory })} />

        <Stepper label="Număr de clipuri" value={use.videos} min={1} max={20} unit={clips} onChange={(videos) => set({ videos })}>
          {use.videos >= clipsLimit && (
            <p className="label cm-limit-note">Peste {clips(clipsLimit)}, cererea merge la echipa de parteneriate.</p>
          )}
        </Stepper>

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
              hint="Cu artistul în reclamă, prețul îl stabilește echipa de parteneriate a casei de discuri."
              on={use.artist_appears === true}
              onChange={(on) => set({ artist_appears: on })}
            />
          </div>
        </fieldset>

        <div className="actions cm-actions">
          {handoff && shown ? (
            <HandoffPanel handoff={shown.handoff} />
          ) : (
            <section className="price-row" aria-live="polite" aria-label="Preț">
              {quote.state === 'error' ? (
                <>
                  <span className="label">Nu am putut calcula prețul. {quote.message}</span>
                  <button type="button" className="btn btn-secondary" onClick={() => setRetry((n) => n + 1)}>
                    Încearcă din nou
                  </button>
                </>
              ) : noPlatform ? (
                <span className="label" role="status">
                  Alege cel puțin o platformă.
                </span>
              ) : shown ? (
                <>
                  <span className="label">{busy ? 'Recalculăm prețul' : 'Preț'}</span>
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
                  Calculăm prețul
                </span>
              )}
            </section>
          )}
          {!handoff && quote.state !== 'error' && !noPlatform && shown && <p className="label cm-use-line">{useLine}</p>}
          {!handoff && quote.state !== 'error' && !noPlatform && shown && <PriceReceipt quote={shown} busy={busy} />}
          {/* A failed request is said here, in the bar, right above the button that sends it. */}
          {sendError && (
            <Notice tone="accent" title={sendError.title}>
              {sendError.text && <p className="label">{sendError.text}</p>}
            </Notice>
          )}
          <button type="button" className="btn btn-primary" aria-disabled={noPlatform || sending} onClick={() => void submit()}>
            {buttonText}
          </button>
          {hint && <p className="label hint">{hint}</p>}
        </div>
      </div>
    </main>
  )
}
