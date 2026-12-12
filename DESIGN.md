# SYNC NOW: design rules

Short on purpose. Two surfaces: the customer's phone (390 wide first) and the label's console (1440 wide first).
The look follows the team's sketches (a dark stage theme, one warm accent). All code is written new at the event;
nothing is copied from a sketch.

## Tokens (CSS custom properties on `:root`; use these names, never raw values in components)

| Token | Value | Use |
|---|---|---|
| `--bg` | `#111312` | Page background |
| `--panel` | `#1e2220` | Cards, inputs, rows |
| `--line` | `#383d39` | Borders and dividers, 1px |
| `--ink` | `#f4f1ea` | Text, primary button fill |
| `--muted` | `#a9a79f` | Secondary text, labels |
| `--btn-ink` | `#141614` | Text on a primary button |
| `--a` | `#d9682a` | The one accent: the chosen item, the beat marker, a refusal |
| `--b` | `#4a93e8` | Second data series only (charts) |
| `--ok` | `#6fbf8a` | "Clear" status, with a label, never alone |
| `--display` | `"Bricolage Grotesque Variable", system-ui, sans-serif` | Headings, big numbers |
| `--body` | `"Instrument Sans Variable", system-ui, sans-serif` | Everything else |
| `--num` | `"IBM Plex Mono", ui-monospace, Menlo, monospace` | Prices, times, IDs |

Fonts are bundled with `@fontsource` packages, never loaded from a CDN: the demo runs without internet.

Type: 16px body, 1.4 line height. Headings 30/1.1 weight 700 on the phone, 28/1.15 on the console. Small labels
13px in `--muted`. Numbers in `--num` with `font-variant-numeric: tabular-nums`.

Space: a 4px grid; 20px page gutter on the phone, 24px on the console; 14px between stacked blocks.
Radius: 6px for inputs, buttons and cards; 999px for chips only. No shadows; separation is by `--line` and
`--panel`.

## Components

- **Primary button:** full width on the phone, 52px high, `--ink` fill, `--btn-ink` text, weight 600. One per
  screen. **Secondary:** transparent with a `--line` border.
- **Song card:** title, one line of reason in `--muted`, tempo and cut time in `--num`. The chosen card gets an
  `--ink` border, not a fill.
- **Status chip:** text plus a small dot; colour is never the only signal.
- **Table (console):** 1px row dividers, numbers right-aligned in `--num`, headers 12px uppercase `--muted`.
- **Video:** 9:16, 6px radius, native controls hidden behind one play button; muted autoplay is not relied on.

## Words

- Romanian with correct diacritics (ă â î ș ț). Short labels, no exclamation marks, no emoji.
- Every price carries the word "exemplu". Every licence page says "draft". Never "licență validă", never revenue.
- Buttons say what happens: "Filmează", "Alege piesa", "Cere licența".
- A refusal names the rule: "Refuzat: artistul nu acceptă pariuri".

## States every screen has

Empty, loading (say what is happening: "Tăiem piesa pe frază"), error with one way out, and long text that wraps.
Touch targets at least 44px. Focus is visible. Text contrast at least 4.5:1 on `--bg` and `--panel`.

## Not allowed

Gradients as decoration, glass or blur panels, glow, drop shadows, emoji, more than one accent colour, centred
walls of text, cards inside cards, "AI-powered" labels and sparkles, placeholder lorem, numbers without a unit or
a comparison, a spinner with no words.
