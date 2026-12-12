import { useCallback, useEffect, useLayoutEffect, useRef, useState, type ReactNode } from 'react'
import { PlayIcon } from './ui'

/**
 * A 9:16 player with native controls hidden behind one button. Sound is on after a tap; muted autoplay is not
 * relied on. A new `src` keeps the same video element and starts from the beginning.
 *
 * On a slow link (any address that is not local) it plays the light file when there is one, and the full file
 * when the light one is missing or fails. It starts by itself only when asked (`autoTry` grows, or the previous
 * source was playing and was not paused by the person) and only once the element says it can play through, so
 * sound never comes before the picture. While the file loads or stalls, the button says so and stays a real
 * control: a tap asks it to play as soon as it can, a second tap cancels. A pause always pauses.
 */

/** A page served from this laptop or the local network: the full file arrives quickly. */
function onLocalAddress(): boolean {
  try {
    const h = window.location.hostname.toLowerCase()
    if (h === 'localhost' || h === '::1' || h === '[::1]' || h.endsWith('.local')) return true
    if (/^127\./.test(h) || /^10\./.test(h) || /^192\.168\./.test(h)) return true
    return /^172\.(1[6-9]|2\d|3[01])\./.test(h)
  } catch {
    return true
  }
}

function prefersReducedMotion(): boolean {
  try {
    return window.matchMedia('(prefers-reduced-motion: reduce)').matches
  } catch {
    return false
  }
}

/** An automatic start asked for longer ago than this is dropped: sound never comes long after the request. */
const AUTO_WITHIN_MS = 30_000

