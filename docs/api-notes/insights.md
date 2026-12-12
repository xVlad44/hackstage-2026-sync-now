# Insights API (label console) and catalogue tags

Read-only views for the label console. Nothing here writes. Every amount is an example (EUR) and every response
that carries an amount says `"example": true`; the screen must say "exemplu" next to every amount. Never call any
of it revenue ("venit"): these are requests and example prices.

Router: `api/routes_insights.py` (`router`, no prefix). Logic: `api/commerce/insights.py`. Tags:
`api/commerce/catalogue.py`. All names and values below are made-up examples.

Statuses and the counter each one feeds:

| Sale `status` | Counter key | Label (`status_label`, from `labels.STATUSES`) |
|---|---|---|
| `draft_issued` | `issued` | Draft emis |
| `pending_approval` | `waiting` | Așteaptă acord |
| `refused` | `refused` | Refuzat |
| `revoked` | `revoked` | Draft retras |
| `lead` | `lead` (`leads` in /today) | Pregătită pentru echipa de parteneriate |

`total` / `requests` count every row, whatever its status.

**Example rows.** Rows written by the seed script carry `"seed": true`. `/demand` and `/today` leave them out
unless `include_seed=1`. `/artists` and `/artists/{artist}` keep them by default (like `/api/sales`), and leave
them out with `include_seed=0`. `include_seed` accepts `1`/`0`/`true`/`false`.

Errors use the same shape as the commerce routes: `{"detail": {"error": "...", "message": "Romanian text"}}`.

---

## 1. GET /api/insights/demand?include_seed=0

