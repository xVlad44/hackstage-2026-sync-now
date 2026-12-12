# SYNC NOW: instructions for Claude Code in this repo

Read these before you change anything: `README.md` (what it is, how to run it), `CONTRACTS.md` (the shapes the
parts exchange, the HTTP table, the rules every seat follows), `DESIGN.md` (the design system), and for the
artists' settings and the detected category `docs/artist-controls-api.md`.

Who owns what: `web/` and the look of `api/templates/` are Fineas's. The engine (`songbrain/`, `cutter/`, `sync/`,
`api/`) is Vlad's window. If you need a field or an endpoint from the other side, ask for it; don't reach across.

## gstack is required

Every Claude Code session that works in this repo has gstack installed. It is where the design skills, the real
browser and the review skills below come from. Install once per laptop:

```
git clone --single-branch --depth 1 https://github.com/garrytan/gstack.git ~/.claude/skills/gstack && cd ~/.claude/skills/gstack && ./setup
```

If a skill named below is missing from your session, gstack is not installed or is stale (`/gstack-upgrade`). Don't
work around a missing skill by doing its step from memory.

## Design: the skills to use, in this order

This is the pipeline Vlad's own harness runs for every UI. No screen goes into the demo because the tests pass;
somebody has to have looked at it, by these steps.

How big is the change?

- **Big:** a new screen or component, or the page structure moves. Runs every step.
- **Small:** a change inside an existing component (spacing, colour, a state, a label). Runs steps 2, 6 and 7.
- **Correction:** it restores what `DESIGN.md` already says. Runs steps 6 and 7.

| Step | Skill | What it is for |
|---|---|---|
| 1. Research | `/design-taste` | How do the products that lead in this kind of screen build it? Measure two or three references (a URL or a screenshot) so the comparison is in real values, not impressions |
| 2. System | `DESIGN.md`, changed only through `/design-consultation` | Tokens, glass, motion, words, states, the not-allowed list. A colour, radius, shadow, font or button style that is not in it is a finding, not a choice |
| 3. Plan | `/plan-design-review` | Before building: every state (empty, loading, error, long text), the phone at 390, the keyboard, what it does to the screens around it |
| 4. Variants | `/design-shotgun` | Two or three directions for the new screen, side by side on one board. The team picks one before any of it is built |
| 5. Build | `/design-html` | The picked variant as real HTML and CSS, then brought into the repo with its own components and tokens |
| 6. Review | `/design-review` | While building (`--build`) and once more on the finished screens. Fix every finding, or write down why not |
| 7. Look | `/browse` | A real browser on the changed flow: phone at 390 wide, console at 1440 wide. Screenshots of both go to `docs/screens/`, which stays on your laptop (git-ignored); the ones the README shows are in `docs/img/` |

Next to the pipeline:

- **Motion** goes through `/design-motion`, and only where `DESIGN.md` has motion.
- **Any chart, number tile or meter** (the console's sales and splits) goes through `dataviz`, which ships with
  Claude Code.
- **A page to show someone** (a board, a preview) is a local HTML file. It ships with `artifact-design` if you
  publish it; ask Vlad before publishing anything about this project.
- **Testing a flow end to end:** `/qa`. **Before a larger push:** `/review` on the diff.

## Words on screen

`DESIGN.md` has the list. The ones that must never slip: every licence says "draft", never "licență validă", Romanian with
correct diacritics (ă â î ș ț), no exclamation marks, no emoji, and no "AI-powered" labels. Prices and splits carry no
"exemplu" or "demo" label on screen (Vlad, 12 Dec 18:50: "remove exemplu/demo text from the pages"); no screen may
claim a price is the label's own. A pinned demo result is a saved earlier run: no screen may say it was computed just now.

## Rules of the event that bind every session

- All product code is written at the event. Nothing is copied in from a mock or another project.
- Song audio, video text, clips and renders live under `data/`, which is never committed and is deleted after the
  event. Nothing the organiser hands out goes into this repo.
- No keys in any file or output: they live in `.env` on each laptop.
- Frames with a face are never sent to a model. Demo clips show a product, not a person.
- Every library and AI tool we use is listed in `LIBRARIES.md`. Add yours when you add one.
- Commits carry no `Co-Authored-By` or `Claude-Session` trailers. Never `git stash` (it is shared across
  worktrees); shelve with a commit on your own branch.
- Tests: `.venv/bin/python -m pytest api songbrain cutter sync -q` for the engine; `pnpm build` type-checks the web.
