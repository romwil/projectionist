# About Projectionist

Projectionist is a private movie-and-TV companion for your Plex household: browse your collection by mood and connection on **Explore**, ask a BYO-LLM curator for something to watch, press **Play** directly in the browser with **Native Play** (or throw to an Apple TV room with your phone as a remote), tune **Live Studio** and optional **Antenna** channels, publish household **Courses**, and keep everyone's picks their own.

It is open source (AGPL-3.0) and self-hosted: local-first, no phone-home, with taste modeling, dual-key MCP access, and owner, member, and Youth accounts for one household. It indexes what you own into SQLite, only writes to Radarr/Sonarr/Seerr after you confirm, and can also drive **Lobby Theater** wall kiosks (now playing plus library-fed idle carousels).

## Why Projectionist?

Projectionist serves as a **real-world, production-quality example of an MCP (Model Context Protocol) interface** against structured and unstructured local data. It demonstrates a privacy-first pattern: the LLM operates over a highly optimized local SQLite index of your Plex library — your server token, watch history, and collection details never leave your hardware.

> "The LLM gets to act like a natural language surgeon on a highly optimized, predictable local dataset. It's incredibly fast, it's cheap, and it keeps your Plex token and personal collection server info locked down."

The dual-key MCP transport (privacy / full) shows how a single dataset can be exposed at different trust levels — sharing read-only library metadata externally while keeping *arr mutations and internal fields behind a separate boundary.

For the full MCP protocol surface and integration guide, see [MCP.md](MCP.md).

## Links

- **Help** — [HELP.md](HELP.md) (also in-app at `/help`)
- **Web UI overview** — [WEB_UI.md](WEB_UI.md)
- **Curator knowledge** — [CURATOR_KNOWLEDGE.md](CURATOR_KNOWLEDGE.md)
- **Playback engine & Native Play** — [PLAYBACK_ENGINE.md](PLAYBACK_ENGINE.md)
- **Privacy & data use** — [PRIVACY.md](PRIVACY.md) (also in-app at `/privacy`)
- **Security assessment** — [SECURITY.md](SECURITY.md)
- **Architecture** — [ARCHITECTURE.md](ARCHITECTURE.md)
- **MCP integration** — [MCP.md](MCP.md)
- **Changelog** — [../CHANGELOG.md](../CHANGELOG.md)

The in-app About page lives at `/about` (linked from the Account menu and footer; not a top-bar tab). Help is at `/help`. This file is the short docs companion.
