// Pieces of the use and outcome screens that deal with money words: the toggles, the price receipt, the hand-off
// panel and the launch offer's credit line. Styles live in commerce.css (classes prefixed cm-), tokens only.

import { useId, useState } from 'react'
import { money } from '../format'
import { CheckIcon, Notice } from '../ui'
import { times, type FullQuote, type Handoff } from './commerceApi'

/** One on/off option as a glass card: a tick that fills (shape, not only colour), a title and one line. */
export function ToggleOption({
  title,
  hint,
  on,
  onChange,
}: {
  title: string
  hint: string
  on: boolean
  onChange: (on: boolean) => void
}) {
  const titleId = useId()
  const hintId = useId()
  return (
    <button
      type="button"
      className={on ? 'option cm-toggle is-on' : 'option cm-toggle'}
      aria-pressed={on}
      aria-labelledby={titleId}
      aria-describedby={hintId}
      onClick={() => onChange(!on)}
    >
      <span className="cm-tick" aria-hidden="true">
        {on && <CheckIcon />}
      </span>
      <span className="cm-toggle-text">
        <span className="cm-toggle-title" id={titleId}>
          {title}
        </span>
        <span className="label" id={hintId}>
          {hint}
        </span>
      </span>
    </button>
  )
}

function ChevronIcon({ open }: { open: boolean }) {
  return (
    <svg className={open ? 'icon cm-chevron is-open' : 'icon cm-chevron'} viewBox="0 0 16 16" width="16" height="16" aria-hidden="true" focusable="false">
      <path d="M4 6l4 4 4-4" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  )
}

/** The steps of the example price, the base first. Folded on the phone (the dock stays short), open at desktop. */
export function PriceReceipt({ quote, busy }: { quote: FullQuote; busy: boolean }) {
  const [open, setOpen] = useState(false)
  const listId = useId()
  if (!quote.lines.length) return null
  return (
    <div className={busy ? 'cm-receipt is-busy' : 'cm-receipt'} data-open={open ? 'true' : 'false'}>
      <button
        type="button"
        className="cm-receipt-toggle"
        aria-expanded={open}
        aria-controls={listId}
        onClick={() => setOpen((o) => !o)}
      >
        {open ? 'Ascunde calculul' : 'Vezi cum se calculează'}
        <ChevronIcon open={open} />
      </button>
      <p className="label cm-receipt-caption" aria-hidden="true">
        Calculul prețului exemplu
      </p>
      <ol id={listId} className="cm-lines" aria-label="Calculul prețului exemplu" aria-busy={busy} tabIndex={open ? 0 : undefined}>
        {quote.lines.map((l, i) => (
          <li key={l.key} className={i === 0 ? 'cm-line cm-line--base' : l.key === 'promo' ? 'cm-line cm-line--promo' : 'cm-line'}>
            <span className="cm-line-label">
              {l.label}
              {l.detail && <span className="cm-line-detail">{l.detail}</span>}
            </span>
            <span className="cm-line-value num">
              {l.multiplier !== null ? times(l.multiplier) : l.amount !== null ? money(l.amount, quote.currency) : null}
            </span>
          </li>
        ))}
      </ol>
      {quote.fromArtist && <p className="label cm-receipt-note">Pornește de la prețul stabilit de artist.</p>}
    </div>
  )
}

/** In place of the price when the request is above the self-service limit (an example limit). */
export function HandoffPanel({ handoff }: { handoff: Handoff }) {
  return (
    <div className="cm-handoff">
      <Notice tone="idle" title="Peste limita pentru o cerere directă">
        {handoff.reasons.length > 0 && (
          <ul className="reasons cm-list" aria-label="De ce">
            {handoff.reasons.map((r) => (
              <li key={r} className="reason">
                {r}
              </li>
            ))}
          </ul>
        )}
        <p className="cm-handoff-text">
          Nu afișăm un preț. Cererea va fi pregătită pentru {handoff.team}. Limita este un exemplu.
        </p>
      </Notice>
    </div>
  )
}

/** The credit line a post under the launch offer must carry, exactly as the server wrote it. */
export function CreditLine({ text }: { text: string }) {
  return (
    <div className="cm-credit">
      <p className="label">Postarea trebuie să poarte acest credit pentru artist</p>
      <p className="cm-credit-text">{text}</p>
    </div>
  )
}
