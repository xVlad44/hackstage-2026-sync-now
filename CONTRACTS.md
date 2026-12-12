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

**UI ownership since 12 Dec, about 12:15 (Vlad): Fineas does the UI work.** `web/` (the phone flow and the console)
and the look of `api/templates/` are his. Vlad's Claude window no longer edits them; it keeps the engine
(`songbrain/`, `cutter/`, `sync/`, the API) and tells Fineas when an endpoint or a field changes. Open UI points
are listed in `docs/ui-open-points.md`.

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

**The category is detected.** The request no longer needs `category`. The result carries
`"detected_category": {"id": "coffee" | null, "label": "Cafea" | null, "source": "model" | "words" | null,
"confidence": 0.0 to 1.0 | null, "why": "..." | null}` and `"category_used"` (the request's category when one was
sent, else the detected one, else `"other"`: never null since 12 Dec 15:00). `source` is `model` when the model told it from the frames or the brief
in the same call that picks the songs, `words` when only the brief's words decided, null when nothing could be
told: then the customer chooses. The customer can always correct it.

**The phone sends no category (since 12 Dec 15:00).** The start screen no longer asks for the industry. The result
also carries `"category_confirm": {"needed": bool, "reason": "low_confidence" | "no_signal" | null,
"suggestions": [{"id", "label"}]}`: `needed` is true when nothing was detected or the confidence is under 0.6, and
the phone then asks. A correction goes back as `category` with `"category_confirmed": true`, and then wins over
the clip; it does not need a new match (`POST /api/sales` takes the corrected category; `POST /api/quote` takes
none). The result says who picked: `"picked_by": "model" | "features" | "pin"` and `picked_by_label`. Examples:
`docs/api-notes/match-category.md`.

**The clip beats the form.** When frames were sent and the model's category differs from the one the request
sent, with confidence 0.6 or more, the songs are picked for the detected category, `category_used` is the
detected one, and the result carries `"category_conflict": {"sent": "coffee", "detected": "soft_drinks"}` (null in
every other case). With a brief only, the sent category wins. There are 23 categories since 12 Dec 14:00
(`GET /api/options`): soft drinks, snacks, retail, home, health, events and "other" were added; 34 since the
evening of 12 Dec, in groups (next paragraph).

**Category groups (`GET /api/options`).** The categories are grouped the way ad platforms and music licensors
group advertisers; the one source is `api/commerce/labels.py` (`CATEGORIES`, `CATEGORY_GROUPS`). Every entry of
`categories` is `{"id", "label", "group", "sensitive"}` (`group` is a group id, null for `other`; `sensitive` is true
only in the sensitive group), group by group in the order below, `other` last. The response also carries
`"category_groups": [{"id", "label", "sensitive", "description", "categories": [ids]}]` in this order (no entry for
`other`; `description` is null except for the sensitive group): `food_drink` (coffee, food, snacks, soft_drinks,
energy_drinks), `style` (fashion, beauty, fitness), `home_shopping` (retail, home, kids, pets), `tech_services`
(tech, telecom, finance, gaming, education, real_estate), `travel_auto_events` (automotive, travel, events),
`health` (health, supplements, weight_loss), `sensitive` (alcohol, tobacco, betting, politics, adult, weapons,
religion, social_causes, crypto). Existing ids and labels did not change. `GET /api/rules` `categories` rows and
`GET /api/insights/demand` rows also carry `group`. The engine's restricted set (`songbrain.match.
RESTRICTED_CATEGORIES`: word tie-breaks, the question to the customer, the look at the ad) is the sensitive group;
`api/tests/test_category_groups.py` fails when the two differ.

**Pins.** A rehearsed scenario can be pinned (`tools/demo_pin.py`, `docs/demo-pins.md`): the same brief, the
same clip bytes and the same category sent then replay the saved songs, scores and reasons without a model call,
with CutSpecs cut fresh. The result carries `"pinned": true` (false otherwise) and its explain record has source
`pin`. A pinned pick is a saved earlier run; no screen may say it was computed just now. Every pick is logged to
`data/logs/match.jsonl` (local only) with `picked_by` (`model`, `features` or `pin`) and, for a pin, `pin_key`.

**Look, then pick.** With a clip, the model is asked twice: a short look at two frames (what the clip shows,
the product, the category; cap `SYNC_NOW_LOOK_TIMEOUT`), then the pick from text only, which gets the look's
answer in words. A look that fails, times out or is skipped (a face in the frames) never blocks the pick. The log
line carries `look` (`ok`, `timeout`, `error`, `skipped_face`, `none`), `look_elapsed_s` and `pick_elapsed_s`.

**Who picks.** When a model is configured (`SYNC_NOW_LLM`), the model picks up to three songs from every song on
offer, from the brief, the brand category chosen on the start screen (`category` in the request body), what it sees
in the clip, and each song's title, tempo, energy and moods. The artists' rules are not used for picking: a refusal
happens at the licence step. The match then waits for the model, up to `SYNC_NOW_PICK_TIMEOUT` seconds; on a
timeout or an error, and always when no model is configured or `SYNC_NOW_PICK=features`, it ranks by audio
features, the clip's measurements and the words in the brief, in under a second, and says so in a reason.

### 4b. Explain (C asks, A answers, a few seconds after the match)

`songbrain.explain.explain(brief=None, clip_path=None, customer_kind="agency", candidates=None)` asks a model what it
sees in the clip and why each candidate fits. It returns

```json
{"source": "model", "backend": "cli", "model": "claude-sonnet-5-5", "saw_frames": true,
 "clip_summary": "o ceașcă pe o masă de lemn, lumină caldă",
 "songs": [{"song_id": "demo-01", "fit": 0.8, "reason": "…"}], "note": null, "elapsed_s": 4.9}
