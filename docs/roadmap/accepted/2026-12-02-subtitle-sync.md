# Fix: subtitles are noticeably out of sync

**Date:** 2026-12-02 · **Area:** `frontend/src/components/theater/LibraryPlayer.tsx` (`getSubtitleTimeSec`, `handlePictureReady`), `frontend/src/lib/theaterPlayer.ts` (`seekTimelineOriginMs`, `playheadMsFromMedia`), `frontend/src/components/theater/SubtitleOverlay.tsx`, `projectionist/library/subtitles.py` (`pick_search_candidate`, `download_preferred_subtitles`), engine/Plex session start offsets.
**Symptom:** Will reports that every subtitle he's tried recently is "a good bit off": seconds, not frames.

## Two likely causes (measure before fixing)

### A. The player's timeline origin is wrong after resume or seek

Cue lookup time = `video.currentTime + seekTimelineOriginRef` (+ the user's delay). The origin is set only in `handlePictureReady` after a held seek, from the **requested** offset (`seekCommittedMsRef`), and only when `seekTimelineOriginMs`' heuristic decides the timeline is 0-based.

Ways this goes wrong:
- A transcoder (Plex universal, or engine remux) starts the new timeline at the **keyframe before** the requested offset, not at the offset. Every cue is then early or late by the distance to that keyframe: typically 2–10 s, constant until the next seek. That matches "a good bit off".
- The **first** start with a resume offset may not go through `handlePictureReady`, so the origin stays 0 on a 0-based stream.
- The heuristic (`mediaMs + 1500 < committed`) can pick the wrong branch near the start of a title or after small seeks.
- Since 1.47.2, each Plex seek opens a fresh transcode session (`plex_session_id`), so every seek resets the timeline.

### B. The subtitle file doesn't match this release

"Find more subtitles" goes through Plex's on-demand search. `pick_search_candidate` ranks by forced / SDH / external only. It ignores whether the hit is a hash match (OpenSubtitles moviehash) or the same release and frame rate. A subtitle for a different cut or a 25 fps PAL release drifts or sits several seconds off from the first line.

## Diagnose first

Build a fixture title (in the e2e fixtures, not a real title) with a **burned-in timecode** and a VTT whose cues print the expected timecode. Then record the cue/picture difference for each:

| | From start | Resume at 40 min | Seek forward 20 min | Seek back 5 min |
|---|---|---|---|---|
| Engine (direct/remux) | | | | |
| Plex universal HLS | | | | |
| Plex direct play | | | | |

Also record `video.currentTime`, `seekTimelineOriginRef`, the requested offset, and the first segment's start PTS (`hls.js` `FRAG_LOADED` `frag.start` / the playlist's `#EXT-X-PROGRAM-DATE-TIME` or the transcode's reported offset).

On QA, check two real downloaded subtitles that looked wrong: is the error constant (A or a release offset) or growing over time (frame-rate mismatch, B)?

Post the table in the PR. Fix what the table shows; if neither A nor B, stop and report.

## Fix (expected)

1. **True media time.** Take the origin from what the stream actually started at, not from what we asked for:
   - Plex: the transcode session reports its start; or read the first fragment's start and compare to the requested offset.
   - Engine: the remux knows its `-ss`/keyframe start; return `timeline_start_ms` in the session payload (and on each restart).
   - One helper `mediaTimeMs(video, session)` used by subtitles, progress reporting, the scrubber and the resume prompt. Remove the 1.5 s heuristic.
2. **Initial resume** sets the origin the same way as a seek.
3. **Better downloads.** Prefer hash-matched / same-release hits:
   - send the file's OpenSubtitles hash (`episode_investigate/oshash.py` already computes it) when searching;
   - rank `moviehash_match` first, then the release name's similarity to the file name, then frame rate equal to the file's, then download count;
   - show the source and "Matched to your file" in the Audio & subtitles panel when it's a hash match.
4. **Frame-rate correction.** When a subtitle's declared fps differs from the file's (23.976 / 24 / 25), rescale cue times on load. Never silently; show "Adjusted for 25 fps" in the panel.
5. Keep the manual timing stepper (Watch spec) as the last resort, per title, remembered per member.

## Acceptance

- The fixture table: every cell within ±150 ms after the fix (engine and Plex), including after five seeks in a row.
- Unit: `mediaTimeMs` for 0-based and absolute timelines, with keyframe-early starts.
- Unit: search ranking puts a hash match first and rescales a 25 fps file on a 23.976 title.
- QA: the two subtitles Will found off are in sync, or replaced by a hash-matched one automatically.

---
## Processing note (agent, 2026-12-22)
- Created: none. This is a defect, not an item. The fix shipped in 1.48.0 (pull request 384), and the 0.1 s timing control and source line in 1.49.0 (pull requests 447 and 449).
- Outbox: none.
- Needs the person: nothing. Automatic subtitle sync is a later Native Play phase (ENG-016).
