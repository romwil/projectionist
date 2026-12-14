# Fix: the engine ignores the media roots the rest of the app already uses

**Date:** 2026-11-29 · **Area:** `projectionist/engine/source.py`, `projectionist/engine/routes.py`, `projectionist/engine/remux.py`
**Ship after:** `2026-11-29-plex-seek-and-pause-fix.md` (separate PR and release, so a playback-path change and a transport change don't land together).

## What is wrong

Projectionist can already see the household's media. Investigate, Full remove and the subtitle cache all find files through `library/episode_investigate/path_map.py`. That module uses `tv_root` / `movies_root` (env `PROJECTIONIST_TV_MEDIA` / `PROJECTIONIST_MOVIE_MEDIA`), the Sonarr/Radarr roots, the container `/tv` and `/movies`, and host hint roots.

The engine uses none of that. `PlexMediaSource.lookup` in `engine/source.py` tries only:
1. `engine.path_mappings` (empty on most installs), then
2. Plex's raw `Part.file` path as-is.

When both miss, it returns `readable=False, reason="No path mapping for this file"`. The plan becomes Plex fallback. On prod, every title takes that path, which is why direct play and remux never happen even though the files are mounted.

## Change 1 — engine falls back to the app's media resolver

**`projectionist/engine/source.py`**

1. Add an optional parameter to `PlexMediaSource.__init__`:
   ```python
   resolve_local: Optional[Callable[[str], Optional[str]]] = None,
   ```
   and store it: `self.resolve_local = resolve_local`.
2. In the lookup, both branches that return `reason="No path mapping for this file"` first try:
   ```python
   if self.resolve_local is not None:
       try:
           found = self.resolve_local(source_path)
       except Exception:  # noqa: BLE001
           found = None
       if found and self._exists(found):
           local = found
   ```
   Return the "No path mapping" asset only if `local` is still `None`. Order stays: explicit mapping → raw path → resolver.

**`projectionist/engine/routes.py`**, in `plex_media_source(settings, db)`, pass:
```python
resolve_local=lambda path: resolve_engine_media_path(path, settings),
```

**New function `resolve_engine_media_path(path, settings)`** in `projectionist/library/episode_investigate/path_map.py`. It returns the first candidate that `Path(c).is_file()`, or `None`:
1. `resolve_visible_media_path(path, settings)` (today's TV-oriented resolver: Sonarr / `tv_root` prefixes).
2. **Plex section locations → local roots.** For each location `L` in `plex_library_locations(settings, section_type="movie") + plex_library_locations(settings, section_type="show")` where `path` starts with `L + "/"`, take `rel = path[len(L)+1:]`. For each root `R` in `configured_local_roots(settings) + existing_host_hint_roots()`, try `R/rel`. Also try `R/<last folder name of L>/rel`, because a Plex location `/data/movies` often lands as `/movies` or `/media/movies` in the container.

   `plex_library_locations` calls Plex, so cache its result for 10 minutes in a module-level dict keyed by `(plex_url, section_type)`.

The engine already caches the resolved location per title (`write_location`), so this runs once per title, not per play.

**Tests (`tests/test_engine_source.py` or a new file):**
- No mappings, raw path missing, resolver returns an existing file → asset is readable, `local_path` is the resolved file.
- Explicit mapping still wins when its file exists.
- Resolver returns `None` → still `"No path mapping for this file"` (unchanged message).
- `resolve_engine_media_path`, with Plex location `/data/movies`, `movies_root=/movies`, and a fake `is_file`, finds `/movies/Example Film (2020)/Example Film.mkv` for `/data/movies/Example Film (2020)/Example Film.mkv`.

## Change 2 — stop the remux from freezing (must ship with Change 1)

Once the engine plays real files, this bug becomes live. `start_remux` in `projectionist/engine/remux.py` opens ffmpeg with `stderr=subprocess.PIPE` and nothing ever reads it. ffmpeg writes a stats line about twice a second. After a few minutes the pipe (64 KB) fills, ffmpeg blocks, and playback buffers forever at that point.

- In `remux_command`, add `"-nostats"` and `"-loglevel", "error"` right after `ffmpeg` (before `"-y"`).
- In `start_remux`, change `stderr=subprocess.PIPE` to write to a file in the session folder:
  ```python
  log = open(av / "ffmpeg.log", "ab")
  return subprocess.Popen(remux_command(binary, source), cwd=av, stdout=subprocess.DEVNULL, stderr=log)
  ```
  (Close `log` after `Popen` returns; the child keeps its own handle.)
- Check `copied_hls.py`: it also uses `stderr=PIPE` but reads it after the process exits. Add `-nostats` there too so a long copy can't fill it first.

**Test:** `remux_command` contains `-nostats`; `start_remux` with a fake runner does not pass `subprocess.PIPE` for stderr.

## Step 0 — confirm on prod before coding (read-only)

Run as the app user, and print paths only:
```
docker exec -u 1000 projectionist sh -c 'ls -d /movies /tv /media /data 2>/dev/null; echo TV=$PROJECTIONIST_TV_MEDIA MOVIES=$PROJECTIONIST_MOVIE_MEDIA'
```
Then, as the owner in the browser, open `/api/engine/titles/<rating-key>` (or the owner engine "describe title" view). Note `source_path` (Plex's path) and `reason`. The new resolver must turn that `source_path` into one of the folders listed above. If it can't, report both paths before changing code.

## Manual check (QA :8792)

1. a movie (`<rating-key>`) and an episode (`<rating-key>`): the session plan is `direct` or `remux`, not Plex fallback. Network shows `/api/playback/sessions/…` segments, not `/api/library/playback/…`.
2. Play one feature film for 10 minutes: no stall. `ffmpeg.log` in the session folder stays small.
3. A title that needs a real transcode (HEVC 10-bit or DTS-only) still falls back to Plex cleanly.

---
## Processing note (agent, 2026-11-30)
- Included in PR tree as already-accepted drop (was untracked on main).
- Needs the person: nothing
