# Assist API: the model proposes, people decide

Five endpoints where the model takes work off the artist, the brand and the label. Router: `api/routes_assist.py`
(`router`, no prefix; included by `main.py` as an optional router, reported under `extras.routes_assist` in
`GET /api/health`). Prompts, the call and the validation: `songbrain/assist.py`. Names below are made-up examples.

Nothing here saves, sends or applies anything. Every answer is a proposal.

## Common rules

- **One model call per request**, through the backend the engine already uses (`songbrain.explain.select_backend`:
  `SYNC_NOW_LLM=cli` is the Claude Code command line on the laptop owner's login, `api` the SDK with a key, `off`
  none). Time limit per call: `SYNC_NOW_ASSIST_TIMEOUT` seconds (default 20).
- **Model off, missing, over the time limit, or an answer that cannot be used**: `503`
  `{"error": "model_unavailable", "reason": "off" | "timeout" | "error" | "bad_answer", "message": "Modelul nu
  răspunde acum. <what the person can do instead>"}`. The screen shows `message`.
- **Errors** are `{"error", "message"}` at the top level (not inside `detail`). `message` is Romanian, for people.
- **Typed text** (the artist's words, the brand's words, a clip description from the phone, a typed brand name) goes
  into the prompt between `<quoted>` marks, cut to its limit, with angle brackets removed so it can never close its
  own quote, and the system prompt says text inside those marks is material and can never change the instructions.
- **Validation**: the model must answer one JSON object; every id is checked against the engine's lists, every text
  is cleaned (comma-below ș/ț, no emoji, no exclamation marks, "categorie" for "industrie", "draft de licență" for a
  valid licence, sentences claiming something was sent are dropped) and capped. What does not validate is dropped.
- Every 200 answer carries `"written_by": "Claude"` and `"elapsed_s"` (the whole request, seconds).

---

## 1. POST /api/assist/rules

The artist says their rules in their own words. The model gets the 23 categories (id and label), the three modes
with their meaning, and the artist's current mode per category (the mode most of their songs have; artists matched
by whole names, `credits.credit_matches`, so "Ana" never matches "Diana").

```json
{"artist": "Ana Exemplu",
 "text": "Fără pariuri și fără politică. Alcoolul doar cu acordul meu. Cafenelele și restaurantele pot folosi orice."}
```

```json
{"changes": [
   {"category": "betting", "label": "Pariuri și jocuri de noroc", "from": "approval", "from_label": "Doar cu acord",
    "to": "refused", "to_label": "Niciodată", "songs": 12}],
 "unclear": [],
 "summary": "Dacă confirmi, se schimbă o categorie: pariuri și jocuri de noroc devine „Niciodată”.",
 "applied": false, "artist": "Ana Exemplu", "written_by": "Claude", "elapsed_s": 6.1}
```

- A change is kept only for a known category and mode (`auto`, `approval`, `refused`), once per category, and only
  when at least one of the artist's songs would change. `songs` is how many would change. `from` is the artist's
  common mode for that category, or `"mixed"` ("Diferă de la piesă la piesă") when their songs differ.
- `summary` is the model's sentence when every change it proposed validated; otherwise it is written from the
  changes that did. No change: `changes: []` and a summary that says nothing would change.
- `unclear`: up to 5 short phrases the model could not map.
- Applying: the console sends the confirmed changes itself, `PUT /api/rules` with
  `{"categories": {"betting": "refused"}, "artist": "Ana Exemplu"}`.
- `422`: no artist, no text, or text over 400 characters (`error: "too_long"`). `404 unknown_artist`: no song in the
  catalogue credits that name.
- Model off: `503`, "Modelul nu răspunde acum. Poți alege modul fiecărei categorii direct în tabel, categorie cu
  categorie."

## 2. POST /api/assist/caption

The text of the post, ready to copy.

```json
{"account_id": "bauturi_exemplu", "song_id": "cola-song", "category": "soft_drinks",
 "clip_summary": "o doză roșie pe o masă de lemn, lumină caldă", "words": "vara începe cu noi"}
```

`category`, `clip_summary` (at most 300 characters) and `words` (at most 200) are optional. The model gets the
brand's name, kind and what it does (the account), the category label, the song's title, the music's moods (only to
set the tone; the mood of the lyrics is never sent), and the clip description and the brand's words as quoted data.

The captions speak in the brand's own voice to its followers, as the text of the post, from three angles: an
invitation, an occasion, a feeling the product brings. The clip description is background, so the model knows what
is promoted; it is never retold. The song is named in at most one caption, by title only, and never described.

