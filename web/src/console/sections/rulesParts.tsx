// Small pieces shared by the rules and brands sections: the shapes that tell the modes apart without colour, the
// segmented radio control, a plain (non-glass) notice, short-lived messages and a date in Romanian.

import { useCallback, useEffect, useRef, useState } from 'react'
import type { FocusEvent, ReactNode } from 'react'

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
