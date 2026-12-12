# Sale lifecycle: trail, timestamps, withdrawn drafts, licence status, hand-off

Written 12 Dec 2026 by the commerce half (`api/routes_commerce.py`, `api/commerce/`). Everything here is
additive: every field that existed keeps its name and meaning. Rows already in `data/sales.db` work without a
migration (a new table `sale_events`, and missing fields are filled when a row is read).

Brand names below are fictional. Every amount is an example and every licence is a draft.

## What changed, in one list

| Call | Change |
|---|---|
| `POST /api/sales` | Accepts optional `flow_started_at`. Response gains the lifecycle fields and `events`. A request above the hand-off threshold comes back with `status: "lead"` |
| `GET /api/sales/{sale_id}` | Gains the lifecycle fields and `events` (the decision trail, oldest first) |
| `POST /api/sales/{sale_id}/decision` | Response gains the lifecycle fields and `events` (same shape as the GET). `remember_brand` on a refusal adds a `brand_blocked` step |
| `POST /api/sales/{sale_id}/revoke` | New. Withdraws an issued draft |
| `GET /api/licences/{licence_id}/status` | New. `active`, `revoked` or `expired` |
| `GET /licence/{licence_id}` | One status line near the top; it refreshes itself every 3 s |
| `POST /api/quote` | Gains `handoff` and `priced`; above the hand-off threshold `label` is the hand-off text; `use` gains `artist_appears`; `videos` may go up to 50 |
| `GET /api/sales`, `?status=` | Rows gain the lifecycle fields but no `events` (lists stay light). `status` also accepts `revoked` and `lead` |
| `GET /api/summary` | `counts` gains `revoked` and `lead`; new top-level `revoked_count`, `lead_count`. Neither adds money |
| `GET /api/options` | `defaults` gains `"artist_appears": false` |

## Statuses

| `status` | `status_label` | Licence number | Counts as issued, adds money |
|---|---|---|---|
| `draft_issued` | Draft emis | yes | yes |
| `pending_approval` | Așteaptă acord | no | no |
| `refused` | Refuzat | no | no |
| `revoked` (new) | Draft retras | keeps its number | no |
| `lead` (new) | Pregătită pentru echipa de parteneriate | no | no |

The phone's outcome screen today branches only on `refused` and `pending_approval`; everything else is shown as a
ready draft. A `lead` needs its own screen (see the end of this file).

## New fields on every sale

