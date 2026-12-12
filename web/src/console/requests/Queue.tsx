// "Așteaptă acordul": every request with status pending_approval, clip first, with "Aprobă", "Refuză" and the
// tick that remembers the brand (POST /api/sales/{sale_id}/decision).

import { useEffect, useId, useRef, useState } from "react";
import type { CatalogueSong, Sale } from "../data";
import { DASH, fmtInt, fmtMoney, fmtTime, kindLabel, plural } from "../words";
import type { ActDone, ActKind, ActState } from "./actions";
import { ClipPlayer, clipUrl } from "./Clip";
import { describeUse, saleCategory, songArtist, songTitle } from "./describe";
import { Busy, Notice, Retry } from "./ui";

const SENDING: Record<ActKind, string> = {
  approve: "Se trimite aprobarea",
  refuse: "Se trimite refuzul",
  revoke: "Se retrage draftul",
};

const FAILED: Record<ActKind, string> = {
  approve: "Aprobarea nu a ajuns la server.",
  refuse: "Refuzul nu a ajuns la server.",
  revoke: "Draftul nu a fost retras.",
};

function doneText(d: ActDone): string | null {
  const brand = d.before.customer_name ?? "cererea";
  if (d.kind === "approve") {
    return d.after.licence_id ? `Aprobată: ${brand}. Draft ${d.after.licence_id} emis.` : `Aprobată: ${brand}. Draftul a fost emis.`;
  }
  if (d.kind === "refuse") return `Refuzată: ${brand}.`;
  return null;
}

export function QueueSection({
  items,
  loading,
  failed,
  stale,
  onRetry,
  retrying,
  songs,
  acts,
  onDecide,
  done,
  artist,
}: {
  items: Sale[] | null;
  loading: boolean;
  failed: boolean;
  stale: boolean;
  onRetry: () => void;
  retrying: boolean;
  songs: Map<string, CatalogueSong>;
  acts: Record<string, ActState>;
  onDecide: (sale: Sale, kind: "approve" | "refuse", remember: boolean) => void;
  done: ActDone | null;
  artist: string | null;
}) {
  const headingRef = useRef<HTMLHeadingElement>(null);
  const lastDone = done && done.kind !== "revoke" ? done : null;
  const confirmation = lastDone ? doneText(lastDone) : null;

  // A decided card leaves the list; if focus was on it, it lands on the heading instead of the page top.
  useEffect(() => {
    if (!lastDone) return;
    const t = window.setTimeout(() => {
      const a = document.activeElement;
      if (!a || a === document.body || !document.contains(a)) headingRef.current?.focus();
    }, 0);
    return () => window.clearTimeout(t);
  }, [lastDone]);

  const n = items?.length ?? 0;
  return (
    <section className="cn-section cn-queue" aria-labelledby="cn-queue-h">
      <div className="cn-section__head">
        <div>
          <h2 id="cn-queue-h" ref={headingRef} tabIndex={-1}>
            Așteaptă acordul
          </h2>
          <p className="cn-sub">
            {items
              ? n === 0
                ? "Industriile pe „Doar cu acord” și piesele cu drepturile de verificat ajung aici."
                : `${fmtInt(n)} ${plural(n, "cerere așteaptă", "cereri așteaptă", "de cereri așteaptă")}${artist ? ` pentru piesele cu ${artist}` : ""}. „Aprobă” emite un draft, „Refuză” închide cererea.`
              : "Industriile pe „Doar cu acord” și piesele cu drepturile de verificat ajung aici."}
          </p>
        </div>
      </div>

      {/* Screen readers hear this from the page's own live region; here it is only shown. */}
      {confirmation && (
        <p className="cn-done">
          <span className="cn-dot" aria-hidden="true" />
          <span>
            {confirmation} <span className="cn-muted">La {fmtTime(lastDone?.at ?? null)}.</span>
          </span>
        </p>
      )}

      {stale && items && (
        <Notice>
          <p>Lista nu s-a actualizat la ultima încercare. Cererile de mai jos sunt ultimele primite.</p>
        </Notice>
      )}
      {loading && (
        <Notice>
          <p role="status">Încărcăm cererile care așteaptă acordul.</p>
        </Notice>
      )}
      {!items && failed && (
        <Notice>
          <p>Cererile nu au putut fi citite de la server.</p>
          <Retry onRetry={onRetry} retrying={retrying} />
        </Notice>
      )}
      {items && n === 0 && (
        <Notice>
          <p>Nicio cerere nu așteaptă.</p>
        </Notice>
      )}
      {items && n > 0 && (
        <ul className="cn-cards" aria-label="Cereri care așteaptă acordul">
          {items.map((s) => (
            <QueueCard key={s.sale_id} sale={s} songs={songs} act={acts[s.sale_id] ?? null} onDecide={onDecide} />
          ))}
        </ul>
      )}
    </section>
  );
}

