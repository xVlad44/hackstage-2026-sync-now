// A request opened in the live list: its clip, its trail (GET /api/sales/{sale_id} -> events, oldest first)
// and, on an issued draft, "Retrage draftul" (two presses, the second confirms in place; no dialog).

import { useEffect, useId, useRef, useState } from "react";
import { licencePageUrl } from "../../api";
import { eventsFromSale } from "../data";
import type { CatalogueSong, Sale, SaleDetail, SaleEvent, Source } from "../data";
import { DASH, byLabel, fmtMoney, fmtTime, secondsLabel } from "../words";
import type { ActState } from "./actions";
import { ClipPlayer, clipUrl } from "./Clip";
import { songTitle } from "./describe";
import { FAILED, SENDING } from "./Queue";
import { Busy, NewTabIcon, Notice, Retry, StatusChip } from "./ui";

type Load = { phase: "loading" | "ok" | "failed"; detail: SaleDetail | null };

export function SaleDetailPanel({
  id,
  sale,
  source,
  songs,
  act,
  onRevoke,
}: {
  id: string;
  sale: Sale;
  source: Source;
  songs: Map<string, CatalogueSong>;
  act: ActState | null;
  onRevoke: (sale: Sale) => void;
}) {
  const [load, setLoad] = useState<Load>({ phase: "loading", detail: null });
  const [attempt, setAttempt] = useState(0);
  const sideRef = useRef<HTMLDivElement>(null);
  const lastStatus = useRef(sale.status);

  // After a withdrawal the button is gone; if focus was on it, it lands on the facts beside the trail.
  useEffect(() => {
    if (lastStatus.current === sale.status) return;
    lastStatus.current = sale.status;
    const a = document.activeElement;
    if (!a || a === document.body || !document.contains(a)) sideRef.current?.focus();
  }, [sale.status]);

  // Read the trail when the row opens, again when its status changes, and on a retry.
  useEffect(() => {
    let alive = true;
    setLoad((l) => ({ phase: "loading", detail: l.detail }));
    source
      .saleDetail(sale.sale_id)
      .then((d) => alive && setLoad({ phase: "ok", detail: d }))
      .catch(() => alive && setLoad((l) => ({ phase: "failed", detail: l.detail })));
    return () => {
      alive = false;
    };
  }, [source, sale.sale_id, sale.status, attempt]);

  const served = load.detail?.events.length ? load.detail.events : null;
  const firstLoad = load.phase === "loading" && !load.detail;
  const brand = sale.customer_name ?? DASH;
  const title = songTitle(sale, songs);

  return (
    <div className="cn-detail" id={id}>
      <ClipPlayer src={clipUrl(sale)} title={`${brand}, ${title}`} autoPlay />

      <div className="cn-detail__trail">
        <h3>Istoricul cererii</h3>
        {firstLoad && (
          <p className="cn-muted" role="status">
            Încărcăm istoricul cererii.
          </p>
        )}
        {load.phase === "failed" && (
          <Notice>
            <p>Istoricul nu a putut fi citit de la server. Mai jos e ce știe rândul.</p>
            <Retry onRetry={() => setAttempt((n) => n + 1)} />
          </Notice>
        )}
        {served && <Timeline events={served} />}
        {!served && !firstLoad && (
          <>
            {load.phase === "ok" && <p className="cn-small">Serverul nu a trimis pașii. Ce știe rândul:</p>}
            <Timeline events={eventsFromSale(sale)} />
          </>
        )}
      </div>

      <div className="cn-detail__side" ref={sideRef} tabIndex={-1} aria-label={`Starea cererii ${brand}`}>
        <StatusChip sale={sale} />
        <dl className="cn-facts cn-facts--one">
          <div>
            <dt>Cerută la</dt>
            <dd className="cn-num">{fmtTime(sale.created_at)}</dd>
          </div>
          {sale.licence_id && (
            <div>
              <dt>Draft</dt>
              <dd>
                <span className="cn-num">{sale.licence_id}</span>
                <a className="cn-textlink" href={licencePageUrl(sale.licence_id)} target="_blank" rel="noopener noreferrer">
                  Pagina draftului <NewTabIcon />
                  <span className="cn-sr"> (se deschide într-o filă nouă)</span>
                </a>
              </dd>
            </div>
          )}
          {sale.price && sale.status !== "lead" && sale.status !== "refused" && (
            <div>
              <dt>Preț exemplu</dt>
              <dd>
                <span className="cn-num">{fmtMoney(sale.price.amount, sale.price.currency)}</span> exemplu
              </dd>
            </div>
          )}
          {secondsLabel(sale.seconds_to_draft) && (
            <div>
              <dt>Până la draft</dt>
              <dd>
                <span className="cn-num">{secondsLabel(sale.seconds_to_draft)}</span>
                <span className="cn-small">de la începutul filmării, sau de la cerere când telefonul nu a trimis ora</span>
              </dd>
            </div>
          )}
          {sale.decision?.by === "label" && sale.decision.at && (
            <div>
              <dt>Decis în consolă</dt>
              <dd className="cn-num">{fmtTime(sale.decision.at)}</dd>
            </div>
          )}
          {sale.status === "revoked" && (
            <div>
              <dt>Draft retras</dt>
              <dd>
                <span className="cn-num">{fmtTime(sale.revoked_at)}</span>
                {sale.revoked_by && <span className="cn-small">{byLabel(sale.revoked_by)}</span>}
              </dd>
            </div>
          )}
        </dl>
        {sale.status === "draft_issued" && <RevokeControl sale={sale} act={act} onRevoke={onRevoke} />}
      </div>
    </div>
  );
}

