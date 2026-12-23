# Fix: Start over runs two remuxes at once (stutter)

**Date:** 2026-11-30 · **Area:** `frontend/src/components/theater/LibraryPlayer.tsx`, `scripts/generate-release-notes.sh`
**Symptom:** after **Start over** on a title with saved progress, the picture plays, hitches and catches up for a while.

## Cause

Opening a title with saved progress (≥ 2 min) immediately opens a playback session while the resume prompt is showing. Choosing **Start over** calls `begin({ startOver: true })`, which:

1. stops the open session with `stopLibraryPlayback(...)`. That is the **Plex** route. For an **engine** session it fails silently (wrong endpoint), so that session's ffmpeg remux keeps running;
2. opens a second session at 0.

Result: two ffmpeg remuxes of the same file read the array at once, plus a leaked session. The closing path (`stopSession`) already chooses the right route; only `begin` is wrong.

The engine never starts ffmpeg mid-file (no `-ss` in `projectionist/engine/`); every engine plan remuxes from the start. So Start over on the engine needs no new session at all: jump the open stream to 0.

## Change 1 — engine Start over reuses the open session

In `LibraryPlayer.tsx`, at the top of `begin` (after the `if (!key || startingRef.current) return;` line), add:

```ts
const open = sessionRef.current;
if (startOver && open?.engine && open.session_id && open.stream_url) {
  const restarted = { ...open, view_offset_ms: 0, can_resume: false };
  sessionRef.current = restarted;
  setSession(restarted);
  setResumeOpen(false);
  setEnded(false);
  setError("");
  setNowMs(0);
  rememberPlayedProgress(open, 0, Number(open.duration_ms) || 0);
  void progressEnginePlayback(open.session_id, {
    time_ms: 0,
    duration_ms: Number(open.duration_ms) || 0,
  }).catch(() => {});
  const video = videoRef.current;
  if (video) {
    try {
      video.currentTime = 0;
    } catch {
      // The silent-seek effect sees view_offset_ms 0 and leaves the stream at the start.
    }
  }
  if (shouldPlayMoviePreroll(open)) {
    try {
      setPreroll(normalizePrerollPayload(await fetchNextPreroll("movie")));
    } catch {
      setPreroll(null);
    }
  } else {
    setPreroll(null);
  }
  setStatus("ready");
  return;
}
```

Notes for the builder:
- `progressEnginePlayback` is already imported (used in `stopSession`). Add any missing imports from the same modules the rest of `begin` uses.
- `view_offset_ms: 0` is what stops the "silent engine seek" effect (the `useEffect` that sets `video.currentTime = target / 1000` when `target >= 1500`) from jumping back to the saved spot. Do not change that effect.
- The bumper behaviour matches today's Start over (`startOver` → movie preroll).

## Change 2 — the remaining stop in `begin` uses the right route

Still in `begin`, the existing block:
```ts
if (sessionRef.current?.session_id && startOver) {
  try {
    await stopLibraryPlayback(sessionRef.current.session_id, { time_ms: 0 });
```
becomes:
```ts
if (sessionRef.current?.session_id && startOver) {
  const previous = sessionRef.current;
  try {
    if (previous.engine) {
      await stopEnginePlayback(previous.session_id);
    } else {
      await stopLibraryPlayback(previous.session_id, { time_ms: 0 });
    }
```
Keep the rest of that block (`rememberPlayedProgress`, `sessionRef.current = null`) as is, using `previous` where it read `sessionRef.current`. After Change 1 this branch only runs for Plex sessions or an engine session with no stream yet, but it must never leak an engine session again.

## Change 3 — release notes stop dirtying the tree

`scripts/generate-release-notes.sh` writes `generated_at` with the current time (around line 138), so every build changes `frontend/public/release-notes.json` even when no release changed.

Make the generator keep the existing `generated_at` when the `releases` array it is about to write is identical to the one already in the file:
- Read the existing JSON if present.
- If `existing.get("releases") == new_releases`, reuse `existing["generated_at"]`; otherwise stamp now.

No other output changes.

## Tests

- `frontend/src/lib/` or a component test, using the existing LibraryPlayer test patterns (look for `LibraryPlayer` / `theaterPlayer` tests):
  - Engine session with `view_offset_ms: 432000`, resume gate open → Start over → **no** call to `openEnginePlayback`, **no** stop call, one `progressEnginePlayback` with `time_ms: 0`, session `view_offset_ms` is 0, resume gate closed.
  - Plex session → Start over → `stopLibraryPlayback` then `startLibraryPlayback` with `startOver: true` (unchanged behaviour).
  - Engine session without `stream_url` → Start over → `stopEnginePlayback` (not `stopLibraryPlayback`), then a new engine open.
- Release notes: running the generator twice in a row leaves `frontend/public/release-notes.json` byte-identical. A shell or Python test under `tests/` is fine.
- Existing suites: `pytest -q`, `cd frontend && npm test && npm run build`, and the e2e suite if CI runs it.

## Manual check (QA :8792)

1. Engine-path title with saved progress over 2 minutes (e.g. a movie `<rating-key>`). Open → resume prompt → **Start over**. Network shows **no** new `POST /api/playback/sessions` and no stop call. Video starts at 0:00 (after the bumper for movies) and plays 3 minutes with no hitching.
2. Host: during step 1, only **one** ffmpeg process runs for that title. Read-only check: `docker exec -u 1000 projectionist-qa sh -c 'pgrep -a ffmpeg'` (use the QA container's name).
3. Same title, **Resume** → plays from the saved spot (unchanged).
4. Plex-path title (one that needs a transcode) → Start over still works.
5. Build twice; `git status` stays clean.

---
## Processing note (agent, 2026-11-30)
- Belongs in issues / break-glass patch (not a roadmap item): Start over leaked a second engine remux.
- Implemented on `fix/start-over-one-session` for ship as 1.47.4.
- Needs the person: nothing
