# SYNC NOW: hand-off shapes between the three seats

Written at the event (Sat 12 Dec 2026, about 11:00). These are the only things the seats need to agree on to build
in parallel. Times are seconds as floats. Paths are relative to `data/`. Change a shape only by editing this file
and telling the other two seats.

Folders and who owns them:

| Folder | Seat | Holds |
|---|---|---|
| `songbrain/` | A | Song analysis, matching a song to a brief or a clip |
| `cutter/`, `sync/` | B | The musical cut, shot detection, re-timing, the render |
| `api/`, `web/` | C | HTTP API, customer flow, price grid, rules, draft licence, label console |
| `data/` | shared | Media and JSON. Never committed: the organiser's files stay out of git (Art. 9.3, 9.4) |

## 1. SongAnalysis (A writes, B and C read): `songs/<song_id>/analysis.json`

```json
{
  "song_id": "demo-01",
  "title": "Demo 1",
  "artist": "Test",
  "audio_path": "songs/demo-01/master.wav",
  "duration": 187.4,
  "tempo_bpm": 100.2,
  "beats": [0.52, 1.12],
  "downbeats": [0.52, 2.92],
  "phrases": [
    {"index": 0, "start": 0.52, "end": 10.12, "bars": 4, "energy": 0.41, "section": "intro"}
  ],
  "sections": [{"label": "chorus", "start": 48.5, "end": 67.7}],
  "words": [{"text": "morning", "start": 49.1, "end": 49.6}],
  "features": {"energy": 0.72, "moods": ["warm", "bright"]}
}
```

`section` and `sections[].label` are one of `intro`, `verse`, `chorus`, `bridge`, `outro`, `unknown`. `words` may be
an empty list until lyric timing exists. `energy` is 0 to 1.

## 2. CutSpec (B writes, everyone reads)

```json
{
  "song_id": "demo-01",
  "start": 48.5,
  "end": 63.7,
  "length": 15.2,
  "fade_in": 0.02,
  "fade_out": 0.35,
  "beats": [0.0, 0.6, 1.2],
  "downbeats": [0.0, 2.4],
  "reason": "chorus; starts on a downbeat; ends on the end of a phrase",
  "audio_path": "cuts/demo-01_48.50_63.70.wav"
}
```

`beats` and `downbeats` are relative to the cut's start. A cut never starts or ends inside a word when `words`
exist.

## 3. RenderJob (C asks, B answers)

Request:

```json
{"job_id": "r_001", "clip_path": "clips/c_001.mp4", "cut": {"…": "a CutSpec"},
 "output": {"width": 1080, "height": 1920, "fps": 30}}
```

Result:

```json
{"job_id": "r_001", "status": "done", "video_path": "renders/r_001.mp4", "duration": 15.2,
 "shots": [{"src_start": 0.0, "src_end": 2.1, "dst_start": 0.0, "dst_end": 2.4}],
 "elapsed_s": 6.3, "error": null}
```

`status` is `queued`, `running`, `done` or `failed`. Every shot change in the output lands on a beat of the cut.

## 4. Match (C asks, A answers)

Request: `{"brief": "agenție, promo de toamnă pentru o cafenea", "clip_path": null, "customer_kind": "agency"}`.
One of `brief` and `clip_path` is set.

Result: three candidates, best first.

```json
{"candidates": [
  {"song_id": "demo-01", "score": 0.83,
   "reasons": ["tempo 100 suits slow shots", "the chorus is about mornings"],
   "cut": {"…": "a CutSpec"}}
]}
```

If the model call fails or takes more than five seconds, A answers from audio features alone and says so in
`reasons`.

## 5. Sale (C writes; the console reads)

```json
{
  "sale_id": "s_001",
  "licence_id": "SN-2026-0001",
  "created_at": "2026-12-12T12:00:00Z",
  "customer_kind": "festival_sponsor",
  "customer_name": "Cafea Exemplu",
  "category": "coffee",
  "song_id": "demo-01",
  "use": {"platforms": ["tiktok", "instagram"], "paid": false, "territory": "RO", "videos": 1, "months": 12},
  "price": {"amount": 149, "currency": "EUR", "example": true},
  "split": {"master": 0.5, "composition": 0.3, "artist": 0.2},
  "status": "draft_issued",
  "refusal_reason": null,
  "video_path": "renders/r_001.mp4"
}
```

`customer_kind` is `festival_sponsor`, `creator_brand_deal` or `agency`. `status` is `draft_issued`, `refused` or
`pending_approval`. A refusal carries the artist's rule in `refusal_reason`. `price.example` is always `true`: every
price on screen is an example, and every licence page says "draft".

## 6. Catalogue (C owns, A reads): `catalogue.json`

```json
{"songs": [
  {"song_id": "demo-01", "rights": "clear", "tier": "hit",
   "rules": {"refused_categories": ["betting", "alcohol"], "artist_share": 0.2}}
]}
```

`rights` is `clear`, `to_check` or `excluded`. Only `clear` songs are offered.

## 7. HTTP (C serves; the phone and the console call)

| Call | Does |
|---|---|
| `POST /api/clips` (multipart `file`) | Stores a clip, returns `{"clip_id", "clip_path"}` |
| `POST /api/match` | Shape 4 |
| `POST /api/render` | Starts a RenderJob, returns `{"job_id"}` |
| `GET /api/jobs/{job_id}` | The RenderJob result |
| `POST /api/sales` | Creates a Sale (or a refusal) |
| `GET /api/sales` | The console's list, newest first |
| `GET /licence/{licence_id}` | The public verification page for a draft licence |

## Rules every seat follows

- All code is written here, at the event. Nothing is copied from the planning repo's mocks (Art. 5.2).
- Test with made-up media only (generated tones, test patterns, our own phone clips of objects). The label's songs
  come only from the organiser's files (Art. 9.4). No person in a demo clip (Art. 9.5).
- Add every library and AI tool you use to `LIBRARIES.md`; the submission has to list them.
- No keys in the repo. Keys go in `.env`, which is git-ignored.
