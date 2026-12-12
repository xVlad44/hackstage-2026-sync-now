import { useEffect, useRef, useState, type ReactNode } from 'react'
import { PlayIcon } from './ui'

/**
 * A 9:16 player with native controls hidden behind one play button. Sound is on after a tap; muted autoplay is
 * not relied on. `autoTry` asks it to try to start by itself once (allowed only after an earlier tap in the page).
 */
export default function VideoPlayer({
  src,
  title,
  autoTry,
  placeholder,
}: {
  src: string | null
  title: string
  autoTry: number
  placeholder?: ReactNode
}) {
  const ref = useRef<HTMLVideoElement>(null)
  const [playing, setPlaying] = useState(false)
  const [failed, setFailed] = useState(false)
  const [progress, setProgress] = useState(0)

  useEffect(() => {
    setPlaying(false)
    setFailed(false)
    setProgress(0)
  }, [src])

  useEffect(() => {
    const v = ref.current
    if (!v || !src || autoTry === 0) return
    v.muted = false
    v.play().catch(() => setPlaying(false))
  }, [src, autoTry])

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
    <div className="player">
      <video
        ref={ref}
        src={src}
        playsInline
        preload="auto"
        aria-label={`Videoclip cu ${title}`}
        onClick={toggle}
        onPlay={() => setPlaying(true)}
        onPause={() => setPlaying(false)}
        onEnded={() => setPlaying(false)}
        onError={() => setFailed(true)}
        onTimeUpdate={(e) => {
          const v = e.currentTarget
          if (v.duration > 0) setProgress(v.currentTime / v.duration)
        }}
      />
      {failed && (
        <div className="player-placeholder">
          <p>Videoclipul nu se poate reda în acest browser.</p>
          <a className="btn btn-secondary" href={src} target="_blank" rel="noopener">
            Deschide fișierul video
          </a>
        </div>
      )}
      {!playing && !failed && (
        <button type="button" className="player-play" onClick={play}>
          <PlayIcon />
          {progress > 0 ? 'Continuă cu sunet' : 'Redă cu sunet'}
        </button>
      )}
      {playing && (
        <button type="button" className="player-pause" onClick={toggle} aria-label="Pauză">
          Pauză
        </button>
      )}
      <div className="player-progress" aria-hidden="true">
        <span style={{ width: `${progress * 100}%` }} />
      </div>
    </div>
  )
}
