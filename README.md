# SYNC NOW

**A label's hit in a brand's ad: from a phone clip to a draft licence in minutes.**

[![SYNC NOW: watch the 2-minute film](docs/video/teaser.gif)](https://xvlad44.github.io/hackstage-2026-sync-now/film.html)

Built at HACKSTAGE (Bucharest, 12-13 December 2026), inside the 24 hours. The hand-in is this repository:

| | |
|---|---|
| **Film, 2 minutes** | [Watch it with sound](https://xvlad44.github.io/hackstage-2026-sync-now/film.html) (Romanian). The file is [docs/video/sync-now-prezentare.mp4](docs/video/sync-now-prezentare.mp4) |
| **Presentation** | [docs/sync-now-prezentare.pdf](docs/sync-now-prezentare.pdf), 12 slides, in Romanian |
| **Live build** | <https://hack.xvlad.dev> on a phone; the label's console at [/console](https://hack.xvlad.dev/console), the artist's at [/console/artist](https://hack.xvlad.dev/console/artist). It runs from the team's laptop, so it answers while the laptop is on at the event |
| **Description** | The rest of this page |
| **AI conversation history** | [docs/ai-history](docs/ai-history/README.md): the build conversation with Claude Code, exported as Markdown |

A brand films its product on a phone. A hit from the label's catalogue comes back cut on a musical phrase, with the
clip edited on its beats, a price and a draft licence. The artist decides which categories may use the music. The
label sees every request, its price and its split in one console.

## Why

Today everyone loses money on music in brand ads.

- **The brand** wants a hit in its ad. On TikTok a business account may not use the general music library
  ("Businesses cannot use the general music library for commercial usage"), and classic licensing is negotiated
  case by case, too slow for a post that has to go out tomorrow.
- **The label** collects nothing when a brand uses a hit without a licence, and the dispute can end in court: Sony
  Music v. Marriott listed 931 unlicensed uses in social posts.
- **The artist** is neither asked nor credited.

Music has been here before. In the days of torrents people pirated because it was simpler, and the fix was a legal
service that was better than piracy. SYNC NOW does that for music in ads.

<sub>Sources: TikTok Business Help Center, "Commercial Music Library" (read 12 December 2026); Digital Music News,
22 May 2024; Bloomberg Law, 9 October 2024.</sub>

## How it works

<p align="center">
  <img src="docs/img/phone-start.png" width="200" alt="Start screen: the brand's account and the button that films the clip">
  <img src="docs/img/phone-results.png" width="200" alt="Results: the clip edited on a song, with the button that picks it">
  <img src="docs/img/phone-price.png" width="200" alt="Use and price: platforms, organic or paid, and the price">
  <img src="docs/img/phone-draft.png" width="200" alt="The draft licence with its number and QR code">
</p>

1. **Film the product.** The brand opens the page on a phone and films 8 to 15 seconds, or types a few words.
2. **Three songs come back, already edited.** Claude looks at the clip, recognises what is being promoted and picks
   three songs from the catalogue, with a reason for each. Every song is cut on a musical phrase, never in the
   middle of a line, and the clip is edited on the song's beats. The brand can ask for three more, search for the
   hit it has in mind, or tune the edit.
3. **The price shows at once.** Platforms, organic or paid, territory and duration set it, line by line.
4. **A draft licence follows,** with a number and a QR code, as soon as the artist's rules allow the category.

## The artist decides

![The artist's console: a betting brand's request waits for the artist, with the edited clip beside it](docs/img/console-artist.jpg)

Every category sits in one of three columns: **Automat** (the draft is issued at once), **Doar cu acord** (the
request waits for the artist) and **Niciodată** (refused at once). The artist can also write the rules in their own
words; Claude turns them into proposed changes and nothing applies until the artist confirms.

A sensitive request, here an ad for a betting brand, waits in the artist's console with the edited clip. The artist
can ask what Claude sees in the ad, then approves or refuses, and the brand's phone updates by itself.

![The artist's rules: every category under Automat, Doar cu acord or Niciodată](docs/img/console-artist-rules.jpg)

## The label sees everything

![The label's console: the request that waits, with its clip, price and reason](docs/img/console-label.jpg)

Each request appears the moment it arrives, with its clip. The console shows the price and how it is split between
master and composition, what the artists' rules refused, and the steps that follow a draft on YouTube, Meta and
TikTok. Small requests reach a draft without anyone at the label lifting a finger. Big campaigns get no automatic
price: they go to the partnerships team, and Claude can write the brief.

![The label's console: every request and draft with its use, price, split and state](docs/img/console-requests.jpg)

## What is real today, and what is not

Real, and running at the event:

- The whole flow on a phone, end to end: upload, recognition of the product, song choice, the musical cut, the
  beat-synced edit, the price, the draft licence, the artist's approval and the label's console.
- 51 songs analysed for tempo, energy, sections and phrases. 34 categories with a rule per artist.
- 865 automated tests on the engine, 41 API routes.

Not claimed:

- Every licence is a **draft**. The signed licence, the price grid and the contract stay with the label; the grid
  in the build is ours.
- The app prepares the platform steps for the label. It does not put any account on a platform's allow list and it
  does not keep a post live.
- On stage, the rehearsed scenes use song picks saved from an earlier run, so a slow network cannot stall the demo.
  The cut, the edit, the price and the draft are made live.

## Architecture

```mermaid
flowchart LR
  subgraph PHONE["Brand's phone (browser)"]
    FLOW["Phone flow<br/>React + TypeScript"]
  end
  subgraph DESK["Label and artist (browser)"]
    CON["Label console<br/>Artist console"]
  end
  subgraph SERVER["One Python process plus ffmpeg"]
    API["API<br/>FastAPI, Python 3.12"]
    MATCH["songbrain<br/>what the clip shows,<br/>3 songs with reasons"]
    CUT["cutter<br/>the cut on musical phrases"]
    SYNC["sync<br/>shots, beat-synced edit,<br/>vertical render<br/>OpenCV + ffmpeg"]
    COM["commerce<br/>price, artists' rules,<br/>requests, draft licence + QR"]
    DATA[("data/<br/>SQLite, song analysis,<br/>clips, renders")]
    STATIC["web/dist<br/>static build served by the API"]
  end
  subgraph BEFORE["Once per song"]
    FILES["Song files"]
    ANALYZE["songbrain.analyze<br/>beats, phrases, sections<br/>librosa"]
  end
  CLAUDE["Claude<br/>looks at the clip, picks songs,<br/>proposes edits and rules"]

  FLOW -- "clip or words, HTTP" --> API
  CON -- "requests, rules, decisions" --> API
  API --> MATCH
  MATCH --> CUT
  API --> SYNC
  API --> COM
  MATCH -. "time budget, falls back<br/>to measured features" .-> CLAUDE
  MATCH --> DATA
  SYNC --> DATA
  COM --> DATA
  API --> STATIC
  FILES --> ANALYZE --> DATA
```

## Where the AI is, and its limits

| What Claude does | Limit |
|---|---|
| Looks at the clip's frames and names the product and its category | A frame with a face is never sent to a model |
| Picks three songs and gives a reason for each | If it does not answer in time, a ranking on measured features answers instead |
| Proposes up to three edits for a montage (pace, zoom, colour, title) | Validated by code; the brand applies them or not |
| Turns an artist's own words into rule changes | A proposal only; nothing changes until the artist confirms |
| Describes what an ad shows, for the artist who has to approve it | Never decides; the artist or the label does |
| Writes a brief on a big campaign for the partnerships team | Nothing is sent anywhere |

The musical work is not a language model: beats, bars, sections and phrases come from signal analysis (librosa),
shots from OpenCV and PySceneDetect, and the edit is rendered with ffmpeg.

## Run it

```
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -r requirements.txt
.venv/bin/python tools/make_test_media.py        # made-up songs and clips for testing, into data/
(cd web && pnpm install && pnpm build)           # the phone flow and the consoles, into web/dist
scripts/dev.sh                                   # API and web on port 8000; prints the address for a phone
scripts/e2e.sh                                   # with the server running: upload, match, render, check
.venv/bin/python -m api.commerce.seed            # example requests so the console is not empty
```

The phone flow is at `/`, the label's console at `/console`, the artist's at `/console/artist`, and a draft licence
at `/licence/<id>`. Tests: `.venv/bin/python -m pytest api songbrain cutter sync -q`.

Claude is optional. Without it the engine picks songs on measured features. With it, set `SYNC_NOW_LLM` in `.env`
(see `.env.example`): `cli` uses the Claude Code command line, `api` a key.

### Adding a song

1. Put the file at `data/songs/<song_id>/master.<wav|mp3|flac|m4a>`. Optional beside it: `meta.json` with
   `{"title": "...", "artist": "..."}`.
2. `.venv/bin/python -m songbrain.analyze --all` writes `analysis.json` for every song that has none.
3. Add the song to `data/catalogue.json` with its rights (`clear`, `to_check`, `excluded`), tier (`hit`,
   `new_release`, `catalogue`) and the artist's rules. Only `clear` songs are offered.

## Repo layout

| Folder | What |
|---|---|
| `songbrain/` | Song analysis (beats, phrases, sections), matching a song to a clip or to words, the model calls |
| `cutter/` | The musical cut |
| `sync/` | Shot detection, the beat-synced edit, the vertical render |
| `api/` | FastAPI: clips, match, render jobs, price, rules, requests, decisions, the licence page |
| `web/` | The phone flow, the label's console, the artist's console (Vite, React, TypeScript) |
| `tools/` | Test media, song fingerprints, the demo's rehearsal and reset tools, the AI conversation export |
| `docs/` | API notes, the film and its page, the presentation, screenshots, the AI conversation history |
| `data/` | Media and databases. Never committed |

The shapes the parts exchange are in [CONTRACTS.md](CONTRACTS.md), the design system in [DESIGN.md](DESIGN.md).

## The event's rules, kept

- All product code was written at the event, with AI coding agents directed and reviewed by the team. Every
  library and AI tool is listed in [LIBRARIES.md](LIBRARIES.md).
- Song audio, clips and renders live under `data/`, which is never committed. Nothing the organiser handed out is
  in this repo.
- No keys in any file. No frame with a face goes to a model.

## Team

[Vlad](https://github.com/xVlad44), [Fineas](https://github.com/FineasBene) and
[David](https://github.com/David-Mal).
