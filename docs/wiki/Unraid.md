# Unraid

Projectionist is packaged for Unraid Community Applications as a single container with one config volume. The CA template uses **`romwil/projectionist:latest`**. Pin a minor line (e.g. `:1.12`) or an exact release (e.g. `:1.12.0`) if you prefer a fixed tag.

CA stays a free self-host household app. New releases are **AGPL-3.0-only** (source on GitHub). Already-shipped Hub tags through **1.36.2** remain MIT.

Keep port **8788** on a trusted LAN. Do not expose it to the internet without an authenticated reverse proxy in front.

CA packaging in this repo:

| File | Role |
|------|------|
| `ca_profile.xml` (repo root) | Repository profile for CA submission (Profile, icon, support links) |
| `templates/projectionist.xml` | Canonical Docker template (CA TemplateURL) |
| `unraid/projectionist.xml` | Same template, kept in sync for Unraid asset layout |

## Community Applications icon

| Spec | Value |
|------|--------|
| Format | PNG (transparency optional; solid cinema-dark background is fine) |
| Size | **256×256** minimum (also ship **512×512** for sharper CA/Docker UI) |
| Style | Clear at thumbnail size; distinctive mark, not tiny text |
| Repo assets | `unraid/projectionist-icon.png` (256), `unraid/projectionist-icon-512.png` (512) |
| Old installs | `unraid/curatorx-icon.png` is the same picture. Templates from before 1.27 load that address, so keep it |
| Template `<Icon>` | Raw GitHub URL to the 256 PNG |

Resize from a larger master if needed: `sips -z 256 256 source.png --out unraid/projectionist-icon.png` (macOS) or ImageMagick `convert`.

## Install from template

1. Open **Apps** (Community Applications) and search for **Projectionist**. If it isn't listed, save the template on the server yourself:

```bash
curl -fsSL -o /boot/config/plugins/dockerMan/templates-user/my-projectionist.xml https://raw.githubusercontent.com/romwil/projectionist/main/templates/projectionist.xml
```

   Then open **Docker → Add Container** and pick **projectionist** under *Template*.
2. Set:

| Field | Value |
|-------|-------|
| Owner password | **Needed.** At least 8 characters. The first page asks for it, then setup creates your owner account |
| Movie library, TV library | Your own folders, the same ones Plex uses. Read-write, so copies can be saved beside the original and Investigate can rename files. Choose Read Only if you use neither |
| Config | `/mnt/user/appdata/projectionist/config` → `/config`. Installs that never moved keep `/mnt/user/appdata/curatorx/config` |
| Web UI port | `8788`, or any free port |
| Preroll folder | Optional. Leave blank for none |
| Live filler folder | Optional. After installing, add `/data/filler/commercials` under **Filler folders** in Admin → Live. Enter exactly that, whatever your own folder is called |
| Repository | `romwil/projectionist:latest`, a line such as `:1.59`, or an exact version |

3. Press Apply, then open the WebUI link and enter the owner password.

The time zone comes from Unraid's own setting. The container restarts by itself after a crash; whether it starts with the array is up to the **Autostart** switch. It runs with read-only system folders and almost no privileges: [what the container can and can't do](../DOCKER.md#what-the-container-can-and-cant-do).

Optional advanced env (or generate in **Admin → Advanced**): `PROJECTIONIST_MCP_API_KEY` (privacy) and `PROJECTIONIST_MCP_FULL_API_KEY` (full; must differ). Use `PROJECTIONIST_MCP_*` only. Privacy notes: in-app `/privacy` or [PRIVACY.md](../PRIVACY.md).

## First run on Unraid

1. Open `http://<unraid-ip>:8788`
2. Finish **Admin / Settings** (Name → Connections → Libraries) — Plex server URL + server token, TMDB, LLM; optionally Radarr/Sonarr
3. Map movie and TV Plex libraries
4. Click **Sync library**
5. Watch progress in the status dock (bottom of the conversation sidebar)

Household sign-in is optional — enable multi-user later if you need per-person chats/watchlists (Plex PIN, local password, and/or OIDC).

## Networking tips

- Prefer the **same Docker network** as Plex / Radarr / Sonarr when possible, or use host LAN IPs.
- For Ollama on the Unraid host:

```
LLM_PROVIDER=ollama
LLM_BASE_URL=http://host.docker.internal:11434/v1
```

If `host.docker.internal` is unavailable, use the host’s bridge IP (often `172.17.0.1`) or the server LAN IP.

## Backups

Projectionist makes a snapshot every day in `/mnt/user/appdata/projectionist/config/backups/` (`settings.json` and a consistent copy of the database, newest seven kept). Those snapshots sit on the same disk as the app, so copy that folder to another share or machine for disk-failure protection. Keep `PROJECTIONIST_SECRETS_KEY` with them. (Legacy installs that never migrated may still use `/mnt/user/appdata/curatorx/config/`.)

**Restore only with `backups restore`.** Don't copy a database file back into `config/` by hand: that brings back accounts you removed and data members deleted. Stop the container, restore in a one-off container, start it again:

```bash
docker stop projectionist
docker run --rm -v /mnt/user/appdata/projectionist/config:/config romwil/projectionist:latest python -m projectionist.backups restore --data-dir /config --from /config/backups/projectionist-auto-YYYYMMDDTHHMMSSZ.zip --yes
docker start projectionist
```

Use the image tag the container runs, not a newer one. Details and limits: [../DOCKER.md](../DOCKER.md#backing-up-config-wal-safe).

## Updating

On the **Docker** page, use **Check for Updates**, then **apply update** (or **Force Update**). Unraid downloads the new image and recreates the container with your saved settings. `/config` is kept. This was tested on Unraid 7.3 with an out-of-date `:latest` on the server.

If it says **TOTAL DATA PULLED: 0 B** and you are still on the old version, see [../DOCKER.md](../DOCKER.md#unraid-force-update-pulls-0-b--stays-on-an-old-version).

### Installed before 1.59.6

Unraid keeps its own copy of the template from the day you installed, and never refreshes it. Copies from before 1.59.6 have two problems: they lack the reduced privileges, and some aren't valid XML, so Unraid says *Configuration not found* instead of updating. To replace yours:

1. Write down your folders, ports and any variables you set.
2. Save the current template over the old one with the command under [Install from template](#install-from-template).
3. Open **Docker → Add Container**, pick **projectionist**, enter your values and press Apply. Keep the same Config folder: your settings and history are in it.

### Updating from a script

`scripts/unraid-rollout.sh` pulls, recreates and checks the container over SSH. It keeps its own settings and does not read the Unraid template, so use one or the other: [../DOCKER.md](../DOCKER.md#unraid-rollout-automation).

An interrupted sync job is marked failed; start sync again — phase checkpoints resume unfinished work when still valid (≤72h).

See also: [Installation](Installation.md) · [Troubleshooting](Troubleshooting.md) · [../DOCKER.md](../DOCKER.md)
