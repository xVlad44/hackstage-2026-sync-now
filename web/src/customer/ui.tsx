// Small building blocks for the phone flow. Styles live in flow.css and use only theme tokens.

import { useId, type ReactNode } from 'react'
import type { Choice } from '../api'

export function CheckIcon() {
  return (
    <svg className="icon" viewBox="0 0 16 16" width="16" height="16" aria-hidden="true" focusable="false">
      <path d="M3 8.5 6.5 12 13 4.5" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  )
}

export function PlayIcon() {
  return (
    <svg className="icon" viewBox="0 0 16 16" width="16" height="16" aria-hidden="true" focusable="false">
      <path d="M4 2.5v11l9-5.5z" fill="currentColor" />
    </svg>
  )
}

/** Single choice as chips: one radio group, named once by its visible label. */
export function ChipChoice({
  legend,
  options,
  value,
  onChange,
  name,
}: {
  legend: string
  options: Choice[]
  value: string | null
  onChange: (v: string) => void
  name: string
}) {
  const labelId = useId()
  return (
    <div className="field" role="radiogroup" aria-labelledby={labelId}>
      <span className="label" id={labelId}>
        {legend}
      </span>
      <div className="chips">
        {options.map((o) => {
          const on = o.value === value
          return (
            <button
              key={o.value}
              type="button"
              role="radio"
              aria-checked={on}
              name={name}
              className={on ? 'chip is-on' : 'chip'}
              onClick={() => onChange(o.value)}
            >
              {on && <CheckIcon />}
              {o.label}
            </button>
          )
        })}
      </div>
    </div>
  )
}

/** Several choices as toggle chips. */
export function ChipMulti({
  legend,
  options,
  values,
  onChange,
}: {
  legend: string
  options: Choice[]
  values: string[]
  onChange: (v: string[]) => void
}) {
  return (
    <fieldset className="field">
      <legend className="label">{legend}</legend>
      <div className="chips">
        {options.map((o) => {
          const on = values.includes(o.value)
          return (
            <button
              key={o.value}
              type="button"
              aria-pressed={on}
              className={on ? 'chip is-on' : 'chip'}
              onClick={() => onChange(on ? values.filter((v) => v !== o.value) : [...values, o.value])}
            >
              {on && <CheckIcon />}
              {o.label}
            </button>
          )
        })}
      </div>
    </fieldset>
  )
}

/** Two to four mutually exclusive options in one row: one radio group, named once by its visible label. */
export function Segmented({
  legend,
  options,
  value,
  onChange,
}: {
  legend: string
  options: Choice[]
  value: string
  onChange: (v: string) => void
}) {
  const labelId = useId()
  return (
    <div className="field" role="radiogroup" aria-labelledby={labelId}>
      <span className="label" id={labelId}>
        {legend}
      </span>
      <div className="segs">
        {options.map((o) => {
          const on = o.value === value
          return (
            <button
              key={o.value}
              type="button"
              role="radio"
              aria-checked={on}
              className={on ? 'seg is-on' : 'seg'}
              onClick={() => onChange(o.value)}
            >
              {on && <CheckIcon />}
              {o.label}
            </button>
          )
        })}
      </div>
    </div>
  )
}

/** A count with − and +. At an end the button stays focusable (aria-disabled) and does nothing. */
export function Stepper({
  label,
  value,
  min,
  max,
  unit,
  onChange,
  children,
}: {
  label: string
  value: number
  min: number
  max: number
  /** The whole count in words: n => "3 clipuri". */
  unit: (n: number) => string
  onChange: (n: number) => void
  /** A line under the stepper (a warning near a limit). */
  children?: ReactNode
}) {
  const labelId = useId()
  const atMin = value <= min
  const atMax = value >= max
  return (
    <div className="field">
      <span className="label" id={labelId}>
        {label}
      </span>
      <div className="stepper" role="group" aria-labelledby={labelId}>
        <button
          type="button"
          className="step-btn"
          aria-label="Mai puține"
          aria-disabled={atMin}
          onClick={() => {
            if (!atMin) onChange(value - 1)
          }}
        >
          −
        </button>
        <output className="num stepper-value" aria-live="polite">
          {unit(value)}
        </output>
        <button
          type="button"
          className="step-btn"
          aria-label="Mai multe"
          aria-disabled={atMax}
          onClick={() => {
            if (!atMax) onChange(value + 1)
          }}
        >
          +
        </button>
      </div>
      {children}
    </div>
  )
}

export type Tone = 'ok' | 'busy' | 'accent' | 'idle'

export function StatusChip({ tone, children }: { tone: Tone; children: ReactNode }) {
  return (
    <span className={`status tone-${tone}`}>
      <span className="dot" aria-hidden="true" />
      {children}
    </span>
  )
}

export function Notice({ tone = 'idle', title, children }: { tone?: Tone; title: string; children?: ReactNode }) {
  return (
    <div className={`notice tone-${tone}`} role={tone === 'accent' ? 'alert' : 'status'}>
      <p className="notice-title">
        <span className="dot" aria-hidden="true" />
        {title}
      </p>
      {children}
    </div>
  )
}

/** Moves the keyboard and the screen reader to the first heading inside `scope` (made focusable, no ring). */
export function focusHeading(scope: ParentNode | null | undefined): void {
  const h = scope?.querySelector<HTMLElement>('h1')
  if (!h) return
  if (!h.hasAttribute('tabindex')) h.setAttribute('tabindex', '-1')
  try {
    h.focus({ preventScroll: true })
  } catch {
    h.focus()
  }
}

export function BackButton({ onClick, children = 'Înapoi' }: { onClick: () => void; children?: ReactNode }) {
  return (
    <button type="button" className="back" onClick={onClick}>
      <span aria-hidden="true">←</span> {children}
    </button>
  )
}
