# Demo pins

A pin is a saved pick for one exact scenario. When a request matches a pin, the server replays the songs that were
picked in an earlier, rehearsed run instead of asking the model again. Anything else still goes through the live pick.

## What counts as the same scenario

The pin's key is a hash of three things:

- the brief, normalised: case, accents, punctuation and extra spaces do not matter ("Promo de toamnă!" and
  "promo de toamna" are the same; an empty brief is "");
- the clip's bytes (its sha1), or no clip. A typed brief that plays over a pre-loaded clip counts as no clip;
- the category the request sent from the start screen, or none.

The customer kind is not part of the key. A different brief, clip or category goes live.

## What a replay gives

The pinned songs in their order, with their pinned scores and reasons, and CutSpecs cut now for this clip's length
by the same code as a live pick. `detected_category`, `category_used` and the clip summary are the pinned ones. The
explanation (`GET /api/explain/{id}`) is ready at once with `source: "pin"`. The response carries `"pinned": true`.
A pinned song that is no longer on offer (rights not clear, analysis missing) is dropped and its place is filled from
the feature ranking. If none of the pinned songs is left, the pin is ignored. A replay neither reads nor feeds the
"recent songs" memory. The match log line says `picked_by: "pin"` with the `pin_key`.

## Rehearse and pin

1. Run the scenario on the phone as you will present it (same clip file, same brief, same category), until you like
   what you hear.
2. Find that run in the log:

       .venv/bin/python tools/demo_pin.py recent        # the last 10 picks, numbered; `recent 30` for more

3. Pin it by its number:

       .venv/bin/python tools/demo_pin.py pin 42 --label "Scene 1: coffee cup"

   The server picks it up at once, no restart. Run the scenario again: the response says `"pinned": true`.

Other commands:

    .venv/bin/python tools/demo_pin.py list            # every pin: key, label, brief, clip, category, songs
    .venv/bin/python tools/demo_pin.py check           # clip still the same file? songs still on offer? exit 1 if not
    .venv/bin/python tools/demo_pin.py unpin <key>     # remove one
    .venv/bin/python tools/demo_pin.py unpin --all     # remove all

Run `check` before going on stage. Pins live in `data/pins/<key>.json` (never committed). The tool uses
`$SYNC_NOW_DATA` when set, like the server.

## A pin for a product filmed live

On stage the object is filmed again, so the clip's bytes never match a pin. A pin may also carry the product:
`"product": {"category": "soft_drinks", "words": ["cola", "doza"]}`. When a request has a clip, no exact pin and
none of `exclude_song_ids`, `nudge` or `song_ids`, the live look at the clip runs as usual; if it reads the pin's
category itself (source "model", confidence 0.75 or more) and its own words (the `why` and the clip summary, without
case or diacritics) contain one of the pin's words, the pin's songs and reasons are replayed for this clip: no pick
call, the cut and the montages are made now. A word matches at the start of a word, with up to four more letters
("ceas" in "ceasul"); Romanian changes some stems, so list the forms the look says ("doza,doze"). With the model off, on its time limit or on a less sure look there is no product match and the
live pick answers. The answer says `"pinned": true`, `"pin_kind": "product"` (`"clip"` for an exact pin, null for a
live pick), and the detected category is the live one. `SYNC_NOW_PRODUCT_PINS=off` turns product matching off.

    .venv/bin/python tools/demo_pin.py pin 42 --label "Doza de cola" --product "cola,doza"   # the run's category
    .venv/bin/python tools/demo_pin.py product "Doza de cola" --words "cola,doza,suc"      # add or change
    .venv/bin/python tools/demo_pin.py product "Doza de cola" --clear                      # remove it

`list` and `check` show which pins match by product and with which words. Rehearse with the same object and light
as on stage and read `clip_summary` in the log line: the words should be ones the look actually says.

A product pin is a saved rehearsal run, and every screen must say so: `pinned_label` and `picked_by_label` read
"Piese alese de Claude la repetiție, pentru același produs. Tăierea și montajul se fac acum." (a run pinned from
the audio-measurement ranking: "Piese alese la repetiție, după măsurători audio, pentru același produs. Tăierea și
montajul se fac acum.").

## Switching pins off

Start the server with `SYNC_NOW_PINS=off` and every request goes through the live pick. Pins stay on disk.

## Honesty

A pinned result is a saved earlier run, chosen by ear in rehearsal. Nothing on screen may say it was computed just
now. If anyone asks, say so plainly: for the scenarios we present, we replay a pick we made earlier with the same
clip and brief; anything else you type goes through the live pick.

The screens show one label for it: `pinned_label` = "Piese alese de Claude la repetiție. Tăierea și montajul se fac
acum." (null on a live pick; a run pinned from the audio-measurement ranking reads "Piese alese la repetiție, după
măsurători audio. Tăierea și montajul se fac acum."). `picked_by_label` carries the same sentence for a pin, and so
does the pin's explanation (`note` of `GET /api/explain/{id}`). It is true as written: the songs are the saved
pick; the cut and the montage are made fresh for this request.
