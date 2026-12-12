import { useEffect, useRef, useState, type ReactNode } from 'react'
import { PlayIcon } from './ui'

/**
 * A 9:16 player with native controls hidden behind one play button. Sound is on after a tap; muted autoplay is
 * not relied on. `autoTry` asks it to try to start by itself once (allowed only after an earlier tap in the page).
 * A new `src` keeps the same video element and starts from the beginning, so switching what plays after a tap
 * still plays with sound.
 */
export default function VideoPlayer({
  src,
  title,
  autoTry,
  placeholder,
  ariaLabel,
  onTime,
}: {
  src: string | null
  title: string
  autoTry: number
  placeholder?: ReactNode
  /** Replaces the default label "Montaj cu <title>", e.g. for the customer's own clip. */
  ariaLabel?: string
  /** The playback time, once per frame while playing and after a seek, an end or a new source (then 0). */
  onTime?: (time: number, duration: number) => void
}) {
  const ref = useRef<HTMLVideoElement>(null)
  const [playing, setPlaying] = useState(false)
  const [failed, setFailed] = useState(false)
  const [progress, setProgress] = useState(0)
  // A montage that is not 9:16 (4:5, 1:1, a landscape clip) is shown whole inside the same box, with bars.
  const [letterbox, setLetterbox] = useState(false)
  const onTimeRef = useRef(onTime)

  useEffect(() => {
    onTimeRef.current = onTime
  }, [onTime])

  const tell = (v: HTMLVideoElement | null) => {
    if (!v) return
    onTimeRef.current?.(v.currentTime, Number.isFinite(v.duration) ? v.duration : 0)
  }

  useEffect(() => {
    setPlaying(false)
    setFailed(false)
    setProgress(0)
    setLetterbox(false)
    onTimeRef.current?.(0, 0)
  }, [src])

  useEffect(() => {
    const v = ref.current
    if (!v || !src || autoTry === 0) return
    v.muted = false
    v.play().catch(() => setPlaying(false))
  }, [src, autoTry])

  // While playing, read the time every frame: timeupdate alone comes only about four times a second.
  useEffect(() => {
    if (!playing) return
    let frame = 0
    const tick = () => {
      if (onTimeRef.current) tell(ref.current)
      frame = requestAnimationFrame(tick)
    }
    frame = requestAnimationFrame(tick)
    return () => cancelAnimationFrame(frame)
  }, [playing])

  const play = () => {
    const v = ref.current
    if (!v) return
    v.muted = false
    if (v.ended) v.currentTime = 0
    v.play().catch(() => setFailed(true))
  }

  const toggle = () => {
    const v = ref.current
    if (!v) return
    if (v.paused) play()
    else v.pause()
  }

  if (!src) {
    return (
      <div className="player is-empty" aria-live="polite">
        <div className="player-placeholder">{placeholder}</div>
      </div>
    )
  }

  return (
    <div className={letterbox ? 'player is-letterbox' : 'player'}>
      <video
        ref={ref}
        src={src}
        playsInline
        preload="auto"
        aria-label={ariaLabel ?? `Montaj cu ${title}`}
        onClick={toggle}
        onLoadedMetadata={(e) => {
          const v = e.currentTarget
          const ratio = v.videoWidth > 0 && v.videoHeight > 0 ? v.videoWidth / v.videoHeight : 9 / 16
          setLetterbox(Math.abs(ratio - 9 / 16) > 0.03)
        }}
        onPlay={() => setPlaying(true)}
        onPause={(e) => {
          setPlaying(false)
          tell(e.currentTarget)
        }}
        onEnded={(e) => {
          setPlaying(false)
          tell(e.currentTarget)
        }}
        onSeeked={(e) => tell(e.currentTarget)}
        onError={() => setFailed(true)}
        onTimeUpdate={(e) => {
          const v = e.currentTarget
          if (v.duration > 0) setProgress(v.currentTime / v.duration)
          if (v.paused) tell(v)
        }}
      />
      {failed && (
        <div className="player-placeholder">
          <p>Browserul nu poate reda acest fișier.</p>
          <a className="btn btn-secondary" href={src} target="_blank" rel="noopener">
            Deschide fișierul
          </a>
        </div>
      )}
      {/* One button that changes its words and place, so the keyboard stays on it between play and pause. */}
      {!failed && (
        <button type="button" className={playing ? 'player-pause' : 'player-play'} onClick={toggle}>
          {!playing && <PlayIcon />}
          {playing ? 'Pauză' : progress > 0 ? 'Continuă cu sunet' : 'Redă cu sunet'}
        </button>
      )}
      <div className="player-progress" aria-hidden="true">
        <span style={{ width: `${progress * 100}%` }} />
      </div>
    </div>
  )
}
