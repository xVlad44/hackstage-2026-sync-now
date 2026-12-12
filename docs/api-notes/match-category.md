# Match: no category sent, when to ask, the customer's correction, who picked

For the phone (results screen). Applies to `POST /api/match` and `POST /api/match-and-render`; both answer the same
fields below (match-and-render adds its usual `job_id` per candidate, `explain_id`, `clip_path`, `clip_url`,
`preloaded`, `match_elapsed_s`). Everything is additive: every field that existed keeps its name and meaning, and a
phone that still sends `category` works as before.

## Request

```json
{"brief": "o promoție pentru Cafeneaua Exemplu", "clip_id": "c_1a2b3c4d5e", "customer_kind": "local_brand"}
```

- `category`: **leave it out.** Absent, `null`, `""` and spaces all mean "none sent"; the engine detects the industry
  from the clip (the look at two frames) or from the brief. An id that is not in `GET /api/options` is dropped.
- `category_confirmed` (new, optional, default false): send `true` together with `category` only when the customer
  corrected the industry on the results screen. Then that category is used whatever the clip shows. Without a
  `category` the flag is ignored.

## Response fields

| Field | Meaning |
|---|---|
| `detected_category` | Unchanged: `{"id", "label", "source": "model" \| "words" \| null, "confidence", "why"}`. What was detected, also when the customer's category is used |
| `category_used` | The category the songs were picked for. **Never null any more**: the category sent (and confirmed), else the clip's when it beats the form, else the detected one (a guess when `category_confirm.needed`), else `"other"` (label "Alt domeniu") |
| `category_conflict` | Unchanged: `{"sent", "detected"}` when the clip beat the category sent, else null. Always null with `category_confirmed` |
| `category_confirm` | `{"needed": bool, "reason": "low_confidence" \| "no_signal" \| null, "suggestions": [{"id", "label"}], "basis": "words" \| "clip" \| "none"}` (at most three suggestions) |
| `picked_by` | `"model"`, `"features"`, `"pin"` or `"customer"` (songs the customer chose, `song_ids`) |
| `pin_kind` | `"clip"` for a replayed exact pin, `"product"` for a pin found by what the look saw (docs/demo-pins.md), null for every other answer |
| `picked_by_label` | The sentence for who picked (see "Who picked" below) |
| `pinned` | Unchanged: true for a replayed rehearsal run (then `picked_by` is `"pin"`) |
| `pinned_label` | New: `"Piese alese de Claude la repetiție. Tăierea și montajul se fac acum."` for a replayed run, null otherwise |
| `clip_trimmed_to_s` | New: the limit (`max_clip_s`, 60 s by default) when the clip was longer and only its first `max_clip_s` seconds were used; null otherwise |
| `clip_length_s`, `max_clip_s` | New: the clip length used (after any trim; null without a clip) and the limit in force |
| per candidate `reason_main`, `reasons_more` | New: the main reason (the model's or the saved run's own) and the measured ones, secondary. `reasons` is unchanged for older readers |

### When to ask (`category_confirm`)

- `needed: true, reason: "no_signal"`: nothing named an industry (no frames seen, or the look saw no product, and
  neither the model nor the word list found one in the brief). `category_used` is `"other"`. `suggestions` can be
  empty: then show the full list from `GET /api/options`.
- `needed: true, reason: "low_confidence"`: an industry was found with a confidence under 0.6 (for example one
  word in the brief, or a hesitant look). `category_used` is that guess.
- `needed: false`: the detection is sure (0.6 or more), or the customer sent the category and it is the one used,
  or sent it with `category_confirmed`. `reason` is null and `suggestions` is `[]`. The screen can still show
  "Categorie detectată: …" with a way to change it (full list from `GET /api/options`).
- `suggestions` (since the judges' review, 12 Dec): restricted categories first (alcohol, tobacco, betting,
  politics, and any the catalogue's rules hold back), so a betting or alcohol brand cannot slip through under a
  lenient category; then the detected category; then the others the brief's words (and the look's description of
  the product) point to. Never more than three.
- `basis`: what the detected category rests on, so the phone can word the question: `"words"` ("not sure from
  your words": the word list, or the model reading the words only), `"clip"` ("not sure from the clip": the look
  at the frames), `"none"` (nothing was detected). Present in every answer, also when `needed` is false.

