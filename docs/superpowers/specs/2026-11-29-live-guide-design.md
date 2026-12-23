# Live Guide redesign — design

**Status:** proposed · **Date:** 2026-11-29 · **Area:** web app, `/live`
**Companion drop:** `docs/roadmap/accepted/2026-11-29-live-guide.md`

## Why

Live is the most "television" part of Projectionist, and the Guide is where people decide what to watch. Today it works, but it feels like a table: picking a cell either does nothing visible or tunes straight away, the horizon is short, the info about a program sits in a hover card that touch screens never see, and Share hands out a link with no scannable code. The goal is a guide that feels like sitting down in front of a good cable box — calm, glanceable, and honest about what is on — while staying fast on an iPad and fully usable from a keyboard.

## The one rule: selecting is not tuning

Focus moves freely around the grid. Wherever focus lands, the **preview header** shows that program and **Share** targets that channel. Nothing plays until the person asks: **Watch** (button, Enter, double-click, or a second tap on the same cell) tunes.

This is the decision everything else hangs on, so it is stated once and every input below follows it.

## Goals

- A preview header that shows the focused program with art, title, year, time, runtime, rating, a short synopsis, the channel's theme, and Watch / Details plus a share icon.
- A guide that scrolls smoothly in both directions on touch, trackpad, mouse, and keyboard, with sticky time ruler, channel column and now-line.
- Opening the Guide from Watch keeps the current video playing, small, in the preview — no restart, no second stream.
- A real QR code for Share, made in the browser.
- Live channels that look like what they say they are (Craft honesty).

## Non-goals (v1)

- A week-long, virtualized guide. The horizon is up to 12 hours.
- A live mini-player for channels you are **not** already watching. Other channels show art.
- LLM-written fill or synopses (tracked separately as PRD-007).
- Copying any third-party guide's look. We borrow the *shape* of a cable guide, not its skin.

## Anti-goals

- Tuning by accident. A stray tap, scroll, or hover must never start playback.
- A second HLS session per preview. One playback session per viewer, always.
- A share link that carries a session token or any credential.

## Layout

Mockups: the "Projectionist — native era mockups" canvas, boards **Web · Live Guide · iPad (preview header)**, **… opened from Watch**, **Web/iPhone · Live Guide · compact**, and **… program sheet**.

