# SYNC NOW

Built at HACKSTAGE (Bucharest, 12-13 Dec 2026), inside the 24 hours. A brand films ten seconds of its product; a hit
from the label's catalogue comes back cut on its musical phrases and synced to the clip, with an example price and
a draft licence. The label's console shows the sale, the split and what its artists' rules refused.

What it is not: the licences are drafts, the prices are examples, and nothing here keeps a post live on a platform.

Screens of the running build: [docs/screens](docs/screens/README.md).

## Live build and film

**Live build:** <https://hack.xvlad.dev> (the brand's phone flow). The label's console is at
[/console](https://hack.xvlad.dev/console) and the artist's at [/console/artist](https://hack.xvlad.dev/console/artist).
It runs from the team's laptop, so it answers only while the laptop is on at the event.

**Film, 2 minutes, in Romanian:** [watch it here](https://xvlad44.github.io/hackstage-2026-sync-now/film.html). The file itself is
[docs/video/sync-now-prezentare.mp4](docs/video/sync-now-prezentare.mp4) ([download](https://github.com/xVlad44/hackstage-2026-sync-now/raw/main/docs/video/sync-now-prezentare.mp4)).

[![SYNC NOW: the 2-minute film](docs/video/poster.jpg)](https://xvlad44.github.io/hackstage-2026-sync-now/film.html)

## Architecture

```mermaid
flowchart LR
  subgraph PHONE["Customer's phone (browser)"]
    FLOW["Customer flow<br/>React + TypeScript"]
  end
  subgraph CONSOLE["Label console (browser)"]
    CON["Console<br/>React + TypeScript"]
  end
  subgraph LAPTOP["Demo laptop: one Python process plus ffmpeg"]
    API["API<br/>FastAPI, Python 3.12"]
    MATCH["songbrain.match<br/>pick 3 songs, give reasons"]
    CUT["cutter<br/>musical cut on phrases"]
    SYNC["sync<br/>shots, beat-synced edit, vertical render<br/>OpenCV + ffmpeg"]
    COM["commerce<br/>example prices, artists' rules,<br/>sales, draft licence + QR"]
    DATA[("data/<br/>SQLite, analysis JSON,<br/>clips, renders")]
    STATIC["web/dist<br/>static build served by the API"]
  end
  subgraph BEFORE["Before the demo, once per song"]
    FILES["Organiser's song files"]
    ANALYZE["songbrain.analyze<br/>beats, phrases, sections (librosa)"]
  end
  CLAUDE["Claude API<br/>optional: richer match reasons"]

  FLOW -- "clip or brief, HTTP" --> API
  CON -- "sales, rules, HTTP" --> API
  API --> MATCH
  MATCH --> CUT
  API --> SYNC
  API --> COM
  MATCH -. "5 s budget, falls back" .-> CLAUDE
  MATCH --> DATA
  SYNC --> DATA
  COM --> DATA
  API --> STATIC
  FILES --> ANALYZE --> DATA
```

## Layout

| Folder | What |
|---|---|
| `songbrain/` | Song analysis (beats, phrases, sections) and matching a song to a brief or a clip |
| `cutter/` | The musical cut |
| `sync/` | Shot detection, the beat-synced edit, the vertical render |
| `api/` | FastAPI: clips, match, render jobs, price, rules, sales, the licence page |
| `web/` | The phone flow and the label console (Vite, React, TypeScript) |
| `common/` | Shared path helpers |
| `tools/` | Test media generator |
| `data/` | Media and databases. Never committed |

The shapes the parts exchange are in `CONTRACTS.md`. The design rules are in `DESIGN.md`. Libraries and AI tools
are listed in `LIBRARIES.md`.

## Run

```
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -r requirements.txt
.venv/bin/python tools/make_test_media.py        # made-up songs and clips for testing, into data/
(cd web && pnpm install && pnpm build)           # the phone flow and the console, into web/dist
scripts/dev.sh                                   # API and web on port 8000; prints the address for a phone
scripts/e2e.sh                                   # with the server running: upload, match, render, check
.venv/bin/python -m api.commerce.seed            # example sales so the console is not empty
```

The phone flow is at `/`, the label console at `/console`, a draft licence at `/licence/<id>`.

## Adding a real song

1. Put the file at `data/songs/<song_id>/master.<wav|mp3|flac|m4a>`. Optional beside it: `meta.json` with
   `{"title": "...", "artist": "..."}`.
2. `.venv/bin/python -m songbrain.analyze --all` writes `analysis.json` for every song that has none.
3. Add the song to `data/catalogue.json` with its rights (`clear`, `to_check`, `excluded`), tier (`hit`,
   `new_release`, `catalogue`) and the artist's rules. Only `clear` songs are offered.

`data/` never goes into git: the organiser's files stay on the laptops.

## Checked so far, and not

Checked: every part has tests on generated tones and test-pattern clips; the whole flow runs through the API and
was clicked through in a desktop browser at phone width.

Not checked yet: a real phone, real phone footage (HEVC, HDR, rotation), a real song, the optional model call.
