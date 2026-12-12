// A draft's platform steps ("Platforme: liste albe și dovezi"): which of the brand's accounts goes on which
// platform's allow list, for how long, and which proof to keep. It is the label's own checklist: the product sends
// nothing anywhere. A step can be marked done on an issued draft (POST /api/sales/{sale_id}/clearance) and the
// distributor's request text copied (GET /api/sales/{sale_id}/clearance/request). Without `clearance` on the sale
// nothing here shows.

import { useEffect, useId, useRef, useState } from "react";
import { ApiError } from "../data";
import type { Clearance, ClearanceItem, Sale, Source } from "../data";
import { DASH, fmtDay } from "../words";
import { Busy, errorText } from "./ui";

const COUNTED = new Set(["allowlist", "proof"]);

/** "0 din 2" for the list: the allow-list and proof steps that exist, how many are done, and whether the brand gave
 *  no account at all. */
export function clearanceProgress(c: Clearance | null): { done: number; total: number; noAccount: boolean } | null {
  const steps = c ? c.items.filter((i) => i.kind !== null && COUNTED.has(i.kind)) : [];
  if (!steps.length) return null;
  return {
    done: steps.filter((i) => i.status === "done").length,
    total: steps.length,
    noAccount: steps.every((i) => !i.account),
  };
}

function periodText(c: Clearance): string {
  const from = fmtDay(c.from);
  const to = fmtDay(c.to);
  if (from && to) return `De la ${from} până la ${to}`;
  if (from) return `De la ${from}`;
  return "Perioada începe când se emite draftul";
}

const STATUS_WORDS: Record<string, string> = {
  done: "Făcut",
  prepared: "Pregătit",
  missing_account: "Brandul nu a dat contul",
};
const statusWords = (i: ClearanceItem) => i.statusLabel ?? (i.status ? STATUS_WORDS[i.status] : null) ?? DASH;

/** An answer kept over the row until the list says the same (or a few polls have passed). */
const KEEP_MS = 6000;
type Kept = Record<string, { item: ClearanceItem; at: number }>;

export function ClearanceBlock({ sale, source }: { sale: Sale; source: Source }) {
  const clearance = sale.clearance;
  const headId = useId();
  const [kept, setKept] = useState<Kept>({});
  const [busy, setBusy] = useState<string | null>(null);
  const [msgs, setMsgs] = useState<Record<string, string>>({});
  const alive = useRef(true);

  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
    };
  }, []);

  // The polled row wins once it agrees with the answer, or after a few polls.
  useEffect(() => {
    setKept((k) => {
      const now = Date.now();
      let changed = false;
      const next: Kept = {};
      for (const [p, v] of Object.entries(k)) {
        const polled = clearance?.items.find((i) => i.platform === p);
        if ((polled && polled.status === v.item.status) || now - v.at > KEEP_MS) changed = true;
        else next[p] = v;
      }
      return changed ? next : k;
    });
  }, [clearance]);

  const items = clearance ? clearance.items.map((i) => kept[i.platform]?.item ?? i) : [];
  const issued = sale.status === "draft_issued";

  const say = (platform: string, text: string) => setMsgs((m) => ({ ...m, [platform]: text }));

  const mark = (item: ClearanceItem, status: "done" | "prepared") => {
    if (busy) return;
    setBusy(item.platform);
    say(item.platform, "");
    source
      .setClearance(sale.sale_id, item.platform, status)
      .then((answer) => {
        if (!alive.current) return;
        const fromServer = answer?.items.find((i) => i.platform === item.platform);
        const next: ClearanceItem = fromServer ?? {
          ...item,
          status,
          statusLabel: STATUS_WORDS[status] ?? null,
          doneAt: status === "done" ? new Date().toISOString() : null,
        };
        setKept((k) => ({ ...k, [item.platform]: { item: next, at: Date.now() } }));
        say(item.platform, status === "done" ? "Pasul e marcat ca făcut." : "Marcarea a fost anulată.");
      })
      .catch((e: unknown) => alive.current && say(item.platform, errorText(e)))
      .finally(() => alive.current && setBusy(null));
  };

  // A confirmation goes after a few seconds; an error stays until the next press.
  useEffect(() => {
    const done = Object.entries(msgs).filter(([, t]) => t === "Pasul e marcat ca făcut." || t === "Marcarea a fost anulată.");
    if (!done.length) return;
    const t = window.setTimeout(() => {
      setMsgs((m) => {
        const next = { ...m };
        for (const [p, text] of done) if (next[p] === text) next[p] = "";
        return next;
      });
    }, 4000);
    return () => window.clearTimeout(t);
  }, [msgs]);

  if (!clearance || !items.length) return null;

  return (
    <section className="cn-clear" aria-labelledby={headId}>
      <h3 id={headId}>Platforme: liste albe și dovezi</h3>
      <p className="cn-clear__period">{periodText(clearance)}</p>
      <ul className="cn-clear__list">
        {items.map((item) => (
          <ClearanceRow
            key={item.platform}
            saleId={sale.sale_id}
            item={item}
            canMark={issued}
            busy={busy === item.platform}
            message={msgs[item.platform] ?? ""}
            onMark={mark}
          />
        ))}
      </ul>
      <CopyRequest sale={sale} source={source} items={items} />
      {clearance.note && <p className="cn-small">{clearance.note}</p>}
    </section>
  );
}

