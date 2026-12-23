# OpenSubtitles account sign-in (VIP allowance)

**Date:** 2026-11-30 · **Builds on:** `docs/roadmap/accepted/2026-11-30-opensubtitles-in-connections.md` (the API key in Admin → Connections, already built)
**Area:** settings, setup routes, `library/subtitle_cache.py`, Connections UI, template, docs

## Why

With only the API key, every download counts against the key's small anonymous allowance. Will has a VIP account (1,000 downloads a day). OpenSubtitles applies an account's allowance only to downloads that carry that account's sign-in token, and the token lasts about 24 hours. Projectionist must sign in with the owner's username and password, keep the token, renew it, and use the server address the sign-in returns.

## What already exists (do not redo)

The key-only work is in place:
- `opensubtitles_api_key` in `Settings`, encrypted, env-first;
- `test_opensubtitles(api_key)` and `POST /api/setup/test/opensubtitles`;
- the `OPTIONAL_SERVICES` entry and the Connected badge.

This spec **extends** each of those. Where a step below says "add", add beside the existing OpenSubtitles entry.

## Settings and secrets

1. **`projectionist/config_store.py`**
   - `Settings`: add `opensubtitles_username: str = ""` and `opensubtitles_password: str = ""`.
   - `ENV_TO_FIELD`: add `"PROJECTIONIST_OPENSUBTITLES_USERNAME": "opensubtitles_username"` and `"PROJECTIONIST_OPENSUBTITLES_PASSWORD": "opensubtitles_password"`.
   - The secret-sources `secret_fields` tuple: add `"opensubtitles_password"`.
2. **`projectionist/secrets_crypto.py`**: `SETTINGS_SECRET_FIELDS`: add `"opensubtitles_password"`. The username is not a secret and stays plain.
3. **`projectionist/web/setup.py`**
   - `SECRET_FIELDS`: add `"opensubtitles_password"`, and exclude it from `REVEALABLE_SECRET_FIELDS` (like the MCP keys). A password is replaced, never revealed.
   - `_SERVICE_FIELDS["opensubtitles"]`: add the username and password.
   - The changed-credentials entry for `"opensubtitles"`: also true when the username changes or a new password arrives (`_incoming_secret_changed(incoming, "opensubtitles_password", …)`).
   - The backfill loop: add `"opensubtitles_username"` and `"opensubtitles_password"`, so saving the form with a blank password keeps the stored one.
   - `test_opensubtitles(api_key, username="", password="")`. It builds the client via the factory below and:
     - with no username: today's key-only search → `"OpenSubtitles connected (API key only, anonymous download allowance)."`;
     - with a username: a **forced fresh** sign-in → `"Signed in as <username> — VIP, 1000 downloads a day."` or `"Signed in as <username> — <n> downloads a day."`, from `user.vip` and `user.allowed_downloads`;
     - a wrong password → `ok: False`, `"OpenSubtitles rejected the username or password."`.
     Never include the key, password or token in any message.
4. **`projectionist/web/app.py`**: add the two fields to both settings payload models that have `opensubtitles_api_key`.
5. **`projectionist/web/setup_routes.py`**: the test route passes `resolved.get("opensubtitles_username", "")` and `resolved.get("opensubtitles_password", "")`. `_resolve_test_payload` and `TestPayload` learn the two fields. A blank password falls back to the stored one.
6. **`projectionist/library/episode_investigate/capabilities.py`**: add `opensubtitles_credentials(settings) -> tuple[str, str]` (username, password), env first.

## Account sign-in (VIP quota)

How the OpenSubtitles API works, per its docs:
- `POST /login` with `{"username", "password"}` plus the `Api-Key` and `User-Agent` headers returns `token` (a JWT valid for about 24 hours), `base_url` (for VIP accounts a separate host such as `vip-api.opensubtitles.com`) and `user` (`vip`, `allowed_downloads`, …).
- Downloads sent with `Authorization: Bearer <token>` count against that user's allowance. Without it, they count against the API key's anonymous allowance.
- Sign-in is rate limited, so a client must reuse the token and not sign in per request.

**`projectionist/library/subtitle_cache.py`**

1. `OpenSubtitlesClient.__init__` gains `username: str = ""`, `password: str = ""`. Keep all existing arguments, so tests and callers that pass only a key keep working.
2. Add a module-level session cache guarded by a `threading.Lock`:
   ```python
   _OS_SESSIONS: dict[tuple[str, str], dict] = {}   # (api_key, username) -> {token, base_url, vip, allowed, expires_at}
   _OS_SESSION_TTL_S = 23 * 3600
   ```
   Memory only, never written to disk or logs. A restart signs in again on first use.
