# Detect: which of our songs is in this file

The label drops a video or audio file into its console. The laptop compares the file's sound with the songs under
`data/songs` and answers which song it is, which seconds of the song, and whether a draft licence exists for that
song. When there is none, the console can offer the song at the example price.

Only the uploaded file is checked. It is saved under `data/detect/` while it is compared and deleted right after.
Nothing leaves the laptop. Every response carries `"note": "Verificăm doar fișierul încărcat."`: show it next to
the result.

Code: `api/routes_detect.py` (router `router`, mounted by the lead in `api/main.py`), `songbrain/fingerprint.py`,
`tools/build_fingerprints.py`. Tests: `songbrain/tests/test_fingerprint.py`, `api/tests/test_routes_detect.py`.

## Endpoints

| Method and path | What it does |
|---|---|
| `POST /api/detect` | One file in the multipart field `file` (video or audio, up to 200 MB). Answers in well under a second once the index is in memory |
| `GET /api/detect/status` | How many songs are indexed, when, and whether a build is running. Never builds |
| `POST /api/detect/rebuild` | Refresh the index. Starts in the background and answers at once; poll the status. `?wait=true` waits for it, `?force=true` redoes every song |

The index refreshes itself on the next `POST /api/detect` when a song's master was added, removed or changed. The
very first detect on a laptop with no index builds it (about 13 s for 54 songs); call `POST /api/detect/rebuild`
once when the console opens to have it ready.

## POST /api/detect

```
curl -F "file=@reclama.mp4" http://127.0.0.1:8000/api/detect
```

### Found, with a draft for that song (200)

```json
{
  "found": true,
  "matches": [
    {
      "song_id": "piesa-doi", "title": "Piesa Doi", "artist": "Artist Exemplu",
      "song_start_s": 13.1, "song_end_s": 23.57,
      "clip_start_s": 1.09, "clip_end_s": 11.56,
      "offset_s": 12.0, "hits": 160, "confidence": 0.996, "found": true
    },
    {
      "song_id": "piesa-trei", "title": "Piesa Trei", "artist": "Artist Exemplu",
      "song_start_s": 31.32, "song_end_s": 31.42, "clip_start_s": 10.61, "clip_end_s": 10.7,
      "offset_s": 20.71, "hits": 3, "confidence": 0.0, "found": false
    }
  ],
  "song": {
    "song_id": "piesa-doi", "title": "Piesa Doi", "artist": "Artist Exemplu",
    "song_start_s": 13.1, "song_end_s": 23.57, "clip_start_s": 1.09, "clip_end_s": 11.56,
    "offset_s": 12.0, "hits": 160, "confidence": 0.996, "found": true
  },
  "drafts": [
    {"sale_id": "s_014", "licence_id": "SN-2026-0007", "customer_name": "Cafeneaua Exemplu",
     "created_at": "2026-12-12T10:42:00Z"}
  ],
  "has_draft": true,
  "drafts_checked": true,
  "offer": {"song_id": "piesa-doi", "customer_kind": "local_brand", "total": 170, "currency": "EUR",
            "example": true, "label": "170 EUR, exemplu"},
  "note": "Verificăm doar fișierul încărcat.",
  "clip_seconds": 12.03,
  "songs_indexed": 3,
  "elapsed_s": 0.189
}
```

### Found, no draft yet (200)

Same shape, with `"drafts": []`, `"has_draft": false`. `offer` is filled: the console can offer the song at that
example price.

### Not one of our songs (200)

```json
{
  "found": false,
  "matches": [
    {"song_id": "piesa-unu", "title": "Piesa Unu", "artist": "Artist Exemplu", "song_start_s": 6.57,
     "song_end_s": 6.66, "clip_start_s": 6.18, "clip_end_s": 6.27, "offset_s": 0.39, "hits": 3,
     "confidence": 0.099, "found": false}
  ],
  "song": null,
  "drafts": [],
  "has_draft": false,
  "drafts_checked": true,
  "offer": null,
  "note": "Verificăm doar fișierul încărcat.",
  "clip_seconds": 12.03,
  "songs_indexed": 3,
  "elapsed_s": 0.045
}
```

`matches` can hold weak entries (a few hits) even when nothing was found. Show `song`, not `matches`, as the answer.

### Fields

