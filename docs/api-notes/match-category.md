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
| `category_confirm` | New: `{"needed": bool, "reason": "low_confidence" \| "no_signal" \| null, "suggestions": [{"id", "label"}]}` (at most three) |
| `picked_by` | New: `"model"`, `"features"` or `"pin"` |
| `picked_by_label` | New: `"Ales de model"`, `"Ales după măsurători audio"` or `"O rulare salvată din repetiție"` |
| `pinned` | Unchanged: true for a replayed rehearsal run (then `picked_by` is `"pin"`) |

### When to ask (`category_confirm`)

- `needed: true, reason: "no_signal"`: nothing named an industry (no frames seen, or the look saw no product, and
  neither the model nor the word list found one in the brief). `category_used` is `"other"`. `suggestions` can be
  empty: then show the full list from `GET /api/options`.
- `needed: true, reason: "low_confidence"`: an industry was found with a confidence under 0.6 (for example one
  word in the brief, or a hesitant look). `category_used` is that guess.
- `needed: false`: the detection is sure (0.6 or more), or the customer sent the category and it is the one used,
  or sent it with `category_confirmed`. `reason` is null and `suggestions` is `[]`. The screen can still show
  "Categorie detectată: …" with a way to change it (full list from `GET /api/options`).
- `suggestions`: the detected industry first when there is one, then the industries the brief's words (and the
  look's description of the product) point to. Restricted industries (alcohol, tobacco, betting, politics, and any
  the catalogue's rules hold back) come after the others; a restricted one is first only when it is the one
  detected. Never more than three.

With a conflict (`category_conflict` not null) the clip read the product with confidence 0.6 or more, so
`needed` is false; show the conflict as before and let the customer correct it.

## Examples

Brief only, one telling word (no model):

```json
POST /api/match
{"brief": "o bere rece pentru terasă", "customer_kind": "local_brand"}

{"candidates": [{"song_id": "s-01", "score": 0.78, "reasons": ["…"], "cut": {"…": "a CutSpec"}}],
 "detected_category": {"id": "alcohol", "label": "Alcool", "source": "words", "confidence": 0.5,
                       "why": "în brief: „bere”"},
 "category_used": "alcohol",
 "category_conflict": null,
 "category_confirm": {"needed": true, "reason": "low_confidence",
                      "suggestions": [{"id": "alcohol", "label": "Alcool"}]},
 "picked_by": "features", "picked_by_label": "Ales după măsurători audio",
 "pinned": false, "elapsed_s": 0.41}
```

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
                                      {"id": "food", "label": "Mâncare și restaurante"}]},
 "picked_by": "model", "picked_by_label": "Ales de model",
 "pinned": false, "explain_id": "e_…", "clip_path": "clips/c_1a2b3c4d5e.mp4", "clip_url": "/media/clips/…",
 "preloaded": false, "match_elapsed_s": 7.9}
```

Nothing to go on (a clip, no brief, the look skipped because of a face; when the look ran but saw no product,
`source` is `"model"` with `id` null, and the rest is the same):

```json
{"detected_category": {"id": null, "label": null, "source": null, "confidence": null, "why": null},
 "category_used": "other",
 "category_conflict": null,
 "category_confirm": {"needed": true, "reason": "no_signal", "suggestions": []},
 "picked_by": "model", "picked_by_label": "Ales de model", "pinned": false}
```

The customer corrected it (clip shows a soft drink at 0.9, the customer says coffee):

```json
POST /api/match-and-render
{"clip_id": "c_1a2b3c4d5e", "customer_kind": "local_brand", "category": "coffee", "category_confirmed": true}

{"detected_category": {"id": "soft_drinks", "label": "Băuturi răcoritoare", "source": "model", "confidence": 0.9,
                       "why": "o doză de suc"},
 "category_used": "coffee",
 "category_conflict": null,
 "category_confirm": {"needed": false, "reason": null, "suggestions": []},
 "picked_by": "model", "picked_by_label": "Ales de model", "pinned": false}
```

The same request without `category_confirmed` keeps the old rule: `category_used` `"soft_drinks"` and
`category_conflict` `{"sent": "coffee", "detected": "soft_drinks"}`.

A replayed rehearsal (pin):

```json
{"detected_category": {"id": "coffee", "label": "Cafea", "source": "model", "confidence": 0.5, "why": "o ceașcă"},
 "category_used": "coffee", "category_conflict": null,
 "category_confirm": {"needed": true, "reason": "low_confidence",
                      "suggestions": [{"id": "coffee", "label": "Cafea"}]},
 "picked_by": "pin", "picked_by_label": "O rulare salvată din repetiție", "pinned": true}
```

A pin is a saved earlier run: show `picked_by_label` as it is and never say it was computed now. Pins saved before
these fields existed get them filled when they replay.

## A correction does not need a new pick

When the customer only corrects the industry, the phone does not have to call the match again: it keeps the songs
and sends the corrected id as `category` to `POST /api/sales` (the request is then decided by the artist's rules
for that industry). `POST /api/quote` does not read a category at the time of writing (the example price does not
depend on the industry); sending one there is ignored.

Run `POST /api/match` or `POST /api/match-and-render` again with `category` and `category_confirmed: true` only when
the customer also wants other songs, picked for the corrected industry. That is a new pick (and, with a model, the
usual look and pick calls); no other call is added.
