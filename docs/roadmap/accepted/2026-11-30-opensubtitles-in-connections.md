# OpenSubtitles key in Admin → Connections

**Date:** 2026-11-30 · **Area:** settings, setup routes, Connections UI, Unraid template, docs
**Ship after:** `2026-11-30-start-over-one-session.md`.

## Why

Subtitle enrichment, Backfill subtitles, Play, Live and the Episode Investigate hash lane all use an OpenSubtitles key. Owners have no way to enter or change it: it is read only from the environment (`PROJECTIONIST_OPENSUBTITLES_API_KEY` or `OPENSUBTITLES_API_KEY`).

The code and docs pretend otherwise:
- `opensubtitles_api_key()` in `library/episode_investigate/capabilities.py` falls back to `settings.opensubtitles_api_key`, but **that field does not exist**.
- `docs/PRIVACY.md` says "(or the UI key)".
- The Unraid template's changelog says it forwards the variable, but has no field for it.

## Goal

OpenSubtitles appears under **Admin → Connections → optional services**, next to Fanart.tv:
- one masked API-key field;
- a **Test** button;
- the usual Connected badge.

The key is stored **encrypted** in settings like every other key. **The environment still wins** when set, as it does for the other keys. Copy **Fanart.tv** exactly: it is the closest existing service (one optional key, no URL).

## Backend

Each item below copies what `fanart_api_key` / `"fanart"` already has in the same place.

1. **`projectionist/config_store.py`**
   - `Settings`: add `opensubtitles_api_key: str = ""` next to `fanart_api_key`.
   - `ENV_TO_FIELD`: add `"PROJECTIONIST_OPENSUBTITLES_API_KEY": "opensubtitles_api_key"` and `"OPENSUBTITLES_API_KEY": "opensubtitles_api_key"`. If both are set, the branded one must win. Check how `ENV_TO_FIELD` resolves two names for one field (as with `PROJECTIONIST_MOVIE_MEDIA` / `MOVIES_ROOT`) and order the entries to match.
   - The `secret_fields` tuple inside the secret-sources function (around line 1168): add `"opensubtitles_api_key"`.
2. **`projectionist/secrets_crypto.py`**: `SETTINGS_SECRET_FIELDS`: add `"opensubtitles_api_key"`. This is what encrypts it at rest.
3. **`projectionist/web/setup.py`**
   - `SECRET_FIELDS`: add `"opensubtitles_api_key"`. This makes it masked in `_mask_settings` (`opensubtitles_api_key_set`, `_source`) and revealable by the owner.
   - `_SERVICE_FIELDS`: add `"opensubtitles": ("opensubtitles_api_key",)`.
   - `service_credential_stored`: add the `opensubtitles` case, the same as `fanart`.
   - The changed-credentials map (around line 584): add the `"opensubtitles"` entry, the same as `"fanart"`.
   - The backfill loop `for key_field in ("tmdb_api_key", "fanart_api_key", "tvdb_api_key")`: add `"opensubtitles_api_key"`.
   - New `test_opensubtitles(api_key)` next to `test_fanart`:
     ```python
     def test_opensubtitles(api_key: str) -> CheckResult:
         if not api_key:
             return {"ok": False, "message": "OpenSubtitles API key is required."}
         try:
             from projectionist.library.subtitle_cache import OpenSubtitlesClient
             OpenSubtitlesClient(api_key.strip(), timeout=10).search({"imdb_id": 133093, "languages": "en"})
             return {"ok": True, "message": "OpenSubtitles connected."}
         except Exception as error:  # noqa: BLE001
             return {"ok": False, "message": str(error)}
     ```
     A search does not use the download quota. Check `OpenSubtitlesClient.__init__` accepts `timeout`; if not, drop that argument.
4. **`projectionist/web/app.py`**
   - Import `test_opensubtitles` next to `test_fanart`.
   - Add `opensubtitles_api_key: str = ""` to both settings payload models that have `fanart_api_key` (around lines 963 and 1030).
5. **`projectionist/web/setup_routes.py`**: add `test_opensubtitles = app_mod.test_opensubtitles`, and a route copied from `/api/setup/test/fanart`:
   ```python
   @router.post("/api/setup/test/opensubtitles")
   def api_test_opensubtitles(payload: TestPayload, user=Depends(require_role("owner"))) -> Dict[str, Any]:
       del user
       resolved = _resolve_test_payload(payload)
       result = test_opensubtitles(resolved["opensubtitles_api_key"])
       _finish_test("opensubtitles", payload, result, api_token=resolved["opensubtitles_api_key"])
       return result
   ```
   Make sure `_resolve_test_payload` and `TestPayload` know the new field (follow `fanart_api_key`).