export default function VideoPlayer({
  src,
  liteSrc = null,
  title,
  autoTry,
  placeholder,
  ariaLabel,
  onTime,
}: {
  /** The full file. */
  src: string | null
  /** The light file for slow links (`video_lite_url`, `clip_lite_url`); null when there is none. */
  liteSrc?: string | null
  title: string
  /** Grows each time the screen asks for an automatic start (a tap on a song, the first montage of a set). */
  autoTry: number
  placeholder?: ReactNode
  /** Replaces the default label "Montaj cu <title>", e.g. for the customer's own clip. */
  ariaLabel?: string
  /** The playback time, once per frame while playing and after a seek, an end or a new source (then 0). */
  onTime?: (time: number, duration: number) => void
}) {
  const videoRef = useRef<HTMLVideoElement | null>(null)
  // The light files that failed here: the full file is used for them.
  const [brokenLite, setBrokenLite] = useState<string[]>([])
  const useLite = Boolean(src && liteSrc && liteSrc !== src && !onLocalAddress() && !brokenLite.includes(liteSrc))
  const actual = src ? (useLite ? (liteSrc as string) : src) : null

  // The element's own state, from its events.
  const [paused, setPaused] = useState(true)
  const [playingNow, setPlayingNow] = useState(false)
  const [canPlay, setCanPlay] = useState(false)
  const [started, setStarted] = useState(false)
  const [buffered, setBuffered] = useState<number | null>(null)
  const [failed, setFailed] = useState(false)
  const [progress, setProgress] = useState(0)
  // A montage that is not 9:16 (4:5, 1:1, a landscape clip) is shown whole inside the same box, with bars.
  const [letterbox, setLetterbox] = useState(false)

  const pausedRef = useRef(true)
  const userPaused = useRef(false)
  /** When an automatic start was asked for (ms), or null. */
  const wantAuto = useRef<number | null>(null)
  const lastAutoTry = useRef(0)
  const lastTime = useRef(0)
  const onTimeRef = useRef(onTime)

  useEffect(() => {
    onTimeRef.current = onTime
  }, [onTime])

  const tell = (v: HTMLVideoElement | null) => {
    if (!v) return
    onTimeRef.current?.(v.currentTime, Number.isFinite(v.duration) ? v.duration : 0)
  }

  // Leaving the screen (or the placeholder taking the video's place) stops the sound of this element.
  const setVideo = useCallback((el: HTMLVideoElement | null) => {
    if (!el && videoRef.current) {
      try {
        videoRef.current.pause()
      } catch {
        // already gone
      }
    }
    videoRef.current = el
  }, [])

  const readBuffered = (v: HTMLVideoElement) => {
    const d = v.duration
    if (!Number.isFinite(d) || d <= 0 || v.buffered.length === 0) return
    let end = v.buffered.end(v.buffered.length - 1)
    for (let i = 0; i < v.buffered.length; i++) {
      if (v.buffered.start(i) <= v.currentTime && v.currentTime <= v.buffered.end(i)) end = v.buffered.end(i)
    }
    setBuffered(Math.max(0, Math.min(1, end / d)))
  }

  /** A real media failure: the light file gives way to the full one; the full file shows the failure text. */
  const mediaFailed = () => {
    if (useLite && liteSrc) {
      setBrokenLite((list) => (list.includes(liteSrc) ? list : [...list, liteSrc]))
      return
    }
    setFailed(true)
  }

  const start = (v: HTMLVideoElement) => {
    v.muted = false
    if (v.ended) v.currentTime = 0
    const p = v.play()
    if (p && typeof p.catch === 'function') {
      p.catch((e: unknown) => {
        const name = e instanceof DOMException || e instanceof Error ? e.name : ''
        // An interrupted play (a pause, a new source) or a start the browser does not allow is not a failure.
        if (name === 'NotSupportedError') mediaFailed()
      })
    }
  }

  const tryAuto = () => {
    const v = videoRef.current
    const asked = wantAuto.current
    if (!v || asked === null || userPaused.current) return
    // With reduced motion asked for, nothing starts by itself: the person taps.
    if (prefersReducedMotion()) {
      wantAuto.current = null
      return
    }
    if (Date.now() - asked > AUTO_WITHIN_MS) {
      wantAuto.current = null
      return
    }
    if (v.readyState < 4 || !v.paused) return
    wantAuto.current = null
    start(v)
  }

  // A new source: whatever played stops; it starts again by itself only if the previous one was playing (and was
  // not paused by the person) or a start is asked for, and only once it can play through.
  useLayoutEffect(() => {
    const wasPlaying = !pausedRef.current
    if (wasPlaying && !userPaused.current) wantAuto.current = Date.now()
    pausedRef.current = true
    setPaused(true)
    setPlayingNow(false)
    setCanPlay(false)
    setStarted(false)
    setBuffered(null)
    setFailed(false)
    setProgress(0)
    setLetterbox(false)
    lastTime.current = 0
    onTimeRef.current?.(0, 0)
  }, [actual])

  // The screen asks for an automatic start (a tap on a song, the first montage of a set).
  useEffect(() => {
    if (autoTry <= 0 || autoTry === lastAutoTry.current) return
    lastAutoTry.current = autoTry
    userPaused.current = false
    wantAuto.current = Date.now()
    tryAuto()
  }, [autoTry]) // tryAuto reads refs only

  // While playing, read the time every frame: timeupdate alone comes only about four times a second.
  useEffect(() => {
    if (paused) return
    let frame = 0
    const tick = () => {
      if (onTimeRef.current) tell(videoRef.current)
      frame = requestAnimationFrame(tick)
    }
    frame = requestAnimationFrame(tick)
    return () => cancelAnimationFrame(frame)
  }, [paused])

  const toggle = () => {
    const v = videoRef.current
    if (!v || failed) return
    if (!v.paused) {
      // Playing, or asked to play while loading: a pause, or the request cancelled.
      userPaused.current = true
      wantAuto.current = null
      v.pause()
      return
    }
    // Plays now, or as soon as it can (the element waits for data by itself).
    userPaused.current = false
    wantAuto.current = null
    start(v)
  }

  if (!actual) {
    return (
      <div className="player is-empty" aria-live="polite">
        <div className="player-placeholder">{placeholder}</div>
      </div>
    )
  }

  const pct = buffered !== null ? `${Math.min(99, Math.floor(buffered * 100))}%` : null
  const loadingWords = pct ? `Se încarcă ${pct}` : 'Se încarcă'
  // Asked to play, waiting for data (at the start or in a stall); a file that has data plays at once, no flicker.
  const waiting = !paused && !playingNow && (videoRef.current?.readyState ?? 0) < 3
  // Not asked to play and the file is not ready yet.
  const loading = paused && !canPlay

  let button: ReactNode
  if (waiting) {
    button = (
      <button
        type="button"
        className="player-play is-loading tone-busy"
        aria-label={`${loadingWords}. Pornește când e gata. Atinge ca să anulezi.`}
        onClick={toggle}
      >
        <span className="dot" aria-hidden="true" />
        {loadingWords}
      </button>
    )
  } else if (loading) {
    button = (
      <button type="button" className="player-play is-loading" aria-label={`${loadingWords}. Atinge ca să pornească când e gata.`} onClick={toggle}>
        <PlayIcon />
        {loadingWords}
      </button>
    )
  } else if (!paused) {
    button = (
      <button type="button" className="player-pause" onClick={toggle}>
        Pauză
      </button>
    )
  } else {
    button = (
      <button type="button" className="player-play" onClick={toggle}>
        <PlayIcon />
        {started || progress > 0 ? 'Continuă cu sunet' : 'Redă cu sunet'}
      </button>
    )
  }

  return (
    <div className={letterbox ? 'player is-letterbox' : 'player'}>
      <video
        ref={setVideo}
        src={actual}
        playsInline
        preload="auto"
        aria-label={ariaLabel ?? `Montaj cu ${title}`}
        onClick={toggle}
        onLoadedMetadata={(e) => {
          const v = e.currentTarget
          const ratio = v.videoWidth > 0 && v.videoHeight > 0 ? v.videoWidth / v.videoHeight : 9 / 16
          setLetterbox(Math.abs(ratio - 9 / 16) > 0.03)
          readBuffered(v)
        }}
        onLoadedData={(e) => {
          if (e.currentTarget.readyState >= 3) setCanPlay(true)
        }}
        onCanPlay={() => setCanPlay(true)}
        onCanPlayThrough={() => {
          setCanPlay(true)
          tryAuto()
        }}
        onProgress={(e) => readBuffered(e.currentTarget)}
        onPlay={() => {
          pausedRef.current = false
          setPaused(false)
        }}
        onPlaying={() => {
          setPlayingNow(true)
          setStarted(true)
        }}
        onWaiting={() => setPlayingNow(false)}
        onStalled={(e) => {
          // A stalled fetch matters only while playback has run out of data.
          if (e.currentTarget.readyState < 3) setPlayingNow(false)
        }}
        onPause={(e) => {
          pausedRef.current = true
          setPaused(true)
          setPlayingNow(false)
          tell(e.currentTarget)
        }}
        onEnded={(e) => {
          pausedRef.current = true
          setPaused(true)
          setPlayingNow(false)
          tell(e.currentTarget)
        }}
        onSeeked={(e) => tell(e.currentTarget)}
        onError={mediaFailed}
        onTimeUpdate={(e) => {
          const v = e.currentTarget
          if (v.duration > 0) setProgress(v.currentTime / v.duration)
          // Time moving on means it plays, even when no "playing" came after a stall.
          if (!v.paused && v.currentTime !== lastTime.current) setPlayingNow(true)
          lastTime.current = v.currentTime
          readBuffered(v)
          if (v.paused) tell(v)
        }}
      />
      {failed && (
        <div className="player-placeholder">
          <p>Browserul nu poate reda acest fișier.</p>
          <a className="btn btn-secondary" href={src ?? actual} target="_blank" rel="noopener">
            Deschide fișierul
          </a>
        </div>
      )}
      {/* One button that changes its words and place, so the keyboard stays on it between play and pause. */}
      {!failed && button}
      <div className="player-progress" aria-hidden="true">
        <span style={{ width: `${progress * 100}%` }} />
      </div>
    </div>
  )
}
