# Demo accounts and rehearsed scenes

Code: `api/accounts.py`, `api/routes_account.py` (an `APIRouter` named `router`; the lead mounts it in `api/main.py`).
Tests: `.venv/bin/python -m pytest api/tests/test_accounts.py -q`.

## No sign-in

The phone opens as a demo account instead of asking "Cine ești". There is no sign-in, no password, no token and no
session on the server. The phone keeps the chosen `account_id` itself (for example in `localStorage`) and reads the
account with `GET /api/account?account_id=...`. With no stored id it calls `GET /api/account` and gets the default
account. When the phone sends a match, it sends the account's `customer_kind` as before (`customer_kind` in
`POST /api/match-and-render`); the brand name for a sale is the account's `name`.

Every account is fictional and has `"demo": true`. Show the note "Conturi demonstrative, fără parolă." wherever the
account can be switched.

## GET /api/accounts

```
GET /api/accounts
200
{
  "accounts": [
    {"account_id": "bauturi_exemplu", "name": "Băuturi Exemplu", "customer_kind": "local_brand",
     "kind_label": "Brand local", "about": "Băuturi răcoritoare la doză, vândute în magazinele din oraș.",
     "demo": true},
    {"account_id": "cafeneaua_exemplu", "name": "Cafeneaua Exemplu", "customer_kind": "local_brand", ...},
    {"account_id": "cote_exemplu", "name": "Cote Exemplu", "customer_kind": "local_brand", ...},
    {"account_id": "pariuri_exemplu", "name": "Pariuri Exemplu", "customer_kind": "local_brand", ...},
    {"account_id": "agentia_exemplu", "name": "Agenția Exemplu", "customer_kind": "agency",
     "kind_label": "Agenție", ...},
    {"account_id": "festival_exemplu", "name": "Festival Exemplu", "customer_kind": "festival_sponsor",
     "kind_label": "Sponsor de festival", ...},
    {"account_id": "creator_exemplu", "name": "Creator Exemplu", "customer_kind": "creator_brand_deal",
     "kind_label": "Creator cu un brand", ...}
  ],
  "default_account_id": "bauturi_exemplu",
  "note": "Conturi demonstrative, fără parolă.",
  "source": "defaults",
  "problems": []
}
```

- `kind_label` always comes from `api/commerce/labels.py` (`CUSTOMER_KINDS[kind]["label"]`).
- `source` is `"file"` when `data/accounts.json` was used, `"defaults"` otherwise.
- `problems` is a list of Romanian lines for the team, empty when all is well. When `data/accounts.json` exists but
  cannot be used, the defaults answer and `problems` says why, for example:
  `"Fișierul data/accounts.json nu poate fi folosit: nu e JSON valid. Se folosesc conturile implicite."`
  The phone does not need to show it; the team page should.

## GET /api/account

```
GET /api/account                          -> the default account
GET /api/account?account_id=cote_exemplu
200
{"account_id": "cote_exemplu", "name": "Cote Exemplu", "customer_kind": "local_brand", "kind_label": "Brand local",
 "about": "Casă de pariuri sportive, încă nevalidată de casa de discuri.", "demo": true}

GET /api/account?account_id=nimeni
404
{"detail": "Contul demonstrativ „nimeni” nu există."}
```

An empty `account_id` counts as none (default account). On a 404 the phone should drop the stored id and load the
default account (the accounts file may have changed between rehearsals).

## GET /api/scenes (team page only)

The rehearsed scenes. Not linked from the phone's normal flow.

```
GET /api/scenes
200
{
  "scenes": [
    {"scene_id": "doza_de_suc", "label": "Doza de suc", "account_id": "bauturi_exemplu",
     "brand_name": "Băuturi Exemplu", "customer_kind": "local_brand",
     "preloaded_clip": "doza_de_suc.mp4", "brief": null, "category": null,
     "expect": "Clipul e recunoscut ca băutură răcoritoare și draftul se emite pe loc.",
     "pinned": true, "pin_key": "0a1b2c3d4e5f6a7b", "ready": true, "problems": [],
     "request": {"customer_kind": "local_brand", "preloaded": "doza_de_suc.mp4", "brief": null, "category": null}},
    {"scene_id": "casa_de_pariuri", "label": "Casă de pariuri", "account_id": "cote_exemplu",
     "brand_name": "Cote Exemplu", "customer_kind": "local_brand",
     "preloaded_clip": "trei_cadre.mp4", "brief": "Pariuri sportive pentru derby, cote live", "category": null,
     "expect": "Cererea așteaptă acordul artistului.",
     "pinned": false, "pin_key": null, "ready": true, "problems": [],
     "request": {"customer_kind": "local_brand", "preloaded": "trei_cadre.mp4",
                 "brief": "Pariuri sportive pentru derby, cote live", "category": null}},
    {"scene_id": "brand_validat", "label": "Brand validat", "account_id": "pariuri_exemplu",
     "brand_name": "Pariuri Exemplu", ...same clip and brief as casa_de_pariuri...,
     "expect": "Cererea trece singură, pentru că casa de discuri a validat acest brand.", ...},
    {"scene_id": "campanie_mare", "label": "Campanie mare", "account_id": "agentia_exemplu",
     "brand_name": "Agenția Exemplu", "customer_kind": "agency",
     "preloaded_clip": "doza_de_suc.mp4", "brief": "Campanie plătită, internațională", "category": null,
     "expect": "Fără preț pe loc: cererea e pregătită pentru echipa de parteneriate a casei de discuri.", ...}
  ],
  "note": "O scenă fixată redă o rulare salvată din repetiție.",
  "source": "defaults",
  "problems": [],
  "pins_on": true
}
```

