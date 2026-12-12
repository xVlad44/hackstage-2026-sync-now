// Small pieces shared by the rules and brands sections: the shapes that tell the modes apart without colour, the
// segmented radio control, a plain (non-glass) notice, short-lived messages, the undo toast and a date in Romanian.

import { useCallback, useEffect, useRef, useState } from 'react'
import type { FocusEvent, ReactNode } from 'react'
import { createPortal } from 'react-dom'

export type ShapeKind = 'auto' | 'approval' | 'refused'

/** Filled disc: automatic. Half disc: needs agreement. Slashed ring: never. */
export function Shape({ kind }: { kind: ShapeKind }) {
  return <span className={`ru-shape ru-shape--${kind}`} aria-hidden="true" />
}

export function Busy() {
  return <span className="ru-busy" aria-hidden="true" />
}

export interface RadioOption<T extends string> {
  id: T
  label: string
  shape: ShapeKind
}

/** Native radios (arrow keys, Tab, Space work as the browser does), drawn as a glass pill of segments. With
 * `words` each segment shows its word; without, only the shape shows and the word stays for screen readers and
 * as a tooltip, and the caller writes the chosen word under the control. */
export function ShapeRadios<T extends string>({
  name,
  label,
  options,
  value,
  onChange,
  words = false,
  busy = false,
  onFocus,
  onBlur,
}: {
  name: string
  label: string
  options: RadioOption<T>[]
  value: T | null
  onChange: (v: T) => void
  words?: boolean
  busy?: boolean
  onFocus?: () => void
  onBlur?: (e: FocusEvent<HTMLDivElement>) => void
}) {
  return (
    <div
      role="radiogroup"
      aria-label={label}
      aria-busy={busy || undefined}
      className={`ru-seg ${words ? 'ru-seg--words' : 'ru-seg--icons'}`}
      onFocus={onFocus}
      onBlur={onBlur}
    >
      {options.map((o) => (
        <label key={o.id} className="ru-opt" title={words ? undefined : o.label}>
          <input
            type="radio"
            className="ru-opt__input"
            name={name}
            value={o.id}
            checked={value === o.id}
            onChange={() => onChange(o.id)}
          />
          <span className="ru-opt__face">
            <Shape kind={o.shape} />
            <span className={words ? 'ru-opt__word' : 'cn-sr'}>{o.label}</span>
          </span>
        </label>
      ))}
    </div>
  )
}

/** A notice inside a section. Not glass: the section already is one, and glass goes two layers deep at most. */
export function Note({ children, action }: { children: ReactNode; action?: ReactNode }) {
  return (
    <div className="ru-note">
      <div className="ru-note__text">{children}</div>
      {action}
    </div>
  )
}

/** Messages keyed by cell or row that clear themselves after `ms`. */
export function useFlash(ms = 6000) {
  const [map, setMap] = useState<Record<string, string>>({})
  const timers = useRef(new Map<string, ReturnType<typeof setTimeout>>())

  useEffect(() => {
    const t = timers.current
    return () => {
      t.forEach((id) => clearTimeout(id))
      t.clear()
    }
  }, [])

  const show = useCallback(
    (key: string, message: string) => {
      setMap((m) => ({ ...m, [key]: message }))
      const old = timers.current.get(key)
      if (old !== undefined) clearTimeout(old)
      timers.current.set(
        key,
        setTimeout(() => {
          timers.current.delete(key)
          setMap((m) => {
            if (!(key in m)) return m
            const next = { ...m }
            delete next[key]
            return next
          })
        }, ms),
      )
    },
    [ms],
  )

  return [map, show] as const
}

/**
 * A short message at the foot of the screen, with at most one action ("Anulează"). It sits on document.body: the
 * console's glass sections clip and contain fixed children. It closes itself after `ms` (null: stays), waits while
 * the pointer or the keyboard is on it, closes with Escape, and gives the focus back to where it was when it opened.
 * The words are announced by the caller's live region, not here, so they are read once.
 */
export function Toast({
  text,
  action,
  onAction,
  busy = false,
  hint,
  ms,
  onClose,
}: {
  text: string
  action?: string
  onAction?: () => void
  busy?: boolean
  hint?: string
  ms: number | null
  onClose: () => void
}) {
  const [paused, setPaused] = useState(false)
  const box = useRef<HTMLDivElement>(null)
  const closeRef = useRef(onClose)
  const back = useRef<HTMLElement | null>(null)

  useEffect(() => {
    closeRef.current = onClose
  }, [onClose])

  // Where the focus was when the toast appeared: it goes back there if the toast closes while holding it.
  useEffect(() => {
    const el = document.activeElement
    back.current = el instanceof HTMLElement ? el : null
    const node = box.current
    return () => {
      if (node && node.contains(document.activeElement) && back.current?.isConnected) back.current.focus()
    }
  }, [])

  // The action went away (it ran) while the keyboard was on it: keep the focus in the toast.
  useEffect(() => {
    if (!action && box.current && !box.current.contains(document.activeElement) && paused) box.current.focus()
  }, [action, paused])

  // Only an offer to act waits for the person; a plain result closes on time and the focus goes back.
  const waiting = paused && !!action
  useEffect(() => {
    if (ms === null || waiting) return
    const t = window.setTimeout(() => closeRef.current(), ms)
    return () => window.clearTimeout(t)
  }, [ms, waiting, text])

  return createPortal(
    <div
      ref={box}
      className="ru-toast"
      tabIndex={-1}
      onMouseEnter={() => setPaused(true)}
      onMouseLeave={() => setPaused(box.current?.contains(document.activeElement) ?? false)}
      onFocus={() => setPaused(true)}
      onBlur={(e) => {
        const next = e.relatedTarget
        if (!(next instanceof Node && e.currentTarget.contains(next))) setPaused(false)
      }}
      onKeyDown={(e) => {
        if (e.key === 'Escape') {
          e.preventDefault()
          closeRef.current()
        }
      }}
    >
      <p className="ru-toast__text">{text}</p>
      {action && (
        <span className="ru-toast__act">
          <button
            type="button"
            className="cn-btn ru-toast__btn"
            aria-disabled={busy || undefined}
            aria-keyshortcuts={hint ? 'Control+Z Meta+Z' : undefined}
            onClick={() => {
              if (!busy) onAction?.()
            }}
          >
            {busy && <Busy />}
            {busy ? 'Anulăm' : action}
          </button>
          {hint && <span className="ru-toast__hint">{hint}</span>}
        </span>
      )}
    </div>,
    document.body,
  )
}

/** "azi, 14:32" or "11 dec., 09:05". */
export function fmtWhen(iso: string | null): string {
  if (!iso) return '—'
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return '—'
  const time = d.toLocaleTimeString('ro-RO', { hour: '2-digit', minute: '2-digit' })
  if (d.toDateString() === new Date().toDateString()) return `azi, ${time}`
  return `${d.toLocaleDateString('ro-RO', { day: 'numeric', month: 'short' })}, ${time}`
}

export function omit<V>(map: Record<string, V>, key: string): Record<string, V> {
  if (!(key in map)) return map
  const next = { ...map }
  delete next[key]
  return next
}
