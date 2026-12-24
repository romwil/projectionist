# Projectionist

**Projectionist is a private movie-and-TV companion for your Plex household: ask for something to watch, browse your library by mood and connection, watch in-app or on household live stations, and keep everyone's picks their own.**

Self-hosted. One container, one data folder, no cloud account, no phone-home.

## What you need

- A **Plex Media Server** you can reach from the container
- **Docker** or **Unraid** (amd64 or arm64)
- Optional: an AI key (OpenAI, Anthropic, OpenRouter) or a local **Ollama** for chat. Explore, Search, Library, Watch, and Live work without one.
- Optional: Radarr, Sonarr, or Seerr (only the owner adds titles, and only after confirming), plus HDHomeRun or Tvheadend for over-the-air Live Antenna channels.

## Run it

```bash
docker run -d --name projectionist -p 8788:8788 \
  -e PROJECTIONIST_SESSION_SECRET="$(openssl rand -hex 32)" \
  -e PROJECTIONIST_OWNER_PASSWORD='choose-a-long-passcode' \
  -v /path/to/projectionist/config:/config romwil/projectionist:latest
```

Open `http://your-server:8788`. A new install stays on the lock page until `PROJECTIONIST_OWNER_PASSWORD` is entered, then setup (**Environment → Connections → Owner**) creates the owner account. Keep port 8788 on your home network, or put it behind an authenticated reverse proxy. Don't expose it to the internet directly.

On Unraid, search for "Projectionist" in **Community Applications**. If it isn't listed, [add the template by hand](https://github.com/romwil/projectionist/blob/main/docs/wiki/Unraid.md#install-from-template).

## What you get

- **Explore & Chat** — mood, era, holiday, and named-connection rails alongside a curator that knows your library and explains why each pick fits
- **In-app Watch** — movies and episodes with Projectionist's playback engine (plus opt-in Native Play failover), intro/credits skip, subtitle and track controls, scrubber previews, and phone remote
- **Live channels & Lobby Theater** — household stations programmed from your library (with optional Live Studio scheduling, station IDs, breaks, and filler), optional HDHomeRun / Tvheadend antenna channels, Weather Channel, and a wall display on port 8791
- **Courses & Lists** — shared shelves plus structured viewing courses with modules and study notes
- **Owner, Member, and Youth accounts for one household** — separate chats, watchlists, notifications, and Year in review
- **Daily on-box backups** of your settings and database

## Tags

| Tag | Use |
|-----|-----|
| `latest` | Newest release. Most people want this. |
| `X.Y` (e.g. `1.58`) | Newest patch on a minor line |
| `X.Y.Z` (e.g. `1.58.2`) | One exact release. Pin this if you want to control upgrades. |

Images are multi-arch (`linux/amd64`, `linux/arm64`).

## Privacy

No phone-home. Activity (chat turn counts, plays started here) is counted on your server, kept 90 days, and never sent anywhere. Chat goes only to the AI provider you choose. Details: [Privacy](https://github.com/romwil/projectionist/blob/main/docs/PRIVACY.md).

## Links

- Source and full README: [github.com/romwil/projectionist](https://github.com/romwil/projectionist)
- Docker and Unraid guide: [docs/DOCKER.md](https://github.com/romwil/projectionist/blob/main/docs/DOCKER.md)
- Configuration: [docs/CONFIGURATION.md](https://github.com/romwil/projectionist/blob/main/docs/CONFIGURATION.md)
- License: AGPL-3.0-only