| Field | Meaning |
|---|---|
| `found` | One of our songs plays in the file. Same as `song != null` |
| `song` | The best match when `found`, else `null` |
| `matches` | Up to 5 songs, best first. Only the first can have `found: true` |
| `song_start_s`, `song_end_s` | The seconds of the song that the file's sound covers ("din piesă: 1:27 – 1:39") |
| `clip_start_s`, `clip_end_s` | Where in the file that sound sits |
| `offset_s` | The second of the song that plays at second 0 of the file (can be negative when the music starts later) |
| `hits` | Landmarks of the file that agree with this song at this offset |
| `confidence` | 0..1. `found` is true exactly when the best song's confidence is 0.5 or more |
| `drafts` | Issued drafts (status `draft_issued`) for the found song, newest first |
| `has_draft` | `drafts` is not empty |
| `drafts_checked` | `false` when the sales could not be read: then do not say "no draft", say the drafts could not be checked |
| `offer` | Example price for a local brand on the default use, or `null` when not found or when pricing failed. `total` is whole EUR; always show it with "exemplu" (`label` already says it) |
| `note` | Show it with every result |
| `clip_seconds` | Length of the file's sound that was compared (only the first 10 minutes of a file are compared) |
| `elapsed_s` | Seconds the comparison took |

### Errors

Every error body is `{"detail": <Romanian text for the console>, "code": <stable id>, "note": ...}`.

| Status | `code` | `detail` |
|---|---|---|
| 422 | `no_audio` | Fișierul nu are pistă de sunet. Încarcă un video cu sunet sau un fișier audio. |
| 422 | `silent` | În fișier nu se aude nimic: pista de sunet este liniște. |
| 422 | `too_short` | Sunetul din fișier are 2,0 secunde. Avem nevoie de cel puțin 3 secunde. |
| 422 | `unreadable` | Fișierul nu poate fi citit ca video sau audio. |
| 422 | `empty` | Fișierul încărcat este gol. |
| 422 | `no_file` | Trimite fișierul în câmpul „file”. |
| 413 | `too_large` | Fișierul este mai mare de 200 MB. |
| 503 | `no_ffmpeg` | Lipsește ffmpeg pe acest calculator. |

Example:

```json
{"detail": "Fișierul nu are pistă de sunet. Încarcă un video cu sunet sau un fișier audio.", "code": "no_audio",
 "note": "Verificăm doar fișierul încărcat."}
```

## GET /api/detect/status

```json
{"songs_indexed": 54, "built_at": "2026-12-12T14:57:32", "building": false, "songs_available": 54}
```

`songs_available` counts song folders with a master file; when it is larger than `songs_indexed`, the next detect
(or a rebuild) adds the rest. `built_at` is `null` before the first build.

## POST /api/detect/rebuild

```
curl -X POST http://127.0.0.1:8000/api/detect/rebuild
```

```json
{"songs_indexed": 54, "built_at": "2026-12-12T14:57:32", "building": true, "songs_available": 54, "started": true}
```

`started` is `false` when a build was already running. With `?wait=true` the answer comes when the index is ready
(`"building": false`). Same from the command line: `.venv/bin/python tools/build_fingerprints.py`.

## How the comparison works, and the threshold

The sound is decoded to mono at 11 025 Hz. The loud peaks of its spectrogram are paired (a peak with the next few
peaks close in pitch within 1.5 s); each pair is a landmark. A file's landmarks are looked up in the index and vote
for (song, offset). A song that plays in the file collects many landmarks at one offset; other songs collect a few
scattered ones.

`found` needs both: at least 20 hits at the best offset, and at least 3 times the hits of the second best song.

Measured on this laptop's 54 songs, a 12 s excerpt from the middle of each song, compared against the full index and
again with that song left out (so the best answer is a wrong song):

| Case | Right song, hits (lowest / median) | Best wrong song, hits (highest) | Best / second best |
|---|---|---|---|
| Clean excerpt | 54 of 54, 999 / 2685 | 17 | right: 92 or more; wrong: 2.3 or less |
| 12 dB quieter, white noise 5 dB under the music | 54 of 54, 28 / 316 | 17 | right: 4.0 or more; wrong: 1.7 or less |

No wrong song reached 20 hits or a lead of 3 in any case, so 20 and 3 sit between the two groups; the lead is the
wider gap. The hardest right case (28 hits, lead 4.0, confidence 0.62) still passes.
