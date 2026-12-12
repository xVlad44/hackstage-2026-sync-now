import { useEffect, useMemo, useState } from 'react'
import type { CutSpec, RenderResult } from '../../api'
import type { Playhead } from './playhead'
import { cutMarks, marksCaption } from './read'
import './results.css'

/**
 * A row of dots under the video, one per cut point of the rendered edit, placed along the clip's length. The
 * cut the playback last passed is the current one: it pulses once as the edit cuts there and stays filled.
 * Dots already passed are filled, the ones still to come are rings, so the state never rests on colour alone.
 */
export default function BeatDots({
  job,
  cut,
  playhead,
  parts = null,
}: {
  job: RenderResult | null
  cut: CutSpec | null
  playhead: Playhead
  /** Several clips joined into one: how many. */
  parts?: number | null
}) {
  const marks = useMemo(() => cutMarks(job, cut), [job, cut])
  const [now, setNow] = useState(-1)
  const [videoLength, setVideoLength] = useState(0)

  useEffect(
    () =>
      playhead.subscribe((time, duration) => {
        if (duration > 0) setVideoLength((prev) => (Math.abs(prev - duration) > 0.05 ? duration : prev))
        let i = -1
        for (let k = 0; k < marks.times.length; k++) {
          const t = marks.times[k]
          if (t !== undefined && t <= time + 0.02) i = k
          else break
        }
        setNow(i)
      }),
    [playhead, marks],
  )

  const length = marks.length > 0 ? marks.length : videoLength
  const times = length > 0 ? marks.times.filter((t) => t < length) : []
  if (!times.length) return null

  return (
    <div className="rs-beats">
      <div className="rs-beats-track" aria-hidden="true">
        {times.map((t, i) => (
          <span
            key={`${i}-${t}`}
            className={i === now ? 'rs-dot is-now' : i < now ? 'rs-dot is-past' : 'rs-dot'}
            style={{ left: `${Math.min(100, Math.max(0, (t / length) * 100))}%` }}
          />
        ))}
      </div>
      <p className="label rs-beats-caption">{marksCaption(marks, typeof job?.mode === 'string' ? job.mode : null, parts)}</p>
    </div>
  )
}
