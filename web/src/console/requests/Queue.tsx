// "Așteaptă acordul": every request with status pending_approval (read on its own, GET /api/sales?status=...),
// oldest first like an inbox, each with how long it has waited, why it waits, its montage, "Aprobă", "Refuză"
// (one press, five seconds to take it back) and the tick "Ține minte pentru {brand}", which validates or blocks
// the brand on all the songs of the song's first credited artist. In stage mode (the projector) the newest request
// comes first and is marked "nouă", with its buttons right under its name.

import { useEffect, useId, useRef, useState } from "react";
import type { CatalogueSong, Sale } from "../data";
import { DASH, fmtInt, fmtMoney, fmtWhen, kindLabel, plural, waitedLabel } from "../words";
import type { ActKind, ActNote, ActState, Decide } from "./actions";
import { AdScreenBlock, screenWarning } from "./Assist";
import type { Assist } from "./Assist";
import { ClipPlayer, clipUrl } from "./Clip";
import { describeUse, firstArtist, saleCategory, songArtist, songTitle } from "./describe";
import { Busy, NARROW, Notice, Retry, useMedia, useNow, useReducedMotion } from "./ui";

const SENDING: Record<ActKind, string> = {
  approve: "Salvăm aprobarea",
  refuse: "Salvăm refuzul",
  revoke: "Retragem draftul",
};

const FAILED: Record<ActKind, string> = {
  approve: "Aprobarea nu a ajuns la server.",
  refuse: "Refuzul nu a ajuns la server.",
  revoke: "Draftul nu a fost retras.",
};

/** A waiting request in stage mode counts as new for this long after it arrived. */
const NEW_FOR_MS = 60 * 60_000;

/** "piesele lui INNA", or "piesele artistului" when the credit is unknown. */
const songsOf = (artist: string | null) => (artist ? `piesele lui ${artist}` : "piesele artistului");

/** The words for the last thing that happened to a request (the queue's line and the page's live region). */
export function noteText(n: ActNote): string {
  const brand = n.before.customer_name ?? "cererea";
  const songs = songsOf(firstArtist(n.before.artist));
  const draft = n.after?.licence_id ? ` Draft ${n.after.licence_id} emis.` : "";
  if (n.kind === "gone") return `Cererea a fost deja decisă: ${brand}.`;
  if (n.kind === "approve") {
    return n.remember
      ? `Aprobată. Brandul ${brand} e validat pentru ${songs}.${draft}`
      : `Aprobată: ${brand}.${draft || " Draftul a fost emis."}`;
  }
  if (n.kind === "refuse") return n.remember ? `Refuzată. Brandul ${brand} e blocat pentru ${songs}.` : `Refuzată: ${brand}.`;
  return `Draftul ${n.after?.licence_id ?? n.before.licence_id ?? ""} pentru ${brand} a fost retras.`;
}

