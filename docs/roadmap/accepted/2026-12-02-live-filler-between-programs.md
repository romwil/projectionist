# Fix: Live shows "Between programs" instead of filler

**Date:** 2026-12-02 · **Area:** `projectionist/live_channels/native_schedule.py`, `projectionist/live_channels/filler.py`, `projectionist/engine/`, `frontend/src/components/live/LivePlayer.tsx`
**Symptom:** during a flex pad between two programmes, Watch shows the static slate "Between programs — up next: …" instead of playing short filler (commercials, bumpers). Seen on several stations, several times a day.

## What should happen

1. A pad starts: Watch plays random short clips from the owner's filler pool, back to back, with the "Up next" lower-third.
2. The next programme's start time arrives: the clip is **cut off mid-play** and Watch tunes to the programme at its true elapsed offset (normally 0 s). The schedule never waits for a clip to finish.
3. The slate appears only when the station really has no playable filler, and then Settings/Admin says why.

## Likely cause (confirm before fixing)

Since the lineup moved into `live_lineup.json`, `play_source_for_channel` finds filler only as **Plex rating keys**:

- `filler_rating_keys(channel)`: explicit `filler_rating_keys`, or flex rows carrying a Plex key;
- `_filler_keys_from_tunarr`: reads `program.plex_rating_key` from Tunarr's filler show.

The owner's filler, though, is **folders of local files** (`filler_binds`), mounted into Tunarr and indexed as the local media source "Projectionist Fillers". Those programmes have no Plex rating key, so both lookups come back empty, the loop never runs, and the response is `reason: "no_filler"` → slate. Tunarr used to play them; Projectionist no longer calls Tunarr for playback.

### Diagnose first (read-only)

- On QA, and on prod with `docker exec -u 1000` read-only queries only:
  - Call `play_source_for_channel` for a station during a pad, or hit the Watch tune route, and record `reason`.
  - Count `program` rows in Tunarr's `db.db` joined to the station's filler show, split into rows **with** and **without** `plex_rating_key`.
  - Check whether the filler host folders are visible **inside the Projectionist container** (not only Tunarr's).
- Write the findings at the top of the PR. If the cause is different, stop and report before changing code.

## Fix (if confirmed)

1. **Filler pool owned by Projectionist.** Build the pool from the configured filler folders directly: walk them, keep video files from 1 s to 15 min (`_MIN/_MAX_FILLER_DURATION_MS`), probe the durations once, and cache them in the data dir. Reuse `filler_container_paths` and the path mappings / known media roots. If the folders aren't mounted into the Projectionist container, add the bind the same way `filler_binds` already does for Tunarr, and add a doctor/preflight check that names the missing path.
2. **Play local filler through the engine.** Add an engine session kind that remuxes a pool file by an opaque pool id (never a raw path from the client; resolve server-side and refuse anything outside the filler roots). Plex rating keys stay supported as a second source.
3. **Rotation.** Shuffle seeded by pad start, honour the 30-minute repeat cooldown (`DEFAULT_FILLER_COOLDOWN_SECONDS`), and keep it per station.
4. **Hard cut at the programme start.** The tune response for a pad carries `ends_at` (already present). The client:
   - when a clip ends before `ends_at`, asks for the next clip (`/tune` again or a `next_filler` call) and keeps going;
   - at `ends_at`, stops the filler session (correct route: engine vs Plex) and tunes the programme, even mid-clip. Use a timer on wall-clock time, not the video's `ended` event.
   - Stop each filler session when it's replaced, so remuxes don't pile up.
5. **Slate only as a fallback.** Keep the "Between programs" slate when the pool is truly empty, and surface "Filler pool empty or not mounted" in Admin → Live status.

## Acceptance

- Unit: a pad with only local filler returns a playable filler session (not `no_filler`); an empty pool returns the slate; a path outside the filler roots is refused.
- Unit: the rotation is stable for a pad seed and honours the cooldown.
- e2e (fixture station with a 2-minute pad and 20-second fixture clips): Watch plays filler, rolls to a second clip, and at `ends_at` cuts to the programme at offset ≈ 0, with at most one open session afterwards.
- QA: two stations, three pads each, no slate; the programme starts within 2 s of its guide time.
