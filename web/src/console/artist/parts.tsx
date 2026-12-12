// Small pieces the artist's console shares between the page, the song column and the board. Styles in artist.css.

import type { Mode } from "../artistData";

/** The colour of a mode, always next to its word: green Automat, cobalt Doar cu acord, fuchsia Niciodată. */
export function Dot({ mode }: { mode: Mode | "mixed" }) {
  return <span className={`ac-dot ac-dot--${mode}`} aria-hidden="true" />;
}

/** One bar split by how many industries sit in each mode. */
export function Meter({ c }: { c: Record<Mode, number> }) {
  return (
    <span className="ac-meter" role="img" aria-label={`${c.auto} automat, ${c.approval} cu acord, ${c.refused} niciodată`}>
      <span className="ac-meter-auto" style={{ flexGrow: c.auto }} />
      <span className="ac-meter-approval" style={{ flexGrow: c.approval }} />
      <span className="ac-meter-refused" style={{ flexGrow: c.refused }} />
    </span>
  );
}