| Field | Type | Meaning |
|---|---|---|
| `flow_started_at` | ISO string or null | When the customer started filming, as sent by the phone. Null when not sent or rejected (see below) |
| `issued_at` | ISO string or null | When the draft was issued: at creation for an automatic draft, at the label's approval otherwise. Null when no draft |
| `decided_at` | ISO string or null | When the request got its final yes or no: creation time for a draft or refusal by the rules, the label's decision time otherwise. Null while waiting and for a lead |
| `revoked_at` | ISO string or null | When the draft was withdrawn |
| `revoked_by` | `"label"` or `"artist"` | Only on withdrawn drafts |
| `seconds_to_draft` | integer or null | `issued_at` minus `flow_started_at`, whole seconds, never negative. Null when no draft was issued or the phone sent no usable `flow_started_at` (never measured from `created_at`: for an automatic draft that is always 0) |
| `seed` | boolean | `true` on rows written by `python -m api.commerce.seed` (the console's example rows). Rows stored before this flag are recognised by the seed's fictional names |
| `lead_reasons` | list of strings | Why the request went to the label's team; `[]` for every other sale |

All times are UTC, second precision, ending in `Z`.

## 1. The decision trail: `events`

`GET /api/sales/{sale_id}` (and the single-sale responses of `POST /api/sales`, `/decision`, `/revoke`) carry
`events`, oldest first. Each event:

```json
{"at": "2026-12-12T12:57:04Z", "kind": "rule_applied", "label": "Regula artistului aplicată", "by": "rules",
 "detail": {"rule": "auto", "category": "coffee", "mode": "auto",
            "text": "Categoria cafea este pe „Automat” la această piesă."}}
```

`label` is the Romanian name of the kind. `detail.text` is one Romanian sentence for this event, ready to show.
`by` is `brand` (the customer), `rules` (decided by the artist's rules) or `label` (decided in the console; a
withdrawal can also say `artist`).

| `kind` | `label` | Written when | `detail` |
|---|---|---|---|
| `requested` | Cerere primită | Every new sale | `customer_name`, `category`, `song_id`, `flow_started_at`, `text` |
| `rule_applied` | Regula artistului aplicată | Every new sale | `rule` (`auto`, `approval`, `refused`, `brand_approved`, `brand_blocked`, `rights`), `category`, `mode`, `text` |
| `waiting` | Așteaptă acord | The rules made it wait | `reason`, `text` (the `pending_reason`) |
| `approved` | Aprobată | The label approved | `rule`, `remember_brand`, `text` |
| `refused` | Refuzată | Refused by the rules or by the label | `reason`, `text` (the `refusal_reason`); from the label also `rule`, `remember_brand` |
| `brand_validated` | Brand validat | Issued because the brand is validated, or approved with `remember_brand: true` | `brand`, `text`; from the label also `scope` (the song) |
| `brand_blocked` | Brand blocat pentru această piesă | Refused with `remember_brand: true` | `brand`, `scope` (the song), `text` |
| `draft_issued` | Draft emis | A draft got its number | `licence_id`, `amount`, `currency`, `example: true`, `text` |
| `revoked` | Draft retras | The draft was withdrawn | `licence_id`, `text` |
| `lead_prepared` | Pregătită pentru echipa de parteneriate | The request is above the hand-off threshold | `reasons`, `team`, `note` (`"prag exemplu"`), `text` |

Typical trails:

- automatic: `requested`, `rule_applied`, `draft_issued`
- validated brand: `requested`, `rule_applied`, `brand_validated`, `draft_issued`
- waiting, then approved: `requested`, `rule_applied`, `waiting`, `approved` (`brand_validated`), `draft_issued`
- waiting, then refused: `requested`, `rule_applied`, `waiting`, `refused` (`brand_blocked`)
- refused by the rules: `requested`, `rule_applied`, `refused`

With `remember_brand: true` the brand is validated (approve) or blocked (refuse) for that song in the same
transaction as the decision, and `brand_validated` / `brand_blocked` is written only with it: the trail never shows a
brand step that was not stored. A brand name that cannot be stored is a 422 and nothing changes.
- hand-off: `requested`, `rule_applied`, `lead_prepared`
- withdrawn: any issued trail, then `revoked`

Several events often share the same second; keep the array order, it is the real order.

Sales stored before the trail existed get a short trail built from their own fields (the request at
`created_at`, the rule and the decision if the row has one). Those events carry `"derived": true` in `detail`.

## 2. Timestamps: `flow_started_at`

```http
POST /api/sales
{"customer_kind": "festival_sponsor", "customer_name": "Cafeneaua Exemplu", "category": "coffee",
 "song_id": "demo-01", "use": {"platforms": ["tiktok"], "months": 3},
 "flow_started_at": "2026-12-12T12:56:17.412Z"}
```

Send the moment the customer started filming, ISO 8601, any offset (no offset means UTC). It never causes an
error: it is stored as `null` when it does not parse, is not a string, is more than 5 seconds after the request
reaches the server, or is more than 6 hours before it. Response (abridged):

```json
{"sale_id": "s_001", "licence_id": "SN-2026-0001", "created_at": "2026-12-12T12:57:04Z",
 "status": "draft_issued", "status_label": "Draft emis",
 "flow_started_at": "2026-12-12T12:56:17Z", "issued_at": "2026-12-12T12:57:04Z",
 "decided_at": "2026-12-12T12:57:04Z", "revoked_at": null, "seconds_to_draft": 47,
 "seed": false, "lead_reasons": [],
 "events": [
   {"at": "2026-12-12T12:57:04Z", "kind": "requested", "label": "Cerere primită", "by": "brand",
    "detail": {"customer_name": "Cafeneaua Exemplu", "category": "coffee", "song_id": "demo-01",
               "flow_started_at": "2026-12-12T12:56:17Z",
               "text": "Cafeneaua Exemplu cere piesa Piesa Exemplu pentru cafea."}},
   {"at": "2026-12-12T12:57:04Z", "kind": "rule_applied", "label": "Regula artistului aplicată", "by": "rules",
    "detail": {"rule": "auto", "category": "coffee", "mode": "auto",
               "text": "Categoria cafea este pe „Automat” la această piesă."}},
   {"at": "2026-12-12T12:57:04Z", "kind": "draft_issued", "label": "Draft emis", "by": "rules",
    "detail": {"licence_id": "SN-2026-0001", "amount": 265, "currency": "EUR", "example": true,
               "text": "Draft SN-2026-0001, 265 EUR, exemplu."}}]}
```

When the label approves a waiting request, `issued_at`, `decided_at` and `seconds_to_draft` are set at that
moment, so `seconds_to_draft` includes the wait (the stage counters keep those apart: `approved_by_label` in
`GET /api/insights/today`). Without `flow_started_at` (a seeded row, a phone that did not send it, a value out of
range) `seconds_to_draft` is `null`: there is no start to measure from. Rows stored earlier with a 0 measured from
`created_at` read as `null` too.

## 3. Withdrawing a draft

```http
POST /api/sales/s_001/revoke
{"by": "label"}
```

The body is optional (`by` defaults to `"label"`; `"artist"` is the other value, anything else is a 422). Only a
sale in `draft_issued` can be withdrawn. Response 200: the sale with its trail, now

```json
{"sale_id": "s_001", "licence_id": "SN-2026-0001", "licence_url": "/licence/SN-2026-0001",
 "status": "revoked", "status_label": "Draft retras",
 "revoked_at": "2026-12-12T12:57:04Z", "revoked_by": "label",
 "events": ["… the issued trail …",
   {"at": "2026-12-12T12:57:04Z", "kind": "revoked", "label": "Draft retras", "by": "label",
    "detail": {"licence_id": "SN-2026-0001",
               "text": "Draftul SN-2026-0001 a fost retras de casa de discuri."}}]}
```

The licence number stays taken (the next draft gets the next number) and the licence page keeps working: it says
the draft was withdrawn.

Errors:

```json
404 {"detail": {"error": "unknown_sale", "message": "Cererea s_999 nu există."}}
409 {"detail": {"error": "not_revocable",
                "message": "Doar un draft emis se poate retrage. Cererea s_001 are starea: Draft retras."}}
422 {"detail": {"error": "bad_request", "message": "Cine retrage draftul: label, artist, nu cineva."}}
```

A `/decision` on a withdrawn draft or on a lead is a 409 `not_waiting`, as for any sale that is not waiting.

## 4. Licence status

```http
GET /api/licences/SN-2026-0002/status
```

```json
{"licence_id": "SN-2026-0002", "status": "active", "label": "Draft activ",
 "term_start": "2026-12-12T12:57:04Z", "term_end": "2027-12-12T12:57:04Z",
 "checked_at": "2026-12-12T12:57:04Z"}
```

| `status` | `label` |
|---|---|
| `active` | Draft activ |
| `revoked` | Draft retras de casa de discuri (or "Draft retras de artist" when `by` was `artist`) |
| `expired` | Draft expirat (once `term_end` has passed) |

The term is the one the licence page prints: from `issued_at` for the use's months. A withdrawn draft stays
`revoked` even after its term ends. Unknown number: 404 `{"detail": {"error": "unknown_licence", "message": "Nu
există un draft cu codul SN-2026-9999."}}`.

The licence page (`GET /licence/{licence_id}`) now has, under the number:

```html
<p><span class="tag" id="licence-status" data-status="active" role="status" aria-live="polite">Draft activ</span></p>
```

rendered by the server, and a small inline script that asks the status endpoint every 3 seconds and updates the
text and `data-status` without reloading (it stops once the status is no longer `active`). It reuses the page's
existing `tag` class: no new colours or fonts. Styling by `data-status` is the template owner's call.

## 5. Hand-off: big campaigns go to the label's team

Some requests get no instant draft: they are prepared for the label's own team. The threshold is an example for
the demo ("prag exemplu"), set in `api/commerce/pricing.py`:

- paid promotion with territory `worldwide`;
- more videos than the self-service maximum (`VIDEOS_MAX`, 5). A request may now ask for up to 50 videos
  (`VIDEOS_REQUEST_MAX`); above 50 it is still a 422;
- the new use flag `artist_appears: true` (the artist appears in the campaign).

The team's name is one constant, `HANDOFF_TEAM_LABEL = "echipa de parteneriate a casei de discuri"`. The wording
is always "pregătită", never "trimisă": nothing is sent to anyone.

### Quote

```http
POST /api/quote
{"customer_kind": "agency", "song_id": "demo-01",
 "use": {"paid": true, "territory": "worldwide", "artist_appears": true}}
```

Every field the quote had is still there (`amount`, `price`, `label`, `breakdown`, …); new:

```json
{"use": {"platforms": ["tiktok", "instagram"], "paid": true, "territory": "worldwide", "videos": 1,
         "months": 12, "mode": "standard", "artist_appears": true},
 "amount": 1920, "label": "Fără preț pe loc: cerere pentru echipa de parteneriate", "priced": false,
 "handoff": {"required": true,
             "reasons": ["Promovare plătită la nivel global", "Artistul apare în campanie"],
             "note": "prag exemplu", "team": "echipa de parteneriate a casei de discuri"}}
```

Above the threshold the numeric fields stay (`amount`, `price`, `standard_amount`, `breakdown`), but there is no
instant price: `label` is the hand-off text and `priced` is `false`. Show `label`, not the amount.

Below the threshold: `"priced": true`, `label` is the example price (`"1.280 EUR, exemplu"`) and
`"handoff": {"required": false, "reasons": [], "note": "prag exemplu", "team": "…"}`.
The reason for videos reads `"8 clipuri, peste maximul de 5 pentru o cerere directă"`.

### Sale

```http
POST /api/sales
{"customer_kind": "agency", "customer_name": "Agenția Exemplu", "category": "coffee", "song_id": "demo-01",
 "use": {"paid": true, "territory": "worldwide", "videos": 8}}
```

```json
{"sale_id": "s_003", "licence_id": null, "licence_url": null,
 "status": "lead", "status_label": "Pregătită pentru echipa de parteneriate",
 "price": {"amount": 0, "currency": "EUR", "example": true},
 "refusal_reason": null, "pending_reason": null,
 "decision": {"by": "rules", "rule": "handoff", "at": "2026-12-12T12:57:04Z"},
 "issued_at": null, "decided_at": null, "seconds_to_draft": null,
 "lead_reasons": ["Promovare plătită la nivel global",
                  "8 clipuri, peste maximul de 5 pentru o cerere directă"],
 "events": [
   {"kind": "requested", "…": "…"},
   {"kind": "rule_applied", "label": "Regula artistului aplicată", "by": "rules",
    "detail": {"rule": "auto", "category": "coffee", "mode": "auto",
               "text": "Categoria cafea este pe „Automat” la această piesă."}},
   {"at": "2026-12-12T12:57:04Z", "kind": "lead_prepared", "label": "Pregătită pentru echipa de parteneriate",
    "by": "rules",
    "detail": {"reasons": ["Promovare plătită la nivel global",
                           "8 clipuri, peste maximul de 5 pentru o cerere directă"],
               "team": "echipa de parteneriate a casei de discuri", "note": "prag exemplu",
               "text": "Pregătită pentru echipa de parteneriate a casei de discuri. Nu s-a trimis nimic."}}]}
```

`decision.rule` has a new value, `handoff`. A lead takes no licence number and is not in the approval queue.

Order of outcomes: a refusal by the artist's rules stays a refusal (an industry set to "Niciodată", a blocked
brand, a song excluded from the offer); otherwise a request above the threshold becomes a lead, even when its
industry needs the artist's agreement or the song's rights are to be checked; otherwise the rules decide as
before (waiting or issued).

