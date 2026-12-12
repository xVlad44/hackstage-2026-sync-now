// Where the model takes work off the label: a summary of a big campaign for the partnerships team
// (POST /api/assist/lead-brief/{sale_id}) and what the ad shows, on a waiting request
// (POST /api/assist/screen/{sale_id}). Both can take up to 20 seconds. An answer stays for the session (kept here,
// by sale), so asking again never calls again unless "Pregătește din nou" is pressed. A 404 from an older server
// hides the action everywhere; a 503 shows the server's Romanian message.

import { useCallback, useEffect, useRef, useState } from "react";
import type { Dispatch, SetStateAction } from "react";
import { ApiError } from "../data";
import type { AdScreen, LeadBrief, Sale, Source } from "../data";
import { categoryLabel } from "../words";
import { Busy, Retry, errorText } from "./ui";

export interface Ask<T> {
  phase: "busy" | "ok" | "failed";
  data: T | null;
  message: string | null;
  open: boolean;
}

type Asks<T> = Record<string, Ask<T>>;

export function useAssist(source: Source) {
  const [briefs, setBriefs] = useState<Asks<LeadBrief>>({});
  const [screens, setScreens] = useState<Asks<AdScreen>>({});
  const [off, setOff] = useState({ brief: false, screen: false });
  const alive = useRef(true);

  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
    };
  }, []);

  const ask = useCallback(
    <T,>(kind: "brief" | "screen", set: Dispatch<SetStateAction<Asks<T>>>, id: string, call: () => Promise<T>) => {
      set((m) => ({ ...m, [id]: { phase: "busy", data: m[id]?.data ?? null, message: null, open: true } }));
      call()
        .then((data) => {
          if (alive.current) set((m) => ({ ...m, [id]: { phase: "ok", data, message: null, open: true } }));
        })
        .catch((e: unknown) => {
          if (!alive.current) return;
          // An older server has no such endpoint: the action goes away, it is not an error.
          if (e instanceof ApiError && e.status === 404 && e.code !== "unknown_sale") {
            setOff((o) => ({ ...o, [kind]: true }));
            set((m) => {
              const next = { ...m };
              delete next[id];
              return next;
            });
            return;
          }
          set((m) => ({
            ...m,
            [id]: { phase: "failed", data: m[id]?.data ?? null, message: errorText(e), open: true },
          }));
        });
    },
    [],
  );

  const brief = useCallback((id: string) => ask("brief", setBriefs, id, () => source.leadBrief(id)), [ask, source]);
  const screen = useCallback((id: string) => ask("screen", setScreens, id, () => source.screenAd(id)), [ask, source]);
  const flip = <T,>(set: Dispatch<SetStateAction<Asks<T>>>, id: string) =>
    set((m) => {
      const cur = m[id];
      return cur ? { ...m, [id]: { ...cur, open: !cur.open } } : m;
    });
  const toggleBrief = useCallback((id: string) => flip(setBriefs, id), []);
  const toggleScreen = useCallback((id: string) => flip(setScreens, id), []);

  return { briefs, screens, off, brief, screen, toggleBrief, toggleScreen };
}

export type Assist = ReturnType<typeof useAssist>;

/** Who wrote it: the model, unless the server says another hand did (then the line does not claim Claude). */
function writtenByLine(by: string | null): string {
  return !by || /claude|model|llm/i.test(by) ? "Scris de Claude din datele cererii" : "Scris automat din datele cererii";
}

function briefText(brand: string, b: LeadBrief): string {
  const lines = [`Rezumat pentru echipa de parteneriate: ${brand}`, ""];
  if (b.summary) lines.push(b.summary, "");
  if (b.points.length) lines.push("De știut:", ...b.points.map((p) => `- ${p}`), "");
  if (b.questions.length) lines.push("De întrebat brandul:", ...b.questions.map((q) => `- ${q}`), "");
  if (b.note) lines.push(b.note);
  lines.push(`${writtenByLine(b.writtenBy)}.`);
  return lines.join("\n");
}

