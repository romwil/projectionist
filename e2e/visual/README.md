# Screenshot baseline

A picture of every screen in the UI redo inventory (`docs/roadmap/accepted/2026-11-30-ui-redo-foundations.md`, Parts 2 and 3), so each redo pull request shows exactly what it changed, and the token pass can prove it changed nothing.

- Compare: `npm run test:visual`
- Refresh after an intended change: `npm run test:visual:update`, then commit the images in the private store.

The images are maintainer-only and stored privately, not in this repo. `VISUAL_BASELINE_DIR` points at them (default `../projectionist-program/visual/baseline`).

On a failure, Playwright writes `*-actual.png`, `*-expected.png` and `*-diff.png` under `test-results/`.

## What it captures

- 71 screens (`screens.ts`): member pages, the ten Settings sections and the 19 Admin sections.
- Three sizes (`playwright.visual.config.ts` projects): `desktop-1440` (1440×900), `ipad-1194` (1194×834), `phone-390` (390×844).
- Both themes: `lights-down` and `lights-up`.
- Images: `$VISUAL_BASELINE_DIR/<size>/<theme>/<screen>.png`. Each capture is the full page, capped at two screens tall.

Signed-in screens are the owner. Data comes from the shared e2e mocks (`e2e/fixtures/api-mocks.ts`) and the mocked e2e server on port 8799. Some screens have no data in those mocks and show their empty or not-found state: Title detail, Episode, Person, Collection, Remote, Year in review and Join. A redo that needs real content on one of them adds its mocks and refreshes that screen's images before it changes the screen.

## What keeps two runs identical

- **Clock:** fixed at 20:30 on 15 June 2026 in New York, in the page and in the test process (the mocks build timestamps from `Date.now()`). See `freeze.ts`.
- **Randomness:** a seeded `Math.random` (warm-up lines, shuffles).
- **Motion:** no animations, transitions, smooth scrolls, carets, scrollbars or video frames. Each capture starts from the top with nothing focused.
- **Server state:** routes whose answers change while the e2e server runs (the app log, scheduled tasks, knowledge telemetry, notifications, open issues, the setup handshake) get fixed answers. See `server-fixtures.ts`.
- **Rendering:** Chromium without the GPU, sRGB, greyscale text, at 1× pixel ratio.
- **Tolerance:** no pixel may change by more than about 2/255 per channel. That covers a rounded corner at the window edge that the rasteriser rounds one value differently under load.

## Platform

The images were captured on macOS with Playwright's Chromium. Text renders slightly differently on Linux, so the comparison runs on a Mac and is not a CI check. Refresh the baseline on the same kind of machine you compare on.
