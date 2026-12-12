// How an example price is split. The engine sends master and composition (0.5 each by default) and a
// `split_note`; a sale saved earlier may still carry an artist part. Only the parts present with a value above
// zero are drawn, always in the order master, composition, artist, never a fixed three.

import type { Money, Sale, Split, SplitKey } from "../data";
import { DASH, NBSP, fmtAmount, fmtMoney, fmtPct } from "../words";

export const SPLIT_PARTS: { key: SplitKey; name: string }[] = [
  { key: "master", name: "Master (casa de discuri)" },
  { key: "composition", name: "Compoziție (editori și autori)" },
  { key: "artist", name: "Artist" },
];

/** The parts' short names, for the one-line split in the list. */
const SHORT: Record<SplitKey, string> = { master: "Master", composition: "Compoziție", artist: "Artist" };

/** The parts of a split that have a value above zero, in order. */
export function splitParts(split: Split | null): { key: SplitKey; name: string; share: number }[] {
  if (!split) return [];
  return SPLIT_PARTS.flatMap((p) => {
    const share = split[p.key];
    return share !== undefined && share > 0 ? [{ ...p, share }] : [];
  });
}

/** The legend for a list of sales: only the parts at least one of them has. */
export function SplitLegend({ sales }: { sales: Sale[] }) {
  const present = new Set(sales.flatMap((s) => splitParts(s.split).map((p) => p.key)));
  const parts = SPLIT_PARTS.filter((p) => present.has(p.key));
  if (!parts.length) return null;
  return (
    <ul className="cn-legend" aria-label="Legendă împărțire">
      {parts.map((p) => (
        <li key={p.key}>
          <span className={`cn-swatch cn-swatch--${p.key}`} aria-hidden="true" />
          {p.name}
        </li>
      ))}
    </ul>
  );
}

/** The split in the list, on one line in the number font: "Master 147,50 · Compoziție 147,50 EUR" (the shares when
 *  there is no price). A part never breaks inside; on a phone the line may wrap between parts. The full names are in
 *  the opened request (SplitCell). */
export function SplitLine({ split, price }: { split: Split | null; price: Money | null }) {
  const parts = splitParts(split);
  if (!parts.length) return <span className="cn-muted">{DASH}</span>;
  const full = parts
    .map((p) => `${p.name} ${fmtPct(p.share)}${price ? `, ${fmtMoney(price.amount * p.share, price.currency)}` : ""}`)
    .join("; ");
  const text =
    parts.map((p) => `${SHORT[p.key]}${NBSP}${price ? fmtAmount(price.amount * p.share) : fmtPct(p.share)}`).join(" · ") +
    (price ? `${NBSP}${price.currency}` : "");
  return (
    <span className="cn-splitline cn-num" title={full}>
      <span aria-hidden="true">{text}</span>
      <span className="cn-sr">Împărțire: {full}</span>
    </span>
  );
}

/** One split: a bar of its parts, each part's share written out, and the amounts for screen readers. */
export function SplitCell({ split, price }: { split: Split | null; price: Money | null }) {
  const parts = splitParts(split);
  if (!parts.length) return <span className="cn-muted">{DASH}</span>;
  const amounts = parts
    .map((p) => `${p.name} ${fmtPct(p.share)}${price ? `, ${fmtMoney(price.amount * p.share, price.currency)}` : ""}`)
    .join("; ");
  return (
    <div className="cn-split" title={amounts}>
      <div className="cn-split__bar" aria-hidden="true">
        {parts.map((p) => (
          <span key={p.key} className={`cn-split__seg cn-swatch--${p.key}`} style={{ flexGrow: p.share }} />
        ))}
      </div>
      <div className="cn-split__vals" aria-hidden="true">
        {parts.map((p) => (
          <span key={p.key}>
            {p.name} <span className="cn-num cn-plain">{fmtPct(p.share)}</span>
          </span>
        ))}
      </div>
      <span className="cn-sr">Împărțire: {amounts}</span>
    </div>
  );
}
