# Artist controls: industries and brands (API for the console and the phone)

Where it comes from: the Global Records CEO, at the table on 12 Dec, about 12:55: "Idee să poți alege industriile
unde pot folosi piesa automat, ce branduri validezi tu să îți folosească piesa."

What it means in the product: for every song the artist (or the label for them) sets, per industry, one of three
modes, and keeps a list of brands they have validated or blocked. A request is then decided by those settings.
Everything stays an example: prices are examples, licences are drafts, and the starting settings are made up.

| Mode | id | What happens to a request |
|---|---|---|
| Automat | `auto` | A draft licence is issued at once |
| Cu aprobare | `approval` | The request waits in the console until someone approves or refuses it |
| Refuzat | `refused` | Refused at once, with the rule named |

Brands: `approved` (validated: goes through automatically even in an industry set to "cu aprobare"; never
overrides "refuzat"), `blocked` (always refused). A brand is matched by name, ignoring case, accents and spaces.
Scope is one song or all songs.

## Endpoints

```
GET  /api/rules
  -> {"example": true,
      "categories": [{"id": "coffee", "label": "Cafea"}, ...],
      "modes": [{"id": "auto", "label": "Automat"}, {"id": "approval", "label": "Cu aprobare"},
                {"id": "refused", "label": "Refuzat"}],
      "songs": [{"song_id", "title", "artist", "rights", "categories": {"coffee": "auto", "alcohol": "approval", ...}}],
      "brands": [{"brand": "Cafea Exemplu", "status": "approved", "scope": "all", "updated_at": "..."}]}

PUT  /api/rules/{song_id}     body {"categories": {"alcohol": "approval", "betting": "refused"}}
  -> that song's entry as in GET /api/rules. Only the industries in the body change.

PUT  /api/rules               body {"categories": {...}, "artist": "INNA"}      ("artist" optional)
  -> {"changed": 12}. Applies to every song, or to every song whose artist contains that text.

PUT  /api/brands              body {"brand": "Cafea Exemplu", "status": "approved" | "blocked" | "none",
                                    "scope": "all" | "<song_id>"}
  -> {"brands": [...]}. "none" removes the entry.

GET  /api/sales/{sale_id}
  -> the Sale. The phone polls this while `status` is `pending_approval`.

POST /api/sales/{sale_id}/decision   body {"decision": "approve" | "refuse", "remember_brand": true | false}
  -> the Sale, now `draft_issued` (with its licence id) or `refused`. `remember_brand` also saves the brand as
     approved (or blocked) for that song. 409 when the sale is not waiting.
```

## How a request is decided (`POST /api/sales`)

1. The song's rights are `excluded`: refused. `to_check`: waits (`pending_reason` says the rights are being checked).
2. The brand is blocked for this song or for all: refused, "Refuzat: brandul nu este acceptat de artist".
3. The industry is `refused` for this song: refused, "Refuzat: artistul nu acceptă pariuri".
4. The industry is `approval` and the brand is not approved: waits, `pending_reason` "Așteaptă aprobarea
   artistului pentru categoria Alcool".
5. Otherwise: a draft licence is issued.

A Sale gains: `pending_reason` (text or null) and `decision` `{"by": "rules" | "label", "rule": "auto" |
"approval" | "refused" | "brand_approved" | "brand_blocked" | "rights", "at": "..."}`. `GET /api/summary` gains
`pending` (how many requests wait). `GET /api/sales?status=pending_approval` filters the list.

## What the screens need (Fineas)

- **Console:** the rules section becomes editable: one row per song, one control per industry with the three
  modes, and a way to set an industry for all songs at once. A list of validated and blocked brands. A queue of
  waiting requests with "Aprobă" and "Refuză", and a tick "validează brandul pentru viitor".
- **Phone:** when a request waits, the outcome screen says so with the reason, polls `GET /api/sales/{id}` every
  two seconds, and switches to the draft licence or the refusal when the decision arrives.
