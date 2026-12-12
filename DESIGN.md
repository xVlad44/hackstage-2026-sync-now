# SYNC NOW: design rules

Since 12 Dec 2026, about 14:00 (Fineas, design lead): palette 4 "Vii", liquid glass and a lot of motion, as on the
team's design canvas. Two surfaces: the customer's phone (390 wide first) and the label's console (1440 wide
first). The tokens live in `web/src/theme.css`; the glass and motion layer is `web/src/glass.css`, loaded after the
screens' own CSS. Components use the tokens, never raw values.

## Tokens (CSS custom properties on `:root`)

| Token | Value | Use |
|---|---|---|
| `--bg` | `#fbfaf8` | Page ground (warm white) |
| `--panel` | `rgba(255,255,255,.62)` | Glass surfaces where a flat value is needed |
| `--line` | `rgba(18,18,18,.12)` | Dividers, 1px |
| `--ink` | `#121212` | Text; the fill of a chosen chip or segment |
| `--muted` | `rgba(18,18,18,.62)` | Secondary text, labels (passes 4.5:1 on `--bg`) |
| `--btn-ink` | `#ffffff` | Text on the primary button |
| `--a` | `#2f5bff` | Cobalt: the primary action, the chosen card, the beat marker, a refusal dot |
| `--b` | `#ff3d7f` | Fuchsia: the second data series (composition, customer kinds) |
| `--ok` | `#00a676` | "Clear" or "live" status, with a label, never alone |
| `--glass-1`, `--glass-2` | white at .64 and .26 | The glass gradient |
| `--glass-border`, `--glass-hi` | white at .9 and 1 | Glass edge and its top highlight |
| `--glass-shadow` | `0 18px 50px rgba(30,40,90,.14)` | The one shadow glass casts |
| `--glass-blur` | `blur(24px) saturate(170%)` | The backdrop filter |
| `--o1`, `--o2`, `--o3` | `#ff4f8b`, `#3c6cff`, `#ffd23f` | The three lights that drift behind everything |
| `--spring`, `--ease-out` | cubic-beziers | The recoil of buttons; entrances |
| `--display` | `"Syne Variable"` | Headings, big numbers |
| `--body`, `--num` | `"Schibsted Grotesk Variable"` | Everything else; numbers with `tabular-nums` |

Fonts are bundled with `@fontsource-variable` packages, never loaded from a CDN: the demo runs without internet.
Both carry Romanian diacritics.

Type: 16px body, 1.4 line height. Screen headings 34px Syne, -0.02em. Small labels 13px in `--muted`.
Shape: glass cards 22px radius, inputs 16px, the video 28px, buttons, chips and segments are pills (999px).

## Glass

- Glass is a gradient of `--glass-1` to `--glass-2`, `--glass-blur` behind it, a `--glass-border` edge, a
  `--glass-hi` top highlight and `--glass-shadow`. Panels, notices, options, song cards, inputs, console tiles and
  console sections are glass; so are secondary buttons, chips, segments and status pills.
- A light crosses a glass card under the pointer (`sn-sheen`).
- At most two layers: a glass card may hold glass pills, never a glass card holding a glass card holding glass.
- The QR stays black on white whatever the theme.

## Motion

- The three lights drift slowly (24-32 s). Screens and the console arrive in a cascade (60 ms apart); lists,
  chips, segments, figures and stages pop in one after another.
- Buttons, chips and cards lift 2px on hover and recoil when pressed (`--spring`).
- Live things move: the working bar flows cobalt to fuchsia, the stage in progress breathes, a busy dot sends out
  a ring, console bars and splits grow in, a new sale flashes.
- Entrances use `animation-fill-mode: backwards` so they never pin a transform after they finish (hover keeps
  working).
- Everything stops under `prefers-reduced-motion` (theme.css).

## Words

- Romanian with correct diacritics (ă â î ș ț). Short labels, no exclamation marks, no emoji.
- Every licence page says "draft". Never "licență validă", never revenue. Prices and splits carry no "exemplu" or
  "demo" label (Vlad, 12 Dec 18:50); no screen claims a price is the label's own.
- Buttons say what happens: "Filmează", "Alege piesa", "Cere licența".
- A refusal names the rule: "Refuzat: artistul nu acceptă pariuri".

## States every screen has

Empty, loading (say what is happening: "Tăiem piesa pe frază"), error with one way out, and long text that wraps.
Touch targets at least 44px. Focus is visible. Text contrast at least 4.5:1 on `--bg` and on glass.

## Not allowed

Glass three layers deep, motion that hides or delays text someone needs to read, colour as the only signal, emoji,
centred walls of text, "AI-powered" labels and sparkles, placeholder lorem, numbers without a unit or a
comparison, a spinner with no words.
