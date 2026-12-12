// "Caută o piesă anume": a panel under the songs (the video above stays in view) with one field and the matching
// songs of the catalogue the flow already loaded. Only songs whose rights are verified are listed. Each row says the
// artist's rule for the category in force, as the song cards do.

import { useEffect, useId, useMemo, useRef, useState, type KeyboardEvent } from 'react'
import type { CatalogueSong } from '../../api'
import { fold, ruleFor } from '../model'
import { countRo, ruleWords } from './read'
import './results.css'

const SHOWN = 8

function textOf(v: unknown): string | null {
  return typeof v === 'string' && v.trim() ? v.trim() : null
}

export default function SongSearch({
  catalogue,
  category,
  onChoose,
  onClose,
}: {
  catalogue: CatalogueSong[]
  /** The category in force, for the rule line. */
  category: string | null
  onChoose: (songId: string) => void
  onClose: () => void
}) {
  const [query, setQuery] = useState('')
  const fieldRef = useRef<HTMLInputElement>(null)
  const fieldId = useId()
  const rowId = useId()

  useEffect(() => {
    fieldRef.current?.focus()
  }, [])

  const listable = useMemo(
    () =>
      catalogue
        .filter((s) => s && typeof s === 'object' && s.rights === 'clear' && (s as { offered?: unknown }).offered !== false)
        .map((s) => {
          const title = textOf(s.title) ?? s.song_id
          const artist = textOf(s.artist)
          return { song: s, title, artist, key: fold(`${title} ${artist ?? ''}`) }
        }),
    [catalogue],
  )

  const words = fold(query).split(/\s+/).filter(Boolean)
  const matches = words.length ? listable.filter((r) => words.every((w) => r.key.includes(w))).slice(0, SHOWN) : []

  const closeOnEscape = (e: KeyboardEvent<HTMLElement>) => {
    if (e.key !== 'Escape') return
    e.stopPropagation()
    onClose()
  }

  const n = listable.length
  const before = n === 0 ? 'Catalogul nu s-a încărcat încă.' : n === 1 ? 'Scrie ca să cauți piesa din catalog' : `Scrie ca să cauți în cele ${countRo(n, 'piesă', 'piese')}`

  return (
    <section className="panel rs-search" aria-label="Caută o piesă anume" onKeyDown={closeOnEscape}>
      <div className="rs-search-head">
        <label className="label" htmlFor={fieldId}>
          Titlu sau artist
        </label>
        <button type="button" className="btn btn-quiet rs-search-close" onClick={onClose}>
          Închide
        </button>
      </div>
      <input
        id={fieldId}
        ref={fieldRef}
        className="input"
        type="search"
        autoComplete="off"
        enterKeyHint="search"
        maxLength={80}
        value={query}
        onChange={(e) => setQuery(e.target.value)}
      />
      <p className="label" role="status">
        {!words.length
          ? before
          : matches.length
            ? `${matches.length === 1 ? 'O piesă găsită' : `${matches.length} piese găsite`}${matches.length === SHOWN ? ', primele opt' : ''}`
            : 'Nicio piesă din catalog nu se potrivește'}
      </p>
      {matches.length > 0 && (
        <ul className="rs-search-list">
          {matches.map((r, i) => {
            const rule = ruleWords(ruleFor(r.song, category))
            const descId = `${rowId}-${i}`
            return (
              <li key={r.song.song_id}>
                <button
                  type="button"
                  className="option rs-search-row"
                  aria-label={r.artist ? `${r.title}, ${r.artist}` : r.title}
                  aria-describedby={rule ? descId : undefined}
                  onClick={() => onChoose(r.song.song_id)}
                >
                  <span className="rs-search-text">
                    <span className="rs-search-title">{r.title}</span>
                    {r.artist && <span className="label">{r.artist}</span>}
                    {rule && (
                      <span className="rs-rule" id={descId}>
                        {rule}
                      </span>
                    )}
                  </span>
                </button>
              </li>
            )
          })}
        </ul>
      )}
    </section>
  )
}
