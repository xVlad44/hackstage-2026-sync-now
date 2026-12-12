import type { CutSpec } from '../../api'
import { cutPlace, mss } from './read'
import './results.css'

/**
 * Where the cut sits in the whole song: a bar for the song with the passage that was cut lit on it, its section
 * and its times. Without the song's length it shows the section and the times only. Rendered inside the song
 * card (a button), so it is made of spans.
 */
export default function SongMap({ cut, duration }: { cut: CutSpec | null; duration: number | null | undefined }) {
  const place = cutPlace(cut, duration)
  if (!place) return null
  const { start, end, section, duration: total } = place
  const times = `${mss(start)} – ${mss(end)}`

  return (
    <span className="rs-map">
      {total !== null && (
        <span className="rs-map-track" aria-hidden="true">
          <span
            className="rs-map-cut"
            style={{ left: `${(start / total) * 100}%`, width: `${((end - start) / total) * 100}%` }}
          />
        </span>
      )}
      <span className="rs-map-legend">
        <span className="rs-map-where">
          <span className="visually-hidden">Fragmentul tăiat: </span>
          {section && <span className="rs-map-section">{section}</span>}
          <span className="rs-map-times">{times}</span>
        </span>
        {total !== null && <span className="rs-map-total">din {mss(total)}</span>}
      </span>
    </span>
  )
}