```

When the model picked the songs, the same call already produced this record, so it is ready at once.
`source` is `features` when no model answered (none configured, a timeout, an error); the screen then keeps the
match's own reasons. Frames with a face in them are never sent (`saw_frames` false, `note` says why). The model
does not reorder the songs. Which way the model is reached is set by `SYNC_NOW_LLM` (see `.env.example`).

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
  "split": {"master": 0.5, "composition": 0.5},
  "split_note": "Artistul este plătit din partea de master, după contractul lui cu casa de discuri.",
  "status": "draft_issued",
  "refusal_reason": null,
  "video_path": "renders/r_001.mp4"
}
```

**The split (since the evening of 12 Dec).** A sync fee is split between the two sides of the song, not three ways:
`split` is `{"master": m, "composition": c}`, summing to 1 (`rules.split`): from the song's `master_share` and
`composition_share` when the catalogue has both, else 0.5 and 0.5. The artist is not a third slice; the label pays
the artist out of the master side under the recording contract. A song's `artist_share` is still read without
failing and is ignored by the split. Labels (`labels.SPLIT_PARTS`): "Master (casa de discuri)", "Compoziție (editori
și autori)". Every split the API gives (`POST /api/quote`, which now also returns `split`; every Sale; `GET
/api/summary` `split_amounts`) has `split_note` beside it, the constant sentence above; the licence page prints it
under the split. Sales saved earlier keep their three-part split (`artist` included, shown as "Artist" with "Cota
artistului"); `split_amounts` sums whatever parts occur, in the order master, composition, artist, leaving out a
part that is zero or absent, so old and new sales still add up to the example total.

`customer_kind` is `local_brand`, `festival_sponsor`, `creator_brand_deal` or `agency`. `status` is `draft_issued`,
`refused` or `pending_approval`. A refusal carries the artist's rule in `refusal_reason`. `price.example` is always
`true`: the prices come from an example grid. Since 12 Dec 18:50 no text field carries the word "exemplu" (the
screens no longer label prices); every licence page still says "draft".

Since 12 Dec 13:25 a Sale also carries `pending_reason` (text while it waits for the artist's agreement, else null)
and `decision` `{"by": "rules" | "label", "rule": "auto" | "approval" | "refused" | "brand_approved" |
"brand_blocked" | "rights", "at": "..."}`. A waiting Sale has no `licence_id` until it is approved. How a request is
decided, the artist's settings and their endpoints: `docs/artist-controls-api.md`.

**Clearance: platform accounts and a checklist (since the evening of 12 Dec; `api/commerce/clearance.py`).** Nothing
is ever sent to a platform or a distributor, and no account is said to be on a list unless the label marked the step
done. `POST /api/sales` takes optional `"accounts": {"instagram", "facebook", "youtube", "tiktok"}`, what the brand
typed per platform: trimmed, at most 80 characters each, empty ones and keys outside the use's platforms dropped
(the use's ids map to these keys in `labels.PLATFORM_ACCOUNT_KEYS`: `youtube_shorts` -> `youtube`, the others the
same); stored as the Sale's `accounts` (`{}` on older sales). `POST /api/quote` ignores it. The label's marks are
stored as `clearance_marks` (`{"youtube": {"status": "done", "at", "by": "label"}}`). Every Sale answer carries
`clearance` (null for a refused Sale): `{"window": {"from": "2026-12-12" | null, "to": "2027-03-12" | null}, "items":
[...], "note": "Pași pregătiți pentru casa de discuri și distribuitorul ei. Nimic nu a fost trimis și niciun cont nu a
fost trecut pe vreo listă."}`. `window` is the draft's issue date and that date plus the use's months (nulls while
no draft is issued). One item per platform of the use, in the order YouTube, Instagram, Facebook, TikTok (Instagram
and Facebook are two items): `{"platform": "youtube", "platform_label": "YouTube", "account": "…" | null, "kind":
"allowlist" | "proof", "title", "what", "who", "caution", "status": "missing_account" | "prepared" | "done",
"status_label", "done_at": null | "…Z", "source": "support.google.com/youtube/answer/6070344"}`; the fixed texts are
in `clearance.STEPS` (YouTube "Lista albă Content ID", Meta "Lista albă Meta", TikTok "Dovada licenței pentru
TikTok", kind `proof`). `status_label`: "Brandul nu a dat contul" (an allowlist item without an account; TikTok's
item is `prepared` with or without one), "Pregătit, de făcut", "Marcat ca făcut de casa de discuri, 12 decembrie
2026, 18:50". `POST /api/sales/{sale_id}/clearance` `{"platform": "youtube", "status": "done" | "prepared"}`: the
label marks a step done or takes the mark back; the Sale with its trail (`clearance_done`, `clearance_undone`
events). 404 `unknown_sale` or `unknown_platform` (not in the use); 409 `not_issued` (the draft is not issued) or
`missing_account` (done without an account); 422 for another status. `GET /api/sales/{sale_id}/clearance/request`:
`{"text", "note": "Text pregătit. Nimic nu a fost trimis."}`, a short Romanian text for the distributor with the
brand, the song and artist, the draft number, the period and, per allowlist step with an account, what is asked
(YouTube: the channel on the Content ID allowlist and off it on the end date; Meta: the Instagram account and the
Facebook Page on the allow list, and whether it covers promoted posts and ads); TikTok is never in it. 409
`not_issued` or `no_accounts`. The licence page shows a "Platforme" block after the use.

