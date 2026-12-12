// The console's writes: a decision on a waiting request and the withdrawal of a draft. Each sale keeps its
// own state so the card or the row can say what is happening:
//   undo     "Refuză" was pressed; for UNDO_MS nothing goes to the server and "Anulează" puts the card back
//   sending  the write is on its way
//   failed   the server did not answer, or answered with an error; a retry is offered
//   blocked  the server said no for a reason a retry cannot fix (409 rule_now_refused, a draft already withdrawn)
// A 409 on a decision means someone else decided first (the artist's console): the request leaves the queue with
// one line and the lists are read again at once. A finished write is laid over the polled lists while the
// server still shows the old status.

import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError } from "../data";
import type { Sale, Source } from "../data";
import { errorText } from "./ui";

export type ActKind = "approve" | "refuse" | "revoke";
export type Decide = "approve" | "refuse";

export const UNDO_MS = 5000;

export interface ActState {
  kind: ActKind;
  phase: "undo" | "sending" | "failed" | "blocked";
  message: string | null;
  remember: boolean;
}

/** The last thing that happened to a request, for the confirmation line and the page's live region. */
export interface ActNote {
  key: number; // changes on every note
  at: string; // when it happened
  kind: ActKind | "gone"; // "gone": someone else decided first
  before: Sale;
  after: Sale | null;
  /** The decision also validated (approve) or blocked (refuse) the brand. */
  remember: boolean;
}

interface Laid {
  before: string | null; // the status the server showed when the write was made
  after: Sale;
  at: number;
}

const OVERLAY_MS = 120_000;

function guess(sale: Sale, kind: ActKind): Sale {
  if (kind === "approve") return { ...sale, status: "draft_issued", pending_reason: null };
  if (kind === "refuse") return { ...sale, status: "refused", pending_reason: null };
  return { ...sale, status: "revoked" };
}

export function useSaleActions(source: Source, onConflict: () => void) {
  const [acts, setActs] = useState<Record<string, ActState>>({});
  const [overlay, setOverlay] = useState<Record<string, Laid>>({});
  const [gone, setGone] = useState<Set<string>>(() => new Set());
  const [note, setNote] = useState<ActNote | null>(null);
  const counter = useRef(0);
  const alive = useRef(true);
  const timers = useRef(new Map<string, number>());
  const conflict = useRef(onConflict);
  conflict.current = onConflict;

  useEffect(() => {
    alive.current = true;
    const pending = timers.current;
    return () => {
      alive.current = false;
      // A refusal still inside its undo window is never sent once the console is closed.
      pending.forEach((t) => window.clearTimeout(t));
      pending.clear();
    };
  }, []);

  const setAct = (id: string, a: ActState | null) =>
    setActs((all) => {
      const next = { ...all };
      if (a) next[id] = a;
      else delete next[id];
      return next;
    });

  const noteNow = (kind: ActNote["kind"], before: Sale, after: Sale | null, remember: boolean) => {
    counter.current += 1;
    setNote({ key: counter.current, at: new Date().toISOString(), kind, before, after, remember });
  };

  /** The write itself, with no undo window (also the retry after a failure). */
  const send = useCallback(
    (sale: Sale, kind: ActKind, remember = false) => {
      const id = sale.sale_id;
      setAct(id, { kind, phase: "sending", message: null, remember });
      const call = kind === "revoke" ? source.revoke(id) : source.decide(id, kind, remember);
      call
        .then((updated) => {
          if (!alive.current) return;
          const after = updated ? { ...sale, ...updated } : guess(sale, kind);
          const now = Date.now();
          setOverlay((o) => {
            const next: Record<string, Laid> = {};
            for (const [k, v] of Object.entries(o)) if (now - v.at < OVERLAY_MS) next[k] = v;
            next[id] = { before: sale.status, after, at: now };
            return next;
          });
          setAct(id, null);
          noteNow(kind, sale, after, remember);
        })
        .catch((e: unknown) => {
          if (!alive.current) return;
          if (e instanceof ApiError && e.status === 409) {
            conflict.current();
            if (kind === "revoke" || e.code === "rule_now_refused") {
              setAct(id, { kind, phase: "blocked", message: errorText(e), remember });
              return;
            }
            // Someone else decided first: the request leaves the queue, the lists are read again.
            setAct(id, null);
            setGone((g) => new Set(g).add(id));
            noteNow("gone", sale, null, false);
            return;
          }
          setAct(id, { kind, phase: "failed", message: errorText(e), remember });
        });
    },
    [source],
  );

  /** A press of "Aprobă", "Refuză" or the confirmed "Retrage draftul". "Refuză" waits UNDO_MS before it is sent. */
  const run = useCallback(
    (sale: Sale, kind: ActKind, remember = false) => {
      const id = sale.sale_id;
      const old = timers.current.get(id);
      if (old !== undefined) window.clearTimeout(old);
      if (kind !== "refuse") {
        timers.current.delete(id);
        send(sale, kind, remember);
        return;
      }
      setAct(id, { kind, phase: "undo", message: null, remember });
      timers.current.set(
        id,
        window.setTimeout(() => {
          timers.current.delete(id);
          if (alive.current) send(sale, "refuse", remember);
        }, UNDO_MS),
      );
    },
    [send],
  );

  /** "Anulează": the refusal never leaves the console and the card is as it was. */
  const cancel = useCallback((id: string) => {
    const t = timers.current.get(id);
    if (t !== undefined) window.clearTimeout(t);
    timers.current.delete(id);
    setAct(id, null);
  }, []);

  /** A polled list with this console's finished writes laid over it, while the server still shows the old status. */
  const apply = useCallback(
    (list: Sale[] | null): Sale[] | null => {
      if (!list) return null;
      if (!Object.keys(overlay).length) return list;
      return list.map((s) => {
        const o = overlay[s.sale_id];
        return o && o.before === s.status ? { ...s, ...o.after } : s;
      });
    },
    [overlay],
  );

  return { acts, run, send, cancel, apply, gone, note };
}