Fields:

- `brand_name`, `customer_kind`: from the scene's account; both `null` when the account does not exist.
- `preloaded_clip`: a file in `data/clips/preloaded`, or `null`. The two "casă de pariuri" scenes have no clip of
  their own and use the first stand-in clip the folder has (`un_singur_cadru.mp4` / `trei_cadre.mp4`, see
  `STAND_IN_CLIPS` in `api/routes_media.py`; with today's folder that is `trei_cadre.mp4`).
- `category`: an industry id to send, normally `null` (the industry is worked out from the clip or the brief).
- `pinned`: a saved rehearsal run exists for exactly this input (brief, clip bytes, category sent; see
  `docs/demo-pins.md`). `pin_key` is that pin's key, `null` when not pinned. Running a pinned scene replays the
  saved run. On screen, a pinned scene may say "Rulare salvată din repetiție" or the `note` above; no text may say
  the result is computed now. `pins_on` is false when the server runs with `SYNC_NOW_PINS=off`, and then no scene
  is pinned.
- `ready`: false when something is missing; `problems` then lists why, in Romanian, for example
  `"Clipul „doza_de_suc.mp4” nu e în data/clips/preloaded."`, `"Nu e niciun clip de rezervă în data/clips/preloaded."`,
  `"Contul „nimeni” nu există."`, `"Domeniul „pirati” nu există."`, `"Scena nu are nici clip, nici brief."`.
- `request`: the body to send to run the scene, unchanged, as `POST /api/match-and-render`. Send the clip as
  `preloaded` (its file name), never as `clip_path`: with a stand-in clip, `preloaded` is what keeps the clip out of
  the pin key, so the scene finds its pin.
- `brand_validat` and `casa_de_pariuri` send the same input, so they share one pin (the account is not part of the
  key). What differs is the outcome on the commerce side: the label must have validated the brand "Pariuri Exemplu"
  in the console for `brand_validat` to pass by itself.

Top level: `source` is `"file"` when `data/scenes.json` was used; `problems` holds file-level lines for both
`data/scenes.json` and `data/accounts.json` (a bad scenes file falls back to the default scenes and says so here).

## Override files (data/, never committed)

`data/accounts.json`, read on every request (no restart):

```
{"default_account_id": "brutaria_exemplu",
 "accounts": [
   {"account_id": "brutaria_exemplu", "name": "Brutăria Exemplu", "customer_kind": "local_brand",
    "about": "Pâine caldă în fiecare dimineață."}
 ]}
```

A plain list of accounts works too; the default is then the first one. `account_id` uses letters without
diacritics, digits, `_` and `-`. `customer_kind` must be one of `api/commerce/labels.py`. `kind_label` and `demo` are
always set by the server. Any bad entry (unknown kind, missing name, repeated id, a default that is not in the list)
makes the whole file fall back to the defaults, with the reason in `problems`.

`data/scenes.json`, read on every request:

```
{"scenes": [
   {"scene_id": "cafea", "label": "Cafea", "account_id": "cafeneaua_exemplu",
    "preloaded_clip": "doza_de_suc.mp4", "brief": null, "category": null,
    "expect": "Draftul se emite pe loc."}
 ]}
```

`scene_id`, `label`, `account_id` and `expect` are required; `preloaded_clip`, `brief` and `category` are optional.
`"preloaded_clip": "@stand_in"` means the first stand-in clip in the folder. A scene whose account or clip is missing
stays in the list with `ready: false`; a malformed file falls back to the default scenes.

Nothing here writes to `data/`: pins are only looked up, never written or removed.