function ClearanceRow({
  saleId,
  item,
  canMark,
  busy,
  message,
  onMark,
}: {
  saleId: string;
  item: ClearanceItem;
  canMark: boolean;
  busy: boolean;
  message: string;
  onMark: (item: ClearanceItem, status: "done" | "prepared") => void;
}) {
  const [open, setOpen] = useState(false);
  const moreId = `cn-clear-${saleId}-${item.platform}`;
  const hasMore = !!(item.what || item.caution || item.source);
  const done = item.status === "done";
  // The engine marks a step done only with the brand's account; without one the button could only fail.
  const markable = canMark && (done || (item.status === "prepared" && !!item.account));
  const words = statusWords(item);
  const st = item.status === "done" ? "done" : item.status === "missing_account" ? "missing" : "prepared";

  return (
    <li className="cn-clear__item">
      <div className="cn-clear__where">
        <span className="cn-strong">{item.platformLabel}</span>
        {item.account ? <span className="cn-clear__account">{item.account}</span> : <span className="cn-small">{words}</span>}
      </div>
      <div className="cn-clear__what">
        {item.title && <span>{item.title}</span>}
        {item.who && <span className="cn-small">{item.who}</span>}
      </div>
      <div className="cn-clear__state">
        {/* Without an account the status already stands where the account would be. */}
        {item.account && (
          <span className={`cn-clear__st cn-clear__st--${st}`}>
            <span className="cn-dot" aria-hidden="true" />
            <span>{words}</span>
          </span>
        )}
      </div>
      <div className="cn-clear__acts">
        {hasMore && (
          <button
            type="button"
            className="cn-quiet"
            aria-expanded={open}
            aria-controls={moreId}
            aria-label={`Detalii, ${item.platformLabel}`}
            onClick={() => setOpen((o) => !o)}
          >
            Detalii
          </button>
        )}
        {markable && (
          // One element whose words change, so focus stays on it after the answer.
          <button
            type="button"
            className={done ? "cn-quiet" : "cn-btn cn-btn--small"}
            aria-disabled={busy || undefined}
            aria-label={`${done ? "Anulează marcarea" : "Marchează ca făcut"}, ${item.platformLabel}`}
            onClick={() => !busy && onMark(item, done ? "prepared" : "done")}
          >
            {done ? "Anulează marcarea" : "Marchează ca făcut"}
          </button>
        )}
      </div>
      <p className="cn-clear__msg" aria-live="polite">
        {busy ? <Busy>{done ? "Se anulează marcarea" : "Se marchează ca făcut"}</Busy> : message}
      </p>
      {hasMore && (
        <div className="cn-clear__more" id={moreId} hidden={!open}>
          {item.what && <p>{item.what}</p>}
          {item.caution && <p>{item.caution}</p>}
          {item.source && <p className="cn-muted">Sursa: {item.source}</p>}
        </div>
      )}
    </li>
  );
}

