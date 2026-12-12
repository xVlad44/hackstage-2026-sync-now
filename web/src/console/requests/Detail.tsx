// A request opened in the list: its montage, its trail (GET /api/sales/{sale_id} -> events, oldest first), who
// decided it, and what can still be done: "Aprobă" / "Refuză" on a waiting request (the same controls as the
// queue card) and "Retrage draftul" on an issued draft (two presses, the second confirms in place; no dialog).
// Under them, across the whole width, the draft's platform steps (Clearance.tsx) when the sale carries them.

import { useEffect, useId, useRef, useState } from "react";
import { licencePageUrl } from "../../api";
import { eventsFromSale } from "../data";
import type { CatalogueSong, Sale, SaleDecision, SaleDetail, SaleEvent, Source } from "../data";
import { DASH, byLabel, decidedByText, fmtMoney, fmtWhen, lowerFirst, secondsLabel } from "../words";
import type { ActState } from "./actions";
import { AdScreenBlock, screenWarning } from "./Assist";
import type { Assist } from "./Assist";
import { ClearanceBlock } from "./Clearance";
import { ClipPlayer, clipUrl } from "./Clip";
import { firstArtist, songArtist, songTitle } from "./describe";
import { DecideControls, FAILED, SENDING } from "./Queue";
import { SplitCell, splitParts } from "./Split";
import type { DecideHandlers } from "./Queue";
import { Busy, NewTabIcon, Notice, Retry, StatusChip } from "./ui";

type Load = { phase: "loading" | "ok" | "failed"; detail: SaleDetail | null };

export function SaleDetailPanel({
  id,
  sale,
  source,
  songs,
  act,
  onRevoke,
  handlers,
  gone,
  assist,
}: {
  id: string;
  sale: Sale;
  source: Source;
  songs: Map<string, CatalogueSong>;
  act: ActState | null;
  onRevoke: (sale: Sale) => void;
  handlers: DecideHandlers;
  /** Someone else decided first (409); the list is being read again. */
  gone: boolean;
  assist: Assist;
}) {
  const [load, setLoad] = useState<Load>({ phase: "loading", detail: null });
  const [attempt, setAttempt] = useState(0);
  const sideRef = useRef<HTMLDivElement>(null);
  const lastStatus = useRef(sale.status);

  // After a decision or a withdrawal the button is gone; if focus was on it, it lands on the facts beside the
  // trail (a programmatic target: no ring).
  useEffect(() => {
    if (lastStatus.current === sale.status) return;
    lastStatus.current = sale.status;
    const a = document.activeElement;
    if (!a || a === document.body || !document.contains(a)) sideRef.current?.focus();
  }, [sale.status]);

  // Read the trail when the row opens, again when its status or a platform step changes, and on a retry.
  const steps = sale.clearance?.items.map((i) => i.status ?? "").join(",") ?? "";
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
  }, [source, sale.sale_id, sale.status, steps, attempt]);

  const served = load.detail?.events.length ? load.detail.events : null;
  const firstLoad = load.phase === "loading" && !load.detail;
  const brand = sale.customer_name ?? DASH;
  const title = songTitle(sale, songs);
  const waiting = sale.status === "pending_approval";
  const decided = sale.status !== "pending_approval" && sale.status !== "lead";
  const who = decided ? sale.decision?.by_label ?? decidedByText(sale.decision?.by ?? null) : null;
  const decidedAt = sale.decided_at ?? sale.decision?.at ?? null;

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
        {served && <Timeline events={served} decision={sale.decision} />}
        {!served && !firstLoad && (
          <>
            {load.phase === "ok" && <p className="cn-small">Serverul nu are pașii acestei cereri. Ce știe rândul:</p>}
            <Timeline events={eventsFromSale(sale)} decision={sale.decision} />
          </>
        )}
      </div>

      <div className="cn-detail__side" ref={sideRef} tabIndex={-1} aria-label={`Starea cererii ${brand}`}>
        <StatusChip sale={sale} />
        <dl className="cn-facts cn-facts--one">
          <div>
            <dt>Cerută la</dt>
            <dd className="cn-num cn-plain">{fmtWhen(sale.created_at)}</dd>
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
              <dt>Preț</dt>
              <dd>
                <span className="cn-num">{fmtMoney(sale.price.amount, sale.price.currency)}</span>
              </dd>
            </div>
          )}
          {splitParts(sale.split).length > 0 && sale.status !== "lead" && sale.status !== "refused" && (
            <div>
              <dt>Împărțire</dt>
              <dd>
                <SplitCell split={sale.split} price={sale.price} />
                {sale.split_note && <span className="cn-small">{sale.split_note}</span>}
              </dd>
            </div>
          )}
          {secondsLabel(sale.seconds_to_draft) && (
            <div>
              <dt>Până la draft</dt>
              <dd>
                <span className="cn-num">{secondsLabel(sale.seconds_to_draft)}</span>
                <span className="cn-small">de la începutul filmării</span>
              </dd>
            </div>
          )}
          {who && (
            <div>
              <dt>Cine a decis</dt>
              <dd>
                {who}
                {(sale.decision?.by === "label" || sale.decision?.by === "artist") && decidedAt && (
                  <span className="cn-small cn-num cn-plain">{fmtWhen(decidedAt)}</span>
                )}
              </dd>
            </div>
          )}
          {sale.status === "revoked" && (
            <div>
              <dt>Draft retras</dt>
              <dd>
                <span className="cn-num cn-plain">{fmtWhen(sale.revoked_at)}</span>
                {sale.revoked_by && <span className="cn-small">{byLabel(sale.revoked_by)}</span>}
              </dd>
            </div>
          )}
        </dl>
        {waiting && gone && <p className="cn-gone">Cererea a fost deja decisă. Lista se actualizează.</p>}
        {waiting && !gone && <AdScreenBlock sale={sale} assist={assist} withWarning={false} />}
        {waiting && !gone && (
          <DecideControls
            warning={screenWarning(assist, sale.sale_id)}
            sale={sale}
            act={act}
            handlers={handlers}
            brand={brand}
            artist={firstArtist(songArtist(sale, songs))}
          />
        )}
        {sale.status === "draft_issued" && <RevokeControl sale={sale} act={act} onRevoke={onRevoke} />}
      </div>

      <ClearanceBlock sale={sale} source={source} />
    </div>
  );
}