With a conflict (`category_conflict` not null) the clip read the product with confidence 0.6 or more, so
`needed` is false; show the conflict as before and let the customer correct it.

### Words only (no model, or the model's time ran out)

`detected_category.source` is `"words"`. One word that names a category outright is sure (confidence 0.7, plus 0.1
per further word, at most 0.9): "cafenea", "espresso", "cappuccino", "bere", "pariuri", "laptop" and the rest of
the lists in `songbrain/match.py` (`CATEGORY_WORDS`), Romanian with or without diacritics, and English. Words that
name a category only now and then (`CATEGORY_WEAK`: "meniu", "sală", "abonament", "pun pariu", "alegeri", ...)
alone give 0.5, so the phone asks (`basis: "words"`). When the words name two categories: a restricted one
named outright wins ("Pariuri sportive pentru derby, cote live", "sala de pariuri", "aplicație de pariuri" are
betting); otherwise the more specific one (coffee before food, a soft drink before sport). A restricted category
named only by a weak word ("pun pariu că îți place cafeaua") does not take the category, but the answer is then a
guess (0.55) with the restricted one first in `suggestions`. Two restricted ones named equally ("bere și
pariuri") are a guess too. `why` reads `în cuvintele tale: „espresso”`.

### Who picked (`picked_by_label`)

| `picked_by` | `picked_by_label` |
|---|---|
| `model` | `"Piese alese de Claude, din cuvintele tale și din cadrele clipului"`; only the part that applies: `"…, din cuvintele tale"` (a brief, no frames seen), `"…, din cadrele clipului"` (frames, no brief), `"…, din măsurătorile clipului"` (a clip whose frames were not sent, no brief) |
| `features` | `"Piese alese după măsurători audio"` |
| `pin` | `"Piese alese de Claude la repetiție. Tăierea și montajul se fac acum."` (the same as `pinned_label`); a run saved from the feature ranking: `"Piese alese la repetiție, după măsurători audio. Tăierea și montajul se fac acum."` |

### Reasons (`reason_main`, `reasons_more`)

Show `reason_main` as the reason and `reasons_more` as secondary detail. For a model pick or a saved run,
`reason_main` is the picker's own sentence and `reasons_more` holds the measured tempo line. For a feature pick,
`reason_main` is the mood line when it answers the customer's words (else the tempo line). A measured line never
calls a tempo "cerut" unless the customer's words named one ("lent", "energic", ...), and never reads as a drawback:
"Tempo 125, ritm alert, peste un singur cadru de 10 s cu mișcare lentă."

### Long clips (`clip_trimmed_to_s`, `clip_length_s`, `max_clip_s`)

The server uses at most the first `max_clip_s` seconds of a clip: 60 by default (the usual short-video lengths are
15, 30 and 60 s), or `SYNC_NOW_MAX_CLIP_S` when it is a number from 5 to 120 (read once at start; anything else is
ignored with a log line). `MAX_CLIP_S` in `api/routes_media.py` and `MAX_TARGET_LENGTH` in `songbrain/match.py`
read the same variable. A longer clip is copied to its first `max_clip_s` seconds under `data/clips/trimmed/` and
that copy is matched and rendered; the cut follows the clip's own length (the most whole bars that fit, across
sections when one section is too short). `POST /api/clips`, `POST /api/match`, `POST /api/match-and-render` and
`POST /api/render` carry `clip_trimmed_to_s` (the limit when trimmed, else null), `clip_length_s` (the length
used) and `max_clip_s`. `clip_path` and `clip_url` stay the clip as sent. Suggested line, with the numbers from the
answer: "Am folosit primele {clip_trimmed_to_s} secunde din clip." Over a clip longer than 20 s the first montage
renders alone and the other two wait for it (their job has `waits_for`: the first job's id), so the first video is
ready soonest; over a shorter clip the three render side by side as before.

### Errors

Every error from the media routes (clips, match, render, jobs, explain, media) is
`{"error": "<code>", "message": "<Romanian, says what to do next>", "detail": "<technical text>"}` (a 503 also
has `seat`). Show `message`; never show `detail` or `error`. Codes: `file_too_large`, `no_file`, `empty_file`,
`unreadable_video`, `bad_clip_id`, `bad_clip_path`, `clip_not_found`, `no_preloaded_clips`, `preloaded_not_found`,
`nothing_to_match`, `no_clip`, `job_not_found`, `explain_not_found`, `not_found`, `seat_unavailable`.

A failed render job (`GET /api/jobs/{id}`, `status: "failed"`) has the same three fields: `error` is now a code
(`clip_too_short`, `clip_missing`, `cut_failed`, `render_failed`), `message` the Romanian sentence to show, and
`detail` the technical text. A failed explanation (`GET /api/explain/{id}`) has `error: "explain_failed"`, or
`"pick_fallback"` when the model's pick fell back to the audio measurements, with `message` and `detail`.

### Pre-loaded clips

`GET /api/preloaded-clips` items carry `stand_in`: true for the generated test patterns ("Trei cadre", "Un singur
cadru": the generator's file names, a `test_*` name, or the same bytes as a `data/clips/test_*` file), false for
real footage. Real footage comes first.

## Examples

Brief only, one word that names the category outright (no model): sure, nothing to ask:

```json
POST /api/match
{"brief": "o bere rece pentru terasă", "customer_kind": "local_brand"}

{"candidates": [{"song_id": "s-01", "score": 0.78, "reasons": ["…", "…"], "reason_main": "…",
                 "reasons_more": ["…"], "cut": {"…": "a CutSpec"}}],
 "detected_category": {"id": "alcohol", "label": "Alcool", "source": "words", "confidence": 0.7,
                       "why": "în cuvintele tale: „bere”"},
 "category_used": "alcohol",
 "category_conflict": null,
 "category_confirm": {"needed": false, "reason": null, "suggestions": [], "basis": "words"},
 "picked_by": "features", "picked_by_label": "Piese alese după măsurători audio",
 "pinned": false, "pinned_label": null, "clip_trimmed_to_s": null, "elapsed_s": 0.41}
```

One weak word ("un meniu nou"): `detected_category` food at 0.5, `category_confirm` `{"needed": true, "reason":
"low_confidence", "suggestions": [{"id": "food", "label": "Mâncare și restaurante"}], "basis": "words"}`.

A clip whose look hesitates, with a brief:

```json
POST /api/match-and-render
{"clip_id": "c_1a2b3c4d5e", "brief": "pizza și ceva dulce", "customer_kind": "local_brand"}

{"candidates": [{"song_id": "s-02", "score": 0.86, "reasons": ["…"], "cut": {"…": "a CutSpec"}, "job_id": "r_…"}],
 "detected_category": {"id": "snacks", "label": "Dulciuri și snacks", "source": "model", "confidence": 0.45,
                       "why": "o ciocolată"},
 "category_used": "snacks",
 "category_conflict": null,
 "category_confirm": {"needed": true, "reason": "low_confidence",
                      "suggestions": [{"id": "snacks", "label": "Dulciuri și snacks"},
                                      {"id": "food", "label": "Mâncare și restaurante"}], "basis": "clip"},
 "picked_by": "model", "picked_by_label": "Piese alese de Claude, din cuvintele tale și din cadrele clipului",
 "pinned": false, "explain_id": "e_…", "clip_path": "clips/c_1a2b3c4d5e.mp4", "clip_url": "/media/clips/…",
 "preloaded": false, "match_elapsed_s": 7.9}
```

Nothing to go on (a clip, no brief, the look skipped because of a face; when the look ran but saw no product,
`source` is `"model"` with `id` null, and the rest is the same):

```json
{"detected_category": {"id": null, "label": null, "source": null, "confidence": null, "why": null},
 "category_used": "other",
 "category_conflict": null,
 "category_confirm": {"needed": true, "reason": "no_signal", "suggestions": [], "basis": "none"},
 "picked_by": "model", "picked_by_label": "Piese alese de Claude, din măsurătorile clipului", "pinned": false}
```

The customer corrected it (clip shows a soft drink at 0.9, the customer says coffee):

```json
POST /api/match-and-render
{"clip_id": "c_1a2b3c4d5e", "customer_kind": "local_brand", "category": "coffee", "category_confirmed": true}

{"detected_category": {"id": "soft_drinks", "label": "Băuturi răcoritoare", "source": "model", "confidence": 0.9,
                       "why": "o doză de suc"},
 "category_used": "coffee",
 "category_conflict": null,
 "category_confirm": {"needed": false, "reason": null, "suggestions": [], "basis": "clip"},
 "picked_by": "model", "picked_by_label": "Piese alese de Claude, din cadrele clipului", "pinned": false}
```

The same request without `category_confirmed` keeps the old rule: `category_used` `"soft_drinks"` and
`category_conflict` `{"sent": "coffee", "detected": "soft_drinks"}`.

A replayed rehearsal (pin):

```json
{"detected_category": {"id": "coffee", "label": "Cafea", "source": "model", "confidence": 0.5, "why": "o ceașcă"},
 "category_used": "coffee", "category_conflict": null,
 "category_confirm": {"needed": true, "reason": "low_confidence",
                      "suggestions": [{"id": "coffee", "label": "Cafea"}], "basis": "clip"},
 "picked_by": "pin",
 "picked_by_label": "Piese alese de Claude la repetiție. Tăierea și montajul se fac acum.",
 "pinned": true,
 "pinned_label": "Piese alese de Claude la repetiție. Tăierea și montajul se fac acum."}
```

A pin is a saved earlier run: show `pinned_label` (or `picked_by_label`, the same sentence) as it is and never say
the songs were picked now (the cut and the montage are made now, which the label says). The pin's explanation
(`GET /api/explain/{id}`) carries the same sentence as `note`. Pins saved before these fields existed get them
filled when they replay.

## A correction does not need a new pick

When the customer only corrects the industry, the phone does not have to call the match again: it keeps the songs
and sends the corrected id as `category` to `POST /api/sales` (the request is then decided by the artist's rules
for that industry). `POST /api/quote` does not read a category at the time of writing (the example price does not
depend on the industry); sending one there is ignored.

Run `POST /api/match` or `POST /api/match-and-render` again with `category` and `category_confirmed: true` only when
the customer also wants other songs, picked for the corrected industry. That is a new pick (and, with a model, the
usual look and pick calls); no other call is added.

### Other songs (`exclude_song_ids`, `nudge`)

`POST /api/match` and `POST /api/match-and-render` take `exclude_song_ids` (the songs already shown and turned down; unknown ids are ignored; at most 30) and `nudge` (the customer's few words about what they want instead, such as "mai lent"; trimmed, at most 120 characters). With either one the request is a fresh pick: no saved run is replayed (`pinned: false`, `pinned_label: null`), an excluded song never comes back, the clip's measurements and the look at its frames are reused from the earlier request for the same clip file, the category sent (`category`, `category_confirmed`) stays in force and `category_confirm.needed` is false; the model gets the titles turned down and the nudge as the customer's words, while the audio-measurement ranking continues below the excluded songs and reads the nudge with its tempo and mood words. Every answer carries `round` (1 for a first pick, else 1 + excluded / 3 rounded up), `more_available` (a song on offer for the category used would remain after this answer) and `message` (null, or "Ai văzut toate piesele potrivite din catalog pentru această categorie." with `candidates: []`, `more_available: false`, status 200, no render). With songs turned down, `picked_by_label` reads "Alte piese alese de Claude, fără cele pe care le-ai dat la o parte" (model) or "Alte piese, alese după măsurători audio" (no model).

### A song the customer chose (`song_ids`)

`POST /api/match` and `POST /api/match-and-render` take `song_ids` (one to three catalogue ids the customer picked, in order; trimmed, each once, extras dropped): those songs are the candidates, in that order, each cut by the cutter for the clip's length (chorus first, whole bars) and rendered like any candidate, with no model call, no saved run (`pinned: false`), no `explain_id` and the clip's measurements reused when kept; `exclude_song_ids` does not filter them and `nudge` is not read. The answer says `picked_by: "customer"`, `picked_by_label: "Piesă aleasă de tine, tăiată și montată automat"`, each candidate's `reason_main` "Aleasă de tine. Am tăiat refrenul (1:44–1:53), cea mai potrivită parte pentru un clip de 9,6 s." (section as the cards name it: introul, strofa, refrenul, puntea, finalul, or "strofa, apoi refrenul" across two) with the measured tempo line in `reasons_more`, `score: null`, and `not_offered: [{song_id, title, reason}]` for chosen songs that are not rendered ("Drepturile piesei sunt de verificat", "Piesa nu e în catalog", "Piesa nu e încă pregătită pentru montaj", or for a kids category a song with flagged lyrics "Piesa nu e potrivită pentru reclame pentru copii"); with none on offer the answer is 200 with `candidates: []` and `message: "Piesa aleasă nu poate fi oferită acum."`, `more_available` still saying whether the catalogue has other songs. The category, `category_confirm` (not needed with a confirmed category) and `round` follow the usual rules.

### Montage length (`target_length_s`)

`POST /api/match` and `POST /api/match-and-render` take `target_length_s`: 15 or 30; null or missing means the whole clip. Anything else is 422 `bad_target_length` ("Alege un montaj de 15 sau 30 de secunde, sau tot clipul."). The cut is chosen for min(target, the clip's length, `max_clip_s`); the clip is not trimmed for it (the render takes the liveliest parts of the longer take). The answer carries `target_length_s` beside `clip_length_s`: the length used, or null when the whole clip is used (no target, or a clip no longer than the target). With `song_ids` this re-cuts the same songs at the new length, with no model call.

### Several clips in one upload (`parts`, `part_lengths_s`)

`POST /api/clips` takes two to six `file` parts in one request; they are joined in the order sent into one clip (`sync.join.join_clips`), and the answer is the usual one for that clip plus `parts` (how many) and `part_lengths_s` (each part's length in the joined clip). One part works as before (`parts: 1`, `part_lengths_s: [duration]`). 200 MB is the limit for the whole request (413, "Clipurile au împreună peste 200 MB. …"); the length limit applies to the joined clip, trimmed at match time as for one clip. A part that cannot be read is named: 422 `unreadable_part`, "Al doilea clip nu a putut fi citit. Alege altul sau încarcă-le pe rând."; an empty one, 422 `empty_part`, "Primul clip e gol. …"; more than six, 422 `too_many_parts`, "Cel mult 6 clipuri la un montaj."; no joiner on the server, 503 naming `sync.join.join_clips`.

### End card (`account_id`, `end_card`)

With `account_id` (an id from `GET /api/accounts`) each candidate carries `end_card_lines`: `[<the account's name>, "Muzică: <artist>, <title>"]` (the second line only when the song has a credit); null without an account, for an unknown one, or with `end_card: false`. `POST /api/match-and-render` puts `end_card: {"lines": end_card_lines, "seconds": 1.6}` into each RenderJob that has lines; `POST /api/render` passes an `end_card` object through unchanged. `GET /api/jobs/{id}` says `end_card: true` when the renderer drew the card, `false` otherwise (no card asked, or it could not draw it).

### Montage style (`style`)

`POST /api/match-and-render` and `POST /api/render` take `style: {"pace": "calm"|"normal"|"fast", "zoom": "off"|"soft"|"strong", "look": "natural"|"warm"|"cool"|"contrast"|"mono", "title": {"text", "seconds"}, "format": "9:16"|"4:5"|"1:1"}`, every key optional. It is checked lightly: unknown keys and values are dropped (enum values in any case), the title's text is spaces-collapsed and cut to 40 characters (a plain string is taken as the text; an empty text drops the title), `seconds` is kept only from 0.5 to 6. The cleaned object (or null when nothing is left) goes into every RenderJob of the request and comes back as `style` in the answer. `GET /api/jobs/{id}` passes the renderer's own `style` (what it applied) and `output` through untouched. A style never changes the pick, the pin lookup or the cut; with `song_ids` it re-renders the same song with an edit, with no model call.

### Directions for other songs (`nudge_suggestions`)

When the model picks the songs live (not a saved run, not `song_ids`), it also writes, in the same answer, up to three short Romanian directions the customer could ask for instead ("Mai cald, de seară"). The answer carries them as `nudge_suggestions: [str]`: strings only, trimmed, quotes and exclamation marks taken off, at most 32 characters each (cut at a word), repeats dropped, at most three. It is `[]` for a pin replay, a pick by audio measurements (no model, or the model failed or ran out of time), songs the customer chose, or a model that sent none. The phone sends the chosen one back as `nudge`.