3. Add `_session(force=False)` on the client:
   - No username or password → `None` (key-only mode, today's behaviour).
   - A cached entry not yet expired, and `force` is false → return it.
   - Otherwise `POST {OPENSUBTITLES_API}/login` with the usual headers, store `token`, `base_url` (default `api.opensubtitles.com` when missing), `user.vip`, `user.allowed_downloads`, and `expires_at = now + 23h` → return it.
   - A failed sign-in raises `OpenSubtitlesAuthError(RuntimeError)` with a plain message. Never include the password.
4. `_api_base()` returns `f"https://{session['base_url']}/api/v1"` when there is a session, else `OPENSUBTITLES_API`. `search` and `download` use `_api_base()` instead of the constant.
5. `_headers()` adds `Authorization: Bearer <token>` when there is a session.
6. **Renewal:**
   - If `search` or `download` gets an HTTP 401, drop the cached session, sign in once more (`force=True`), and retry the request once.
   - A second 401 raises `OpenSubtitlesAuthError`.
   - 406/429 stay quota errors as today.
7. **Fallback:** if sign-in fails (wrong password, account issue), log one warning per hour at most ("OpenSubtitles sign-in failed; using the API key's anonymous allowance") and carry on in key-only mode, so subtitles keep flowing. The Connections test shows the real error.
8. Every place that builds `OpenSubtitlesClient(api_key)` (around line 747; also check `episode_investigate/oshash.py`) instead calls a small factory:
   ```python
   def opensubtitles_client(settings, **kwargs) -> OpenSubtitlesClient:
       user, password = opensubtitles_credentials(settings)
       return OpenSubtitlesClient(opensubtitles_api_key(settings), username=user, password=password, **kwargs)
   ```
9. Update the module docstring line "only when `PROJECTIONIST_OPENSUBTITLES_API_KEY` is set" to mention the Connections setting and the optional sign-in.

The quota pause in `scheduler/tasks/subtitle_enrichment.py` already reads `remaining` and `reset_time_utc` from each download, so the higher VIP allowance flows through with no change there.

## Frontend

- **`frontend/src/pages/ConfigPage.tsx`**:
  - add `"opensubtitles_password"` to the secret field list;
  - labels: `opensubtitles_username: "Account username"`, `opensubtitles_password: "Account password"`;
  - help: `opensubtitles_username: "Optional. Sign in so downloads use your account's daily allowance (VIP: 1,000 a day). Projectionist signs in for you and renews the session every day."` and `opensubtitles_password: "Stored encrypted. Leave blank to keep the saved password."`;
  - the `OPTIONAL_SERVICES` entry for `opensubtitles`: fields become `["opensubtitles_api_key", "opensubtitles_username", "opensubtitles_password"]`. The password renders as a password input, the username as plain text (follow how other secret fields render).
- The e2e Connections mock gets `opensubtitles_password_set` and `opensubtitles_username`.

## Template and docs

- **`templates/projectionist.xml` and `unraid/projectionist.xml`** (identical): add after the OpenSubtitles key entry:
  ```xml
  <Config Name="PROJECTIONIST_OPENSUBTITLES_USERNAME" Target="PROJECTIONIST_OPENSUBTITLES_USERNAME" Default="" Mode="" Description="Optional: OpenSubtitles.com account username (uses your account's download allowance)." Type="Variable" Display="advanced" Required="false" Mask="false"/>
  <Config Name="PROJECTIONIST_OPENSUBTITLES_PASSWORD" Target="PROJECTIONIST_OPENSUBTITLES_PASSWORD" Default="" Mode="" Description="Optional: OpenSubtitles.com account password." Type="Variable" Display="advanced" Required="false" Mask="true"/>
  ```
  Add both to `docker-compose.unraid.yml` next to the OpenSubtitles key lines.
- **`CHANGELOG.md` `[Unreleased]`**: "OpenSubtitles account sign-in: downloads use your account's daily allowance (VIP: 1,000 a day)."
- **`docs/CONFIGURATION.md`**: the two new environment names.
- **`docs/PRIVACY.md`**: "When an OpenSubtitles account is set, Projectionist sends its username and password to opensubtitles.com to sign in, about once a day. The password is stored encrypted and never shown again."

## Tests

- Settings: the password is encrypted at rest, masked in `_mask_settings`, **not** revealable; a blank password on save keeps the stored one.
- `tests/test_opensubtitles_session.py`, with fake `request_json`:
  - Key only: no `/login`; no `Authorization` header; `api.opensubtitles.com` base.
  - With an account: one `/login`, then search and download carry `Authorization: Bearer <token>` and use the returned `base_url` (e.g. `vip-api.opensubtitles.com`).
  - Two clients in a row reuse the cached session (one `/login`).
  - After 23 hours (fake clock), the next call signs in again.
  - 401 on download → one fresh `/login` → retry succeeds; a second 401 raises `OpenSubtitlesAuthError`.
  - A failed `/login` falls back to key-only for that call and logs without the password.
  - `test_opensubtitles` returns the VIP and allowance message from the sign-in reply.
- Existing suites: `pytest -q`, `cd frontend && npm test && npm run build`, mocked e2e.

## Manual check (QA :8792)

1. Admin → Connections → OpenSubtitles: key only → Test → "API key only …".
2. Add username and password → Test → "Signed in as … — VIP, 1000 downloads a day." → Save.
3. Reload: password masked with no Reveal; the username visible.
4. Settings file on disk: password encrypted.
5. Run subtitle enrichment once: downloads succeed, and the reported remaining allowance is in the hundreds.