6. **`projectionist/library/episode_investigate/capabilities.py`**: no logic change. Its settings fallback starts working once the field exists. Update the docstring to say "environment wins over the saved key".

## Frontend

1. **`frontend/src/pages/ConfigPage.tsx`**, next to every `fanart_api_key` / `"fanart"` entry:
   - the secret field list (around line 98): add `"opensubtitles_api_key"`;
   - labels (around line 115): `opensubtitles_api_key: "API key"`;
   - help text (around line 143): `opensubtitles_api_key: "Optional. Downloads subtitles your Plex files don't have, and helps Investigate match episodes. Uses opensubtitles.com (consumer API key)."`;
   - the Connected check (around line 330): `case "opensubtitles": return Boolean(settings.opensubtitles_api_key_set);`;
   - `OPTIONAL_SERVICES`: add `{ id: "opensubtitles", label: "OpenSubtitles", fields: ["opensubtitles_api_key"] }` after Fanart.tv. `ConnectionsSection.tsx` imports this list, so it appears there and in the setup wizard.
2. **`frontend/src/api/client.ts`**: `AUTO_CERTIFY_SERVICES`: add `"opensubtitles"`.
3. **`frontend/src/pages/admin/ConnectionsSection.tsx`**: the intro sentence (around line 274) ends "Fanart.tv and Tautulli are optional extras." Change it to "Fanart.tv, OpenSubtitles and Tautulli are optional extras."
4. **`frontend/src/lib/scheduledTasks.ts`**: the note "OpenSubtitles isn't set up, so only subtitles Plex already has are saved." becomes "OpenSubtitles isn't set up (Admin → Connections), so only subtitles Plex already has are saved."

When the key comes from the environment, the field shows the existing "set by environment" treatment from `*_source`, as the other keys do. Check that Fanart shows it, and match.

## Template and docs

- **`templates/projectionist.xml` and `unraid/projectionist.xml`** (kept identical): add after `TMDB_API_KEY`:
  ```xml
  <Config Name="PROJECTIONIST_OPENSUBTITLES_API_KEY" Target="PROJECTIONIST_OPENSUBTITLES_API_KEY" Default="" Mode="" Description="Optional: OpenSubtitles.com API key (subtitle downloads, Investigate hash). You can also set it in Admin → Connections." Type="Variable" Display="advanced" Required="false" Mask="true"/>
  ```
  Add a changelog line to the template: "OpenSubtitles key can be set in Admin → Connections."
- **`docs/PRIVACY.md`** (around line 345): the "When" cell becomes "An OpenSubtitles key is set (Admin → Connections or `PROJECTIONIST_OPENSUBTITLES_API_KEY`)". Also add OpenSubtitles to the outbound-services list near line 160 if it isn't already there.
- **`docs/CONFIGURATION.md`**: add the two environment names with one line: env wins over the saved key.
- **`docs/HELP.md`**: in the subtitles or Investigate section, one sentence: "Add an OpenSubtitles key in Admin → Connections."

## Tests

- `tests/test_setup*.py` or a new `tests/test_opensubtitles_connection.py`:
  - Saving `opensubtitles_api_key` stores it encrypted (the raw file has no plaintext key) and `_mask_settings` returns `opensubtitles_api_key_set: true` with an empty value.
  - With `PROJECTIONIST_OPENSUBTITLES_API_KEY` set, `opensubtitles_api_key(settings)` returns the env value even when a different key is saved.
  - With no env and a saved key, `opensubtitles_api_key(settings)` returns the saved key. **This is the bug today.**
  - `POST /api/setup/test/opensubtitles` as owner with a fake client returns `ok: true`; a member gets 403.
  - `service_credential_stored(settings, "opensubtitles")` follows the key.
- Frontend: if there is a test for `OPTIONAL_SERVICES` or the Connected logic, add the case. Otherwise the e2e Connections mock gets an `opensubtitles_api_key_set` field so the page renders.
- Existing suites: `pytest -q`, `cd frontend && npm test && npm run build`.

## Manual check (QA :8792)

1. Admin → Connections shows OpenSubtitles under optional services, not connected.
2. Paste a key → Test → "OpenSubtitles connected." → Save → the badge shows Connected.
3. Reload → the field is masked; Reveal (owner) shows the key.
4. Admin → Tasks → subtitle enrichment no longer says "isn't set up".
5. Settings file on disk: the key is encrypted, not plaintext.