## 6. Catalogue (C owns, A reads): `catalogue.json`

```json
{"songs": [
  {"song_id": "demo-01", "rights": "clear", "tier": "hit",
   "rules": {"refused_categories": ["betting", "alcohol"], "artist_share": 0.2}}
]}
```

`rules.master_share` and `rules.composition_share` (both or neither) set the split; `artist_share` is ignored by it.

`rights` is `clear`, `to_check` or `excluded`. Only `clear` songs are offered.

`rules.approval_categories` (agreement needed) and `rules.refused_categories` (never) are the starting values of
the artist's settings; every other category starts automatic, except the categories added in the evening of 12 Dec
that start otherwise (`labels.DEFAULT_MODES`, docs/artist-controls-api.md). What the console changes is stored in
`sales.db` on top of them, and so is the artist's own price (`price_base`). `GET /api/catalogue` and `GET /api/rules`
give the result per song: `categories` (category id to `auto`, `approval` or `refused`) and `price`.

## 7. HTTP (C serves; the phone and the console call)

| Call | Does |
|---|---|
| `POST /api/clips` (multipart `file`) | Stores a clip, returns `{"clip_id", "clip_path"}` |
| `POST /api/match` | Shape 4 |
| `POST /api/render` | Starts a RenderJob, returns `{"job_id"}` |
| `GET /api/jobs/{job_id}` | The RenderJob result |
| `POST /api/match-and-render` | Match, start a render per candidate, start the explain; returns candidates with `job_id`, and `explain_id` |
| `GET /api/explain/{explain_id}` | `{"status": "running" \| "done" \| "off" \| "failed", …}` with shape 4b when done |
| `POST /api/sales` | Creates a Sale (or a refusal) |
| `GET /api/sales` | The console's list, newest first; `?status=pending_approval` filters it |
| `GET /api/sales/{sale_id}` | One Sale; the phone polls it while the request waits |
| `POST /api/sales/{sale_id}/decision` | The label approves or refuses a waiting request |
| `GET /api/rules`, `PUT /api/rules/{song_id}`, `PUT /api/rules` | The artist's settings per song: industries and price |
| `PUT /api/brands` | Validate or block a brand |
| `GET /licence/{licence_id}` | The public verification page for a draft licence; shows its live status |
| `POST /api/sales/{sale_id}/revoke` | The label withdraws an issued draft (status `revoked`) |
| `POST /api/sales/{sale_id}/clearance` | The label marks a platform step done, or takes the mark back (shape 5, "Clearance") |
| `GET /api/sales/{sale_id}/clearance/request` | A prepared text for the label's distributor; nothing is sent |
| `GET /api/licences/{licence_id}/status` | `active`, `revoked` or `expired`; the licence page asks it every 3 s |
| `GET /api/accounts`, `GET /api/account` | The demo accounts (no sign-in); the phone opens as one of them |
| `GET /api/scenes` | The team's rehearsed scenes, each with the exact match-and-render body and whether it replays a saved run |
| `GET /api/insights/demand`, `/today`, `/artists`, `/artists/{artist}` | Read-only views for the console: requests by industry, today's counters with the median time to a draft, one artist's songs and requests |
| `POST /api/detect`, `GET /api/detect/status`, `POST /api/detect/rebuild` | Which catalogue song is in an uploaded file (audio fingerprint, local), and whether a draft exists for it |

