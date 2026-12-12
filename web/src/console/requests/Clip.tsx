// The montage of a request (the brand's clip with the song cut in), playing in place. Always muted until the
// person turns the sound on, and only one montage on the page has sound at a time. A montage plays only while at
// least half of it is in view (IntersectionObserver): out of view it pauses and goes quiet. `autoPlay` starts it by
// itself (muted) when it comes into view; under prefers-reduced-motion nothing starts by itself and the first
// frame stays still.

import { useEffect, useRef, useState } from "react";
import { videoUrlOf } from "../../api";
import type { Sale } from "../data";
import { useReducedMotion } from "./ui";

/** Where a sale's render can be fetched (the API's video_url, else /media/ + video_path), or null. */
export function clipUrl(sale: Sale): string | null {
  return videoUrlOf({ video_url: sale.video_url, video_path: sale.video_path });
}

// The one montage that has its sound on, so turning on another one turns this one off.
let withSound: { id: symbol; quiet: () => void } | null = null;

function PlayIcon() {
  return (
    <svg width="18" height="18" viewBox="0 0 18 18" aria-hidden="true" focusable="false">
      <path d="M5 3.2v11.6L14.4 9z" fill="currentColor" />
    </svg>
  );
}

function PauseIcon() {
  return (
    <svg width="18" height="18" viewBox="0 0 18 18" aria-hidden="true" focusable="false">
      <path d="M4.5 3h3v12h-3zM10.5 3h3v12h-3z" fill="currentColor" />
    </svg>
  );
}

function SoundIcon({ on }: { on: boolean }) {
  return (
    <svg width="18" height="18" viewBox="0 0 18 18" aria-hidden="true" focusable="false">
      <path d="M2.5 6.5h3L9.5 3v12l-4-3.5h-3z" fill="currentColor" />
      {on ? (
        <path d="M12 6.2a4 4 0 0 1 0 5.6M14.2 4a7 7 0 0 1 0 10" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" />
      ) : (
        <path d="M12 6.5l4.5 5M16.5 6.5l-4.5 5" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" />
      )}
    </svg>
  );
}

export function ClipPlayer({ src, title, autoPlay }: { src: string | null; title: string; autoPlay: boolean }) {
  const ref = useRef<HTMLVideoElement>(null);
  const frameRef = useRef<HTMLElement>(null);
  const me = useRef(Symbol("montaj"));
  const reduced = useReducedMotion();
  const still = !autoPlay || reduced;
  const [muted, setMuted] = useState(true);
  const [playing, setPlaying] = useState(false);
  const [failed, setFailed] = useState(false);
  const [ready, setReady] = useState(false);
  const [inView, setInView] = useState(false);

  // A still montage shows its first frame (#t= media fragment) instead of a black box.
  const shown = src && still && !src.includes("#") ? `${src}#t=0.1` : src;

  const quiet = () => {
    const v = ref.current;
    if (v) v.muted = true;
    setMuted(true);
    if (withSound?.id === me.current) withSound = null;
  };
  const quietRef = useRef(quiet);
  quietRef.current = quiet;

  useEffect(() => {
    setFailed(false);
    setReady(false);
    setPlaying(false);
    setMuted(true);
  }, [src]);

  // In view means at least half of the montage shows.
  useEffect(() => {
    const el = frameRef.current;
    if (!el) return;
    if (typeof IntersectionObserver === "undefined") {
      setInView(true);
      return;
    }
    const io = new IntersectionObserver(
      (entries) => {
        const e = entries[entries.length - 1];
        if (e) setInView(e.isIntersecting && e.intersectionRatio >= 0.5);
      },
      { threshold: [0, 0.5, 1] },
    );
    io.observe(el);
    return () => io.disconnect();
  }, [shown, failed]);

  useEffect(() => {
    const v = ref.current;
    if (!v || !shown) return;
    if (!inView) {
      v.pause();
      if (!v.muted) quietRef.current();
      return;
    }
    if (!still) v.play().catch(() => setPlaying(false));
  }, [shown, still, inView]);

  // A montage that leaves the page gives the sound back.
  useEffect(() => {
    const id = me.current;
    return () => {
      if (withSound?.id === id) withSound = null;
    };
  }, []);

  if (!src) {
    return (
      <div className="cn-clip cn-clip--empty">
        <p>Fără montaj</p>
        <p className="cn-small">Cererea nu are montaj.</p>
      </div>
    );
  }

  const togglePlay = () => {
    const v = ref.current;
    if (!v) return;
    if (v.paused) v.play().catch(() => setFailed(true));
    else v.pause();
  };

  const toggleSound = () => {
    const v = ref.current;
    if (!v) return;
    if (!v.muted) {
      quiet();
      return;
    }
    if (withSound && withSound.id !== me.current) withSound.quiet();
    withSound = { id: me.current, quiet: () => quietRef.current() };
    v.muted = false;
    setMuted(false);
    if (v.paused) v.play().catch(() => setFailed(true));
  };

  return (
    <figure className="cn-clip" ref={frameRef}>
      <video
        ref={ref}
        src={shown ?? undefined}
        loop
        playsInline
        muted={muted}
        preload="metadata"
        aria-label={`Montajul: ${title}`}
        onClick={togglePlay}
        onPlay={() => setPlaying(true)}
        onPause={() => setPlaying(false)}
        onLoadedMetadata={() => setReady(true)}
        onError={() => setFailed(true)}
      />
      {!ready && !failed && <p className="cn-clip__msg">Încărcăm montajul</p>}
      {failed ? (
        <p className="cn-clip__msg">
          Montajul nu se poate reda aici.{" "}
          <a href={src} target="_blank" rel="noopener noreferrer">
            Deschide fișierul
          </a>
        </p>
      ) : (
        <div className="cn-clip__bar">
          <button
            type="button"
            className="cn-btn cn-btn--icon"
            onClick={togglePlay}
            aria-label={playing ? "Pune pauză" : "Redă montajul"}
            title={playing ? "Pune pauză" : "Redă montajul"}
          >
            {playing ? <PauseIcon /> : <PlayIcon />}
          </button>
          <button
            type="button"
            className="cn-btn cn-btn--icon"
            onClick={toggleSound}
            aria-label={muted ? "Pornește sunetul" : "Oprește sunetul"}
            title={muted ? "Sunet oprit. Pornește sunetul" : "Sunet pornit. Oprește sunetul"}
          >
            <SoundIcon on={!muted} />
          </button>
        </div>
      )}
    </figure>
  );
}
