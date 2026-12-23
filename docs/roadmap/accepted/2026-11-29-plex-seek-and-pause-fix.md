# Fix: Plex-path seek floor and pause → buffering forever

**Date:** 2026-11-29 · **Area:** Library playback over Plex universal HLS (`projectionist/library/playback.py`, `LibraryPlayer.tsx`)
**Status:** both causes confirmed on prod (see "Evidence"). Ship as one patch release.

## The two bugs

1. **Seek floor.** After a play starts at the saved offset (e.g. 7:12), scrubbing to before that point snaps back to it.
2. **Pause, then buffering forever.** After a pause of a minute or two, Play runs the buffered seconds and then buffers forever.

## Causes

1. `seek_playback` stops the Plex transcode and restarts it with the **same** Plex `session=` id (and `copyts=1`). Plex keeps serving the first transcode under that id, so the player gets segments from the original offset (`00360.ts` ≈ 7:12) and lands there again.
2. While paused, nothing tells Plex the transcode is still wanted (one paused timeline, then silence; no transcoder ping). Plex reaps the idle transcode. On Play, segment requests fail and the player's only recovery is `hls.startLoad()` against a dead session.

## Evidence

- A scrub-back playlist was fetched starting at `00360.ts` (the original start offset).
- A 3-minute pause on a Plex-path title shows the transcode session ended in the Plex log.

---

## Change 1 — fresh Plex transcode id per seek

Projectionist's own `session_id` (public URL, proxy root, client state) **does not change**. Only the id we send to Plex changes.

**`projectionist/library/playback.py`**

1. In `class PlaybackSession`, add a field next to `session_id`:
   ```python
   plex_session_id: str = ""
   ```
2. Add a helper below the class:
   ```python
   def plex_transcode_id(session: "PlaybackSession") -> str:
       return session.plex_session_id or session.session_id
   ```
3. In `start_playback` where `PlaybackSession(...)` is built, pass `plex_session_id=session_id`.
4. Replace `session.session_id` with `plex_transcode_id(session)` **only in the Plex-facing URLs**:
   - `stop_plex_session`: the `universal/stop?session=` URL.
   - `start_plex_hls`: `universal_start_url(..., session_id=...)`.
   - `_master_peak_bps`: the `.../transcode/universal/session/{id}/base/index.m3u8` URL.
   - `proxy_session_asset`: the `universal_start_url(..., session_id=...)` call for `index.m3u8` / `master.m3u8`.

   **Do not change:** `playback_proxy_base(session.session_id)`, the `stream_url` in `session_public_payload`, `rewrite_plex_hls_playlist(session_id=session.session_id, ...)`, `forget_session`, `_put_session`, `get_session`. Those are the public id. Segment paths already carry Plex's id inside the proxied path, so they follow the new id with no extra work.
5. In `seek_playback`, right after `stop_plex_session(session, fetch=fetch)`:
   ```python
   session.plex_session_id = str(uuid.uuid4())
   ```
   In the `except` restore branch, before the restore `start_plex_hls(...)`, assign another fresh id the same way (the failed one may be half-started).

**Tests (`tests/test_library_playback*.py` or a new `tests/test_plex_seek_session.py`):**
- After `seek_playback`, the `universal/start` URL's `session=` differs from the one before the seek, and the `universal/stop` URL used the old one.
- `session_public_payload(...)["stream_url"]` is identical before and after the seek.
- A playlist rewritten after the seek still uses `/api/library/playback/<public id>/...` as its root.
- The restore path (start raises once) starts again with a third, fresh id.

## Change 2 — keep the transcode alive while paused

**`projectionist/library/playback.py`**, next to `stop_plex_session`:
```python
def ping_plex_session(session: PlaybackSession, *, fetch: Optional[FetchFn] = None) -> None:
    fetch = fetch or fetch_plex_bytes
    base = session.plex_base.rstrip("/")
    url = f"{base}/video/:/transcode/universal/ping?session={quote(plex_transcode_id(session))}"
    try:
        fetch(url, headers=plex_identity_headers(session.token), timeout=10)
    except PlaybackError:
        logger.debug("Plex universal/ping failed for %s", session.session_id, exc_info=True)
```

**`projectionist/web/playback_routes.py`**, copy the shape of the `/stop` route:
```python
@router.post("/api/library/playback/{session_id}/ping")
def library_playback_ping(session_id: str, user=Depends(get_current_user_dep)) -> Dict[str, Any]:
    try:
        session = get_session(validate_session_id(session_id), user_id=_user_id(user))
    except PlaybackError as error:
        _raise_playback(error, "Could not keep playback alive")
        raise
    ping_plex_session(session)
    return {"ok": True}
```
Import `ping_plex_session` with the other playback imports. A 404 here (session gone) is expected and fine.

**`frontend/src/api/client.ts`**, next to `seekLibraryPlayback`:
```ts
export async function pingLibraryPlayback(sessionId: string) {
  return api(`/library/playback/${encodeURIComponent(sessionId)}/ping`, { method: "POST" });
}
```

**`frontend/src/components/theater/LibraryPlayer.tsx`**, add an effect near the other session effects:
```ts
useEffect(() => {
  if (status !== "paused" || !session?.session_id || session?.engine) return undefined;
  const id = window.setInterval(() => {
    const current = sessionRef.current;
    if (!current?.session_id || current.engine) return;
    void pingLibraryPlayback(current.session_id).catch(() => {});
  }, 25_000);
  return () => window.clearInterval(id);
}, [status, session?.session_id, session?.engine]);
```
Every 25 s is well inside Plex's idle window.

## Change 3 — if the transcode died anyway, restart where we are

Covers a laptop asleep, a long pause, or Plex restarting.

In `LibraryPlayer.tsx`, the player currently passes `onHlsError={handleEngineHlsError}`. Wrap it so the Plex path gets one restart per failure:
```ts
const plexRecoverRef = useRef(0);
const handleHlsError = useCallback((data: any) => {
  if (handleEngineHlsError(data)) return true;
  const current = sessionRef.current;
  if (!data?.fatal || !current?.session_id || current.engine) return false;
  if (data.type !== "networkError") return false;
  const now = Date.now();
  if (now - plexRecoverRef.current < 15_000) return false;
  plexRecoverRef.current = now;
  applySeekRestart(Math.max(0, Math.round(displayedPlayheadMs())));
  return true;
}, [handleEngineHlsError]);
```
Then pass `onHlsError={handleHlsError}`. `applySeekRestart` already holds the picture, calls the seek route (which now gets a fresh Plex id from Change 1) and reloads the playlist. The 15-second guard stops a loop if Plex is really down; then the existing error path shows.

## Out of scope for this patch

- Starting at the saved offset when the client already asked for the beginning. With Change 1 the follow-up seek to 0 now works, so this is cosmetic. Leave it.
- The engine remux `stderr=PIPE` that nothing reads (`projectionist/engine/remux.py`). Real, but this host doesn't use the engine. Separate one-line PR (`stderr=subprocess.DEVNULL` or a log file).

## Manual check before release (QA on :8792)

1. A title with a saved offset around 7 minutes: Resume, scrub to 1:00 → plays from 1:00, pause and play stays there.
2. Same title: pause for 3 minutes → Play continues with no endless buffering. The Plex dashboard shows the transcode kept alive.
3. Seek forward and back several times quickly → no snap-back; the Plex dashboard shows only one live transcode for us.
4. Engine-path titles (if any) are unchanged.

---
## Processing note (agent, 2026-11-30)
- Included in PR tree as already-accepted drop (was untracked on main).
- Needs the person: nothing
