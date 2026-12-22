# UI redo — foundations: token audit + screen inventory

**Date:** 2026-11-30 · **Kind:** audit and proposal (no code changes yet) · **Area:** `frontend/src/styles/`, routes

The redo goes faster and stays consistent if two things are settled first: a complete token set that every file actually uses, and an ordered list of screens. This drop gives both.

---

## Part 1 — Token audit

### What exists (good)

`styles/01-tokens.css` is a real foundation:
- **Two themes** on `html[data-theme]` (Lights Down / Lights Up) with matched semantic colours: `--bg`, `--surface`, `--surface-2`, `--surface-raised`, borders, text, muted, accent, status.
- **Accent fill vs ink** split (`--accent` vs `--accent-ink`) so amber text passes contrast in Lights Up.
- **Type:** display, body and mono families; a size scale `--text-xs` … `--text-2xl`; leading.
- **Space:** `--space-1` … `--space-8` (4 → 48 px).
- **Radius:** `--radius-sm` 6, `--radius` 10, `--radius-lg` 14.
- **Media ink:** `--ink-on-media`, `--picture-black` for surfaces that stay dark in both themes.

Adoption is high: about **4,000 `var(--…)` references** against **253 literal colours** across ~22,000 lines.

### Where the CSS bypasses it

| Kind | Literal uses | Notes |
|---|---|---|
| Spacing (px in padding, margin, gap) | 437 | Mostly `02-nav-chrome` (107) and `04-config-onboarding` (125) |
| Colours (hex, rgb, hsl) | 253 | Heaviest in `13-watch` (54), `10-explore-delight` (52), `12-live` (30), `06-reading-admin-settings` (23), `17-poster-depth` (20) |
| Font sizes in px or rem | 238 | Top values: 14px ×37, 13px ×27, 12px ×27 |
| Border radius | 220 | `999px` ×75 (pills), 8px ×23, 12px ×22, 10px ×19, 50% ×19 |
| Box shadows | 37 | **No shadow tokens exist** |
| Lights Up overrides | 90 | 67 in `12-live`, 21 in `13-watch`: those files hard-code dark values, then patch them per theme |
| z-index | ~90 | Ad-hoc numbers from 1 to 1000 |
| Motion | few | 140ms ×6, 160ms, 220ms, 420ms; no duration or easing tokens |
| Breakpoints | 13 distinct queries | 560, 640, 720, 768, 840, 900, 901, 1024, 1440 |

The colour literals cluster in a few families:
- **Black overlays:** `rgba(0,0,0,.25 → .78)`, about 50 uses. These are scrims behind text on art.
- **Pure black and white:** `#000` ×18, `#fff` ×7, `#111`.
- **A cool grey not in the palette:** `#9aa3ad` ×11.
- **Off-palette ambers:** `#d4a017`, `#c4a574`, `#c6a15b`, `#c9a227`.
- **Near-black panels:** `#121418`, `#0f1218`, `#050608`, `#101218`.

### Proposed additions to `01-tokens.css`

| Token(s) | Value (Lights Down / Lights Up) | Replaces |
|---|---|---|
| `--radius-pill` | `999px` | 75 pill radii |
| `--radius-round` | `50%` | 19 circles |
| `--scrim-1` / `--scrim-2` / `--scrim-3` | `rgba(0,0,0,.35)` / `.55` / `.75` (both themes: scrims sit over pictures) | ~50 black overlays |
| `--shadow-1` / `--shadow-2` / `--shadow-3` | soft, raised, overlay; lighter values in Lights Up | 37 shadows |
| `--shadow-focus` | `0 0 0 3px var(--accent-soft), 0 0 0 1px var(--accent)` | ad-hoc focus rings |
| `--z-raised` 1 · `--z-sticky` 30 · `--z-nav` 40 · `--z-overlay` 60 · `--z-modal` 80 · `--z-toast` 1000 | — | ad-hoc z-index |
| `--dur-fast` 140ms · `--dur` 220ms · `--dur-slow` 420ms · `--ease` `cubic-bezier(.2,.8,.2,1)` | — | motion literals |
| `--muted-cool` | `#9aa3ad` / matching Lights Up value | the 11 cool-grey uses, or fold into `--muted` (design call) |

**Font sizes** map cleanly onto the existing scale on the 15px root:
- 12px → `--text-xs` (12.0)
- 13px → `--text-sm` (13.1)
- 14px → `--text-md` (14.1)
- 16px → `--text-base` (15) or `--text-lg` (16.9). Each of the 7 uses needs a choice.

**Radii, a design call:** 8px and 12px (45 uses) sit between scale steps. Either add `--radius-md: 8px` and `--radius-xl: 12px`, or snap them to 6/10/14. Snapping is cleaner but shifts some shapes slightly.

**Breakpoints:** CSS can't read variables inside `@media`. Settle three and document them in `01-tokens.css`:
- 640 for phone
- 900 for tablet
- 1440 for wide

