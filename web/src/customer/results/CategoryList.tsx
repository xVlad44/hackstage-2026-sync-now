// The list of every category behind "Schimbă" (and "Altă categorie" in the question): under quiet group headings in
// the engine's order, with the ungrouped ones ("Altele") last under no heading, and a search field when the list is
// long. A listbox with one labelled group per heading: the arrow keys move, Enter or Space chooses.

import { useEffect, useId, useLayoutEffect, useMemo, useRef, useState, type KeyboardEvent } from 'react'
import type { CategoryGroup, Choice } from '../../api'
import { fold } from '../model'
import { CheckIcon } from '../ui'

/** From this many categories on, the list gets "Caută o categorie". */
const SEARCH_FROM = 16

interface Section {
  id: string | null
  label: string | null
  options: Choice[]
}

/** The groups in the engine's order, each with its categories; what no group lists comes last, "other" at the end. */
function sectionsOf(options: Choice[], groups: CategoryGroup[] | null | undefined): Section[] {
  if (!groups || !groups.length) return [{ id: null, label: null, options }]
  const placed = new Set<string>()
  const out: Section[] = []
  for (const g of groups) {
    const opts: Choice[] = []
    for (const id of g.categories) {
      const o = options.find((c) => c.value === id)
      if (o && !placed.has(o.value)) {
        placed.add(o.value)
        opts.push(o)
      }
    }
    if (opts.length) out.push({ id: g.id, label: g.label, options: opts })
  }
  const rest = options
    .filter((o) => !placed.has(o.value))
    .sort((a, b) => Number(a.value === 'other') - Number(b.value === 'other'))
  if (rest.length) out.push({ id: null, label: null, options: rest })
  return out
}

/** "bauturi rac" finds "Băuturi răcoritoare": every word, without case or diacritics. */
function matches(label: string, words: string[]): boolean {
  const f = fold(label)
  return words.every((w) => f.includes(w))
}

export default function CategoryList({
  legend,
  options,
  groups,
  value,
  onChange,
  open,
}: {
  legend: string
  options: Choice[]
  groups?: CategoryGroup[] | null
  /** The category in force: marked, and kept in the list while searching. */
  value: string | null
  onChange: (id: string) => void
  /** The list is on screen: the chosen one is brought into view; closing it clears the search. */
  open: boolean
}) {
  const [query, setQuery] = useState('')
  const [active, setActive] = useState<string | null>(null)
  const legendId = useId()
  const searchId = useId()
  const listId = useId()
  const baseId = useId()
  const searchRef = useRef<HTMLInputElement>(null)
  const scrollRef = useRef<HTMLDivElement>(null)
  const optRefs = useRef(new Map<string, HTMLButtonElement>())

  const all = useMemo(() => sectionsOf(options, groups), [options, groups])
  const searchable = options.length >= SEARCH_FROM
  const words = fold(query).split(/\s+/).filter(Boolean)
  const searching = searchable && words.length > 0
  const shown: Section[] = searching
    ? all
        .map((s) => ({ ...s, options: s.options.filter((o) => o.value === value || matches(o.label, words)) }))
        .filter((s) => s.options.length > 0)
    : all
  const hits = searching ? all.reduce((n, s) => n + s.options.filter((o) => matches(o.label, words)).length, 0) : options.length
  const flat = shown.flatMap((s) => s.options)
  // One option is the list's tab stop: the one last moved to, else the chosen one, else the first.
  const current =
    active !== null && flat.some((o) => o.value === active)
      ? active
      : value !== null && flat.some((o) => o.value === value)
        ? value
        : (flat[0]?.value ?? null)

  useEffect(() => {
    if (!open) {
      setQuery('')
      setActive(null)
    }
  }, [open])

  // On opening, the chosen category is scrolled into view inside the list (not the page).
  useLayoutEffect(() => {
    if (!open || value === null) return
    const box = scrollRef.current
    const el = optRefs.current.get(value)
    if (!box || !el) return
    box.scrollTop = Math.max(0, el.offsetTop - box.clientHeight / 2 + el.offsetHeight / 2)
  }, [open, value])

  const focusOption = (id: string | null | undefined) => {
    if (!id) return
    setActive(id)
    optRefs.current.get(id)?.focus()
  }

  const onListKey = (e: KeyboardEvent<HTMLDivElement>) => {
    const i = flat.findIndex((o) => o.value === current)
    let next: number
    switch (e.key) {
      case 'ArrowDown':
      case 'ArrowRight':
        next = Math.min(flat.length - 1, i + 1)
        break
      case 'ArrowUp':
      case 'ArrowLeft':
        if (i <= 0 && searchable) {
          e.preventDefault()
          searchRef.current?.focus()
          return
        }
        next = Math.max(0, i - 1)
        break
      case 'Home':
        next = 0
        break
      case 'End':
        next = flat.length - 1
        break
      default:
        return
    }
    e.preventDefault()
    focusOption(flat[next]?.value)
  }

  const onSearchKey = (e: KeyboardEvent<HTMLInputElement>) => {
    if (e.key === 'ArrowDown' || e.key === 'Enter') {
      e.preventDefault()
      focusOption(current)
      return
    }
    // Escape clears the search first; with nothing typed it closes the list (the panel hears it).
    if (e.key === 'Escape' && query) {
      e.preventDefault()
      e.stopPropagation()
      setQuery('')
    }
  }

  const option = (o: Choice) => {
    const on = o.value === value
    return (
      <button
        key={o.value}
        ref={(el) => {
          if (el) optRefs.current.set(o.value, el)
          else optRefs.current.delete(o.value)
        }}
        type="button"
        role="option"
        aria-selected={on}
        tabIndex={o.value === current ? 0 : -1}
        className={on ? 'chip is-on' : 'chip'}
        onFocus={() => setActive(o.value)}
        onClick={() => onChange(o.value)}
      >
        {on && <CheckIcon />}
        {o.label}
      </button>
    )
  }

  return (
    <div className="rs-catpick">
      <span className="label" id={legendId}>
        {legend}
      </span>
      {searchable && (
        <div className="field rs-catpick-search">
          <label className="visually-hidden" htmlFor={searchId}>
            Caută o categorie
          </label>
          <input
            ref={searchRef}
            id={searchId}
            className="input"
            type="search"
            autoComplete="off"
            enterKeyHint="search"
            placeholder="Caută o categorie"
            aria-controls={flat.length > 0 ? listId : undefined}
            value={query}
            onChange={(e) => {
              setQuery(e.target.value)
              setActive(null)
            }}
            onKeyDown={onSearchKey}
          />
        </div>
      )}
      {searching && hits === 0 && (
        <p className="label" role="status">
          Nicio categorie nu se potrivește
        </p>
      )}
      {flat.length > 0 && (
        <div
          id={listId}
          ref={scrollRef}
          className="rs-catpick-scroll"
          role="listbox"
          aria-labelledby={legendId}
          onKeyDown={onListKey}
        >
          {shown.map((s, i) =>
            s.label ? (
              <div key={s.id ?? `g${i}`} className="rs-catpick-group" role="group" aria-labelledby={`${baseId}-${i}`}>
                <span className="rs-catpick-head" id={`${baseId}-${i}`}>
                  {s.label}
                </span>
                <div className="chips" role="presentation">
                  {s.options.map(option)}
                </div>
              </div>
            ) : (
              <div key={`rest-${i}`} className="chips rs-catpick-rest" role="presentation">
                {s.options.map(option)}
              </div>
            ),
          )}
        </div>
      )}
    </div>
  )
}
