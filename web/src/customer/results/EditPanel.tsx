// "Editează montajul": the selected song's montage rendered again with the customer's choices (pace, zoom, colour,
// format, a title at the start), and the edits Claude recommends for it. Opens under the songs, like the song
// search, so the video above stays in view. Nothing here picks songs: the same song is cut and rendered again.

import { useEffect, useId, useRef, useState, type KeyboardEvent } from 'react'
import {
  FORMATS,
  LOOKS,
  MAX_TITLE,
  PACES,
  ZOOMS,
  readStyle,
  sameStyle,
  type EditAdvice,
  type EditStyle,
} from '../model'
import { ChipChoice, Notice } from '../ui'

function byClaude(writtenBy: string | null): boolean {
  return writtenBy === null || /claude|model|llm/i.test(writtenBy)
}

/** The line under the recommendations: what Claude used, or the answer's own note when it could not see frames. */
function adviceLine(a: EditAdvice): string {
  if (a.framesUsed === false) return a.note ?? 'Recomandări scrise de Claude din piesă'
  return byClaude(a.writtenBy)
    ? 'Recomandări scrise de Claude din cadrele clipului și din piesă'
    : 'Recomandări din cadrele clipului și din piesă'
}

export default function EditPanel({
  title,
  style,
  busy,
  advice,
  adviceOff,
  onAdvice,
  onApply,
  onClose,
  onDirty,
}: {
  /** Told whether the chips hold changes that were not applied (the screen holds "Alege" until then). */
  onDirty?: (dirty: boolean) => void
  /** The selected song's title. */
  title: string
  /** The style in force for this song's montage. */
  style: EditStyle
  /** A render or another request is under way: nothing is sent. */
  busy: boolean
  advice: EditAdvice | null
  /** The server has no recommendations route: the button is not offered. */
  adviceOff: boolean
  onAdvice: () => void
  onApply: (style: EditStyle) => void
  onClose: () => void
}) {
  const [draft, setDraft] = useState<EditStyle>(style)
  // When the style in force changes (an edit came back, or the first render was put back), the chips follow it.
  const [seen, setSeen] = useState<EditStyle>(style)
  if (!sameStyle(seen, style)) {
    setSeen(style)
    setDraft(style)
  }
  const titleId = useId()
  const helpId = useId()
  const same = sameStyle(draft, style)
  const dirtyRef = useRef(onDirty)
  useEffect(() => {
    dirtyRef.current = onDirty
  })
  useEffect(() => {
    dirtyRef.current?.(!same)
  }, [same])
  // Closing the panel leaves nothing pending.
  useEffect(() => () => dirtyRef.current?.(false), [])
  const loading = advice?.state === 'loading'

  const apply = (next: EditStyle) => {
    if (busy) return
    setDraft(next)
    onApply(next)
  }

  const closeOnEscape = (e: KeyboardEvent<HTMLElement>) => {
    if (e.key !== 'Escape') return
    e.stopPropagation()
    onClose()
  }

  return (
    <section className="panel rs-edit" aria-label={`Editează montajul cu ${title}`} onKeyDown={closeOnEscape}>
      <div className="rs-search-head">
        <p className="label">Montajul cu {title}</p>
        <button type="button" className="btn btn-quiet rs-search-close" onClick={onClose}>
          Închide
        </button>
      </div>

      {!adviceOff && (
        <div className="rs-advice">
          {!advice || advice.state === 'idle' ? (
            <button type="button" className="btn btn-secondary" aria-disabled={busy} onClick={() => !busy && onAdvice()}>
              Ce ar schimba Claude
            </button>
          ) : null}
          {loading && (
            <p className="rs-busy tone-busy" role="status">
              <span className="dot" aria-hidden="true" />
              Claude se uită la montaj
            </p>
          )}
          {advice?.state === 'error' && (
            <>
              <Notice tone="accent" title="Recomandările nu au venit">
                {advice.message && <p className="label">{advice.message}</p>}
              </Notice>
              <button type="button" className="btn btn-secondary" aria-disabled={busy} onClick={() => !busy && onAdvice()}>
                Ce ar schimba Claude
              </button>
            </>
          )}
          {advice?.state === 'done' && advice.edits.length > 0 && (
            <>
              <ul className="rs-advice-list">
                {advice.edits.map((e) => (
                  <li key={e.id} className="rs-advice-card">
                    <p className="rs-advice-label">{e.label}</p>
                    {e.reason && <p className="label">{e.reason}</p>}
                    <button
                      type="button"
                      className="btn btn-secondary rs-advice-apply"
                      aria-label={`Aplică: ${e.label}`}
                      aria-disabled={busy}
                      onClick={() => apply(readStyle(e.style, style))}
                    >
                      Aplică
                    </button>
                  </li>
                ))}
              </ul>
              <p className="label">{adviceLine(advice)}</p>
            </>
          )}
          {advice?.state === 'done' && advice.edits.length === 0 && advice.message && (
            <p className="label" role="status">
              {advice.message}
            </p>
          )}
          {advice?.state === 'done' && (
            <button type="button" className="btn btn-quiet rs-search-open" aria-disabled={busy} onClick={() => !busy && onAdvice()}>
              Alte recomandări
            </button>
          )}
        </div>
      )}

      <ChipChoice
        legend="Ritm"
        name="edit-pace"
        options={PACES}
        value={draft.pace}
        onChange={(v) => setDraft((d) => ({ ...d, pace: PACES.find((x) => x.value === v)?.value ?? d.pace }))}
      />
      <ChipChoice
        legend="Zoom"
        name="edit-zoom"
        options={ZOOMS}
        value={draft.zoom}
        onChange={(v) => setDraft((d) => ({ ...d, zoom: ZOOMS.find((x) => x.value === v)?.value ?? d.zoom }))}
      />
      <ChipChoice
        legend="Culoare"
        name="edit-look"
        options={LOOKS}
        value={draft.look}
        onChange={(v) => setDraft((d) => ({ ...d, look: LOOKS.find((x) => x.value === v)?.value ?? d.look }))}
      />
      <ChipChoice
        legend="Format"
        name="edit-format"
        options={FORMATS}
        value={draft.format}
        onChange={(v) => setDraft((d) => ({ ...d, format: FORMATS.find((x) => x.value === v)?.value ?? d.format }))}
      />
      <div className="field">
        <label className="label" htmlFor={titleId}>
          Titlu la început
        </label>
        <input
          id={titleId}
          className="input"
          type="text"
          maxLength={MAX_TITLE}
          autoComplete="off"
          enterKeyHint="done"
          aria-describedby={helpId}
          value={draft.title}
          onChange={(e) => setDraft((d) => ({ ...d, title: e.target.value }))}
        />
        <p className="label" id={helpId}>
          Cel mult {MAX_TITLE} de caractere. Gol înseamnă fără titlu.
        </p>
      </div>

      <button
        type="button"
        className="btn btn-primary"
        aria-disabled={busy || same}
        onClick={() => {
          if (!busy && !same) apply(draft)
        }}
      >
        Aplică editarea
      </button>
    </section>
  )
}