export interface DecideHandlers {
  /** "Aprobă" or "Refuză" ("Refuză" opens the five-second window). */
  onDecide: (sale: Sale, kind: Decide, remember: boolean) => void;
  /** "Anulează" inside the window. */
  onCancel: (saleId: string) => void;
  /** "Încearcă din nou" after a failure: sent at once. */
  onResend: (sale: Sale, kind: Decide, remember: boolean) => void;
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
  handlers,
  note,
  artist,
  stage,
  assist,
}: {
  items: Sale[] | null;
  loading: boolean;
  failed: boolean;
  stale: boolean;
  onRetry: () => void;
  retrying: boolean;
  songs: Map<string, CatalogueSong>;
  acts: Record<string, ActState>;
  handlers: DecideHandlers;
  note: ActNote | null;
  artist: string | null;
  stage: boolean;
  assist: Assist;
}) {
  const headingRef = useRef<HTMLHeadingElement>(null);
  const now = useNow(30_000);
  const shownNote = note && note.kind !== "revoke" ? note : null;

  // A card that leaves the queue takes the focus with it; it lands on the heading (no ring: theme.css).
  useEffect(() => {
    if (!shownNote) return;
    const t = window.setTimeout(() => {
      const a = document.activeElement;
      if (!a || a === document.body || !document.contains(a)) headingRef.current?.focus();
    }, 0);
    return () => window.clearTimeout(t);
  }, [shownNote]);

  // Oldest first, like an inbox; on the stage the newest first, and without the seeded example rows: the
  // projector shows only what the room just did.
  const sorted = items
    ? (stage ? items.filter((s) => !s.seed) : [...items]).sort((a, b) => {
        const d = (a.created_at ?? "").localeCompare(b.created_at ?? "");
        return stage ? -d : d;
      })
    : null;
  const n = sorted?.length ?? 0;
  const first = sorted?.[0];
  const newestIsNew =
    stage && first?.created_at ? now - new Date(first.created_at).getTime() < NEW_FOR_MS : false;

  return (
    <section className="cn-section cn-queue" aria-labelledby="cn-queue-h">
      <div className="cn-section__head">
        <div>
          <h2 id="cn-queue-h" ref={headingRef} tabIndex={-1}>
            Așteaptă acordul
          </h2>
          <p className="cn-sub">
            {sorted && n > 0
              ? `${fmtInt(n)} ${plural(n, "cerere așteaptă", "cereri așteaptă", "de cereri așteaptă")}${artist ? ` pentru piesele cu ${artist}` : ""}, ${stage ? "cea mai nouă prima" : "cea mai veche prima"}. „Aprobă” emite un draft, „Refuză” închide cererea.`
              : "Categoriile pe „Doar cu acord” și piesele cu drepturile de verificat ajung aici."}
          </p>
        </div>
      </div>

      {/* Screen readers hear this from the page's own live region; here it is only shown. */}
      {shownNote && (
        <p className={`cn-done${shownNote.kind === "gone" ? " cn-done--gone" : ""}`}>
          <span className="cn-dot" aria-hidden="true" />
          <span>
            {noteText(shownNote)} <span className="cn-muted">La {fmtWhen(shownNote.at)}.</span>
            {shownNote.after?.brand_note && <span className="cn-small">{shownNote.after.brand_note}</span>}
          </span>
        </p>
      )}

      {stale && sorted && (
        <Notice>
          <p>Lista nu s-a actualizat la ultima încercare. Cererile de mai jos sunt ultimele primite.</p>
        </Notice>
      )}
      {loading && (
        <Notice>
          <p role="status">Încărcăm cererile care așteaptă acordul.</p>
        </Notice>
      )}
      {!sorted && failed && (
        <Notice>
          <p>Cererile nu au putut fi citite de la server.</p>
          <Retry onRetry={onRetry} retrying={retrying} />
        </Notice>
      )}
      {sorted && n === 0 && (
        <Notice>
          <p>Nicio cerere nu așteaptă.</p>
        </Notice>
      )}
      {sorted && n > 0 && (
        <ul className="cn-cards" aria-label="Cereri care așteaptă acordul">
          {sorted.map((s, i) => (
            <QueueCard
              key={s.sale_id}
              sale={s}
              songs={songs}
              act={acts[s.sale_id] ?? null}
              handlers={handlers}
              now={now}
              stage={stage}
              isNew={i === 0 && newestIsNew}
              assist={assist}
            />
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
  handlers,
  now,
  stage,
  isNew,
  assist,
}: {
  sale: Sale;
  songs: Map<string, CatalogueSong>;
  act: ActState | null;
  handlers: DecideHandlers;
  now: number;
  stage: boolean;
  isNew: boolean;
  assist: Assist;
}) {
  const brand = sale.customer_name ?? DASH;
  const title = songTitle(sale, songs);
  const credit = songArtist(sale, songs);
  const use = describeUse(sale);
  const waited = waitedLabel(sale.created_at, now);
  // On a phone the decision comes first, before the montage, as on the stage (the DOM order, so focus follows it).
  const narrow = useMedia(NARROW);
  const first = stage || narrow;

  // On the stage nothing may sit above the decide buttons: the warning opens below them, with the description.
  const decide = (
    <DecideControls
      sale={sale}
      act={act}
      handlers={handlers}
      brand={brand}
      artist={firstArtist(credit)}
      warning={stage ? null : screenWarning(assist, sale.sale_id)}
    />
  );
  const screen = <AdScreenBlock sale={sale} assist={assist} withWarning={stage} />;

  return (
    <li id={`cn-card-${sale.sale_id}`} tabIndex={-1} className={`cn-card${isNew ? " cn-card--new" : ""}`}>
      {!narrow && <ClipPlayer src={clipUrl(sale)} title={`${brand}, ${title}`} autoPlay />}
      <div className="cn-card__body">
        <div className="cn-card__head">
          {isNew && (
            <span className="cn-new">
              <span className="cn-dot" aria-hidden="true" />
              nouă
            </span>
          )}
          <h3 className="cn-card__brand">{brand}</h3>
          <p className="cn-small">
            {kindLabel(sale.customer_kind)} · cerută la <span className="cn-num cn-plain">{fmtWhen(sale.created_at)}</span>
          </p>
          {waited && <p className="cn-wait cn-num">{waited}</p>}
        </div>

        {first && decide}
        {stage && screen}
        {narrow && <ClipPlayer src={clipUrl(sale)} title={`${brand}, ${title}`} autoPlay />}

        <dl className="cn-facts cn-card__facts">
          <div>
            <dt>Categorie</dt>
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
            <dt>Preț</dt>
            <dd>
              {sale.price ? (
                <span className="cn-num cn-nowrap cn-strong">{fmtMoney(sale.price.amount, sale.price.currency)}</span>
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

        {!stage && screen}
        {!first && decide}
      </div>
    </li>
  );
}

/** "Aprobă" and "Refuză" for one waiting request, the tick that remembers the brand, the five-second window after
 *  "Refuză", what is being saved, and what went wrong. The queue card and an opened row use the same controls. */
export function DecideControls({
  sale,
  act,
  handlers,
  brand,
  artist,
  warning = null,
}: {
  sale: Sale;
  act: ActState | null;
  handlers: DecideHandlers;
  brand: string;
  /** The song's first credited artist: a remembered brand covers all of their songs. */
  artist: string | null;
  /** What the model saw in the ad that needs a second look, shown above the buttons. */
  warning?: string | null;
}) {
  const reduced = useReducedMotion();
  const tickId = useId();
  const [tick, setTick] = useState(false);
  // Only a request from an account can be remembered, and not one that waits only for the rights check.
  const canRemember = sale.identity === "account" && sale.decision?.rule !== "rights";
  const remember = canRemember && tick;
  const refuseRef = useRef<HTMLButtonElement>(null);
  const undoRef = useRef<HTMLButtonElement>(null);
  const mine = act && act.kind !== "revoke" ? act : null;
  const phase = mine?.phase ?? null;
  const prev = useRef(phase);
  // The same request can show these controls twice (its queue card and its opened row): only the place where
  // "Refuză" or "Anulează" was pressed moves the focus and speaks.
  const pressedHere = useRef(false);
  const [said, setSaid] = useState("");

  // The rule for this category is now "Niciodată" (rule_now), or the server said so on the last press.
  const ruleNever = sale.rule_now === "refused";
  const blocked = phase === "blocked" ? mine : null;
  const approveOff = ruleNever || (!!blocked && blocked.kind === "approve");

  const undoBlocks = !!mine?.remember;

  // Focus follows the press: onto "Anulează" when the window opens, back onto "Refuză" when it is cancelled.
  // The countdown is announced once, politely.
  useEffect(() => {
    const was = prev.current;
    prev.current = phase;
    if (phase === "undo" && was !== "undo") {
      if (!pressedHere.current) return;
      undoRef.current?.focus();
      setSaid(
        `Refuzăm cererea ${brand}${undoBlocks ? " și blocăm brandul" : ""} în 5 secunde. „Anulează” o păstrează.`,
      );
      return;
    }
    if (was === "undo" && phase !== "undo") {
      setSaid("");
      if (phase === null && pressedHere.current) {
        const a = document.activeElement;
        if (!a || a === document.body || !document.contains(a)) refuseRef.current?.focus();
      }
      pressedHere.current = false;
    }
  }, [phase, brand, undoBlocks]);

  const failed = phase === "failed" ? mine : null;
  const sending = phase === "sending";

  return (
    <div className="cn-decide">
      {warning && <p className="cn-warn">{warning}</p>}
      {ruleNever && (
        <p className="cn-rulenow">
          <span className="cn-strong">Regula artistului este acum „Niciodată”.</span> Cererea nu mai poate fi aprobată;
          o poți refuza.
        </p>
      )}

      {phase === "undo" ? (
        <div className="cn-undo">
          <p className="cn-undo__text">
            <span className="cn-strong">{undoBlocks ? "Refuzăm cererea și blocăm brandul…" : "Refuzăm cererea…"}</span>
            {!reduced && <span className="cn-undo__bar" aria-hidden="true" />}
          </p>
          <button
            ref={undoRef}
            type="button"
            className="cn-btn"
            onClick={() => {
              pressedHere.current = true;
              handlers.onCancel(sale.sale_id);
            }}
            onKeyDown={(e) => {
              if (e.key !== "Escape") return;
              pressedHere.current = true;
              handlers.onCancel(sale.sale_id);
            }}
          >
            Anulează
          </button>
        </div>
      ) : (
        <div className="cn-decide__btns">
          <button
            type="button"
            className="cn-btn cn-btn--go"
            disabled={sending || approveOff}
            onClick={() => handlers.onDecide(sale, "approve", remember)}
          >
            {remember ? "Aprobă și validează brandul" : "Aprobă"}
          </button>
          <button
            ref={refuseRef}
            type="button"
            className="cn-btn"
            disabled={sending}
            onClick={() => {
              pressedHere.current = true;
              handlers.onDecide(sale, "refuse", remember);
            }}
          >
            {remember ? "Refuză și blochează brandul" : "Refuză"}
          </button>
        </div>
      )}
      <p className="cn-small">
        Decizi în numele {artist ? `lui ${artist}` : "artistului"}. Decizia apare și în consola artistului.
      </p>

      {canRemember && (
        <label className="cn-tick" htmlFor={tickId}>
          <input
            id={tickId}
            type="checkbox"
            checked={tick}
            disabled={sending || phase === "undo"}
            onChange={(e) => setTick(e.target.checked)}
          />
          <span>
            Ține minte pentru {brand}
            <span className="cn-small">
              De acum, cererile {brand} pentru {songsOf(artist)} se aprobă automat în categoriile pe „Doar cu acord”.
              „Niciodată” rămâne refuz.
            </span>
          </span>
        </label>
      )}

      <p className="cn-sr" aria-live="polite">
        {said}
      </p>
      <div className="cn-act" aria-live="polite">
        {sending && mine && <Busy>{SENDING[mine.kind]}</Busy>}
        {failed && (
          <>
            <p>
              <span className="cn-strong">{FAILED[failed.kind]}</span> {failed.message}
            </p>
            <Retry onRetry={() => handlers.onResend(sale, failed.kind as Decide, failed.remember)} />
          </>
        )}
        {blocked?.message && <p>{blocked.message}</p>}
      </div>
    </div>
  );
}

export { SENDING, FAILED };