type Req = { phase: "loading" | "ready" | "none" | "failed"; text: string | null; note: string | null };

const hidden = (e: unknown) => e instanceof ApiError && (e.status === 409 || e.status === 404);

/** "Copiază cererea pentru distribuitor": the text is read ahead (so the copy happens on the press itself) and
 *  again whenever a step changes. A 409 (nothing to ask for) or a 404 (older server) hides the button. */
function CopyRequest({ sale, source, items }: { sale: Sale; source: Source; items: ClearanceItem[] }) {
  const [req, setReq] = useState<Req>({ phase: "loading", text: null, note: null });
  const [said, setSaid] = useState("");
  const [box, setBox] = useState(false);
  const boxRef = useRef<HTMLTextAreaElement>(null);
  const boxId = useId();
  const sig = `${sale.status}|${items.map((i) => `${i.platform}:${i.status ?? ""}:${i.account ?? ""}`).join(",")}`;

  useEffect(() => {
    let live = true;
    source
      .clearanceRequest(sale.sale_id)
      .then((r) => live && setReq(r.text ? { phase: "ready", text: r.text, note: r.note } : { phase: "none", text: null, note: null }))
      .catch((e: unknown) => live && setReq((q) => (hidden(e) ? { phase: "none", text: null, note: null } : { ...q, phase: "failed" })));
    return () => {
      live = false;
    };
  }, [source, sale.sale_id, sig]);

  useEffect(() => {
    if (said !== "Copiat") return;
    const t = window.setTimeout(() => setSaid(""), 4000);
    return () => window.clearTimeout(t);
  }, [said]);

  // The fallback: the text in a box, selected, ready for Ctrl+C.
  useEffect(() => {
    if (!box) return;
    boxRef.current?.focus();
    boxRef.current?.select();
  }, [box]);

  if (req.phase === "loading" || req.phase === "none") return null;

  const showBox = () => {
    setBox(true);
    boxRef.current?.focus();
    boxRef.current?.select();
    setSaid("Copierea automată nu merge aici. Textul e selectat: copiază-l cu Ctrl+C sau Cmd+C.");
  };

  const write = (text: string) => {
    if (!navigator.clipboard?.writeText) {
      showBox();
      return;
    }
    navigator.clipboard.writeText(text).then(() => setSaid("Copiat"), showBox);
  };

  const copy = () => {
    if (req.text) {
      write(req.text);
      return;
    }
    // The text could not be read ahead: read it now.
    source
      .clearanceRequest(sale.sale_id)
      .then((r) => {
        if (!r.text) {
          setReq({ phase: "none", text: null, note: null });
          return;
        }
        setReq({ phase: "ready", text: r.text, note: r.note });
        write(r.text);
      })
      .catch((e: unknown) => {
        if (hidden(e)) setReq({ phase: "none", text: null, note: null });
        else setSaid(errorText(e));
      });
  };

  return (
    <div className="cn-clear__copy">
      <div className="cn-clear__copyrow">
        <button type="button" className="cn-btn cn-btn--small" onClick={copy}>
          Copiază cererea pentru distribuitor
        </button>
        {req.note && <span className="cn-small cn-clear__note">{req.note}</span>}
      </div>
      <p className="cn-small" role="status">
        {said}
      </p>
      {box && req.text && (
        <>
          <label className="cn-label" htmlFor={boxId}>
            Cererea pentru distribuitor
          </label>
          <textarea id={boxId} ref={boxRef} className="cn-clear__box" readOnly rows={8} value={req.text} />
        </>
      )}
    </div>
  );
}
