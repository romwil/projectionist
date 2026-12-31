# Delight wishlist — BA opportunity briefs

This is a **pre-backlog brief**. It is what a BA would hand engineering *before* tickets. It is not shipping status and not a sprint plan. The 1.37.61 delivery series is done; its record lives in the [Done table](#done-137-briefs) and in [CHANGELOG 1.37.61](../CHANGELOG.md). This file stays the brief.

Shipping status lives in [CHANGELOG.md](../CHANGELOG.md) and [PRODUCT.md](PRODUCT.md). Knowledge mechanics live in [MEDIA_INTELLIGENCE.md](MEDIA_INTELLIGENCE.md). MCP contract lives in [MCP.md](MCP.md). Native-client platform contract lives in [NATIVE_CLIENTS.md](NATIVE_CLIENTS.md). Living sequencing lives on the [roadmap board](roadmap/README.md).

**Baseline:** production is **1.59.21** (title details while a film plays; unused browsers sign out). Do not list that, Native Play, Live Studio, Live Antenna, Courses, Year in Review, or Settings → My data as future work. Do not reopen parked Phase 6 leftovers or Tunarr-era doors — they sit in the [Archive](#archive). Later notes on `main` after 1.59.21 stay in the changelog; this file does not schedule them.

SQLite WAL. Optional Plex / Radarr / Sonarr / TMDB / LLM. MCP: `python -m projectionist.mcp.server` (tools only; no resources). Dual keys: privacy = read-only public schema; full = internal fields + confirm-gated *arr. Private user memory never leaves either plane.

Jump to: [How to read a brief](#how-to-read-a-brief) · [Done](#done-137-briefs) · [Index](#index-of-briefs) · [Personas](#personas-context-of-use) · [Household viewer](#household-viewer) · [Youth](#youth-member) · [Curator](#curator-admin-maintainer) · [Live TV grazer](#live-tv-grazer) · [Phone and second screen](#phone-and-second-screen) · [Course reader](#course-reader) · [Member privacy](#member-privacy) · [Native client](#native-client-platform-only) · [Lobby](#theater-lobby-kiosk) · [MCP](#mcp) · [Repo agent](#cursor-repo-agent) · [Research spikes](#research-spikes) · [Archive](#archive)

---

## How to read a brief

The unit of this document is an **opportunity brief**, not a paragraph of intent. Every brief is specific enough that a later ticket writer does not invent the product.

| Field | What it must contain |
|-------|----------------------|
| **ID** | Stable (`XC-01`, `TN-01`). Do not renumber when adding. Fresh briefs use new IDs only. |
| **Persona** | One primary. Secondary only when they consume the same object. |
| **Job / situation** | When and where (Explore hub, MCP `what_to_watch_tonight`, iPad Safari Play, Lobby `:8791`, Admin Monday, Claude Desktop, n8n). |
| **Current behavior** | Named surfaces, APIs, tools, example copy, what is wrong or missing *today*. Confirmed against the tree at the 1.59.21 baseline (and `main` where a later note is already in the code). |
| **Desired behavior** | What the human or agent sees/hears/gets: example sentences, JSON fields, UI placement. |
| **Honesty gate** | Exact refuse rules. Empty is better than junk. |
| **Data** | Already in SQLite vs would need to collect. |
| **Success** | Observable pass/fail a reviewer can run. |
| **Out of scope** | So the brief cannot sprawl. |
| **Depends on / unblocks** | Other brief IDs or a roadmap item that already owns the work. |

Shipped substrate is **current behavior**, not a new opportunity. If the remaining work is “do not regress,” the brief says so. Where a roadmap item already owns the work, the brief points at that ID and does not invent a second spec.

**Hard non-goals** (same locks as [PRODUCT.md](PRODUCT.md)): Projectionist does not attach a virtual tuner or XMLTV server to Plex DVR, and does not rebuild Plex Live TV. Live Antenna reading a real HDHomeRun, Tvheadend, or M3U tuner is shipped and is not that lock. Also locked: no Tunarr; no IdleScheduler rewrite; no Postgres/Redis; no scraped or deep-linked “on Netflix”; household streaming availability is [EXP-023](EXPERIENCE.md#roadmap-items); no gift queue / trust diary / Admin House seasonal veto; no 2× on Live TV; no Lobby kiosk campaign unless the house actually relies on `:8791`.

---

## Done 1.37 briefs

Every brief from the 1.37 series is closed. **Do not schedule from this table.** A later change may keep a row as a regression contract. Old IDs stay. Shipping truth is CHANGELOG and PRODUCT.

| ID | Title | Status | Ship note |
|----|-------|--------|-----------|
| XC-01 | Shared reason builder | Shipped | 1.37.61. Named `watched_bridge` sentences on For you, inbox, newsletter, chat, and MCP tonight. |
| XC-02 | Episode overlay is plot, not a watched title | Shipped | 1.37.61. Display names the show and year; episode titles stay in evidence. |
| XC-03 | Citations and availability | Shipped, keep as a regression contract | 1.37.61. Playable rows need a library key; gaps stay `in_library: false`; recently added is not “premiered.” |
| HV-01 | For you copy on the first rail | Shipped | 1.37.61. First-scroll cards show the named-link sentence or the honest empty note. |
| HV-02 | Chat cites the same explanation object | Shipped | 1.37.61. Chat similar-title cards reuse the For you sentence or the empty note. |
| HV-03 | Poster why line when a bridge exists | Shipped | 1.37.61. Browse walls stay why-less unless a named bridge is attached. |
| HV-04 | Play living-room contract | Shipped, keep as a regression contract | Buffering chip, hold-to-2×, one caption overlay, movie preroll. Native Play is the Play path; Live clock stays 1×. |
| HV-05 | Continue Watching → shrink → resume | Shipped, keep as a regression contract | Shrink survives reload. Close means close. Play and Resume go to the saved place (1.59.17). |
| YT-01 | Youth For you and Live fail closed | Shipped, keep as a regression contract | Unrated and over-ceiling titles stay hidden. Empty For you is success. |
| YT-02 | Pick for me with a youth-safe why | Shipped | 1.37.61. Named youth-safe sentence, or no why. |
| YT-03 | Youth Year in Review from their finishes | Shipped | Tracker-backed, rating-gated. Youth Year in Review stays off until the owner turns it on. |
| CA-01 | Named kinship on titles people opened | Shipped | 1.37.61. Coverage quotes opened-title Named kinship beside the global %. |
| CA-02 | `kinship_miss` as a human list | Shipped | 1.37.61. Admin **Empty More Like This** list. |
| CA-03 | Weekly newsletter as a household artifact | Shipped | 1.37.61. Each pick is the named-link sentence, or the honest empty block. |
| CA-04 | Year in Review from the watch tracker | Shipped | Tracker finishes, not Plex `view_count`. Six-card reel shipped in 1.49.1. |
| LV-01 | Cycle pool honesty | Shipped | 1.37.61. A one-title station says it will repeat. |
| LV-02 | Flex and preroll as scheduled identity | Shipped | 1.37.61. Flex stays **Between programs**; missing filler shows a named slate. |
| LV-03 | Guide after a pause | Shipped, keep as a regression contract | Rejoin live vs Finish this. Finishing stretches the clock on purpose. |
| LV-04 | Weather as the last channel | Shipped, keep as a regression contract | Last channel, not a movie grid. Missing music → forecast, no fake soundtrack. |
| LB-01 | Idle feed from the index | Shipped, keep as a regression contract | Idle posters are library titles. Now-playing is Plex sessions, privacy-minimized. |
| LIB-01 | Owned inventory vs gaps | Shipped | `sample_owned_library` is owned rows; gaps come from `discover_missing_titles`. |
| LIB-02 | Named kinship over privacy MCP | Shipped | 1.37.61. Privacy wraps of `list_relations`, `walk_relations`, `titles_by_person`, `find_similar_titles`. |
| TN-01 | `what_to_watch_tonight` is For you | Shipped | 1.37.61. MCP and in-app tonight call `list_linked_unwatched`. |
| TN-02 | In-progress TV is finish this | Shipped | 1.37.61. Tonight payload has a `continue` block separate from new-bridge picks. |
| FL-01 | Confirm-gated *arr writes | Shipped, keep as a regression contract | Propose succeeds; confirm without curation scope returns `requires_human_confirmation`. |
| FL-02 | Propose only real gaps | Shipped | 1.37.61. Pending add only for a real gap or an owner-named id. |
| NW-01 | MCP drafts the same facts as Admin newsletters | Withdrawn | Landed in 1.37.61 as full-mode `weekly_newsletter_preview`. Removed in **1.40.1** as **PRIV-004**. Preview stays in Admin → Newsletters. Do not reopen. |
| OP-01 | Named kinship and miss demand over MCP | Shipped | 1.37.61. Full-MCP `knowledge_coverage_tool` and `kinship_miss_list`. |
| LP-01 | Channel recipe from owned titles | Shipped | 1.37.61. Owned playable hits only; gap titles refused as programmes. Owner still publishes in Admin. |
| LP-02 | Read the published native lineup | Shipped | 1.37.61. Read-only `live_guide`. Missing file → `lineup_missing`. |
| RA-01 | Surfaces match PRODUCT.md | Shipped, keep as a regression contract | Do not resurrect Tunarr, guest tour, gift queue, IdleScheduler rewrite, or Postgres. |
| RA-02 | For you copy tests are the contract | Shipped, keep as a regression contract | Junk For you copy stays refused. Empty-shelf tests stay load-bearing. |

**Checked on this tree, already true — not new briefs**

| Finding | Why it is not open work |
|---------|-------------------------|
| Subtitles stored inside a large film | 1.59.10. The menu says *“Reading these subtitles from the video file. A large film can take a few minutes.”* (`SUBTITLE_PREPARING_NOTE`). The picture keeps playing. |
| Settings → My data buttons | PRIV-023, shipped in 1.39.0. **Download my data** and **Delete my data** are on the page. Privacy already describes them. |
| Antenna weak-signal sentence | On `main` after 1.59.21 (unreleased note): a weak channel says the signal is too weak. Production 1.59.21 may still say the older generic line. |
| Antenna tune youth block | Tune already returns *“This channel's current programme is above your youth rating limit.”* without naming the title. |

---

## Index of briefs

Living briefs only. The 1.37 set is in the [Done table](#done-137-briefs).

| ID | Title | Primary persona |
|----|-------|-----------------|
| [HV-06](#hv-06-title-details-with-no-story) | Title details with no story | Household viewer |
| [HV-08](#hv-08-caption-tracks-that-cannot-be-shown) | Caption tracks that cannot be shown | Household viewer |
| [YT-04](#yt-04-a-skipped-live-programme-says-why) | A skipped Live programme says why | Youth |
| [CA-05](#ca-05-playback-fallback-reason-is-a-sentence) | Playback fallback reason is a sentence | Curator |
| [LV-05](#lv-05-antenna-honesty-on-a-failed-tune) | Antenna honesty on a failed tune | Live grazer |
| [PH-01](#ph-01-help-names-the-phone-remote) | Help names the Phone Remote | Phone and second screen |
| [CR-01](#cr-01-continue-course-when-the-next-title-left) | Continue course when the next title left | Course reader |
| [MB-01](#mb-01-help-matches-settings-my-data) | Help matches Settings → My data | Member privacy |
| [NC-01](#nc-01-a-missing-capability-is-one-closed-sentence) | A missing capability is one closed sentence | Native client (platform) |
| [LIB-03](#lib-03-read-only-research_title-over-mcp) | Read-only `research_title` over MCP | MCP librarian |
| [RA-03](#ra-03-this-file-treats-the-done-table-as-shipped) | This file treats the Done table as shipped | Repo agent |

**Already owned elsewhere — point, do not respecify**

| Work | Owns it | Note |
|------|---------|------|
| Where to watch for titles not in the library | [EXP-023](EXPERIENCE.md#roadmap-items) | Accepted, not started. Household services, JustWatch attribution, the server’s own link. Not a scraped “on Netflix.” |
| Picture-caption reading | [ENG-005](PLAYBACK_ENGINE.md#roadmap-items) | Proposed. Picture captions stay on the Plex path until OCR exists. [HV-08](#hv-08-caption-tracks-that-cannot-be-shown) only asks the menu to say which tracks can appear. |
| Lobby polish | Parked | Stays parked unless [RS-04](#rs-04-does-this-house-use-lobby-8791) says the house relies on the kiosk. [LB-01](#done-137-briefs) stays “do not lie.” |

---

## Personas context of use

Household accounts today are **owner** or **member** (Youth is a flag on a member). Legacy guest rows map to member. There is no public tour. In-app curator voices (The Professor, Spark, The Steward, The Host) are how the household curator *speaks* — they are not a separate backlog.

### Human

**Household viewer.** iPad Safari, phone, or laptop on the production LAN (or a tunneled household session). Signed-in member. Night path is Explore → For you / Continue Watching → `/watch`. Play is Native Play’s fallback chain (copy, file, bounded transcode, then Plex). Title details open along the bottom of the player while the film plays. Library and filtered Explore lists can select, pin, and delete. Year in Review is a six-card reel of that account’s Plex plays. They can Play in-library titles that have a Plex `rating_key`, pin a watchlist, open Chat, open Inbox. They cannot mutate *arr. Youth-gated members are a separate persona below. Members still mostly watch in Plex as well.

**Youth member.** Same house, distinct big-poster shell. Fail-closed rating gate: unrated hidden; ratings above the owner max hidden. Pick for me and youth-safe Live already exist. Empty For you is success when the only bridges are adult titles. Year in Review stays off until the owner turns it on.

**Curator / admin / maintainer.** Owner on production LAN `http://<host>:8788`. Admin → Overview, Household → Playback (including **How playback is going**), Live (Studio + Antenna), Library knowledge, Newsletters, Scheduled Tasks. The public hostname is not version truth. Monday ritual is still about 20 minutes.

**Live TV grazer.** `/live` blends Live Studio household stations, Live Antenna tuners, and the Weather Channel. Studio stations play through library Play. Antenna channels play through the shared tuner hub. Projectionist does not attach those tuners to Plex DVR.

**Phone and second screen.** A phone can shrink Play onto the page, join a named room, and open **Remote** (`/remote`) from Live. Join with the code on the screen, or ask. Until the answer is yes, the page does not name the film. Help still walks Play in and Rooms more than it walks Phone Remote.

**Course reader.** A published course is an ordered list under Collections. Progress is that member’s own watch history. **Continue course** plays the next title that is still in the library and playable.

**Member privacy.** **Settings → My data** lets a signed-in member download their data, delete notes, and delete their data while keeping the account. An owner cannot run that page for someone else. Privacy already says so. Member Help still says the buttons are missing.

**Theater / Lobby kiosk.** LAN-only `:8791` lightbox. Now-playing from Plex sessions; idle recently-added / released / trending. PRODUCT parks kiosk polish unless the house relies on it.

**Native client (platform consumer).** Apple TV, phone, tablet, and other clients that are not the bundled web app talk to this server over HTTP. This public file names only the capabilities and closed sentences those clients need. It does not name client screens, copy, or store plans.

**Cursor / repo agent.** This git repo + production LAN reads. [AGENTS.md](../AGENTS.md), [PRODUCT.md](PRODUCT.md). Interactive UI QA on `:8792` only — never prod `:8788`, never the `:8790` app.

### MCP

MCP has **tools only**. HTTP: `X-Projectionist-MCP-Key`. Stdio: `python -m projectionist.mcp.server` / `projectionist-mcp`. Mode comes from the key, never from a client query param. Privacy and full keys must differ.

**Household librarian (privacy key).** Claude Desktop / ChatGPT. Read-only public schema: titles, metadata, TMDB CDN posters. No `rating_key` lookup, no file sizes, no raw watch timestamps, no `in_radarr` / `in_sonarr`, no tokenized Plex thumbs. Graph tools from [LIB-02](#done-137-briefs) are on this key.

**Tonight concierge (full key).** `what_to_watch_tonight` is For you plus a `continue` block. Privacy-mode clients must not get a fake tonight from public metadata.

**Homelab fleet agent (full key, often n8n).** Confirm-gated *arr writes. Propose only real gaps.

**Library-health / ops agent (full key).** Coverage, miss list, purge suggestions. Suggestions, not deletes.

**Live programming assistant.** Read-only `live_guide`. Owner publishes in Admin. Never schedule a TMDB gap title.

**Newsletter writer.** In-app generate/send stays canonical. Full MCP does not preview a member’s weekly letter (NW-01 withdrawn). Draft from tonight, overview, and pins; Admin → Newsletters sends.

Chat-agent `research_title` is in-process (`projectionist.research.title_research`). MCP does not wrap it yet ([LIB-03](#lib-03-read-only-research_title-over-mcp)).

---

## Household viewer

Couch, iPad Safari, “what should we watch.” Night path: Explore → For you / Continue Watching → `/watch`. Title details, Native Play, and the named-link For you rail are current behavior.

### HV-06 Title details with no story

- **Persona.** Household viewer. Secondary: youth (same player).
- **Job / situation.** `/watch` → **⋯ → Title details** while a film or episode plays. The panel opens along the bottom; the picture plays on.
- **Current behavior.** `TitleInfoPanel` shows `info.story` or *“No story for this one yet.”* Film story is `detail.overview`. Episode story is `episode.summary`. When Plex gave no episode plot, the episode-context attach can fill `summary` from the TMDB season overview of *that episode*. It does not fall back to the show’s plot. Fewer than half the episodes on a real library can have a Plex plot, so the empty sentence is common. The facts still name the show.
- **Desired behavior.** When the episode has no plot of its own, the panel either stays with *“No story for this one yet.”* or shows the show’s plot **labeled as the show** (*“From the show: …”*). It does not present the show plot as the episode’s story. It does not invent a plot.
- **Honesty gate.** No fabricated synopsis. A labeled show plot is allowed only when that show plot is already on the payload. Guest stars and facts stay as they are.
- **Data it already has.** `library_episodes.summary`; show overview on the title row; TMDB season overview when a key is configured.
- **Data it would need.** A decision: labeled show fallback, or honest empty. No new plot source.
- **Success.** An episode with an empty summary never shows a made-up story. If a show fallback is chosen, the label says it is the show. A film with no overview still says *“No story for this one yet.”*
- **Out of scope.** Redesigning the panel. Fetching a plot from a new provider. Changing the full title page.
- **Depends on / unblocks.** None.

---

### HV-08 Caption tracks that cannot be shown

- **Persona.** Household viewer. Secondary: Live grazer (same picker).
- **Job / situation.** Player **Audio & subtitles** / Live **CC**. Picture captions (PGS, VobSub) and some baked-in caption tracks.
- **Current behavior.** The server marks a track `renderable` and, when it cannot draw it, sets `unavailable_reason` to *“This track is picture-based, so Projectionist can’t draw it as text. Pick another track or watch in Plex.”* `normalizeSubtitleTracks` and the player menus **drop** every track with `renderable === false`. When no text track remains, the menu can say *“No text captions we can draw. Off stays Off.”* When some text tracks remain, the picture tracks simply vanish. Burned-in tracks that the player can leave on the picture stay listed. Picture-caption reading itself is still [ENG-005](PLAYBACK_ENGINE.md#roadmap-items). Closed captions baked into the picture (`eia_608`) can be listed by the source and still not drawable here.
- **Desired behavior.** The menu says which tracks can appear and which cannot. A picture track is named, with the existing unavailable sentence, and is not offered as a choice that does nothing. Off stays Off.
- **Honesty gate.** Do not offer a dead chip. Do not claim a picture track will show. Do not start OCR in this brief — that is ENG-005.
- **Data it already has.** `renderable`, `unavailable_reason`, `IMAGE_SUBTITLE_NOTE`.
- **Data it would need.** The picker keeps the non-renderable rows as explanation, not as choices.
- **Success.** A film whose only captions are PGS shows the picture-track sentence, not an empty silent menu. A film with one text track and one PGS track still offers the text track, and still says the PGS track cannot be shown here.
- **Out of scope.** ENG-005 OCR. Changing Plex’s own player. Inventing captions.
- **Depends on / unblocks.** ENG-005 remains the reading work. This brief only asks the menu to tell the truth.

---

## Youth member

Same house, narrower door. Distinct layout already shipped. Invite-only join is the household door — do not build a guest tour.

### YT-04 A skipped Live programme says why

- **Persona.** Youth member.
- **Job / situation.** Live Guide and Watch on a Studio station or an antenna channel.
- **Current behavior.** Studio guide rows that exceed the ceiling are dropped (`apply_youth_filter_to_on_now`). Antenna rows that fail the youth rule are dropped (`filter_rows`). Tune on a blocked Studio channel answers 403 with *“This channel’s current program is above your youth rating limit.”* Antenna tune uses *“This channel's current programme is above your youth rating limit.”* (unrated, when blocked: *“…has no rating, and unrated antenna programmes are off for this account.”*). Neither sentence names the title. The guide itself does not say why a station or a later cell disappeared. Help says *“Youth mode may hide some stations by content rating.”*
- **Desired behavior.** When a programme is skipped, the youth account sees one youth-plain sentence that a show on this channel is above their limit (or has no rating, when that is the rule). The sentence does not name a title above the ceiling. Empty cells stay empty rather than showing the hidden title.
- **Honesty gate.** Never print an over-ceiling title, poster, or plot to a youth account. Skip rather than cite. Adult accounts are unchanged.
- **Data it already has.** Content rating; owner max; the tune refuse sentences.
- **Data it would need.** A guide-level skip reason that carries the same refuse, without the hidden title.
- **Success.** A PG youth account looking at a channel whose current programme is R sees the limit sentence (or an honest skip), never the R title. Tune of that channel still refuses with the existing sentence.
- **Out of scope.** Changing the rating ceiling. Guest tour. Public pages.
- **Depends on / unblocks.** YT-01 (fail closed stays).

---

## Curator admin maintainer

Production LAN is truth (`http://<host>:8788`). Monday ritual, playback health, Live craft.

### CA-05 Playback fallback reason is a sentence

- **Persona.** Curator / owner.
- **Job / situation.** Admin → Household → Playback, card **How playback is going**. Last 7 days. Table **Titles that fell back most**.
- **Current behavior.** The report lists titles that left Native Play for the next backend, with a count and a **Usual reason**. `reasonLabel` turns the stored snake_case code into title case: `video_unsupported` becomes *“Video unsupported”*. The vocabulary in `FALLBACK_REASONS` is a code list for grouping (`audio_unsupported`, `captions_not_ready`, `no_path_mapping`, …). The human sentence, when one exists, lives on the event as `detail.message` and is not what the card shows.
- **Desired behavior.** Each usual reason is one plain sentence an owner can read without the code list. Example: *“This browser cannot play the picture, so the film went to Plex.”* Unknown codes stay *“Unknown”* or *“Other”*, never a guessed cause.
- **Honesty gate.** Do not invent a cause the event did not record. Do not show a Plex path or a file path. Member-facing Play copy is unchanged.
- **Data it already has.** Fallback events; `FALLBACK_REASONS`; optional `detail.message`.
- **Data it would need.** A code-to-sentence map on the card. No new telemetry plane.
- **Success.** After a film falls back because the picture is unsupported, the card’s usual reason is a sentence, not *“Video unsupported.”* A missing reason still says Unknown.
- **Out of scope.** Changing the fallback chain. Member-facing error copy. Ranking titles differently.
- **Depends on / unblocks.** None.

---

## Live TV grazer

Cable-box from Live Studio, plus antenna channels when a tuner is connected. Projectionist does not attach that tuner to Plex DVR.

### LV-05 Antenna honesty on a failed tune

- **Persona.** Live TV grazer. Secondary: owner (tuner strip and notifications).
- **Job / situation.** Watch an antenna channel when the tuner is busy, the signal is weak, the tuner is offline, or the channel cannot play.
- **Current behavior.** The tuner strip already names free, in use, or offline. When every tuner is busy, Watch offers channels already on (`tuners_busy` / `streams_busy` join sheet). Tuner offline: *“The antenna tuner isn't answering right now.”* On `main`, a missing picture uses *“{number} isn't available right now. Its signal is too weak.”* or *“…No signal is coming in for it.”* A missing guide is a **Live broadcast** bar, and the channel still plays. Encrypted ATSC 3.0 channels cannot be turned on; the owner error is *“{number} is encrypted or uses a format Projectionist can't play.”* Any other antenna tune error with no server sentence still falls through to *“This channel isn't available right now.”* Production 1.59.21 may still use that generic line for a weak signal.
- **Desired behavior.** Tuner busy, weak signal, no signal, tuner offline, and a channel that cannot play each keep their own sentence. A missing guide stays a Live broadcast bar, not a fake programme. The generic line is only for a failure the server did not name.
- **Honesty gate.** Do not invent a programme title when the guide is missing. Do not call a weak signal “Antenna TV couldn't be reached.” Do not attach the tuner to Plex DVR.
- **Data it already has.** Hub error codes; `no_signal_message`; join-sheet payload; guide-missing cell.
- **Data it would need.** Keep the distinct sentences; stop mapping a named failure onto the generic line.
- **Success.** A busy tuner offers the join sheet. A weak channel says the signal is too weak. A channel with no guide shows Live broadcast and still plays. An encrypted channel stays off the member guide.
- **Out of scope.** DVR. Start-over on antenna. Plex Live TV. Lobby.
- **Depends on / unblocks.** None. Weak-signal copy on `main` is current behavior to keep, not a new feature.

---

## Phone and second screen

A phone is a player, a room joiner, and a remote. Shared sessions already refuse to name a film until a join is allowed.

### PH-01 Help names the Phone Remote

- **Persona.** Phone and second screen. Secondary: household viewer.
- **Job / situation.** A member on a phone wants to control a living-room screen, or to keep watching after shrinking Play.
- **Current behavior.** PRODUCT names Phone Remote (`/remote`). Live’s chrome has a **Remote** link to `/remote`. An idle room says *“Nothing playing in {room}.”* Empty rooms say *“No rooms paired yet”* and point at Settings to pair a TV. Help’s Play section says **Play in…** lists screens, and that *“The remote plays, pauses, and skips ten seconds on the live channel.”* Help never names **Phone Remote** or `/remote`. The Help page Watching together block names Sign in another device and Settings → Rooms.
- **Desired behavior.** Member Help names Phone Remote the way the product does, says how to open it from Live, and says what it can do on a library title and on Live. Until a join is allowed, Help still says the page does not name the film.
- **Honesty gate.** Do not claim the remote can change another member’s youth ceiling or end a session it does not own. Do not invent a control the remote page does not have.
- **Data it already has.** `/remote`, `/rooms/:roomId/remote`, Live **Remote** link, room status copy.
- **Data it would need.** Help copy only, unless a later check finds the remote page itself silent.
- **Success.** A member reading Help can find Phone Remote, open it, and tell whether the named room is idle. The join page still hides the film until yes.
- **Out of scope.** Native-client remote screens. Changing session join rules. Lobby.
- **Depends on / unblocks.** None.

---

## Course reader

Courses are published ordered lists. Progress is that member’s own finishes.

### CR-01 Continue course when the next title left

- **Persona.** Course reader. Secondary: owner who published the course.
- **Job / situation.** Lists card **Continue**, or the course page **Continue course**, when the next unfinished title is no longer in the library.
- **Current behavior.** A course row whose title left the library shows **Not in library** and hides Play. Discuss stays. `nextCourseItem` skips any item without a playable `rating_key` and picks the next in-progress or unwatched title that can still play. If the server’s `next_item_id` is unplayable, Continue silently uses that later title. If nothing playable remains, Continue is omitted. Help says Continue plays the next title you haven't finished.
- **Desired behavior.** When the planned next title has left the library, Continue says so in one sentence and then names the title it will play instead, or says the course has no playable title left. It does not pretend the missing title is still the next step.
- **Honesty gate.** Do not Play a title that is not in the library. Do not invent a replacement title. Progress stays that member’s own history.
- **Data it already has.** `in_library`; `rating_key`; `next_item_id`; course item order.
- **Data it would need.** A skip reason on Continue when `next_item_id` is unplayable.
- **Success.** A course whose next unfinished title is gone shows **Not in library** on that row, and Continue either says that title left or names the later playable title it will open. Continue never opens a missing title.
- **Out of scope.** Reordering a published course for everyone. Fetching a missing title from outside the library.
- **Depends on / unblocks.** EXP-023 if a later design wants where-to-watch on a missing course title. This brief does not add that.

---

## Member privacy

The buttons exist. Help has not caught up.

### MB-01 Help matches Settings My data

- **Persona.** Member privacy. Secondary: repo agent (Help is in-app).
- **Job / situation.** A member wants a copy of their data, or wants to delete it, and opens Help.
- **Current behavior.** Settings rail **Privacy → Privacy & data** opens `/settings/privacy`. The page title is **My data**. It lists notes, the owner-access log, **Download everything (JSON)**, **Download a readable copy**, and **Delete my data**. The download lead says profile, chats, memory, watchlist, lists, ratings, inbox, and Plex viewing are included; passwords and sign-in tokens are left out. `GET /api/me/memory` exports every registered store for that account. Privacy’s **Getting a copy or leaving** matches the page. The Help page Watching together block already links **Settings → My data**. Member Help still says *“There's no **Download my data** or **Delete my data** button yet.”* Owner Help still says *“Members have no export or delete button yet”* and that the export leaves out the profile, watchlist, lists, reviews, inbox, and taste profile. An owner cannot export or erase another account from the app.
- **Desired behavior.** Help describes the same page Privacy and Settings already show: the rail label, the page title, where the buttons are, what the download includes, what it leaves out, and that an owner cannot run it for someone else. The owner curl examples can stay; they stop claiming the buttons are missing.
- **Honesty gate.** Help must not name a menu that does not exist, and must not claim a button is missing when it is on the page. Export still leaves out secrets. Account removal stays an owner action.
- **Data it already has.** My data page; Privacy; `export_user_memory`; PRIV-023.
- **Data it would need.** Help edits only.
- **Success.** Member Help no longer says the download or delete buttons are missing. A member following Help reaches the My data page. The listed leftovers match Privacy.
- **Out of scope.** Changing what export includes. Owner export of another member. Account self-delete.
- **Depends on / unblocks.** RA-03 (docs stay honest).

---

## Native client platform only

This section is the server contract. It does not describe a client screen.

### NC-01 A missing capability is one closed sentence

- **Persona.** Native client (platform consumer). Secondary: repo agent.
- **Job / situation.** A client reads `GET /api/features` and finds a capability at `0`, or a name this server does not publish.
- **Current behavior.** [NATIVE_CLIENTS.md](NATIVE_CLIENTS.md) already requires clients to branch on capability numbers, never on a version string, and to show one honest line when a capability is absent (*“This Projectionist doesn’t support handheld captions yet.”*). A `0` means this server knows the name and does not offer that contract yet. `caption_tracks` is still published as `0` while the web player already lists and draws text captions. `timeline`, `tracks`, `push`, and `approvals` are also `0`. The server does not publish the closed sentence; the client contract asks the client to show it.
- **Desired behavior.** A capability the server does not offer produces one closed sentence on the client. The server keeps `0` meaning absent. When a contract is actually offered to clients, the number moves off `0` in the same change as the contract. This file does not specify the client chrome around that sentence.
- **Honesty gate.** Do not compare version strings. Do not treat `0` as “coming soon.” Do not put Apple screens, copy, or store plans in this public repo.
- **Data it already has.** `capabilities` on `GET /api/features`; NATIVE_CLIENTS closed-line rule.
- **Data it would need.** Keep the manifest honest (`caption_tracks` in particular). Clients own the sentence.
- **Success.** A client that sees `push: 0` shows one closed sentence and does not call a push route. A client that sees a capability at `1` uses that contract. No version-string gate.
- **Out of scope.** Client screen design. NAT-006 push. Building the missing contracts.
- **Depends on / unblocks.** NAT-001. Roadmap items that later flip a `0` to `1`.

---

## Theater Lobby kiosk

LAN-only `:8791`. PRODUCT parks polish unless the house relies on it. Do not start a campaign.

LB-01 remains a regression contract in the [Done table](#done-137-briefs): idle posters are titles in the index; now-playing is a Plex session; the kiosk stays on the LAN. Any For you-idle variant waits on [RS-04](#rs-04-does-this-house-use-lobby-8791).

---

## MCP

Tools on this tree include the 1.37 wraps: graph tools, tonight as For you, `knowledge_coverage_tool`, `kinship_miss_list`, and `live_guide`. Full MCP has no `weekly_newsletter_preview`. `research_title` is still in-app only.

### LIB-03 Read-only `research_title` over MCP

- **Persona.** Household librarian (privacy MCP). Secondary: tonight concierge.
- **Job / situation.** Claude Desktop: “what do we know about this title?” when the title may or may not be in the library.
- **Current behavior.** The in-app agent’s `research_title` (`projectionist.research.title_research`) combines configured TMDB details with Wikipedia and optional OMDb/TVDB, returns provenance, and does not expose Plex paths. [MCP.md](MCP.md) already lists a read-only MCP wrap as later. `projectionist/mcp/server.py` has no `research_title` tool.
- **Desired behavior.** A read-only MCP `research_title` wraps that same sanitized service. The payload names sources (TMDB / Wikipedia / OMDb / TVDB) and never a Plex path, token, or file path. Privacy mode still omits `rating_key`.
- **Honesty gate.** Do not invent a source that did not answer. Do not claim the title is on disk unless a library lookup said so. Do not add a write or a scrape.
- **Data it already has.** In-app `research_title`; MCP sanitize path.
- **Data it would need.** An MCP wrapper. No second research stack.
- **Success.** Privacy `research_title` returns provenance and no Plex path. A title that is not in the library is not marked playable. The in-app tool and the MCP wrap cannot drift to different providers.
- **Out of scope.** MCP sending mail. A second graph. Changing LIB-02.
- **Depends on / unblocks.** XC-03 (citations). MCP.md’s later note.

---

## Cursor repo agent

Operators of the product who also change it.

### RA-03 This file treats the Done table as shipped

- **Persona.** Cursor / repo agent.
- **Job / situation.** Implementing from this file, PRODUCT, or a copied 1.37 brief.
- **Current behavior.** The 1.37 series shipped in 1.37.61. NW-01 was withdrawn in 1.40.1. Live Antenna, Live Studio, Native Play, Courses, Year in Review, title details, and Settings → My data shipped later. This refresh moves those 1.37 briefs into the Done table so they are no longer written as future work.
- **Desired behavior.** A change spawned from this file treats the Done table as shipped. It does not reopen NW-01, Tunarr, or a Plex DVR tuner attach. It does not copy a Done brief into a new ID. Fresh work starts from the living index. QA UI stays on `:8792`.
- **Honesty gate.** Do not treat the public hostname as version truth. Do not stop the `:8790` app or prod `:8788` for QA. Do not put household titles, host names, or native-client designs in this public file.
- **Data it already has.** This file; CHANGELOG; PRODUCT; NATIVE_CLIENTS.
- **Data it would need.** None.
- **Success.** A PR spawned from this wishlist does not add `weekly_newsletter_preview`, Tunarr orchestration, or a Plex DVR tuner. It does not relist HV-01 as open work.
- **Out of scope.** Reordering the roadmap. Releasing.
- **Depends on / unblocks.** Every living brief in this file.

---

## Research spikes

A note that cannot be specified against real code/data stays here: question, evidence to gather, decision it unlocks. Not fake features. No recorded decision yet on RS-01 through RS-05.

### RS-01 Closed-loop miss → staged augmentation

- **Question.** Should `kinship_miss` ever auto-promote into staged augmentations (MEDIA_INTELLIGENCE “next horizon”), or is idle prefer enough?
- **Evidence.** CA-02’s miss list now exists. Compare miss hit counts with how often idle annotation actually fills More Like This within 24 hours. Owner time spent on empty shelves on Mondays.
- **Decision unlocked.** Whether to schedule closed-loop work. Default until then: **no**. Not an IdleScheduler rewrite.

### RS-02 Episode knowledge graph

- **Question.** After XC-02 shipped, is show+episode overlay still too coarse for TV For you (peers matching the wrong episode story)?
- **Evidence.** Sample episode completions: overlay peers vs owner judgment. Count false peers caused by show-level plot remaining in `plot_blob`.
- **Decision unlocked.** Per-episode embeddings / `item_neighbors` (MEDIA_INTELLIGENCE parked). Default: **do not build** until the shipped XC-02 display still fails that sample.

### RS-03 Mood chips over MCP

- **Question.** Should Companion’s one-shot `mood=` quick-pick exist on MCP tonight?
- **Evidence.** Whether anyone calls MCP tonight for mood vs For you. Risk of overwriting taste (in-app mood is one-shot and must not persist).
- **Decision unlocked.** A `mood` arg on tonight that filters the bridge list, or no. Never a parallel ranker.

### RS-04 Does this house use Lobby 8791

- **Question.** Is the kiosk on in daily use?
- **Evidence.** Owner confirmation; whether `:8791` is up; whether anyone looks at it.
- **Decision unlocked.** If no, LB-01 stays “don’t lie” only — no For you-idle. PRODUCT already parks a polish campaign.

### RS-05 Watch together without a session poll

- **Question.** Is an Inbox note that names a title + why enough, or is the ask live “they’re in the other room”?
- **Evidence.** Current Watch together + inbox usage. Lobby already shows Plex now-playing for the wall. Shared sessions already cover a named room without member now-watching polling.
- **Decision unlocked.** If the ask is live presence of another member outside a joined session, **refuse** (member now-watching polling is parked). If the ask is an Inbox note with a named-link why, that can be a later brief.

---

## Archive

Historical delight program. **Do not schedule from this section.** Living briefs are above. Shipping truth is CHANGELOG / PRODUCT.

Status: **Shipped** = in product; **Superseded** = shipped then replaced; **Withdrawn** = shipped then removed; **Parked** = not on the roadmap.

### 1.37.61 delight series

Shipped 2026-10-23 as one patch on 1.37.60. Shared `watched_bridge` sentences; episode titles kept out of “you finished”; tonight matching For you; chat and posters using that sentence; youth Pick for me staying quiet without a named link; Monday’s empty More Like This list; Live repeat and Between programs honesty; gap-only *arr proposals; Live guide and kinship tools over MCP. Full row list: [Done table](#done-137-briefs). Delivery plan: [2026-10-23-delight-wishlist-delivery.md](superpowers/plans/2026-10-23-delight-wishlist-delivery.md).

**NW-01 withdrawn.** Full-mode `weekly_newsletter_preview` landed in 1.37.61 and was removed in 1.40.1 as PRIV-004. Preview stays in Admin → Newsletters.

### Phases 1–6 (compact)

| Phase | Focus | Status |
| ----- | ----- | ------ |
| **1** | Curator memory — cited knowledge, follow-ups, fail-closed per-user memory | **Shipped** 1.10.0 |
| **2** | Owner tools — health hero, grooming undo, collections/courses, Youth review, weekly digest | **Shipped** 1.16.0 |
| **3** | Adult everyday — where-to-watch, watchlist, continue-watching, inbox + mail, taste/weekly rail | **Shipped** P3a 1.20.0; P3b 1.21.0; P3c 1.22.0. Weekly Explore rail **superseded** by For you (1.37.58+) |
| **4** | Distinct youth + guest doors | **Shipped** 1.23.0; guest tour **superseded** (invite-only join; guest → member) |
| **5** | Curator depth — Enthusiast nudge, Scholar syllabus, Concierge acquire, Companion mood | **Shipped** 1.24.0 (live now-watching dropped). GIF/clip in chat remains parked Like |
| **6** | Honesty, evening, owner story, scholar, craft | **Triaged 1.37.58** — core **shipped** in 1.36; leftovers **parked** |

Historical spec: [2026-09-24-delight-phase-6.md](superpowers/specs/2026-09-24-delight-phase-6.md). Tunarr dual-watch leftovers: [live-channels-deferred](superpowers/plans/2026-07-29-live-channels-deferred.md).

**Still locked from Phases 3–6:** scraped “on Netflix/Max”; live Plex session polling as a member feature; replacing Seerr for post-member *media* requests (Projectionist owns *account* access requests only); public pages; Postgres/Redis; yanking `CURATORX_*` without a CA note. Household streaming availability is EXP-023, not a Phase 3 scrape.

### Locked decisions (Phases 3–5)

| Topic | Decision |
| ----- | -------- |
| Where-to-watch v1 | In-library + Seerr. No scraped streaming-service availability. EXP-023 is the later TMDB-provider item. |
| Notifications | `/inbox` + optional owner-configured mail. Weekly newsletter opt-in. Per-user email + channel prefs. |
| Mail v1 | SMTP **and** Resend; secrets `0600`. Apprise in the same transport family. |
| Youth unrated titles | **Fail-closed** — hide empty `content_rating` and ratings above owner max. |
| Household roles | owner / member. Youth is a flag. Guest tour superseded. |
| Now-watching / Plex sessions | Out of the delight program. Lobby may show Plex now-playing; that is not member now-watching. |
| Guest request-access | Invite/request queue → owner inbox. Seerr remains for *media* requests after membership. |

### Phase 6 / 1.36 triage (1.37.58)

| MUST | Disposition |
|------|-------------|
| Episode investigation (stills, OSHash, runtime, vision fusion) | **Shipped** 1.36.0 (+ 1.36.1–2) |
| ACRCloud Identification API (not Broadcast Monitoring / Custom File Scan) | **Shipped** 1.36.0 / 1.36.1 |
| Rematch studio + repair-the-miss + Good News | **Shipped** 1.36.0 |
| Afterglow, unfinished, whisper inbox | **Shipped** 1.36.0 |
| Tonight’s table | **Shipped** 1.36.0, **superseded** 1.37.38 — For you is the honest shelf |
| Phone Play + pinned composer | `plex://` 1.36.5, **superseded** by `/watch` 1.37.0 |
| Owner letter | **Shipped**; surviving surface Admin → Newsletters |
| Scholar footnotes, walks, syllabus | **Shipped** 1.36.0 |
| Seasonal preview/veto on Admin → House | **Parked** — seasonal editing on **Live Channels** |
| Gift queue | **Parked** — removed 1.37.24 |
| Trust diary | **Parked** — rematch / Investigate / job cards remain the audit trail |

### Parked inventory (do not resurrect as the plan)

| Item | Origin | Notes |
|------|--------|-------|
| Gift queue | Phase 6 / Admin → House | Removed 1.37.24 |
| Trust diary | Phase 6 / Admin → House | Removed 1.37.24 |
| Admin House seasonal preview/veto as a page | Phase 6 | Seasonal shelves: Admin → Live |
| Enthusiast GIF/clip in chat | Phase 5 Like | Still deferred |
| Projectionist-managed Plex HDHomeRun / XMLTV attach / tuner rebuild | Tunarr dual-watch | Live Antenna reads a real tuner; never Repair Plex; never attach to Plex DVR |
| Tunarr Docker orchestration / admin auth / image pin | Tunarr dual-watch | Engine removed from the running path |
| Daypart / Chaos schedule-slots via Tunarr OpenAPI | Tunarr dual-watch | |
| Newspaper EPG / re-run starter pack against Tunarr | Tunarr dual-watch | |
| IdleScheduler rewrite / global priority across all trickle tasks | Craft / MEDIA_INTELLIGENCE | Miss queue prefer is enough |
| Postgres / Redis | Craft lock | SQLite WAL stays |
| Scraped “on Netflix” where-to-watch | Phases 3–6 lock | In-library + Seerr; EXP-023 is TMDB providers with attribution |
| Lobby kiosk polish campaign | PRODUCT parked | Unless RS-04 says the house relies on `:8791` |
| 2× on Live TV | Play 1.37.59 excluded | Linear clock stays 1× |
| Public pages | Phase 6 lock | |
| Live Plex session polling as a member feature | Enthusiast re-rank | Lobby now-playing is a kiosk feed |
| Yank `CURATORX_*` without a CA note | 1.34.0 | Compose-layer map only |
| MCP `weekly_newsletter_preview` | NW-01 | Withdrawn 1.40.1 PRIV-004 |

Older Cursor plans `persona_delight_top_10_a8ebd6a0` and `unified_gaps_and_delight_b1cef49d` are historical.

---

## See also

- [PRODUCT.md](PRODUCT.md) — positioning, surface map, SWOT, parked Tunarr-era non-goals
- [MEDIA_INTELLIGENCE.md](MEDIA_INTELLIGENCE.md) — explainable kinship, `watched_bridge`, `kinship_miss`
- [MCP.md](MCP.md) — dual keys, tool list, H3 confirm scope
- [NATIVE_CLIENTS.md](NATIVE_CLIENTS.md) — capability manifest and closed sentences
- [EXPERIENCE.md](EXPERIENCE.md) — EXP-023 where to watch
- [PLAYBACK_ENGINE.md](PLAYBACK_ENGINE.md) — ENG-005 picture captions
- [HELP.md](HELP.md) — household + owner how-to
- [PRIVACY.md](PRIVACY.md) — export, My data, removal
- [DESIGN.md](DESIGN.md) — product principles
- [docs/ops/HOST.md](ops/HOST.md) — prod `:8788`, the `:8790` app, QA `:8792`
