// The pointer layer (design lead, 12 Dec): a soft light follows the mouse over the page, the glass under it catches
// that light where the pointer is, cards lean toward it and the main buttons are pulled a little toward it.
// Mouse and trackpad only (hover + fine pointer), nothing under prefers-reduced-motion. The looks are in
// interact.css; this file only writes CSS variables (--mx/--my, --rx/--ry, --tx/--ty) on the element under the
// pointer and moves one light. One write per animation frame.

const LIGHT = '.pane, .panel, .notice, .option, .song, .cn-tile, .cn-section, .chip, .seg, .btn, .cn-btn, .how-n'
const TILT = '.option, .song, .cn-tile, .licence'
const PULL = '.btn-primary, .appbar-link, .appbar-brand'

function clear(el: HTMLElement, ...props: string[]) {
  for (const p of props) el.style.removeProperty(p)
}

export function installPointer(): void {
  if (typeof window === 'undefined' || !window.matchMedia) return
  if (!window.matchMedia('(hover: hover) and (pointer: fine)').matches) return
  if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) return

  const glow = document.createElement('div')
  glow.className = 'cursor-light'
  glow.setAttribute('aria-hidden', 'true')
  document.body.appendChild(glow)

  let lit: HTMLElement[] = []
  let tilted: HTMLElement | null = null
  let pulled: HTMLElement | null = null
  let last: PointerEvent | null = null
  let frame = 0

  const paint = () => {
    frame = 0
    const e = last
    if (!e) return
    glow.style.transform = `translate3d(${e.clientX}px, ${e.clientY}px, 0)`
    glow.classList.add('is-on')
    const target = e.target instanceof Element ? e.target : null

    // the light on every glass surface under the pointer: a chip and the pane that holds it
    const now: HTMLElement[] = []
    let el = target?.closest<HTMLElement>(LIGHT) ?? null
    while (el && now.length < 3) {
      now.push(el)
      el = el.parentElement?.closest<HTMLElement>(LIGHT) ?? null
    }
    for (const old of lit) if (!now.includes(old)) clear(old, '--mx', '--my')
    for (const cur of now) {
      const r = cur.getBoundingClientRect()
      cur.style.setProperty('--mx', `${Math.round(e.clientX - r.left)}px`)
      cur.style.setProperty('--my', `${Math.round(e.clientY - r.top)}px`)
    }
    lit = now

    // the card under the pointer leans toward it (less for a wide card)
    const tilt = target?.closest<HTMLElement>(TILT) ?? null
    if (tilted && tilted !== tilt) clear(tilted, '--rx', '--ry')
    if (tilt) {
      const r = tilt.getBoundingClientRect()
      const x = (e.clientX - r.left) / r.width - 0.5
      const y = (e.clientY - r.top) / r.height - 0.5
      const max = r.width > 420 ? 3 : 6
      tilt.style.setProperty('--rx', `${(-y * max).toFixed(2)}deg`)
      tilt.style.setProperty('--ry', `${(x * max).toFixed(2)}deg`)
    }
    tilted = tilt

    // the main buttons are pulled a few pixels toward the pointer
    const pull = target?.closest<HTMLElement>(PULL) ?? null
    if (pulled && pulled !== pull) clear(pulled, '--tx', '--ty')
    if (pull) {
      const r = pull.getBoundingClientRect()
      const x = (e.clientX - r.left) / r.width - 0.5
      const y = (e.clientY - r.top) / r.height - 0.5
      pull.style.setProperty('--tx', `${(x * Math.min(12, r.width * 0.06)).toFixed(1)}px`)
      pull.style.setProperty('--ty', `${(y * 6).toFixed(1)}px`)
    }
    pulled = pull
  }

  window.addEventListener(
    'pointermove',
    (e) => {
      if (e.pointerType !== 'mouse') return
      last = e
      if (!frame) frame = requestAnimationFrame(paint)
    },
    { passive: true },
  )

  // the pointer left the window: the light goes out and everything settles
  document.documentElement.addEventListener('mouseleave', () => {
    glow.classList.remove('is-on')
    for (const old of lit) clear(old, '--mx', '--my')
    if (tilted) clear(tilted, '--rx', '--ry')
    if (pulled) clear(pulled, '--tx', '--ty')
    lit = []
    tilted = null
    pulled = null
  })
}