/** "Pregătește rezumatul pentru echipă" on a big campaign, and the summary under it. */
export function LeadBriefBlock({ sale, brand, assist }: { sale: Sale; brand: string; assist: Assist }) {
  const id = sale.sale_id;
  const a = assist.briefs[id];
  const panelRef = useRef<HTMLDivElement>(null);
  const [copied, setCopied] = useState("");
  const panelId = `cn-brief-${id}`;

  useEffect(() => {
    if (!copied) return;
    const t = window.setTimeout(() => setCopied(""), 4000);
    return () => window.clearTimeout(t);
  }, [copied]);

  if (assist.off.brief) return null;
  const busy = a?.phase === "busy";
  const data = a?.data ?? null;

  const selectPanel = () => {
    const el = panelRef.current;
    const sel = window.getSelection();
    if (!el || !sel) return;
    const range = document.createRange();
    range.selectNodeContents(el);
    sel.removeAllRanges();
    sel.addRange(range);
  };

  const copy = () => {
    if (!data) return;
    const text = briefText(brand, data);
    const fallback = () => {
      selectPanel();
      setCopied("Copierea automată nu merge aici. Textul e selectat: copiază-l cu Ctrl+C sau Cmd+C.");
    };
    if (!navigator.clipboard?.writeText) {
      fallback();
      return;
    }
    navigator.clipboard.writeText(text).then(() => setCopied("Copiat"), fallback);
  };

  return (
    <div className="cn-assist-wrap">
      {data ? (
        <button
          type="button"
          className="cn-btn cn-btn--small"
          aria-expanded={a?.open ?? false}
          aria-controls={panelId}
          onClick={() => assist.toggleBrief(id)}
        >
          {a?.open ? "Ascunde rezumatul" : "Arată rezumatul"}
        </button>
      ) : (
        <button type="button" className="cn-btn cn-btn--small" disabled={busy} onClick={() => assist.brief(id)}>
          Pregătește rezumatul pentru echipă
        </button>
      )}

      <div className="cn-assist__status" aria-live="polite">
        {busy && <Busy>Claude pregătește rezumatul</Busy>}
        {a?.phase === "failed" && (
          <>
            <p>
              <span className="cn-strong">Rezumatul nu a putut fi pregătit.</span> {a.message}
            </p>
            <Retry onRetry={() => assist.brief(id)} />
          </>
        )}
      </div>

      {data && a?.open && (
        <div className="cn-assist" id={panelId}>
          <div ref={panelRef} className="cn-assist__text">
            {data.summary && <p className="cn-assist__summary">{data.summary}</p>}
            {data.points.length > 0 && (
              <>
                <h4 className="cn-label">De știut</h4>
                <ul className="cn-reasons">
                  {data.points.map((p, i) => (
                    <li key={i}>
                      <span className="cn-dot" aria-hidden="true" />
                      <span>{p}</span>
                    </li>
                  ))}
                </ul>
              </>
            )}
            {data.questions.length > 0 && (
              <>
                <h4 className="cn-label">De întrebat brandul</h4>
                <ul className="cn-reasons">
                  {data.questions.map((q, i) => (
                    <li key={i}>
                      <span className="cn-dot" aria-hidden="true" />
                      <span>{q}</span>
                    </li>
                  ))}
                </ul>
              </>
            )}
            {data.note && <p className="cn-small">{data.note}</p>}
            <p className="cn-small">{writtenByLine(data.writtenBy)}</p>
          </div>
          <div className="cn-assist__btns">
            <button type="button" className="cn-btn cn-btn--small" onClick={copy}>
              Copiază rezumatul
            </button>
            <button type="button" className="cn-btn cn-btn--small" disabled={busy} onClick={() => assist.brief(id)}>
              Pregătește din nou
            </button>
          </div>
          <p className="cn-small" role="status">
            {copied}
          </p>
        </div>
      )}
    </div>
  );
}

/** The model's warning about the ad, once it has looked: shown as a clear notice above the decide buttons. */
export function screenWarning(assist: Assist, saleId: string): string | null {
  if (assist.off.screen) return null;
  return assist.screens[saleId]?.data?.warning ?? null;
}

/** "Ce vede Claude în reclamă" on a waiting request, and what it saw. `withWarning` also shows the warning here
 *  (the stage, where nothing may sit above the decide buttons). */
export function AdScreenBlock({ sale, assist, withWarning }: { sale: Sale; assist: Assist; withWarning: boolean }) {
  const id = sale.sale_id;
  if (assist.off.screen) return null;
  const a = assist.screens[id];
  const busy = a?.phase === "busy";
  const data = a?.data ?? null;
  const panelId = `cn-screen-${id}`;
  const seen = data ? data.seen.map((c) => c.label ?? categoryLabel(c.id)).filter((l) => l && l !== "—") : [];

  return (
    <div className="cn-assist-wrap">
      {data ? (
        <button
          type="button"
          className="cn-btn cn-btn--small"
          aria-expanded={a?.open ?? false}
          aria-controls={panelId}
          onClick={() => assist.toggleScreen(id)}
        >
          {a?.open ? "Ascunde ce vede Claude" : "Ce vede Claude în reclamă"}
        </button>
      ) : (
        <button type="button" className="cn-btn cn-btn--small" disabled={busy} onClick={() => assist.screen(id)}>
          Ce vede Claude în reclamă
        </button>
      )}

      <div className="cn-assist__status" aria-live="polite">
        {busy && <Busy>Claude se uită la reclamă</Busy>}
        {a?.phase === "failed" && (
          <>
            <p>
              <span className="cn-strong">Reclama nu a putut fi descrisă.</span> {a.message}
            </p>
            <Retry onRetry={() => assist.screen(id)} />
          </>
        )}
      </div>

      {withWarning && data?.warning && <p className="cn-warn">{data.warning}</p>}

      {data && a?.open && (
        <div className="cn-assist" id={panelId}>
          {data.checked === false ? (
            <p className="cn-muted">{data.note ?? "Reclama nu a fost privită."}</p>
          ) : (
            <>
              {data.summary && <p className="cn-assist__summary">{data.summary}</p>}
              {seen.length > 0 && (
                <p>
                  <span className="cn-strong">Categorii sensibile văzute:</span> {seen.join(", ")}
                </p>
              )}
              {data.note && <p className="cn-small">{data.note}</p>}
              <p className="cn-small">Descriere scrisă de Claude din cadrele reclamei.</p>
            </>
          )}
        </div>
      )}
    </div>
  );
}