export function Timeline({ events }: { events: SaleEvent[] }) {
  return (
    <ol className="cn-trail">
      {events.map((e, i) => {
        const by = byLabel(e.by);
        return (
          <li key={`${e.kind}-${i}`} className="cn-trail__step">
            <span className="cn-trail__time cn-num">{fmtTime(e.at)}</span>
            <span className="cn-trail__dot" aria-hidden="true" />
            <div className="cn-trail__what">
              <span className="cn-strong">{e.label ?? e.kind}</span>
              {by && <span className="cn-muted">, {by}</span>}
              {e.text && <span className="cn-trail__text">{e.text}</span>}
            </div>
          </li>
        );
      })}
    </ol>
  );
}

const ARM_MS = 8000;

function RevokeControl({ sale, act, onRevoke }: { sale: Sale; act: ActState | null; onRevoke: (sale: Sale) => void }) {
  const [armed, setArmed] = useState(false);
  const hintId = useId();
  const mine = act && act.kind === "revoke" ? act : null;
  const sending = mine?.phase === "sending";
  const failed = mine?.phase === "failed" ? mine : null;

  // The first press arms it; it disarms by itself after a few seconds, on Escape or on "Renunță".
  useEffect(() => {
    if (!armed) return;
    const t = window.setTimeout(() => setArmed(false), ARM_MS);
    return () => window.clearTimeout(t);
  }, [armed]);

  if (failed) {
    return (
      <div className="cn-revoke" aria-live="polite">
        <p>
          <span className="cn-strong">{FAILED.revoke}</span> {failed.message}
        </p>
        <Retry onRetry={() => onRevoke(sale)} />
      </div>
    );
  }

  return (
    <div className="cn-revoke">
      <div className="cn-revoke__row">
        <button
          type="button"
          className={`cn-btn${armed ? " cn-btn--go" : ""}`}
          disabled={sending}
          aria-describedby={hintId}
          onClick={() => {
            if (!armed) {
              setArmed(true);
              return;
            }
            setArmed(false);
            onRevoke(sale);
          }}
          onKeyDown={(e) => {
            if (e.key === "Escape") setArmed(false);
          }}
        >
          {armed ? "Apasă din nou ca să retragi" : "Retrage draftul"}
        </button>
        {armed && (
          <button type="button" className="cn-btn" onClick={() => setArmed(false)}>
            Renunță
          </button>
        )}
      </div>
      <p id={hintId} className="cn-small" aria-live="polite">
        {sending ? (
          <Busy>{SENDING.revoke}</Busy>
        ) : armed ? (
          `A doua apăsare retrage draftul ${sale.licence_id ?? ""}. Pagina lui va spune că a fost retras; numărul rămâne ocupat.`
        ) : (
          "Două apăsări: prima pregătește, a doua retrage."
        )}
      </p>
    </div>
  );
}