**Wide (≥ 900 px, iPad landscape, desktop).** The top ~38% is the preview: a 16:9 art panel on the left, carrying the channel chip, a `LIVE · ends 10:50` badge and a thin progress bar; details on the right — an eyebrow (`ON NOW · CHANNEL 4`), title in the display face with the year muted, `start – end · genre · rating · runtime`, two lines of synopsis, the channel theme line, then the actions: **Watch** and **Details** as labelled buttons, and Share as an icon-only button (the generic share glyph from the app's existing Material Symbols set, with `aria-label="Share"` and a tooltip) to leave room for the details. Below sits the grid. The existing hover card is retired on wide layouts: the preview *is* the hover card.

**Compact (< 900 px, phones).** A slim preview strip (thumbnail, title, channel · time, Watch) sits above the grid. Tapping a cell opens the **program sheet** — art, title, episode line, synopsis, Watch / Title details / share icon — because a phone has no room for a header that changes under your thumb.

**From Watch.** The Guide button in the watch chrome (and the `G` key) shows the Guide with the playing video in the preview art slot, muted, with a `WATCHING` badge. The primary button becomes **Back to fullscreen**. Moving focus to another channel swaps that slot to art; moving back restores the video.

## Grid

- **One scroll container** for both axes; time ruler `position: sticky; top: 0`, channel column `sticky; left: 0`, now-line inside the scrolled content behind the cells. This extends today's single horizontal box (`.live-guide-scroll`) to vertical too, keeping the shared `guideTimeScale`.
- `touch-action: pan-x pan-y` on the scroller; no JS scroll hijacking.
- In-progress programs clip at the left edge and say `◂ ends 10:50` instead of a start time that is off-screen.
- Selected cell: amber 2 px inset outline, warmer fill, and an `i` badge; the selected row's channel number turns amber.
- Rows get `contain: layout paint`; cells entirely outside the viewport (plus one screen of margin) are not rendered.

### Horizon

Fetch 6 hours first, then extend in 3-hour steps when the scroll position nears the right edge, up to 12 hours. "Jump to now" (and `Home`) scrolls the now-line to roughly a fifth of the visible width.

## Input map

| Input | Move focus | Preview / details | Tune |
|---|---|---|---|
| iPad / touch (wide) | tap a cell | preview updates; `i` or long-press opens the sheet | tap the focused cell again, or Watch |
| Phone (compact) | — | tap opens the program sheet | Watch in the sheet or strip |
| Mouse / trackpad | hover (≈150 ms settle) previews; click focuses | preview | double-click, or Watch |
| Keyboard | arrows; Page Up/Down = ±1 hour; Home = now | `i` opens details | Enter |
| From Watch | `G` opens the Guide | — | Esc / Back to fullscreen returns |

The preview changes only after selection has settled for about 150 ms, and the art for the neighbouring cells is preloaded, so arrow-key runs do not flicker.

## Share

Share is an icon, never a full-width button, in the header, the sheet, and the top bar. It targets the **focused channel**, not the playing one. The popover shows the channel name, a QR code rendered locally in the browser (no third-party service), and a Copy link button. The link is the normal front-door URL, `/live/watch?channel=<id>`; it never contains a token. Whoever scans it signs in through the usual door and lands on that channel.

## Craft honesty

A channel's theme is a promise. Scheduling is strict on **both** genre and decade; when the library runs short, the scheduler repeats on-theme titles or shortens blocks rather than airing something off-theme. The preview shows the theme line (`Noir Nights — crime dramas, 1940s–1990s`) so the promise is visible.

## Warm-up and on-screen info

When Watch tunes, the warm-up screen uses the same metadata the preview showed (title, year, channel, ends-at), so the hand-off from Guide to player reads as one motion.

## Help layout

Help gets a short "Using the Live Guide" section with the input map above, written to `docs/DOCS_STYLE.md`.

## Accessibility

- Grid uses `role="grid"` with row and gridcell roles; each cell's accessible name reads like "Channel 4, Noir Nights, 8:00 to 10:50 PM, Heat, 1995, on now".
- Focus is always visible (amber outline meets contrast on both themes).
- The preview header is an `aria-live="polite"` region, updated only after the settle delay.
- The light theme keeps its existing test coverage (`liveGuideLightTheme`).

## Approaches considered

1. **Art-first preview, keep the playing video only (chosen).** One stream, cheap, honest; video where it already exists.
2. **Live mini-player for every focused channel.** Most "cable-like", but a second transcode per focus change, slow on Plex, and expensive on the server. Deferred.
3. **No header; richer hover card.** Smallest change, but leaves touch screens without previews. Rejected.

Moving the `<video>` element between containers was also rejected: it can stall or restart HLS in Safari. The player stays mounted; only its container is resized and repositioned.

## Releases

- **Release 1 (fixes):** A horizon and scrolling · C program sheet + Watch · E Guide button from Watch · G warm-up metadata · H Help layout.
- **Release 2 (new look):** B preview header (with the playing video kept live) · D Share with real QR · F Craft honesty.

## Tests

- Playwright on an iPad viewport: touch-pan in both axes, tap-to-focus does not tune, second tap tunes.
- Keyboard: arrows, Page Up/Down, Home, Enter, `i`, `G`, Esc.
- Accessibility check on the grid (roles, names, focus visibility).
- Render budget: 12 hours × all channels stays under the agreed frame budget while scrolling.
- Guide from Watch: the same `<video>` element before and after (no remount, no new session).
- Share: the QR decodes to the front-door URL and contains no token.

## Left to the builder

Exact breakpoints, settle-delay tuning, the QR library choice (small, MIT/Apache, no network), and how the hover card's code is reused by the preview.

## Files expected to change

`frontend/src/pages/LivePage.tsx`, `frontend/src/components/live/LiveGuide.tsx`, `frontend/src/components/live/LivePlayer.tsx`, `frontend/src/components/live/LiveTuneShare.tsx`, `frontend/src/components/live/LiveProgramHoverCard.tsx`, `frontend/src/lib/liveProgramDetail.ts` (or its `components/live` counterpart), `frontend/src/styles/12-live.css`, new `frontend/src/components/live/LiveGuidePreview.tsx`, plus `docs/HELP.md`.
