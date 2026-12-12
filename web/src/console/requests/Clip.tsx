// The rendered clip of a request, playing in place. Always muted until the person turns the sound on.
// `autoPlay` starts it by itself (muted); under prefers-reduced-motion nothing starts by itself and the first
// frame stays still.

import { useEffect, useRef, useState } from "react";
import { videoUrlOf } from "../../api";
import type { Sale } from "../data";
import { useReducedMotion } from "./ui";

/** Where a sale's render can be fetched (the API's video_url, else /media/ + video_path), or null. */
export function clipUrl(sale: Sale): string | null {
  return videoUrlOf({ video_url: sale.video_url, video_path: sale.video_path });
}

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
  const reduced = useReducedMotion();
  const still = !autoPlay || reduced;
  const [muted, setMuted] = useState(true);
  const [playing, setPlaying] = useState(false);
  const [failed, setFailed] = useState(false);
  const [ready, setReady] = useState(false);

  // A still clip shows its first frame (#t= media fragment) instead of a black box.
  const shown = src && still && !src.includes("#") ? `${src}#t=0.1` : src;

  useEffect(() => {
    setFailed(false);
    setReady(false);
    setPlaying(false);
    setMuted(true);
  }, [src]);

  useEffect(() => {
    const v = ref.current;
    if (!v || !shown) return;
    v.muted = true;
    if (!still) v.play().catch(() => setPlaying(false));
    else v.pause();
  }, [shown, still]);

  if (!src) {
    return (
      <div className="cn-clip cn-clip--empty">
        <p>Fără clip</p>
        <p className="cn-small">Cererea nu are un video randat.</p>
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
    const next = !v.muted;
    v.muted = next;
    setMuted(next);
    if (!next && v.paused) v.play().catch(() => setFailed(true));
  };

  return (
    <figure className="cn-clip">
      <video
        ref={ref}
        src={shown ?? undefined}
        loop
        playsInline
        muted={muted}
        preload="metadata"
        aria-label={`Clipul: ${title}`}
        onClick={togglePlay}
        onPlay={() => setPlaying(true)}
        onPause={() => setPlaying(false)}
        onLoadedMetadata={() => setReady(true)}
        onError={() => setFailed(true)}
      />
      {!ready && !failed && <p className="cn-clip__msg">Încărcăm clipul</p>}
      {failed ? (
        <p className="cn-clip__msg">
          Clipul nu se poate reda aici.{" "}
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
            aria-label={playing ? "Pune pauză" : "Redă clipul"}
            title={playing ? "Pune pauză" : "Redă clipul"}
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