function QueueCard({
  sale,
  songs,
  act,
  onDecide,
}: {
  sale: Sale;
  songs: Map<string, CatalogueSong>;
  act: ActState | null;
  onDecide: (sale: Sale, kind: "approve" | "refuse", remember: boolean) => void;
}) {
  const [remember, setRemember] = useState(false);
  const tickId = useId();
  const brand = sale.customer_name ?? DASH;
  const title = songTitle(sale, songs);
  const credit = songArtist(sale, songs);
  const use = describeUse(sale);
  const sending = act?.phase === "sending";
  const failed = act?.phase === "failed" && act.kind !== "revoke" ? act : null;

  return (
    <li className="cn-card">
      <ClipPlayer src={clipUrl(sale)} title={`${brand}, ${title}`} autoPlay />
      <div className="cn-card__body">
        <div>
          <h3 className="cn-card__brand">{brand}</h3>
          <p className="cn-small">
            {kindLabel(sale.customer_kind)} · cerută la <span className="cn-num">{fmtTime(sale.created_at)}</span>
            {sale.seed ? " · rând de exemplu" : ""}
          </p>
        </div>

        <dl className="cn-facts">
          <div>
            <dt>Industrie</dt>
            <dd>{saleCategory(sale)}</dd>
          </div>
          <div>
            <dt>Piesa</dt>
            <dd>
              {title}
              {credit && <span className="cn-small">{credit}</span>}
            </dd>
          </div>
          <div>
            <dt>Preț exemplu</dt>
            <dd>
              {sale.price ? (
                <>
                  <span className="cn-num cn-strong">{fmtMoney(sale.price.amount, sale.price.currency)}</span> exemplu
                </>
              ) : (
                DASH
              )}
              <span className="cn-small">
                {use.main}
                {use.detail ? ` · ${use.detail}` : ""}
              </span>
            </dd>
          </div>
        </dl>

        <div className="cn-why">
          <span className="cn-label">De ce așteaptă</span>
          <p>{sale.pending_reason ?? "Regula artistului cere acordul pentru această cerere."}</p>
        </div>

        <div className="cn-decide">
          <div className="cn-decide__btns">
            <button
              type="button"
              className="cn-btn cn-btn--go"
              disabled={sending}
              onClick={() => onDecide(sale, "approve", remember)}
            >
              Aprobă
            </button>
            <button type="button" className="cn-btn" disabled={sending} onClick={() => onDecide(sale, "refuse", remember)}>
              Refuză
            </button>
          </div>
          <label className="cn-tick" htmlFor={tickId}>
            <input
              id={tickId}
              type="checkbox"
              checked={remember}
              disabled={sending}
              onChange={(e) => setRemember(e.target.checked)}
            />
            <span>
              Validează brandul pentru viitor
              <span className="cn-small">Doar pentru piesa aceasta. Cu „Refuză”, brandul e blocat pe piesă.</span>
            </span>
          </label>
        </div>

        <div className="cn-act" aria-live="polite">
          {sending && act && <Busy>{SENDING[act.kind]}</Busy>}
          {failed && (
            <>
              <p>
                <span className="cn-strong">{FAILED[failed.kind]}</span> {failed.message}
              </p>
              <Retry onRetry={() => onDecide(sale, failed.kind as "approve" | "refuse", failed.remember)} />
            </>
          )}
        </div>
      </div>
    </li>
  );
}

export { SENDING, FAILED };
