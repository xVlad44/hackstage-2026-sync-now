// Requests above the self-service threshold (status "lead"): prepared for the label's partnerships team.
// "Pregătită", never "trimisă": nothing is sent to anyone.

import type { CatalogueSong, Sale } from "../data";
import { DASH, fmtInt, fmtTime, kindLabel, plural } from "../words";
import { ClipPlayer, clipUrl } from "./Clip";
import { describeUse, saleCategory, songArtist, songTitle } from "./describe";
import { Notice, Retry, StatusChip } from "./ui";

export function LeadsSection({
  items,
  loading,
  failed,
  onRetry,
  retrying,
  songs,
  artist,
}: {
  items: Sale[] | null;
  loading: boolean;
  failed: boolean;
  onRetry: () => void;
  retrying: boolean;
  songs: Map<string, CatalogueSong>;
  artist: string | null;
}) {
  const n = items?.length ?? 0;
  return (
    <section className="cn-section" aria-labelledby="cn-leads-h">
      <h2 id="cn-leads-h">Campanii mari, pregătite pentru echipa de parteneriate</h2>
      <p className="cn-sub">
        Cereri peste pragul unei cereri directe (prag exemplu): promovare plătită global, multe clipuri sau artistul în
        campanie. Nu primesc draft automat. Sunt pregătite pentru echipa de parteneriate; nu s-a trimis nimic nimănui.
        {items && n > 0 ? ` ${fmtInt(n)} ${plural(n, "campanie", "campanii", "de campanii")}${artist ? ` pentru piesele cu ${artist}` : ""}.` : ""}
      </p>

      {loading && (
        <Notice>
          <p role="status">Încărcăm campaniile mari.</p>
        </Notice>
      )}
      {!items && failed && (
        <Notice>
          <p>Campaniile nu au putut fi citite de la server.</p>
          <Retry onRetry={onRetry} retrying={retrying} />
        </Notice>
      )}
      {items && n === 0 && (
        <Notice>
          <p>Nicio campanie mare deocamdată. Apar aici cererile peste pragul unei cereri directe.</p>
        </Notice>
      )}
      {items && n > 0 && (
        <ul className="cn-cards" aria-label="Campanii pregătite pentru echipa de parteneriate">
          {items.map((s) => (
            <LeadCard key={s.sale_id} sale={s} songs={songs} />
          ))}
        </ul>
      )}
    </section>
  );
}

function LeadCard({ sale, songs }: { sale: Sale; songs: Map<string, CatalogueSong> }) {
  const brand = sale.customer_name ?? DASH;
  const title = songTitle(sale, songs);
  const credit = songArtist(sale, songs);
  const use = describeUse(sale);
  return (
    <li className="cn-card">
      <ClipPlayer src={clipUrl(sale)} title={`${brand}, ${title}`} autoPlay={false} />
      <div className="cn-card__body">
        <div>
          <h3 className="cn-card__brand">{brand}</h3>
          <p className="cn-small">
            {kindLabel(sale.customer_kind)} · cerută la <span className="cn-num">{fmtTime(sale.created_at)}</span>
            {sale.seed ? " · rând de exemplu" : ""}
          </p>
        </div>
        <StatusChip sale={sale} />

        <div>
          <span className="cn-label">De ce merge la echipă</span>
          {sale.lead_reasons.length ? (
            <ul className="cn-reasons">
              {sale.lead_reasons.map((r) => (
                <li key={r}>
                  <span className="cn-dot" aria-hidden="true" />
                  <span>{r}</span>
                </li>
              ))}
            </ul>
          ) : (
            <p className="cn-muted">Serverul nu a trimis motivele.</p>
          )}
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
            <dt>Utilizare</dt>
            <dd>
              {use.main}
              {use.detail && <span className="cn-small">{use.detail}</span>}
            </dd>
          </div>
          <div>
            <dt>Preț</dt>
            <dd>
              Fără preț exemplu automat
              <span className="cn-small">Echipa stabilește oferta.</span>
            </dd>
          </div>
        </dl>
      </div>
    </li>
  );
}
