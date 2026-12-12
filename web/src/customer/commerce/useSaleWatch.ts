// Keeps one sale fresh while its outcome can still change: every 2 s while it waits for the artist's agreement,
// every 4 s while a draft is issued (the label can withdraw it, or mark a step of its clearance). Stops on unmount, on a final status and in mock
// mode; a failed check is retried on the next tick, a 404 stops it.

import { useEffect, useRef, useState } from 'react'
import { ApiError, isMock, type Sale } from '../../api'
import { clearanceSignature, fetchSale, isAbort } from './commerceApi'

const WAITING_MS = 2000
const ISSUED_MS = 4000
/** Failed checks in a row before the screen says it cannot reach the server. */
const TROUBLE_AFTER = 3

export interface SaleWatch {
  /** Several checks in a row failed; it keeps trying. */
  trouble: boolean
  /** The server no longer knows the sale; checking has stopped. */
  gone: boolean
  /** Check right away (the way out of `trouble`). */
  checkNow: () => void
}

export function useSaleWatch(sale: Sale, onChange: (next: Sale) => void): SaleWatch {
  const [failures, setFailures] = useState(0)
  const [gone, setGone] = useState(false)
  const [nudge, setNudge] = useState(0)
  const changed = useRef(onChange)
  useEffect(() => {
    changed.current = onChange
  })
  // The clearance steps last seen: a step the label marks is handed over without a change of status.
  const steps = useRef(clearanceSignature(sale))
  useEffect(() => {
    steps.current = clearanceSignature(sale)
  }, [sale])

  const every = sale.status === 'pending_approval' ? WAITING_MS : sale.status === 'draft_issued' ? ISSUED_MS : 0
  const active = every > 0 && !gone && !isMock()
  const saleId = sale.sale_id
  const status = sale.status

  useEffect(() => {
    if (!active) return
    let stopped = false
    let timer: ReturnType<typeof setTimeout> | undefined
    const ac = new AbortController()
    const tick = async () => {
      // A hidden tab does not ask; it asks again as soon as it is shown.
      if (typeof document !== 'undefined' && document.visibilityState === 'hidden') {
        timer = setTimeout(tick, every)
        return
      }
      try {
        const next = await fetchSale(saleId, ac.signal)
        if (stopped) return
        setFailures(0)
        if (next.status !== status) {
          // The new status restarts this effect (or ends it on a final status).
          changed.current(next)
          return
        }
        const nextSteps = clearanceSignature(next)
        if (nextSteps !== steps.current) {
          steps.current = nextSteps
          changed.current(next)
        }
      } catch (e) {
        if (stopped || isAbort(e)) return
        if (e instanceof ApiError && e.status === 404) {
          setGone(true)
          return
        }
        setFailures((n) => n + 1)
      }
      if (!stopped) timer = setTimeout(tick, every)
    }
    timer = setTimeout(tick, nudge > 0 ? 0 : every)
    return () => {
      stopped = true
      ac.abort()
      if (timer) clearTimeout(timer)
    }
  }, [active, every, saleId, status, nudge])

  return {
    trouble: active && failures >= TROUBLE_AFTER,
    gone,
    checkNow: () => setNudge((n) => n + 1),
  }
}
