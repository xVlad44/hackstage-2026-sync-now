# Artist controls and category detection (API for the console and the phone)

Where it comes from, 12 Dec, at the table:

- The Global Records CEO: "Idee să poți alege industriile unde pot folosi piesa automat, ce branduri validezi tu să
  îți folosească piesa."
- The mentors, as Vlad wrote it down: the app connects content creators and brands with artists and labels. The
  songs are listed; the artists choose which categories are restricted, the price and other details. A local
  brand or a creator uploads a video; the AI detects the category of the ad by itself and recommends a few songs,
  each with its best passage. In a category the artist restricted, the brand cannot buy instantly: it needs the
  explicit agreement of the artist or the label.

Everything stays an example: prices are examples, licences are drafts, and the starting settings are made up.

## 1. The artist's settings per song

**Industries.** One mode per song and industry:

| Mode | id | Label | What happens to a request |
|---|---|---|---|
| Automatic | `auto` | Automat | A draft licence is issued at once |
| Agreement needed | `approval` | Doar cu acord | The request waits in the console until someone approves or refuses it |
| Never | `refused` | Niciodată | Refused at once, with the rule named |

Starting values come from the catalogue (`rules.approval_categories`, `rules.refused_categories`; everything else
is automatic). The example catalogue: betting, tobacco and alcohol need agreement; politics is never.

**Brands.** `approved` (validated: goes through automatically even where the industry needs agreement; never
overrides "niciodată") or `blocked` (always refused). Matched by name, ignoring case, accents and spaces. Scope:
one song or all songs.

**Price.** The artist may set a song's own price: `price_base`, whole EUR, the price for the reference customer
(a local brand, one video, organic, Romania, three months). The rest of the grid scales it (customer kind, paid,
territory, videos, platforms, months). With no artist price the grid's tier factor decides, as before.

## 2. Endpoints (commerce)

```
GET  /api/rules
  -> {"example": true,
      "categories": [{"id": "coffee", "label": "Cafea"}, ...],
      "modes": [{"id": "auto", "label": "Automat"}, {"id": "approval", "label": "Doar cu acord"},
                {"id": "refused", "label": "Niciodată"}],
      "songs": [{"song_id", "title", "artist", "rights",
                 "categories": {"coffee": "auto", "betting": "approval", "politics": "refused", ...},
                 "price": {"base": 168, "currency": "EUR", "source": "grid" | "artist"}}],
      "brands": [{"brand": "Cafea Exemplu", "status": "approved", "scope": "all", "updated_at": "..."}]}

PUT  /api/rules/{song_id}     body {"categories": {"alcohol": "auto"}, "price_base": 300}
  -> that song's entry as in GET /api/rules. Only what is in the body changes. "price_base": null goes back
     to the grid.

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

A new customer kind, `local_brand` ("Brand local"), is first in `GET /api/options`.

## 3. How a request is decided (`POST /api/sales`)

1. The song's rights are `excluded`: refused. `to_check`: waits (`pending_reason` says the rights are being checked).
2. The brand is blocked for this song or for all: refused, "Refuzat: brandul nu este acceptat de artist".
3. The industry is `refused` for this song: refused, "Refuzat: artistul nu acceptă mesaje politice".
4. The industry is `approval` and the brand is not validated: waits, `pending_reason` "Așteaptă acordul
   artistului pentru categoria Pariuri și jocuri de noroc".
5. Otherwise: a draft licence is issued.

A Sale gains `pending_reason` (text or null) and `decision` `{"by": "rules" | "label", "rule": "auto" |
"approval" | "refused" | "brand_approved" | "brand_blocked" | "rights", "at": "..."}`. `GET /api/summary` gains
`pending`. `GET /api/sales?status=pending_approval` filters the list.

## 4. The category is detected from the clip (media)

`POST /api/match-and-render` and `POST /api/match` no longer need `category`. Their responses gain:

```
"detected_category": {"id": "coffee" | null, "label": "Cafea" | null, "source": "model" | "words" | null,
                      "confidence": 0.0 to 1.0 | null, "why": "ceașcă de espresso pe tejghea" | null}
"category_used": "coffee"             # the request's category when one was sent, else the detected one,
                                      # else "other" (never null since 12 Dec 15:00; see docs/api-notes/match-category.md)
```

`source` is `model` when the model saw the frames or the brief, `words` when only the brief's words decided
(no model, or the frames showed a face and were not sent), and null when nothing could be told: then the customer
chooses. The customer can always correct the category; `POST /api/quote` and `POST /api/sales` take the category
the screen sends.

## 5. What the screens need (Fineas)

- **Phone, start:** the category question can go; the customer kind gets "Brand local" first.
- **Phone, results:** "Categorie detectată: Cafea" with a way to change it; when `id` is null, ask for it there.
- **Phone, after "Cere licența":** when the request waits, say so with `pending_reason`, poll
  `GET /api/sales/{id}` every two seconds, and switch to the draft licence or the refusal when the decision comes.
- **Console:** per song, one control per industry with the three modes, and a price field ("Preț stabilit de
  artist", example); a way to set an industry for all songs; the list of validated and blocked brands; the queue
  of waiting requests with "Aprobă" and "Refuză" and a tick "validează brandul pentru viitor".
