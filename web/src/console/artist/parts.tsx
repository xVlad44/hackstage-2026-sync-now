// Small pieces the artist's console shares between the page, the song column and the board. Styles in artist.css;
// the shapes come from the label console (sections/rulesParts.tsx, rules.css), so a rule reads the same in both.

import { MODES } from "../artistData";
import type { Mode } from "../artistData";
import { Shape } from "../sections/rulesParts";

/** A mode's mark: its shape (full disc Automat, half disc Doar cu acord, struck circle Niciodată) in its colour,
 *  always next to its word. "mixed" (songs differ) is a dashed ring. */
export function Mark({ mode }: { mode: Mode | "mixed" }) {
  if (mode === "mixed") return <span className="ac-mark ac-mark--mixed" aria-hidden="true" />;
  return (
    <span className={`ac-mark ac-mark--${mode}`} aria-hidden="true">
      <Shape kind={mode} />
    </span>
  );
}

/** One bar split by how many categories sit in each mode; a constant width, so it compares song to song. Colour is
 *  not the only cue: the refused part is hatched and the three counts are printed beside the bar ("21, 9, 4"). */
export function Meter({ c }: { c: Record<Mode, number> }) {
  return (
    <span className="ac-meter-row" role="img" aria-label={`${c.auto} automat, ${c.approval} doar cu acord, ${c.refused} niciodată`}>
      <span className="ac-meter">
        <span className="ac-meter-auto" style={{ flexGrow: c.auto }} />
        <span className="ac-meter-approval" style={{ flexGrow: c.approval }} />
        <span className="ac-meter-refused" style={{ flexGrow: c.refused }} />
      </span>
      <span className="ac-meter-n">
        {c.auto}, {c.approval}, {c.refused}
      </span>
    </span>
  );
}

/** What the meter's colours mean, with the shapes. */
export function Legend() {
  return (
    <ul className="ac-legend" aria-label="Ce înseamnă fiecare regulă">
      {MODES.map((m) => (
        <li key={m.id}>
          <Mark mode={m.id} />
          {m.label}
        </li>
      ))}
    </ul>
  );
}