Added on 12 Dec, about 15:00, each with request and response examples in `docs/api-notes/`: `sale-lifecycle.md`,
`accounts-scenes.md`, `insights.md`, `detect.md`, `match-category.md`. A Sale's status can now also be `revoked` or
`lead` (a request above the self-service threshold: no licence, no price, "pregătită pentru echipa de
parteneriate", nothing is sent to anyone). A Sale also carries `flow_started_at`, `issued_at`, `decided_at`,
`revoked_at`, `seconds_to_draft`, `seed`, `lead_reasons`, and `GET /api/sales/{sale_id}` returns its `events`
(the decision trail). `POST /api/quote` returns `handoff: {required, reasons, note}`. `GET /api/catalogue` songs
carry automatic `tags`. `use.videos` goes up to 50 (6 or more is a lead).

After the review of 12 Dec (all additive): `seconds_to_draft` is null unless the phone sent `flow_started_at`, and
`GET /api/insights/today` keeps drafts the label approved by hand out of the median (they are under
`approved_by_label: {median_seconds_to_draft, measured_drafts}`). `POST /api/quote` has `priced` (false above the
threshold: show `label`, not the amount). `POST /api/detect` has `offerable`, `rights`, `rights_label`, gives
`offer: null` unless the song's rights are `clear`, counts only active drafts, and answers 411 without a
Content-Length. A scene in `GET /api/scenes` has `use` (part of a SaleUse the phone sets on the price screen, or
null) and `needs_validated_brand`. The trail has a `brand_blocked` event. `GET /api/health` reports the three
optional routers under `extras` (name to `{ok, error}`).

## 8. Python entry points (the API calls the seats in-process)

All paths go through `common/paths.py` (`data_dir()`, `to_abs()`, `to_rel()`). Functions take and return the JSON
shapes above as plain dicts.

| Function | Seat | Does |
|---|---|---|
| `songbrain.analyze.analyze(audio_path, song_id, title="", artist="", lyrics=None) -> dict` | A | A SongAnalysis; also `python -m songbrain.analyze <audio> --song-id <id>` writes `songs/<id>/analysis.json` |
| `songbrain.match.match(brief=None, clip_path=None, customer_kind="agency", clip_length=None, category=None, model_pick=True, recent=None, categories=None) -> dict` | A | The Match result: three candidates, each with a CutSpec from `cutter.cut.choose_cut`; `category` is a category id, `categories` the list `[{"id", "label"}]` to detect from, `recent` the song ids shown to the last customers; with a model, the result also carries an `explain` record |
| `cutter.cut.choose_cut(analysis, target_length=15.0, prefer="chorus") -> dict` | B | A CutSpec without `audio_path` |
| `cutter.cut.render_cut(cut) -> dict` | B | Writes the wav under `cuts/` and returns the CutSpec with `audio_path` |
| `sync.clipinfo.describe(clip_path) -> dict` | B | `{"duration", "width", "height", "fps", "shots": [{"start", "end"}], "motion": 0..1, "brightness": 0..1, "warmth": 0..1}`, measured locally, no model |
| `sync.render.render(job) -> dict` | B | A RenderJob request in, the result out. Blocking, thread-safe, several at once |

API files: `api/main.py`, `api/routes_media.py`, `api/jobs.py` belong to the media half of seat C (clips, match,
render, jobs, serving `web/dist` and `data/renders`). `api/routes_commerce.py`, `api/commerce/` and `api/templates/`
belong to the commerce half (price, rules, sales, catalogue, the licence page). `main.py` includes both routers,
and `api/routes_account.py`, `api/routes_insights.py` and `api/routes_detect.py` when they import (`app.state.extras`).
The commerce half keeps its own SQLite file, `data/sales.db`.

Web files: `web/` is a Vite + React + TypeScript app. `web/src/customer/` is the phone flow, `web/src/console/` is
the label console (its entry is `web/src/console/Console.tsx`, default export; its sections live in
`web/src/console/sections/`), `web/src/stage/` the projector page (`/stage`) and the scene launcher (`/launcher`).
Shapes shared by the screens: `web/src/customer/contracts.ts`, `web/src/stageChannel.ts`. Design rules are in
`DESIGN.md`.

## 9. Decisions

1. **Length.** With a clip, the output is as long as the song window that fits inside the clip: the cutter picks
   the longest phrase-aligned window that is not longer than the clip (at least two bars). Nothing is slowed down to
   fill time. Fifteen seconds is the default only when there is no clip.
2. **One-take clips.** A visitor filming one object gives one continuous take. With fewer than three shots, `sync`
   makes the edit itself: beat-synced punch-ins (the framing alternates between full and about 115% on downbeats
   or every two beats), using the liveliest parts of the take. With three or more shots, shot changes are moved
   onto beats by trimming or by small speed changes (0.8x to 1.25x).
3. **Three candidates, three renders,** started together. The first is shown as soon as it is ready. Budget: the
   first render of a 10-second clip takes under 10 seconds on the demo laptop.
4. **Capture.** The phone page uses `<input type="file" accept="video/*" capture="environment">`, which works over
   plain HTTP on a local address (camera APIs in the page do not). Uploads up to 200 MB. Inputs may be HEVC, HDR or
   rotated: `sync` normalises them first (upright, SDR, 30 fps).
5. **No model call is needed for the demo to work.** A model only writes richer reasons, and they arrive after
   the first video (shape 4b). Without one, the matcher's own reasons stay on screen. Licence text is a template.
6. **Storage** is SQLite and files under `data/`. No Supabase, no Stripe.
7. **The typed brief** gives three audio cuts, each played over a pre-loaded clip the customer picks, so there is
   always a video.
8. **Fallback ladder for the demo:** the visitor's clip rendered live; a pre-loaded clip rendered live; a
   pre-rendered result.
9. **Language.** The interface is in Romanian with correct diacritics. Code, comments and docs are in English.

## 10. Rules for agents working in this tree

- Write only inside the folders named in your brief. Never edit `CONTRACTS.md`, `DESIGN.md`, `common/` or another
  seat's folder; if a shape has to change, say so in your report.
- No git commands that change anything (add, commit, push, stash, checkout, reset). The lead commits. If you ever
  do commit: no `Co-Authored-By` or `Claude-Session` trailers.
- Use the shared environment: `.venv/bin/python` (Python 3.12) and `pnpm`. Extra packages: install them, and list
  them in `<your folder>/requirements.txt` or the package.json you own.
- No browser of any kind. The lead does the browser checks.
- Never write the zsh form `${(f)"$(...)"}` in a shell command; use `| while read` or `| xargs`.
- No keys, tokens or secrets in any file or output. Keys come from `.env` through the environment.
- Tests use the generated media under `data/` (`tools/make_test_media.py`). Never download music or video.

## Rules every seat follows

- All code is written here, at the event. Nothing is copied from the planning repo's mocks (Art. 5.2).
- Test with made-up media only (generated tones, test patterns, our own phone clips of objects). The label's songs
  come only from the organiser's files (Art. 9.4). No person in a demo clip (Art. 9.5).
- Add every library and AI tool you use to `LIBRARIES.md`; the submission has to list them.
- No keys in the repo. Keys go in `.env`, which is git-ignored.