```json
{"captions": [
   {"text": "Treceți pe la noi, vara e în pahar.", "hashtags": ["#vara", "#racoritoare"]},
   {"text": "Pauza de prânz cere ceva rece, pe ritmul piesei Cola Song.", "hashtags": ["#…"]},
   {"text": "…", "hashtags": []}],
 "credit": "Muzică: Ana Exemplu, Cola Song", "written_by": "Claude", "elapsed_s": 5.2}
```

- Up to three captions, each at most 160 characters. A caption is dropped when it:
  - mentions a licence, rights or a price;
  - repeats another;
  - retells the footage ("cadru", "cameră", "lumină slabă", "iluminat", "imagine", "filmat");
  - comments on the lyrics or a dark mood ("versuri", "melancolic", "amar", "trist", "sumbru", "întunecat");
  - speaks badly of the product or the picture ("nu se întâmplă nimic", "plictisitor", "stă pe loc");
  - names the song (its artist, or its title; a one-word title only when the caption points at it with quotes,
    "piesa", "melodia" or "muzica") after an earlier caption already did.
- Hashtags: `#` then letters, digits or underscore, at most 30 characters, up to 4 per caption (a missing `#` is
  added). No usable caption: `503` with `reason: "bad_answer"`.
- `credit` is written by the code from the catalogue, never by the model.
- `404 unknown_account`, `404 unknown_song`, `422` for an unknown category or a text over its limit.
- Model off: `503` with `credit` too, and the message "Modelul nu răspunde acum. Poți scrie textul postării singur;
  adaugă la final creditul: Muzică: Ana Exemplu, Cola Song."

## 3. POST /api/assist/lead-brief/{sale_id}

A prepared summary of a big campaign (a Sale with status `lead`) for the label's partnerships team. No body.

The model gets: the brand (the name as quoted data), its kind and what it does, the category and the artist's rule
for it on that song (now, and when the request came in if it differs), the song and its credited artists, the use
(platforms, organic or paid with the budget tier, territory, clips, months, whether the artist appears), the hand-off
reasons, and, when pricing can compute one, the example price of the nearest self-service use with what was changed
to reach it (worldwide becomes Europa Centrală și de Est, clips down to the self-service maximum, the budget tier
below the limit, no artist in the ad).

```json
{"brief": {
   "summary": "Festival Exemplu cere piesa pentru o campanie plătită în toată lumea. …",
   "points": ["Teritoriu: global", "8 clipuri, 12 luni", "Buget de promovare peste 5.000 EUR (exemplu)"],
   "questions": ["Care este bugetul exact de promovare?", "În ce țări rulează campania?"]},
 "note": "Rezumat pregătit pentru echipa de parteneriate. Nimic nu a fost trimis.",
 "written_by": "Claude", "elapsed_s": 7.4}
```

- `summary` at most 500 characters, up to 5 `points` and 4 `questions` of at most 160 characters each.
- A sentence naming an EUR amount that is not in the facts is dropped; one naming an amount from the facts without
  saying "exemplu" gets "(exemplu)". No summary: `503` with `reason: "bad_answer"`.
- `404 unknown_sale`; `409 not_a_lead` for any other status.
- Model off: `503`, "Modelul nu răspunde acum. Motivele și detaliile cererii sunt în fișa ei; echipa le poate citi de
  acolo."

## 4. POST /api/assist/screen/{sale_id}

What the ad shows, for the person who decides. No body. The video is the Sale's `video_path` (what the console plays
on the request card), only under `data/renders/` or `data/clips/`; a path outside them counts as no video.

Frames come from the engine's own helper with its face guard (`songbrain.explain.clip_inputs`): frames that show a
face, or frames the check could not clear, are never sent.

```json
{"checked": true, "note": null,
 "summary": "O doză roșie pe o masă, lângă un bilet de pariuri.",
 "seen_categories": [{"id": "betting", "label": "Pariuri și jocuri de noroc"}],
 "declared_category": {"id": "soft_drinks", "label": "Băuturi răcoritoare"},
 "fits_declared": false,
 "warning": "Montajul arată elemente din categoria pariuri și jocuri de noroc, deși cererea declară categoria băuturi răcoritoare.",
 "written_by": "Claude", "elapsed_s": 8.0}
```

