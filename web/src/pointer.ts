// The pointer layer (design lead, 12 Dec): a soft light follows the mouse over the background (never over a
// component: it fades out on a card, a button, a field or a table), the glass under the pointer catches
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

const INTERACTIVE = 'a[href], button, input, textarea, select, label, summary, video, [role="button"], [role="radio"]'
const CLEAR = new Set(['rgba(0, 0, 0, 0)', 'transparent'])

/** True when the pointer is on a component: something you can use, or a surface with its own fill, glass or
 *  frame. Walks up from the element under the pointer (through shadow roots) and stops at the page. Text that
 *  sits on the background, and a heading painted with background-clip: text, count as background. */
function onComponent(start: Element | null): boolean {
  let n: Element | null = start
  while (n && n !== document.body && n !== document.documentElement) {
    if (n.matches(INTERACTIVE)) return true
    const cs = getComputedStyle(n)
    const clipText = cs.backgroundClip === 'text' || cs.getPropertyValue('-webkit-background-clip') === 'text'
    if (!clipText && (!CLEAR.has(cs.backgroundColor) || cs.backgroundImage !== 'none')) return true
    if (cs.backdropFilter && cs.backdropFilter !== 'none') return true
    if (parseFloat(cs.borderTopWidth) > 0 && parseFloat(cs.borderLeftWidth) > 0 && cs.borderTopStyle !== 'none') return true
    n = n.parentElement ?? ((n.getRootNode() as ShadowRoot).host ?? null)
  }
  return false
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
  let under: Element | null = null // the element really under the pointer, inside a shadow root too
  let lastTarget: Element | null = null
  let onBackground = true
  let frame = 0

  const paint = () => {
    frame = 0
    const e = last
    if (!e) return
    glow.style.transform = `translate3d(${e.clientX}px, ${e.clientY}px, 0)`
    const target = e.target instanceof Element ? e.target : null
    if (under !== lastTarget) {
      lastTarget = under
      onBackground = !onComponent(under)
    }
    glow.classList.toggle('is-on', onBackground)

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
      // composedPath is only filled while the event is being dispatched: read it here, not in paint
      const first = e.composedPath()[0]
      under = first instanceof Element ? first : e.target instanceof Element ? e.target : null
      if (!frame) frame = requestAnimationFrame(paint)
    },
    { passive: true },
  )

  // a scroll moves the page under a still pointer: look again at what is under it
  window.addEventListener(
    'scroll',
    () => {
      if (!last) return
      let hit = document.elementFromPoint(last.clientX, last.clientY)
      while (hit?.shadowRoot) {
        const inner = hit.shadowRoot.elementFromPoint(last.clientX, last.clientY)
        if (!inner || inner === hit) break
        hit = inner
      }
      under = hit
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