Snap 560, 720, 768 and 1024 to the nearest. Use container queries where a component, not the page, decides layout (Live Guide rows, poster rails).

### Guardrail

Add a stylelint rule (or a small test under `frontend/src/lib/`) that fails on new hex or rgb colours outside `01-tokens.css`, `00-fonts.css` and an allow-list. Otherwise the count creeps back.

### Suggested order for the token pass (no visual change intended)

1. Add the new tokens.
2. `12-live.css` and `13-watch.css`: move the hard-coded dark values to tokens, which removes most of the 88 Lights Up overrides.
3. `17-poster-depth.css` and `10-explore-delight.css`: scrims and shadows.
4. `02-nav-chrome.css` and `04-config-onboarding.css`: spacing and font sizes.
5. The rest.

Check each step with the screenshot baseline (Part 3).

---

## Part 2 — Screen inventory

Web routes as of 1.47.3. **Board** = a mockup exists on the design canvas. **State** = what has shipped against it. Pure redirects are omitted.

### Member-facing

| Screen | Route | Board | State |
|---|---|---|---|
| Explore (home) | `/explore` | Web, iPad | Board not yet built |
| Explore section | `/explore/section/:id` | — | — |
| Tags / Tag | `/explore/tags`, `/tag/:name` | — | — |
| Related titles | `/explore/related` | — | — |
| Search | `/search` | — | — |
| Title detail | `/title/:type/:id` | — | — |
| Episode detail | `/title/episode/:key` | — | — |
| Person | `/person/:id` | — | — |
| Library hub | `/library` | — | — |
| Saved / Shelves / Collections | `/library/saved`, `/library/shelves/:id`, `/library/collections/:id` | — | — |
| Watch (player) | `/watch/:key` (+ popout) | — | Warm-up screen shipped 1.46.5 |
| Live Guide | `/live` | iPad, from Watch, phone, sheet | **Shipped 1.47.0–1.47.1** |
| Live Watch / Weather | `/live/watch` | 10 weather boards | **Shipped** (`18-weather-boards.css`) |
| Remote | `/remote/:sessionId` | — | — |
| Chat | `/chat` | — | — |
| Inbox / Whisper | `/inbox`, `/whisper` | — | — |
| Year in review | `/year-in-review/:year` | — | — |
| Sign in | `/login` | Passkey-first board | Depends on the identity work |
| Join from invite | `/join` | Web board | Depends on the identity work |
| Setup wizard | `/setup` | — | — |
| Help / About / Privacy | `/help`, `/about`, `/privacy` | — | — |
| Not found | `*` | — | — |

### Settings (`/settings/…`)

Profile, Voice, Taste, Notifications, Watchlist, Lists, My data, Apple TV, Rooms, Room approvals. **No boards.**

### Admin (`/admin/…`)

| Group | Sections | Board |
|---|---|---|
| Setup | Connections, Libraries | — |
| Household | Members, Playback, Access, Youth | — |
| Experience | Live, Lobby, Holidays & seasons, Seerr | Holidays (Web board) |
| Health | Tasks, Health, Library knowledge, Logs | — |
| Advanced | Persona, Mail, Newsletters, Advanced | Weekly letter (email board) |

### Gaps

- **About 40 screens; 7 have web boards.** Two of those (Live, Weather) have shipped.
- The most-used screens have no web board: **Title detail, Search, Library hub, Watch chrome.** Explore has a board that isn't built.
- Settings and Admin have one board between them, which suits a pattern-driven approach (one form and list kit) over screen-by-screen mockups.

### Proposed redo order

By traffic, and by how much each one sets patterns for the rest:

1. **App shell:** nav, header, sidebar on iPad. Carries the most spacing debt (`02-nav-chrome`) and touches every page.
2. **Explore.** The board exists; it sets rails, poster cards and the hero.
3. **Title detail and Episode detail.** Board needed.
4. **Watch chrome:** OSD, scrubber, resume prompt. Board needed; builds on the shipped warm-up screen.
5. **Search and Library hub.** Reuse the rails and cards from step 2.
6. **Sign in, Join, Setup.** Boards exist for sign-in and join; land with the identity work.
7. **Settings kit:** one form and list pattern, then apply it to all ten sections.
8. **Admin kit:** the same pattern applied to about 20 sections. Holidays already has a board.

---

## Part 3 — Screenshot baseline (before the redo starts)

Add a Playwright project (next to `playwright.playback.config.ts`) that captures each screen above:
- at desktop 1440×900, iPad 1194×834 and phone 390×844;
- in both themes;
- with the existing API mocks (`e2e/fixtures/api-mocks.ts`).

Commit the images under `e2e/visual/baseline/`. Each redo PR then diffs against them, and the token pass must diff to zero.

---
## Processing note (agent, 2026-12-22)
- Created: none. The redo shipped for everyone in 1.50.0, and the token pass finished with Brand v2 in 1.51.0 (EXP-001).
- Updated: EXP-001, EXP-002, EXP-003, EXP-007, EXP-012.
- Outbox: none.
- Needs the person: nothing.
