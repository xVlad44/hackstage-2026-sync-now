// Shared pieces of the three insight sections: a polling hook that keeps the last good answer on screen,
// the state line (loading, not available yet, error with one way out) and number words.

import { useEffect, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { isMock } from '../../api'
import { NotAvailableError } from './insightsApi'

export type PollStatus = 'mock' | 'loading' | 'ok' | 'unavailable' | 'error'

interface PollState<T> {
  data: T | null
  status: PollStatus
  /** The last attempt failed; `data` is the last good answer. */
  stale: boolean
}

export interface Poll<T> extends PollState<T> {
  lastOk: Date | null
  /** "15:22": the minute of the last good answer, kept current even when the answer did not change. */
  updatedAt: string | null
  retrying: boolean
  retry: () => void
}

/**
 * Loads now, then every `everyMs`. A refresh never blanks the screen: the previous answer stays until a new one
 * arrives, and an identical answer does not re-render (only the minute of `updatedAt` does, once a minute).
 * In mock mode nothing is fetched (status "mock").
 */
export function usePoll<T>(load: (signal: AbortSignal) => Promise<T>, everyMs: number): Poll<T> {
  const [mock] = useState(isMock)
  const [state, setState] = useState<PollState<T>>(() => ({ data: null, status: mock ? 'mock' : 'loading', stale: false }))
  const [attempt, setAttempt] = useState(0)
  const [retrying, setRetrying] = useState(false)
  const [updatedAt, setUpdatedAt] = useState<string | null>(null)
  const lastJson = useRef('')
  const lastOk = useRef<Date | null>(null)
  const hasData = useRef(false)

  useEffect(() => {
    if (mock) return
    let alive = true
    let timer: number | undefined
    let ctrl: AbortController | null = null

    const tick = async () => {
      // A hidden tab does not need fresh numbers; it catches up on the next tick after it is shown.
      if (hasData.current && typeof document !== 'undefined' && document.visibilityState === 'hidden') {
        timer = window.setTimeout(tick, everyMs)
        return
      }
      ctrl = new AbortController()
      try {
        const data = await load(ctrl.signal)
        if (!alive) return
        lastOk.current = new Date()
        const minute = fmtHour(lastOk.current)
        setUpdatedAt((m) => (m === minute ? m : minute))
        hasData.current = true
        const json = JSON.stringify(data)
        if (json !== lastJson.current) {
          lastJson.current = json
          setState({ data, status: 'ok', stale: false })
        } else {
          setState((s) => (s.status === 'ok' && !s.stale ? s : { ...s, status: 'ok', stale: false }))
        }
      } catch (e) {
        if (!alive || (e instanceof DOMException && e.name === 'AbortError')) return
        const missing = e instanceof NotAvailableError
        setState((s) => {
          if (s.data !== null) return s.stale ? s : { ...s, stale: true }
          const status: PollStatus = missing ? 'unavailable' : 'error'
          return s.status === status ? s : { data: null, status, stale: false }
        })
      }
      if (!alive) return
      setRetrying(false)
      timer = window.setTimeout(tick, everyMs)
    }

    void tick()
    return () => {
      alive = false
      window.clearTimeout(timer)
      ctrl?.abort()
    }
  }, [load, everyMs, attempt, mock])

  return {
    ...state,
    lastOk: lastOk.current,
    updatedAt,
    retrying,
    retry: () => {
      setRetrying(true)
      setAttempt((n) => n + 1)
    },
  }
}

// ---------- states ----------

export function InState({ children, action }: { children: ReactNode; action?: ReactNode }) {
  return (
    <div className="in-state" role="status">
      <div className="in-state__text">{children}</div>
      {action}
    </div>
  )
}

export function RetryButton({ onRetry, retrying }: { onRetry: () => void; retrying: boolean }) {
  return (
    <button type="button" className="cn-btn" onClick={onRetry} disabled={retrying}>
      {retrying ? 'Încercăm din nou' : 'Încearcă din nou'}
    </button>
  )
}

/** One quiet line when a refresh failed but older numbers are still on screen. */
export function StaleLine({ lastOk, what }: { lastOk: Date | null; what: string }) {
  return (
    <p className="in-stale" role="status">
      {what} nu s-au actualizat la ultima încercare
      {lastOk ? `; sunt cele de la ${fmtHour(lastOk)}` : ''}. Încercăm din nou singuri.
    </p>
  )
}

const hourFmt = new Intl.DateTimeFormat('ro-RO', { hour: '2-digit', minute: '2-digit' })

/** "15:22", the console's hour format. */
export function fmtHour(d: Date | string | null): string | null {
  if (d === null) return null
  const date = typeof d === 'string' ? new Date(d) : d
  return Number.isNaN(date.getTime()) ? null : hourFmt.format(date)
}

/** The insight endpoints have no artist filter: say so instead of showing the label's numbers as the artist's. */
export function WholeLabelNote({ artist }: { artist: string | null }) {
  if (!artist) return null
  return (
    <p className="cn-sub in-whole">
      Cifre pentru toată casa de discuri, nu doar pentru {artist}: aici nu se pot filtra pe artist.
    </p>
  )
}

// ---------- words ----------

const secOne = new Intl.NumberFormat('ro-RO', { maximumFractionDigits: 1 })

/** 8,5 s · 41 s · 2 min 5 s */
export function fmtSeconds(s: number): string {
  // A number and its unit never split across lines (NBSP).
  if (s < 10) return `${secOne.format(s)}\u00a0s`
  if (s < 120) return `${Math.round(s)}\u00a0s`
  let m = Math.floor(s / 60)
  let r = Math.round(s - m * 60)
  if (r === 60) {
    m += 1
    r = 0
  }
  return r ? `${m}\u00a0min ${r}\u00a0s` : `${m}\u00a0min`
}

/** "2026-12-12" -> "12 decembrie", read as a local date. */
export function fmtDay(date: string | null): string | null {
  if (!date) return null
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(date)
  if (!m) return null
  const d = new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3]))
  if (Number.isNaN(d.getTime())) return null
  return d.toLocaleDateString('ro-RO', { day: 'numeric', month: 'long' })
}

/** Lower case, no diacritics, single spaces: "Șerban  Probă" -> "serban proba". */
export function fold(s: string): string {
  return s
    .normalize('NFD')
    .replace(/[̀-ͯ]/g, '')
    .toLowerCase()
    .replace(/\s+/g, ' ')
    .trim()
}
