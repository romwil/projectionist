# Watch: the server capabilities the new player needs

**Date:** 2026-12-03 · **Follows:** the Watch redesign (`feat/redo-watch`), which shipped with scope cuts because the server can't do these yet. This spec closes every cut. Placeholders only.
**Area:** `projectionist/library/playback.py`, `projectionist/connectors/plex.py`, `projectionist/engine/` (`planner.py`, `remux.py`, `routes.py`, `quality.py`, `profiles.py`), `projectionist/library/subtitles.py`, a new scheduler task, user preferences, `frontend/src/components/theater/*`.

Each part is its own PR, in this order (1–4 are small, 5–7 are the big ones).

## 1. Subtitle timing in 0.1 s steps (client)

`SUBTITLE_DELAY_STEP_SEC` 0.5 → 0.1 in `lib/subtitleCues.ts`. Hold-to-repeat on the − / + buttons (after 400 ms, every 80 ms). Keyboard: `[` / `]` −/+ 0.1 s while the Audio & subtitles panel is open. The value is remembered per member per title (it usually differs by release, not by night).

## 2. Where a subtitle track came from

Add `source` to every subtitle track the server returns: `embedded` (a stream in the file), `sidecar` (a file next to the media), `opensubtitles` (downloaded by us or via Plex's on-demand search), `plex` (Plex-provided external), plus `hash_match: bool` and `fps_adjusted: number|null` from the subtitle-sync work. The panel's right column shows "In the file", "Next to the file", "OpenSubtitles" and "Matched to your file" when `hash_match`.

## 3. Up next with a picture, and a real credits point

- The next-episode payload gains `thumb` (episode still, through the existing art proxy), `duration_ms`, `summary` (first sentence, ≤ 140 characters) and `season`/`episode`.
- **Credits marker:** request Plex metadata with `includeMarkers=1` and read `Marker type="credits"` (and `intro`) start/end. When present, the Up next card opens at the credits start; otherwise at the last 30 s (today's rule). Cache markers with the episode row.
- **Skip intro** comes free with the same markers: a "Skip intro" pill (bottom-left, above the scrubber) while inside an intro marker. Not in the Watch spec, but it's the obvious use of the data; drawn the same as the Next episode pill.

## 4. Autoplay as a per-profile setting

- New preference `playback.autoplay_next` (default **on**) and `playback.autoplay_countdown_s` (default 8; 5/8/15). Settings → Playback → "Play the next episode automatically".
- Off: the Up next card shows without the ring; Play now still works.
- Youth profiles default to off.
- A run of three autoplayed episodes with no input asks "Still watching?" before the fourth (a pause card in the same style; any key/tap continues).

## 5. Audio track switching

- **Plex path:** list the part's audio streams (language, channels, codec, title, `default`). Switching: `PUT /library/parts/{partId}?audioStreamID=…&allParts=1` for the member's Plex account (or server token if none), then restart the universal session at the current offset (the existing fresh-session-per-seek path, so the seek fix applies), keeping subtitle choice and timing.
- **Engine path:** expose all audio streams as HLS alternate renditions (`#EXT-X-MEDIA:TYPE=AUDIO`, one group, `DEFAULT` on the file's default) so `hls.js` switches without restarting video. If a stream needs transcoding (e.g. TrueHD/DTS for a browser), transcode only that rendition (AAC stereo + the existing 5.1 path) when it's selected; until it's ready, show "Preparing audio…" in the panel.
- The panel shows each track as "Language · channels" (+ "Commentary" from the title), with "Default" on the default. The choice is remembered per member per title.
- Errors: if a switch fails, keep playing the current track and say so in the panel.

## 6. Quality menu

- Settings menu → **Quality:** "Original" (direct play / remux, the default) plus the steps the existing quality ceiling already knows (e.g. 1080p · 8 Mbps, 720p · 4 Mbps, 480p · 1.5 Mbps), filtered to those below the source.
- **Plex path:** restart the universal session at the current offset with `maxVideoBitrate`/`videoResolution` set (today `playback.py` hard-codes `maxVideoBitrate=200000`; make it a parameter).
- **Engine path:** if the chosen step is below the source, switch to the engine's transcode profile for that ceiling (`profiles.py`/`quality.py`) at the current offset; "Original" goes back to remux.
- The choice lasts for this playback only, except "Auto" (below) which is a preference.
- **Auto** (default for phones on cellular, when the browser exposes it): start at Original and step down once after two stalls in 60 s; show "Lowered to 720p to keep playing" as a toast.
- Show the current quality in the menu ("Original · 4K HDR · remux").

## 7. Scrubber thumbnails (trickplay)

- **Plex:** if the part has preview thumbnails (`/library/parts/{partId}/indexes/sd` returns a BIF), fetch it once, parse it server-side (BIF = header + index of timestamps + JPEGs), cache it in the data dir, and serve frames as `GET /api/playback/{session}/thumbs/{n}.jpg` plus an index (`interval_ms`, `count`).
- **Engine / no BIF:** a low-priority scheduler task makes one sprite sheet per title with ffmpeg (a frame every 10 s, 240 px wide, 10×10 per sheet, JPEG q≈70) after a title is first played or added, skipping while anyone is watching or transcoding (same guard as other heavy jobs). Same API shape.
- The player preloads the index and the sheet near the playhead; the tooltip shows the frame within 100 ms of hover, or time only until it loads. Never a spinner.
- Disk budget: ~1–3 MB per film; an Admin → Library knowledge line shows coverage and total size, with a switch to turn the job off.

## 8. Ask the curator from the player (client)

The curator opens as a **420 px right panel over the picture**, in the same style as the Audio & subtitles panel. The film keeps playing (dimmed 15 %), the controls stay, and Esc or the close button returns. The panel knows the title and the playhead ("Who's the actor in this scene?" gets the title and the minute). On phones it's a bottom sheet that pauses playback. It reuses the chat thread component; no new conversation model. Answers that link to a title open it in a new tab on desktop, and after confirming on phones (so the film isn't lost).

## 9. The movie end card, new look

Restyle `EndCardRatingPrompt` to the Up next card's family (same panel, radius, shadow): the poster (Poster component), "You finished [Title]", the existing rating control, and two actions, **More like this** (opens the title's related rail) and **Back to the title**. Shrinks the picture to the top-left frame as the credits treatment does. With the switch off, unchanged.

## Not changing

The classic look keeps ±15 s skips until "New look" is on for everyone; then ±10 s everywhere (as `design/specs/watch.md` says).

## Acceptance

- Per part: unit tests for the new payload fields and parsers (BIF index, markers, audio stream list), e2e on the mocked app for each control, and the visual baseline with the switch on.
- Audio switch keeps position within 1 s and keeps subtitles; quality change keeps position within 1 s; both leave exactly one session open.
- Thumbnails appear within 100 ms once loaded; the trickplay job never runs while someone is watching.
- Autoplay off is respected; "Still watching?" after three in a row.