const DECISION_KINDS = new Set(["approved", "refused"]);
const PERSON_KINDS = new Set(["approved", "refused", "brand_validated", "brand_blocked", "draft_issued"]);

/** What a step says and who did it. A request a person decided follows `decision.by` (and the engine's
 *  `decision.by_label` when it sends one); a decision step that names nobody says where it happened. */
function stepWords(e: SaleEvent, decision: SaleDecision | null): { label: string; by: string | null } {
  const label = e.label ?? e.kind;
  const person = decision?.by === "label" || decision?.by === "artist" ? decision.by : null;
  const personStep = PERSON_KINDS.has(e.kind) && (e.by === "label" || e.by === "artist" || !e.by);
  const by = person && personStep ? person : e.by;
  if (DECISION_KINDS.has(e.kind) && person && personStep && decision?.by_label) {
    return { label, by: lowerFirst(decision.by_label) };
  }
  const phrase = byLabel(by);
  if (DECISION_KINDS.has(e.kind) && !phrase) {
    return { label: e.kind === "approved" ? "Aprobată în consolă" : "Refuzată în consolă", by: null };
  }
  return { label, by: phrase };
}

export function Timeline({ events, decision = null }: { events: SaleEvent[]; decision?: SaleDecision | null }) {
  // A draft issued because the brand is validated carries the engine's own line for it.
  const brandLine = decision?.rule === "brand_approved" ? decision.customer_line : null;
  return (
    <ol className="cn-trail">
      {events.map((e, i) => {
        const w = stepWords(e, decision);
        const extra = brandLine && e.kind === "draft_issued" && brandLine !== e.text ? brandLine : null;
        return (
          <li key={`${e.kind}-${i}`} className="cn-trail__step">
            <span className="cn-trail__time cn-num cn-plain">{fmtWhen(e.at)}</span>
            <span className="cn-trail__dot" aria-hidden="true" />
            <div className="cn-trail__what">
              <span className="cn-strong">{w.label}</span>
              {w.by && <span className="cn-muted">, {w.by}</span>}
              {e.text && <span className="cn-trail__text">{e.text}</span>}
              {extra && <span className="cn-trail__text">{extra}</span>}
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
  const blocked = mine?.phase === "blocked" ? mine : null;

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
  if (blocked) {
    return (
      <div className="cn-revoke" aria-live="polite">
        <p>{blocked.message}</p>
      </div>
    );
  }

  return (
    <div className="cn-revoke">
      <div className="cn-revoke__row">
        <button
          type="button"
          className={`cn-btn${armed ? " cn-btn--ink" : ""}`}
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
          {armed ? "Da, retrage draftul" : "Retrage draftul"}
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
          `„Da, retrage draftul” retrage draftul ${sale.licence_id ?? ""}. Pagina lui va spune că a fost retras; numărul rămâne ocupat.`
        ) : (
          "Clientul vede pe pagina draftului că a fost retras."
        )}
      </p>
    </div>
  );
}
