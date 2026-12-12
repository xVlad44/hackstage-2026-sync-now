// The console's writes: a decision on a waiting request and the withdrawal of a draft. Each sale keeps its
// own state (sending, or failed with the server's words) so the row can say so and offer a retry. A finished
// write is laid over the polled list until the next poll shows the same status.

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { Sale, Source } from "../data";
import { errorText } from "./ui";

export type ActKind = "approve" | "refuse" | "revoke";

export interface ActState {
  kind: ActKind;
  phase: "sending" | "failed";
  message: string | null;
  remember: boolean;
}

export interface ActDone {
  key: number; // changes on every finished write
  at: string; // when the answer came
  kind: ActKind;
  before: Sale;
  after: Sale;
}

function guess(sale: Sale, kind: ActKind): Sale {
  if (kind === "approve") return { ...sale, status: "draft_issued", pending_reason: null };
  if (kind === "refuse") return { ...sale, status: "refused", pending_reason: null };
  return { ...sale, status: "revoked" };
}

export function useSaleActions(source: Source, polled: Sale[] | null) {
  const [acts, setActs] = useState<Record<string, ActState>>({});
  const [overlay, setOverlay] = useState<Record<string, Sale>>({});
  const [done, setDone] = useState<ActDone | null>(null);
  const counter = useRef(0);
  const alive = useRef(true);

  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
    };
  }, []);

  const run = useCallback(
    (sale: Sale, kind: ActKind, remember = false) => {
      const id = sale.sale_id;
      setActs((a) => ({ ...a, [id]: { kind, phase: "sending", message: null, remember } }));
      const call = kind === "revoke" ? source.revoke(id) : source.decide(id, kind, remember);
      call
        .then((updated) => {
          if (!alive.current) return;
          const after = updated ? { ...sale, ...updated } : guess(sale, kind);
          setOverlay((o) => ({ ...o, [id]: after }));
          setActs((a) => {
            const next = { ...a };
            delete next[id];
            return next;
          });
          counter.current += 1;
          setDone({ key: counter.current, at: new Date().toISOString(), kind, before: sale, after });
        })
        .catch((e: unknown) => {
          if (!alive.current) return;
          setActs((a) => ({ ...a, [id]: { kind, phase: "failed", message: errorText(e), remember } }));
        });
    },
    [source],
  );

  // Drop a laid-over sale once the poll agrees with it.
  useEffect(() => {
    if (!polled) return;
    setOverlay((prev) => {
      let changed = false;
      const next = { ...prev };
      for (const s of polled) {
        const o = next[s.sale_id];
        if (o && o.status === s.status) {
          delete next[s.sale_id];
          changed = true;
        }
      }
      return changed ? next : prev;
    });
  }, [polled]);

  const sales = useMemo(() => {
    if (!polled) return null;
    if (!Object.keys(overlay).length) return polled;
    return polled.map((s) => {
      const o = overlay[s.sale_id];
      return o && o.status !== s.status ? { ...s, ...o } : s;
    });
  }, [polled, overlay]);

  return { sales, acts, run, done };
}
