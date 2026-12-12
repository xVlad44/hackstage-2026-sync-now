// Small pieces the console's sections share: notices, the retry button, the status chip, the busy line,
// a clock, a reduced-motion hook and the error words for a failed write.

import { useEffect, useState } from "react";
import type { ReactNode } from "react";
import { ApiError } from "../data";
import type { Sale } from "../data";
import { refusalText, statusText } from "../words";

export function Retry({
  onRetry,
  retrying = false,
  label = "Încearcă din nou",
}: {
  onRetry: () => void;
  retrying?: boolean;
  label?: string;
}) {
  return (
    <button type="button" className="cn-btn" onClick={onRetry} disabled={retrying}>
      {retrying ? "Încercăm din nou" : label}
    </button>
  );
}

/** A notice. `glass` only where it is not already inside a glass section (two layers at most). */
export function Notice({ children, glass = false }: { children: ReactNode; glass?: boolean }) {
  return <div className={glass ? "cn-notice" : "cn-note"}>{children}</div>;
}

export type StatusKind = "issued" | "refused" | "pending" | "revoked" | "lead";

export function statusKind(status: string | null): StatusKind {
  if (status === "draft_issued") return "issued";
  if (status === "refused") return "refused";
  if (status === "revoked") return "revoked";
  if (status === "lead") return "lead";
  return "pending";
}

/** The status as words with a dot whose shape also differs: colour is never the only signal. */
export function StatusChip({ sale }: { sale: Sale }) {
  const kind = statusKind(sale.status);
  const text = sale.status === "refused" ? refusalText(sale.refusal_reason) : statusText(sale.status);
  return (
    <span className={`cn-status cn-status--${kind}`}>
      <span className="cn-dot" aria-hidden="true" />
      <span>{text}</span>
    </span>
  );
}

/** "Se trimite aprobarea" with a dot that breathes (opacity only; still under reduced motion). */
export function Busy({ children }: { children: ReactNode }) {
  return (
    <span className="cn-busy">
      <span className="cn-dot" aria-hidden="true" />
      <span>{children}</span>
    </span>
  );
}

/** The words for a failed write: the server's own Romanian message, else a plain one. */
export function errorText(e: unknown): string {
  if (e instanceof ApiError && e.message && !e.message.startsWith("/")) return e.message;
  return "Serverul nu a răspuns.";
}

/** The console's phone width: below it the queue card puts its decision first and the search hint gets shorter. */
export const NARROW = "(max-width: 560px)";

/** Whether a media query matches now, kept in step with the window. */
export function useMedia(query: string): boolean {
  const [on, setOn] = useState(() => {
    try {
      return window.matchMedia(query).matches;
    } catch {
      return false;
    }
  });
  useEffect(() => {
    let m: MediaQueryList;
    try {
      m = window.matchMedia(query);
    } catch {
      return;
    }
    const sync = () => setOn(m.matches);
    sync();
    m.addEventListener("change", sync);
    return () => m.removeEventListener("change", sync);
  }, [query]);
  return on;
}

/** The time now, read again every `everyMs` (for "Așteaptă de 12 min"). */
export function useNow(everyMs: number): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const t = window.setInterval(() => setNow(Date.now()), everyMs);
    return () => window.clearInterval(t);
  }, [everyMs]);
  return now;
}

export function useReducedMotion(): boolean {
  const query = "(prefers-reduced-motion: reduce)";
  const [reduced, setReduced] = useState(() => {
    try {
      return window.matchMedia(query).matches;
    } catch {
      return false;
    }
  });
  useEffect(() => {
    let mq: MediaQueryList | null = null;
    try {
      mq = window.matchMedia(query);
    } catch {
      return;
    }
    const on = () => setReduced(mq?.matches ?? false);
    mq.addEventListener("change", on);
    return () => mq?.removeEventListener("change", on);
  }, []);
  return reduced;
}

export function NewTabIcon() {
  return (
    <svg className="cn-icon" width="14" height="14" viewBox="0 0 14 14" aria-hidden="true" focusable="false">
      <path d="M5 2h7v7M12 2 4.5 9.5M10 12H2V4" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}
