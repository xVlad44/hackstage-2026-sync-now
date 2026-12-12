import { useEffect, useId, useRef, useState, type KeyboardEvent, type RefObject } from 'react'
import type { CategoryGroup } from '../../api'
import { ChipChoice } from '../ui'
import CategoryList from './CategoryList'
import type { CategoryView } from './read'
import './results.css'

const KEY: Record<NonNullable<CategoryView['who']>, string> = {
  detected: 'Categorie detectată:',
  customer: 'Categorie aleasă de tine:',
  sent: 'Categorie aleasă de tine:',
}

// The example price does not depend on the category (docs/api-notes/match-category.md); the artist's rules for
// the draft do. The saved run is named once, on the results screen, not here.
const RULES = 'Draftul ține cont de categorie: unii artiști refuză anumite categorii.'

function askText(view: CategoryView): string {
  if (view.askBasis === 'words') return `Nu suntem siguri din cuvintele tale. ${RULES}`
  if (view.askBasis === 'clip') return `Nu suntem siguri din clip. ${RULES}`
  return `Spune-ne ce promovezi. ${RULES}`
}

/** The engine's short reason: "o ceașcă" -> "Indiciu: o ceașcă"; "în brief: „bere”" stays as it is. */
function whyText(why: string): string {
  if (why.includes(':')) return why.charAt(0).toUpperCase() + why.slice(1)
  return `Indiciu: ${why}`
}

/**
 * The industry in force, near the top of the results. It names the industry and why, with "Schimbă" to correct
 * it; when the engine is not sure and the customer has not chosen yet, it asks "Ce promovezi?" instead.
 * A correction goes to the licence (the artist's rules per industry); the songs stay as they are.
 */
export default function CategoryBlock({
  view,
  onPick,
  askRef,
  onRestart,
  groups = null,
}: {
  view: CategoryView
  /** The categories' groups from GET /api/options; null on an older server (one flat list). */
  groups?: CategoryGroup[] | null
  onPick: (id: string) => void
  askRef: RefObject<HTMLHeadingElement | null>
  /** The way out when no list of industries reached the screen. */
  onRestart?: () => void
}) {
  const [open, setOpen] = useState(false)
  const [said, setSaid] = useState('')
  // the button that opens the list: "Schimbă" on the line, "Altă categorie" in the question
  const toggleRef = useRef<HTMLButtonElement>(null)
  const refocus = useRef(false)
  const listId = useId()
  const askId = useId()

  // after a pick or Escape the list closes (or the question turns into the line): keep the keyboard on the toggle
  useEffect(() => {
    if (!refocus.current) return
    refocus.current = false
    toggleRef.current?.focus()
  })

  const pick = (id: string) => {
    setOpen(false)
    refocus.current = true
    if (id !== view.inForce || view.needsChoice || view.who !== 'customer') {
      const label = view.all.find((c) => c.value === id)?.label ?? view.suggestions.find((c) => c.value === id)?.label ?? id
      setSaid(`Categoria: ${label}, aleasă de tine.`)
      onPick(id)
    }
  }

  const closeOnEscape = (e: KeyboardEvent<HTMLDivElement>) => {
    if (e.key !== 'Escape') return
    e.stopPropagation()
    setOpen(false)
    refocus.current = true
  }

  const live = (
    <p className="visually-hidden" aria-live="polite">
      {said}
    </p>
  )

  if (view.needsChoice) {
    const others = view.all.filter((c) => !view.suggestions.some((s) => s.value === c.value))
    const showAll = view.suggestions.length === 0 || open
    return (
      <>
        <section className="panel rs-ask" aria-labelledby={askId}>
          <h2 id={askId} ref={askRef} tabIndex={-1} className="rs-ask-title">
            Ce promovezi?
          </h2>
          <p className="label">{askText(view)}</p>
          {view.suggestions.length > 0 && (
            <ChipChoice legend="Cele mai probabile" options={view.suggestions} value={null} onChange={pick} name="rs-cat-suggested" />
          )}
          {view.suggestions.length > 0 && others.length > 0 && (
            <button
              ref={toggleRef}
              type="button"
              className="btn btn-quiet rs-more"
              aria-expanded={open}
              aria-controls={listId}
              onClick={() => setOpen((o) => !o)}
            >
              Altă categorie
            </button>
          )}
          {others.length > 0 && (
            <div id={listId} className="rs-cat-list" hidden={!showAll} onKeyDown={closeOnEscape}>
              <CategoryList legend="Toate categoriile" options={others} groups={groups} value={null} onChange={pick} open={showAll} />
            </div>
          )}
          {view.suggestions.length === 0 && others.length === 0 && (
            <>
              <p className="label">Lista de categorii nu s-a încărcat.</p>
              {onRestart && (
                <button type="button" className="btn btn-secondary" onClick={onRestart}>
                  Începe din nou
                </button>
              )}
            </>
          )}
        </section>
        {live}
      </>
    )
  }

  const notes: string[] = []
  if (view.who === 'customer') notes.push('Piesele rămân aceleași. Draftul folosește această categorie.')
  if (view.why) notes.push(whyText(view.why))
  if (view.conflictFrom) notes.push(`Ai ales ${view.conflictFrom}, dar clipul arată altceva.`)

  return (
    <>
      <div className="rs-cat">
        <div className="rs-cat-row">
          <p className="rs-cat-text">
            <span className="rs-cat-key">{view.who ? KEY[view.who] : 'Categorie:'}</span>{' '}
            <span className="rs-cat-value">{view.label}</span>
          </p>
          {view.all.length > 0 && (
            <button
              ref={toggleRef}
              type="button"
              className="btn btn-secondary rs-cat-change"
              aria-label="Schimbă categoria"
              aria-expanded={open}
              aria-controls={listId}
              onClick={() => setOpen((o) => !o)}
            >
              Schimbă
            </button>
          )}
        </div>
        {notes.map((n) => (
          <p key={n} className="label rs-cat-note">
            {n}
          </p>
        ))}
        {view.all.length > 0 && (
          <div id={listId} className="panel rs-cat-list rs-cat-panel" hidden={!open} onKeyDown={closeOnEscape}>
            <CategoryList legend="Alege categoria" options={view.all} groups={groups} value={view.inForce} onChange={pick} open={open} />
          </div>
        )}
      </div>
      {live}
    </>
  )
}