Requests by industry (the sale's `category`). Only industries with at least one request. Sorted by `total`,
largest first; ties keep the order of the form's industry list (`GET /api/options`).

```
GET /api/insights/demand
```

```json
{
  "categories": [
    {"id": "coffee", "label": "Cafea", "issued": 3, "waiting": 1, "refused": 0, "revoked": 0, "lead": 0, "total": 4},
    {"id": "betting", "label": "Pariuri și jocuri de noroc", "issued": 0, "waiting": 1, "refused": 1, "revoked": 0, "lead": 0, "total": 2},
    {"id": "fashion", "label": "Modă", "issued": 1, "waiting": 0, "refused": 0, "revoked": 0, "lead": 1, "total": 2}
  ],
  "totals": {"issued": 4, "waiting": 2, "refused": 1, "revoked": 0, "lead": 1, "total": 8},
  "include_seed": false,
  "note": "Cereri la masa noastră, nu cererea din piață.",
  "generated_at": "2026-12-12T15:04:10Z"
}
```

| Field | Meaning |
|---|---|
| `categories[].id` | Industry id (`GET /api/options` → `categories[].id`) |
| `categories[].label` | Romanian industry label |
| `issued` / `waiting` / `refused` / `revoked` / `lead` | Requests in that status now |
| `total` | Every request in that industry |
| `totals` | The same counters over all industries |
| `include_seed` | Whether example rows were counted |
| `note` | Show it under the chart, as is |
| `generated_at` | When the view was built, UTC |

Empty: `"categories": []` and every total `0`.

---

## 2. GET /api/insights/today?include_seed=0&since=<ISO, optional>

Counters for the stage. "Today" is the laptop's local date, from local midnight. With `since`, the window starts
there instead: a date (`2026-12-12`, local midnight) or a date-time (`2026-12-12T15:00:00+02:00`,
`2026-12-12T13:00:00Z`; no offset means local time). Encode `+` as `%2B` in the URL (an unencoded `+` that
arrives as a space is also accepted). A request counts when its `created_at` is at or after the start.

```
GET /api/insights/today
GET /api/insights/today?since=2026-12-12T15:00:00%2B02:00
```

```json
{
  "date": "2026-12-12",
  "since": "2026-12-12T00:00:00+02:00",
  "include_seed": false,
  "requests": 14,
  "issued": 7,
  "waiting": 2,
  "refused_by_rules": 2,
  "revoked": 1,
  "leads": 1,
  "median_seconds_to_draft": 50.0,
  "measured_drafts": 3,
  "approved_by_label": {"median_seconds_to_draft": 620.0, "measured_drafts": 1},
  "launch_offer_drafts": [
    {"song_id": "piesa-exemplu", "title": "Piesa Exemplu", "count": 2},
    {"song_id": "alta-piesa", "title": "Altă Piesă Exemplu", "count": 1}
  ],
  "last_request_at": "2026-12-12T14:05:00Z",
  "generated_at": "2026-12-12T14:06:12Z"
}
```

| Field | Meaning |
|---|---|
| `date` | Local date of the window's start, `YYYY-MM-DD` |
| `since` | The window's start, ISO with offset |
| `requests` | Every request in the window, leads included |
| `issued` | Requests now `draft_issued` |
| `waiting` | Requests now `pending_approval` |
| `refused_by_rules` | Requests refused at once by the artist's rules (`decision.by == "rules"`, or no decision on an old row). Refusals by the label at approval are not in it |
| `revoked` | Requests now `revoked` |
| `leads` | Requests now `lead` |
| `median_seconds_to_draft` | Median seconds from the start of the flow on the phone to the draft, for drafts the rules issued at once, one decimal; `null` when nothing was measured |
| `measured_drafts` | How many requests the median rests on. Show the median only with this number |
| `approved_by_label` | `{"median_seconds_to_draft", "measured_drafts"}`, the same two numbers for drafts the label approved by hand in the console. Kept out of the main median: their time includes a person's wait |
| `launch_offer_drafts` | Drafts now `draft_issued` that were taken with the launch offer ("Ofertă de lansare", `use.mode == "promo"`), per song, most first. `title` is the song title stored on the sale |
| `last_request_at` | Newest `created_at` in the window (UTC), `null` when none |
| `generated_at` | When the view was built, UTC |

How a request is measured: only when the phone sent `flow_started_at` (the moment the camera opened). Then the
sale's own `seconds_to_draft` when it is a number, else `issued_at` minus `flow_started_at`; a negative difference is
not a measurement. A request without `flow_started_at` is never measured and is not in `measured_drafts`: its
`created_at` is the moment of an automatic draft, so it would always read 0 s. A request the label approved by hand
(`decision.by == "label"`) is counted in `approved_by_label`, not in the main median.

Errors:

```
GET /api/insights/today?since=ieri
422 {"detail": {"error": "bad_request",
     "message": "Parametrul since nu este o dată ISO: ieri. Exemplu: 2026-12-12T15:00:00+02:00."}}
```

---

## 3. GET /api/insights/artists?include_seed=1

The console seen per artist. One row per artist string from the catalogue, as written (a song by "Ana Exemplu &
Ion Exemplu" belongs to that whole string; names are not split). Artists with no requests are listed too, with
zeros. Songs without an artist are left out. Sorted by `requests`, most first, then by name. A bare JSON array.

```
GET /api/insights/artists
```

```json
[
  {
    "artist": "Artist Exemplu",
    "songs": [{"song_id": "piesa-exemplu", "title": "Piesa Exemplu"},
              {"song_id": "alta-piesa", "title": "Altă Piesă Exemplu"}],
    "requests": 4,
    "issued": 2,
    "waiting": 1,
    "refused": 1,
    "revoked": 0,
    "lead": 0,
    "example_total": 300,
    "artist_share_total": 65.0,
    "currency": "EUR",
    "example": true
  },
  {
    "artist": "Ana Exemplu & Ion Exemplu",
    "songs": [{"song_id": "duet-exemplu", "title": "Duet Exemplu"}],
    "requests": 0, "issued": 0, "waiting": 0, "refused": 0, "revoked": 0, "lead": 0,
    "example_total": 0, "artist_share_total": 0.0, "currency": "EUR", "example": true
  }
]
```

| Field | Meaning |
|---|---|
| `artist` | The artist string as written in the song's analysis |
| `songs` | That artist's songs in the catalogue |
| `requests` | Every request for those songs |
| `issued` / `waiting` / `refused` / `revoked` / `lead` | Requests in that status now |
| `example_total` | Sum of the example prices of requests now `draft_issued`, whole EUR. Show as "… EUR, exemplu" |
| `artist_share_total` | The artist's share of that sum (each draft's price × its `split.artist`), EUR, two decimals, example |
| `currency` | `EUR` |
| `example` | Always `true` |

A request is attributed through its `song_id` to the catalogue's artist for that song; a request for a song no
longer in the catalogue falls back to the artist stored on the sale.

---

## 4. GET /api/insights/artists/{artist}?include_seed=1

One artist. `{artist}` is matched ignoring case, accents and extra spaces (`serban proba` finds "Șerban Probă"),
but otherwise as the whole string: a part of a duo's string does not match. URL-encode it
(`/api/insights/artists/Ana%20Exemplu%20%26%20Ion%20Exemplu`).

```
GET /api/insights/artists/Artist%20Exemplu
```

```json
{
  "artist": "Artist Exemplu",
  "example": true,
  "modes": [{"id": "auto", "label": "Automat"}, {"id": "approval", "label": "Doar cu acord"},
            {"id": "refused", "label": "Niciodată"}],
  "categories": [{"id": "coffee", "label": "Cafea"}, {"id": "food", "label": "Mâncare și restaurante"}],
  "songs": [
    {
      "song_id": "piesa-exemplu",
      "title": "Piesa Exemplu",
      "rights": "clear",
      "rights_label": "Drepturi verificate",
      "offered": true,
      "tier": "hit",
      "tier_label": "Hit",
      "categories": {"coffee": "auto", "betting": "approval", "alcohol": "approval", "politics": "refused"},
      "approval_labels": ["Alcool", "Pariuri și jocuri de noroc"],
      "refused_labels": ["Politică"],
      "artist_share": 0.2,
      "price": {"base": 300, "currency": "EUR", "source": "artist"},
      "artist_price": 300
    }
  ],
  "requests": [
    {
      "sale_id": "s_012",
      "created_at": "2026-12-12T14:05:00Z",
      "customer_name": "Cafeneaua Exemplu",
      "category": "coffee",
      "category_label": "Cafea",
      "song_id": "piesa-exemplu",
      "song_title": "Piesa Exemplu",
      "status": "draft_issued",
      "status_label": "Draft emis",
      "amount": 200,
      "artist_share_amount": 40.0,
      "currency": "EUR",
      "example": true,
      "seed": false
    }
  ],
  "totals": {"requests": 1, "issued": 1, "waiting": 0, "refused": 0, "revoked": 0, "lead": 0,
             "example_total": 200, "artist_share_total": 40.0, "currency": "EUR", "example": true},
  "include_seed": true,
  "generated_at": "2026-12-12T14:06:12Z"
}
```

(`categories` at the top and `songs[].categories` list all 23 industries; shortened here.)

| Field | Meaning |
|---|---|
| `modes` | The three modes with their labels, as in `GET /api/rules` |
| `categories` | Every industry id with its label, in the form's order |
| `songs[].categories` | Mode per industry for that song (`auto` / `approval` / `refused`), the same source as `GET /api/rules` (catalogue starting modes plus the console's overrides) |
| `songs[].approval_labels` / `refused_labels` | Labels of the industries set to "Doar cu acord" / "Niciodată" |
| `songs[].artist_share` | The artist's share of each example price (0..1) |
| `songs[].price` | The song's example starting price, as in `GET /api/rules` (`source` `artist` or `grid`) |
| `songs[].artist_price` | The artist's own price in whole EUR when set, else `null` |
| `requests` | That artist's requests, newest first |
| `requests[].amount` | The request's example price in whole EUR (a lead's is 0). Shown for every status; only `draft_issued` rows count in `totals` |
| `requests[].artist_share_amount` | `amount` × the request's artist share, EUR, two decimals, example |
| `requests[].seed` | `true` on example rows from the seed script |
| `totals` | Same counters and sums as one row of the list in section 3 |

Unknown artist:

```
GET /api/insights/artists/Nimeni%20Exemplu
404 {"detail": {"error": "unknown_artist", "message": "Artistul Nimeni Exemplu nu are piese în catalog."}}
```

---

## 5. Catalogue tags: GET /api/catalogue → `songs[].tags`

Every song in `GET /api/catalogue` gains `tags`. Every other field of the song is unchanged (`tempo_bpm` and
`moods` at the top level stay as they were; the tag copies are cleaned and rounded).

```json
{
  "song_id": "piesa-exemplu",
  "title": "Piesa Exemplu",
  "…": "every existing field, unchanged",
  "tags": {
    "moods": ["energetic", "bright"],
    "tempo_bpm": 128.0,
    "tempo_label": "rapid",
    "energy": 0.81,
    "energy_label": "ridicată",
    "language": "ro",
    "genre": "pop",
    "lyric_mood": ["jucăuș", "îndrăgostit"],
    "theme": "despre o vară la mare",
    "flags": [],
    "basis": "lyrics",
    "auto": true,
    "note": "Etichete automate, neverificate."
  }
}
```

A song with nothing to read (no analysis, no notes):

```json
"tags": {"moods": [], "tempo_bpm": null, "tempo_label": null, "energy": null, "energy_label": null,
         "language": null, "genre": null, "lyric_mood": [], "theme": null, "flags": [], "basis": null,
         "auto": true, "note": "Etichete automate, neverificate."}
```

| Key | Source | Values |
|---|---|---|
| `moods` | `analysis.json` → `features.moods` | list of English mood words (`warm`, `bright`, `energetic`, `calm`, …); `[]` when missing |
| `tempo_bpm` | `analysis.json` → `tempo_bpm` | number, one decimal; `null` when missing |
| `tempo_label` | from `tempo_bpm` | `lent` below 95 bpm, `mediu` 95 to 119.9, `rapid` from 120; `null` when no tempo |
| `energy` | `analysis.json` → `features.energy` | 0..1, two decimals; `null` when missing |
| `energy_label` | from `energy` | `calmă` below 0.65, `medie` 0.65 to 0.749, `ridicată` from 0.75; `null` when no energy. The analysis's energies sit between about 0.55 and 0.9, so the bands are cut inside that range |
| `language` | `meta.json` → `notes.language` | short code such as `ro`, `en`; `null` when missing |
| `genre` | `meta.json` → `notes.genre` | text or `null` |
| `lyric_mood` | `meta.json` → `notes.lyric_mood` | up to 5 Romanian words for the mood of the words; `[]` when missing |
| `theme` | `meta.json` → `notes.theme` | one Romanian sentence on what the song is about, or `null` |
| `flags` | `meta.json` → `notes.flags` | any of `explicit_language`, `sexual`, `alcohol`, `drugs`, `violence`; `[]` when none |
| `basis` | `meta.json` → `notes.basis` | what the notes were written from: `lyrics`, `captions` or `title`; `null` when missing |
| `auto` | | always `true` |
| `note` | | always "Etichete automate, neverificate." Show it wherever tags are shown |

The notes are cleaned the same way the matcher reads them (`songbrain.match.load_notes`), so the console shows the
same tags the model is given. Only `notes` is read from `meta.json`; lyric and caption files are never read or
served.
