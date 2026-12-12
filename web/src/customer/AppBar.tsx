// The bar above every phone-flow screen: the mark (back to the start), where the customer is in four steps, and on
// desktop the way to the label's console. Styles in flow.css (layout) and glass.css (the glass capsule).

import { Link } from 'react-router-dom'
import { CheckIcon } from './ui'

const STEPS = ['Despre tine', 'Clipul', 'Piesa', 'Licența'] as const

export default function AppBar({ current, onHome }: { current: number; onHome: () => void }) {
  return (
    <header className="appbar">
      <button type="button" className="appbar-brand" onClick={onHome} aria-label="SYNC NOW, înapoi la început">
        <svg className="appbar-logo" viewBox="0 0 32 32" aria-hidden="true" focusable="false">
          <rect width="32" height="32" rx="9" fill="currentColor" />
          <g stroke="#ffffff" strokeWidth="2.6" strokeLinecap="round">
            <line className="eq" x1="9" y1="11" x2="9" y2="21" />
            <line className="eq" x1="14" y1="7" x2="14" y2="25" />
            <line className="eq" x1="19" y1="13" x2="19" y2="19" />
            <line className="eq" x1="24" y1="10" x2="24" y2="22" />
          </g>
        </svg>
        <span>SYNC NOW</span>
      </button>

      <ol className="appbar-steps" aria-label={`Pasul ${current + 1} din ${STEPS.length}`}>
        {STEPS.map((label, i) => {
          const state = i < current ? 'is-done' : i === current ? 'is-now' : 'is-next'
          return (
            <li key={label} className={`appbar-step ${state}`} aria-current={i === current ? 'step' : undefined}>
              <span className="appbar-step-mark" aria-hidden="true">
                {i < current ? <CheckIcon /> : i + 1}
              </span>
              <span className="appbar-step-label">{label}</span>
            </li>
          )
        })}
      </ol>

      <Link className="appbar-link" to="/console">
        Consola casei de discuri <span aria-hidden="true">→</span>
      </Link>
    </header>
  )
}
