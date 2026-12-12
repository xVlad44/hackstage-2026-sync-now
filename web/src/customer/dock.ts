// The docked bottom bar of the phone screens (.actions, sticky): its real height goes to --sn-dock on <html>, which
// flow.css turns into scroll-padding-bottom below 1024 wide, so a focused control is never left under the bar. When
// the bar grows (the price receipt opens, the hand-off line appears) and covers the control the customer is on, that
// control is scrolled clear of it.

import { useEffect } from 'react'

const VAR = '--sn-dock'

/** Re-measures whenever `key` changes (a new screen or a new view mounts a new bar). */
export function useDock(key: string): void {
  useEffect(() => {
    const root = document.documentElement
    const bar = document.querySelector<HTMLElement>('.flow main .actions')
    if (!bar) {
      root.style.removeProperty(VAR)
      return
    }
    let last = 0
    const measure = () => {
      const docked = getComputedStyle(bar).position === 'sticky'
      const h = docked ? Math.ceil(bar.getBoundingClientRect().height) : 0
      root.style.setProperty(VAR, `${h}px`)
      if (docked && h > last + 1) {
        const el = document.activeElement
        if (el instanceof HTMLElement && el !== document.body && !bar.contains(el)) {
          const r = el.getBoundingClientRect()
          if (r.bottom > window.innerHeight - h) el.scrollIntoView({ block: 'nearest' })
        }
      }
      last = h
    }
    measure()
    if (typeof ResizeObserver === 'undefined') return
    const ro = new ResizeObserver(measure)
    ro.observe(bar)
    return () => ro.disconnect()
  }, [key])

  useEffect(
    () => () => {
      document.documentElement.style.removeProperty(VAR)
    },
    [],
  )
}
