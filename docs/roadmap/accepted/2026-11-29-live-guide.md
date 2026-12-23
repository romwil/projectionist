# Live Guide + watch chrome + Help layout (revised plan)

**Date:** 2026-11-29 · **Design:** `docs/superpowers/specs/2026-11-29-live-guide-design.md`

## Model

Selecting is not tuning. Focus updates the preview header and the Share target; only Watch (button, Enter, double-click, or a second tap on the focused cell) tunes. The preview is art-first, and the only live video it ever shows is the stream you are already watching. No second HLS session, ever.

## Workstreams

**A — Horizon and scrolling.** Extend the existing single scroll box to both axes with sticky ruler, channel column and now-line; `touch-action: pan-x pan-y`. Fetch 6 h, then +3 h near the right edge, cap 12 h. In-progress cells read `◂ ends 10:50`. `contain` on rows; skip off-screen cells. Home / Jump to now puts the now-line about a fifth in.

**B — Preview header.** New `LiveGuidePreview.tsx`. Wide: art panel (channel chip, LIVE · ends, progress) + details (eyebrow, title + year, time · genre · rating · runtime, two-line synopsis, theme line, Watch, Details, and an icon-only share button). Updates after ~150 ms of settled focus; neighbours' art preloaded; `aria-live="polite"`. Retires the hover card on wide layouts.

**C — Program sheet + Watch.** Compact layouts: slim preview strip above the grid; tapping a cell opens a sheet (art, title, episode line, synopsis, Watch / Title details / share icon). Wide layouts: `i` badge or long-press opens the same sheet.

**D — Share with a real QR.** Icon-only button (generic share glyph from Material Symbols, `aria-label="Share"`), never a labelled button. Targets the focused channel. QR rendered in the browser (small permissively licensed library, no network). Payload is the front-door `/live/watch?channel=<id>`; never a token. Keep Copy link.

**E — Guide from Watch.** Guide button in the watch chrome plus `G`. The player stays mounted; its container shrinks into the preview art slot, muted, badged WATCHING; primary button becomes Back to fullscreen; Esc returns. Never move the `<video>` element.

**F — Craft honesty.** Strict genre AND decade. When short, repeat on-theme titles or shorten blocks; never air off-theme. Show the theme line in the preview.

**G — Warm-up and on-screen info.** Warm-up and the info overlay reuse the preview's metadata (title, year, channel, ends-at) so Guide → player reads as one motion.

**H — Help layout.** "Using the Live Guide" in `docs/HELP.md` with the input map, written to `docs/DOCS_STYLE.md`.

## Input map

| Input | Focus | Details | Tune |
|---|---|---|---|
| Touch, wide | tap | `i` / long-press | tap again, or Watch |
| Touch, compact | — | tap opens sheet | Watch |
| Mouse | hover previews; click focuses | Details | double-click, or Watch |
| Keyboard | arrows; PgUp/PgDn ±1 h; Home = now | `i` | Enter |
| From Watch | `G` opens Guide | — | Esc returns |

## Releases

1. **Fixes:** A, C, E, G, H.
2. **New look:** B (with the playing video kept live), D, F.

## Tests

iPad-viewport Playwright (two-axis pan, tap focuses without tuning, second tap tunes); keyboard map; grid a11y (roles, names like "Channel 4, Noir Nights, 8:00 to 10:50 PM, Heat, 1995, on now"); render budget for 12 h × all channels; Guide-from-Watch keeps the same `<video>` element and session; QR decodes to the front-door URL with no token; light theme still passes.

## Out of scope

Week-long virtualized guide; live mini-player for other channels; cloning any third-party EPG skin. Per-channel LLM fill + Chat handoff ships with the Live Guide overhaul (PRD-007 freeze lifted).

## Mockups

Design canvas boards: Web · Live Guide · iPad (preview header) · opened from Watch · Web/iPhone compact · program sheet.
