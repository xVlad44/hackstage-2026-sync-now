// "Tocmai acum": the newest request of the last ten minutes, whatever happened to it, the moment the console's
// polling sees it, so a request decided on the spot (a draft issued at once) is seen arriving too. Seed rows never
// show. A new request replaces the strip's content with the page's arrival motion (sn-pop, off under reduced
// motion); the page's live region says "Cerere nouă: …" (arrivalText). A request that waits for approval is one
// line here (its card is right below, in the queue), without the montage.

import { useMemo } from "react";
import type { CatalogueSong, Sale } from "../data";
import { DASH, fmtMoney, statusText } from "../words";
import { ClipPlayer, clipUrl } from "./Clip";
import { saleCategory, songArtist, songTitle } from "./describe";
import { statusKind, useNow } from "./ui";

export const NOW_WINDOW_MS = 10 * 60_000;

/** What happened to the request, in the console's own words. */
export function outcomeText(s: Sale): string {
  const by = s.decision?.by ?? null;
  const rule = s.decision?.rule ?? null;
  switch (s.status) {
    case "draft_issued":
      if (by === "label") return "Aprobată de casa de discuri, draft emis";
      if (by === "artist") return "Aprobată de artist, draft emis";
      if (rule === "brand_approved") return "Emis pe loc, brand validat";
      return "Emis pe loc, regula artistului: Automat";
    case "pending_approval":
      return "Așteaptă acordul";
    case "refused":
      if (by === "label") return "Refuzată de casa de discuri";
      if (by === "artist") return "Refuzată de artist";
      if (rule === "brand_blocked") return "Refuzată, brand blocat";
      return "Refuzată de regulă";
    case "lead":
      return "Campanie mare, la echipa de parteneriate";
    default:
      return statusText(s.status);
  }
}

/** "Cerere nouă: Cafeneaua din Colț, emis pe loc", for the page's polite live region. */
export function arrivalText(s: Sale): string {
  const what =
    s.status === "draft_issued" && (s.decision?.by ?? "rules") === "rules"
      ? "emis pe loc"
      : s.status === "refused" && (s.decision?.by ?? "rules") === "rules"
        ? "refuzată de regulă"
        : outcomeText(s).toLowerCase();
  return `Cerere nouă: ${s.customer_name ?? "client"}, ${what}`;
}

function agoText(ms: number): string {
  const s = Math.max(0, Math.floor(ms / 1000));
  if (s < 5) return "chiar acum";
  if (s < 60) return `acum ${s}\u00a0s`;
  return `acum ${Math.floor(s / 60)}\u00a0min`;
}

export function NowStrip({
  sales,
  songs,
  onReveal,
}: {
  sales: Sale[] | null;
  songs: Map<string, CatalogueSong>;
  /** Scroll to the request's card or row and open it. */
  onReveal: (sale: Sale) => void;
}) {
  const now = useNow(1000);
  // The list is newest first; a clock a little behind the server's still counts as "now".
  const newest = useMemo(
    () =>
      sales?.find((s) => {
        if (s.seed || !s.created_at) return false;
        const age = now - new Date(s.created_at).getTime();
        return age > -60_000 && age < NOW_WINDOW_MS;
      }) ?? null,
    [sales, now],
  );

  return (
    <section className="cn-section cn-now" aria-labelledby="cn-now-h">
      <h2 id="cn-now-h" className="cn-now__h">
        Tocmai acum
      </h2>
      {newest ? (
        <NowItem key={newest.sale_id} sale={newest} songs={songs} now={now} onReveal={onReveal} />
      ) : (
        <p className="cn-now__none">Nicio cerere în ultimele minute. Cererile apar aici pe măsură ce sosesc.</p>
      )}
    </section>
  );
}

function NowItem({
  sale,
  songs,
  now,
  onReveal,
}: {
  sale: Sale;
  songs: Map<string, CatalogueSong>;
  now: number;
  onReveal: (sale: Sale) => void;
}) {
  const brand = sale.customer_name ?? DASH;
  const title = songTitle(sale, songs);
  const credit = songArtist(sale, songs);
  const src = clipUrl(sale);
  const priced = sale.price && sale.status !== "refused" && sale.status !== "lead";
  const ago = sale.created_at ? agoText(now - new Date(sale.created_at).getTime()) : null;
  const reveal = (
    <button type="button" className="cn-btn cn-btn--small cn-now__go" onClick={() => onReveal(sale)}>
      Arată cererea
    </button>
  );

  // A request that waits for approval has its card right below, in the queue: one line here, without the montage.
  if (sale.status === "pending_approval") {
    return (
      <div className="cn-now__item cn-now__item--noclip cn-now__item--line">
        <p className="cn-now__line">
          <span className="cn-strong">{brand}</span>, {title}
          {ago && <span className="cn-muted cn-num cn-plain"> · {ago}</span>}
          <span className="cn-muted"> · așteaptă acordul, mai jos</span>
        </p>
        {reveal}
      </div>
    );
  }

  return (
    <div className={`cn-now__item${src ? "" : " cn-now__item--noclip"}`}>
      {src && (
        <div className="cn-now__clip">
          <ClipPlayer src={src} title={`${brand}, ${title}`} autoPlay />
        </div>
      )}
      <div className="cn-now__body">
        <p className="cn-now__brand">
          <span className="cn-strong">{brand}</span>
          {ago && <span className="cn-muted cn-num cn-plain"> {ago}</span>}
        </p>
        <p className="cn-now__song">
          {title}
          {credit ? `, ${credit}` : ""}
          <span className="cn-muted"> · {saleCategory(sale)}</span>
        </p>
        <p className="cn-now__outcome">
          <span className={`cn-status cn-status--${statusKind(sale.status)}`}>
            <span className="cn-dot" aria-hidden="true" />
            <span>{outcomeText(sale)}</span>
          </span>
          {priced && sale.price && (
            <span className="cn-num">
              {" "}
              · <span className="cn-nowrap">{fmtMoney(sale.price.amount, sale.price.currency)}</span>
            </span>
          )}
        </p>
      </div>
      {reveal}
    </div>
  );
}
