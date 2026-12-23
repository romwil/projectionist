# Fix: Live Watch doesn't fill the screen (video stays behind the backdrop)

**Date:** 2026-12-02 · **Area:** `frontend/src/pages/LivePage.tsx`, `frontend/src/components/live/LivePlayer.tsx`, `frontend/src/components/live/LiveGuidePreview.tsx`, `frontend/src/styles/12-live.css`
**Symptom:** while watching in the Guide (small preview top-left), choosing **Back to fullscreen**, Esc, or **Watch** on a programme switches the URL to `mode=watch`, but the picture doesn't take over the stage. The video stays small or sits behind the guide's preview art/backdrop; sometimes there's audio with no picture. Seen in desktop Chrome.

## History

`53457ae5` ("Keep Live Guide preview↔Watch as one absolute video slot") tried to fix this with an absolute-fill shell and a repaint nudge. It's still happening, so treat that as a failed fix and find the real cause before changing CSS again.

## Diagnose first

Reproduce in a **headed** Chromium at 1440×900 and at 1920×1080, on a real (fixture) stream, not a poster:

1. Open the Guide, Watch a station, press G (or the Guide tab) to get the preview, then Back to fullscreen.
2. Record after 1 s and after 5 s:
   - the `<video>` bounding box vs the `.live-player-slot--stage` box;
   - `document.elementFromPoint(centre of the stage)`: is it the video (or its shell) or something else (`.live-guide-preview-art`, the hero/backdrop, a guide layer)?
   - z-index/stacking context of each ancestor, and whether `live-page--guide-watching` is still on the page root;
   - whether the video frame is actually painting (draw it to a canvas and check it isn't blank).
3. Repeat starting from Watch on a programme cell, and from a deep link `?mode=watch`.

Likely suspects: a leftover `--preview`/`guide-watching` class or `compact`/`previewLayout` prop after the mode flips; the preview art or page backdrop forming a higher stacking context than the stage; the stage slot having no height when the guide unmounts (flex parent).

## Fix

- One player instance, one slot; the mode decides only its geometry. In watch mode, the stage fills the area under the app header, and nothing paints above the video except the player's own OSD/controls.
- The player's fullscreen control (and the `f` key) calls `requestFullscreen` on the player shell, not the page, and Esc leaves it cleanly. Check Safari/iPad (`webkitEnterFullscreen` on the video where needed).
- No CSS-only "nudge" hacks unless the diagnosis shows a real Chrome repaint bug, and then say so in a comment with the evidence.

## Acceptance

- e2e (new, in `e2e/live-guide-select-vs-tune.spec.ts` or alongside): for each entry path above, after the switch to watch:
  - the video box covers ≥ 95 % of the stage box;
  - `elementFromPoint` at the stage centre is inside the player;
  - a canvas sample of the video is not blank.
- The same with the "New look" switch on and off.
- QA: desktop Chrome, Safari, and iPad. Guide → Watch → Guide → Watch five times without a frozen or hidden picture.