## 6. Summary

```json
{"counts": {"total": 3, "draft_issued": 1, "refused": 0, "pending_approval": 0, "revoked": 1, "lead": 1},
 "refused_count": 0, "pending": 0, "revoked_count": 1, "lead_count": 1,
 "example_total": {"amount": 295, "currency": "EUR", "example": true}}
```

Withdrawn drafts and leads count in `total` and in `by_customer_kind[].count` / `by_song[].count`, and add 0 to
every amount.

## For the UI owner

- Phone, outcome screen: a `lead` today falls into the "Licența draft e gata" branch with "în așteptare" as the
  number and 0 EUR. It needs its own state: show `status_label` and `lead_reasons`, no price, no QR, and say the
  request is prepared for the label's partnerships team (never "trimisă").
- Phone, use screen: the quote's `handoff.required` can warn before the request is made (same reasons). When
  `priced` is `false`, show the quote's `label` (no amount).
- Phone: send `flow_started_at` (the moment the camera opened) with `POST /api/sales`.
- Console: a "Retrage draftul" action on `draft_issued` rows (`POST /api/sales/{id}/revoke`), the trail in a
  sale's detail view (`GET /api/sales/{id}` -> `events`), the `revoked` and `lead` statuses in the list and the
  filter, and `seed` to mark example rows.
