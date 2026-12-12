# UI: where it stands and what is open (hand-over to Fineas, 12 Dec about 12:15)

Run it: `scripts/dev.sh` serves the built app on port 8000. For UI work, `cd web && pnpm dev` (port 5173, proxies
`/api`, `/media`, `/licence` to 8000) or `pnpm dev:mock` (no server needed, canned data). `pnpm build` writes
`web/dist`, which the API serves. Design rules: `DESIGN.md`. Screens as they looked at 11:35: `docs/screens`.

What exists: the phone flow in `web/src/customer/` (start, typed brief, working, results with video, use and
price, outcome with QR or refusal), the console in `web/src/console/`, the licence page in `api/templates/`.

Checked in a desktop browser at 390 and 1440 wide: every screen above except the ones listed below. Checked on a
real phone by Vlad: upload, results, video playback, the quote.

Open, in the order I would take them:

1. **Results screen on a phone.** The video fills the viewport, so the song cards and the model's text sit below
   the fold. The line "Ce am văzut în clip" (from `GET /api/explain/{id}`) has not been seen on a screen yet.
2. **Typed-brief path** was opened and validates, but was never clicked through to its results in a browser.
3. **Real iPhone and Android:** tap-to-play with sound, saving the video, the file input opening the camera.
4. **Start screen:** sixteen categories is a long list for a sixty-second flow.
5. **Examples are marked in text only.** Prices say "exemplu", licences say "draft", and since 12:15 the rules and
   the rights status say they are examples (real artists' names are on screen now). Worth a consistent treatment.
6. **Console:** it polls every two seconds; at 390 the table turns into cards. With ten real songs the catalogue
   and rules tables are longer than in the screenshots.
7. **The QR** carries the address the page was opened with, so a page opened on `localhost` gives a QR a phone
   cannot open. Open the laptop's pages by its network address when showing the QR.
8. `web` sends `category` to `POST /api/match-and-render`; the API ignores it today.
9. Web tests: `pnpm test` (19 tests) was run by the builders only.