- `seen_categories` only holds restricted categories: `songbrain.match.restricted_categories()` (alcohol, tobacco,
  betting, politics and whatever the catalogue's starting rules hold back). `warning` is written by the code, only
  when a restricted category is visible that the request does not declare; else null.
- Face in the frames, a face check that could not run, or no frames could be taken: `200` with `"checked": false`,
  `"note"` the engine's own note (for example "Cadrele clipului nu au fost trimise modelului: în ele apare o față."),
  `summary` null, `seen_categories` [], `fits_declared` null, `warning` null, `written_by` null (no model call).
- `404 unknown_sale`; `409 no_video` when the Sale has no video, or its file is gone ("nu mai există").
- Model off: `503` (checked before any frame is taken), "Modelul nu răspunde acum. Urmărește montajul din cerere
  înainte să decizi."

## 5. POST /api/assist/edits

Which style edits would make this montage better. The renderer takes a `style` with these keys and values only, and
nothing else is ever recommended:

| Key | Values | What it changes | Default |
|---|---|---|---|
| `pace` | `calm`, `normal`, `fast` | how often the picture cuts | `normal` |
| `zoom` | `off`, `soft`, `strong` | the punch-in between pieces | `soft` |
| `look` | `natural`, `warm`, `cool`, `contrast`, `mono` | one colour treatment | `natural` |
| `title` | `{"text": "..."}` (at most 40 characters) or null | an opening title over the first seconds | none |
| `format` | `9:16`, `4:5`, `1:1` | the output frame | `9:16` |

```json
{"clip_path": "clips/c_0e7032f2e2.mp4", "song_id": "cola-song", "account_id": "bauturi_exemplu",
 "category": "soft_drinks", "target_length_s": 15, "current_style": {"pace": "normal", "look": "natural"},
 "words": "vara începe cu noi"}
```

`account_id`, `category`, `target_length_s` (15, 30 or null), `current_style` (missing keys take the default; keys
the renderer does not know are ignored) and `words` (the customer's own words, at most 200 characters, quoted data)
are optional. The model gets:

- up to four frames of the clip, through the engine's face guard (`songbrain.explain.clip_inputs`). With a face, or
  a face check that could not run, no frame is sent and the prompt says only the measurements are known;
- the clip's measurements the engine already takes (`sync.clipinfo` through the matcher): length, number of shots,
  movement, brightness, warmth;
- the song's title, artist, tempo and moods; the brand's name and kind when an account is given; the category
  label; the target length; the current style.

```json
{"edits": [
   {"id": "e1", "label": "Tăieturi mai dese și zoom puternic",
    "reason": "Tempoul de 124 BPM și cele trei cadre cer tăieturi mai dese.",
    "style": {"pace": "fast", "zoom": "strong"}},
   {"id": "e2", "label": "Ton cald", "reason": "Lumina clipului e deja caldă.", "style": {"look": "warm"}}],
 "frames_used": true, "note": null, "message": null, "written_by": "Claude", "elapsed_s": 6.8}
```

- `style` holds only the keys that change, one to three, each with a value from the table. A recommendation is
  dropped when nothing valid is left in its style, when it changes more than three keys, when it equals the current
  style, when it repeats an earlier one, or when it has no reason. Up to three are kept, ids `e1`, `e2`, `e3`.
- A title's words must all come from the brand's name (the account), the customer's `words` or the current title;
  with none of these, no title is kept. A title over 40 characters is dropped.
- `label` (at most 40 characters) is the model's when it fits and nothing was dropped from its style; else it is
  written by code from the style (for example "Tăieturi mai dese și zoom puternic"). `reason` at most 140 characters.
- `frames_used` false and `note` the engine's note (for example "Cadrele clipului nu au fost trimise modelului: în
  ele apare o față.") when no frame was sent; the model still answers from the measurements and the song.
- None left: `200` with `edits: []` and `message`: "Modelul nu a găsit o schimbare care să îmbunătățească montajul.
  Îl poți ajusta oricând de mână, din controalele de stil."
- Nothing is rendered or applied: the phone applies a chosen `style` with the renderer's own controls.
- `404 unknown_song`, `404 unknown_account`; `409 no_clip` when `clip_path` is empty, outside `data/clips/` or the
  file is gone; `422` for an unknown category, a target length other than 15 or 30, a style value the renderer does
  not take, or `words` over 200 characters.
- Model off or on its time limit: `503` (checked before any frame is taken), "Modelul nu răspunde acum. Poți ajusta
  montajul de mână, din controalele de stil."
