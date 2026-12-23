# Projectionist — Onboarding

Goal: get from a fresh container to a curator that knows your library. This is the task-first path an owner follows after deploying Projectionist (Docker, Unraid, or local dev). Default URL: **http://localhost:8788**.

The whole flow is four moves: **run it → walk through setup → sync your library → let idle enrichment run.** For day-to-day member and owner guides after setup, see [HELP.md](HELP.md) (in-app `/help`).

---

## 1. Run Projectionist

Pick whichever matches how you host. Fresh installs set `PROJECTIONIST_OWNER_PASSWORD` (unlocks the setup wizard) and `PROJECTIONIST_SESSION_SECRET` (signs session cookies).

### Docker (single command)

```bash
docker run -d --name projectionist \
  -p 8788:8788 \
  -v /path/to/config:/config \
  -e PROJECTIONIST_OWNER_PASSWORD="choose-a-strong-password" \
  -e PROJECTIONIST_SESSION_SECRET="$(openssl rand -hex 32)" \
  romwil/projectionist:latest
```

### Docker Compose (env-seeded)

```bash
git clone https://github.com/romwil/projectionist.git
cd projectionist
cp .env.example .env      # fill PROJECTIONIST_OWNER_PASSWORD, PROJECTIONIST_SESSION_SECRET, and optional service keys
./scripts/docker-dep-manifests.sh
docker compose up -d --build
```

### Unraid

Install from **Community Applications** (search "Projectionist"), or add the container with repository `romwil/projectionist:latest`, port `8788`, and config path `/mnt/user/appdata/projectionist/config → /config` (older installs keep `…/curatorx/config`). Full steps: [Wiki → Unraid](wiki/Unraid.md).

Open **http://localhost:8788** (or your host's LAN address). First-time setup opens at `/setup`.

---

## 2. Walk through setup (`/setup`)

Fresh installs start with a **3-step bootstrap wizard** at `/setup`:

```mermaid
flowchart LR
  S1[1 · Environment] -->|profile chosen| S2[2 · Connections]
  S2 -->|Plex / TMDB tested| S3[3 · Owner]
  S3 -->|owner saved| FirstRun[First-run library setup]
```

| Step | You do |
|------|--------|
| **1 · Environment** | Choose private LAN or public reverse-proxy profile and invite policy |
| **2 · Connections** | Enter and test your **Plex** server URL/token (and optional **TMDB** key) |
| **3 · Owner** | Create your owner username and password |

After signing in as owner, **First-run setup** walks through **Connect Plex → Choose libraries → Invite people → Done** so you pick your Movie and TV libraries and can optionally create your first household invite.

You can return to any setting later under **Account menu → Admin** (`/admin`; legacy `/config` redirects here): **Admin → Connections** (`/admin/connections`), **Admin → Libraries** (`/admin/libraries`), **Admin → Household → Members** (`/admin/household`), and **Admin → Persona** (`/admin/persona`).

### Connect Plex

Enter your Plex **server URL** and **server token**, then test the connection. This server token is for *library access* and is separate from household "Sign in with Plex" login.

- Get a server token: open any item in Plex Web → **⋮ → Get Info → View XML**, and copy the `X-Plex-Token` value from the URL.
- After Plex connects, pick your **Movie** and **TV** libraries in first-run setup or **Admin → Libraries**.

Prefer to seed connections from the environment? In Compose:

```yaml
# docker-compose.yml (excerpt)
services:
  projectionist:
    image: romwil/projectionist:latest
    ports: ["8788:8788"]
    volumes: ["/mnt/user/appdata/projectionist/config:/config"]
    environment:
      PROJECTIONIST_OWNER_PASSWORD: "choose-a-strong-password"
      PROJECTIONIST_SESSION_SECRET: "a-long-random-secret"
      PLEX_URL: "http://your-plex-host:32400"
      PLEX_TOKEN: "YOUR_PLEX_SERVER_TOKEN"
      TMDB_API_KEY: "YOUR_TMDB_KEY"
      LLM_API_KEY: "YOUR_LLM_KEY"
      LLM_MODEL: "gpt-4o-mini"
```

### Connect your LLM (optional for browse; required for Ask the curator)

Explore, Library, Search, Watch, and Live work without an LLM. Conversational curation (**Ask the curator** at `/chat`) needs an LLM provider set under **Admin → Connections** (or via `.env` / environment). Common providers:

| Provider | Base URL |
|----------|----------|
| OpenAI | `https://api.openai.com/v1` |
| Anthropic (Claude) | `https://api.anthropic.com` |
| Google Gemini | `https://generativelanguage.googleapis.com/v1beta/openai` |
| Groq | `https://api.groq.com/openai/v1` |
| Mistral | `https://api.mistral.ai/v1` |
| Together AI | `https://api.together.xyz/v1` |
| DeepSeek | `https://api.deepseek.com/v1` |
| OpenRouter | `https://openrouter.ai/api/v1` |
| Ollama (fully local) | `http://localhost:11434/v1` |
| Custom OpenAI-compatible | Your endpoint |

```dotenv
# .env — seed the LLM so Verify passes without re-typing the key
LLM_API_KEY=YOUR_LLM_KEY
LLM_MODEL=gpt-4o-mini
# For a local model instead, point at Ollama and leave the key blank:
# LLM_BASE_URL=http://localhost:11434/v1
# LLM_MODEL=llama3.1
```

Want a fully private setup with nothing leaving your LAN? Point the LLM at a local **Ollama** endpoint.

### Connect Radarr / Sonarr / TMDB (optional but recommended)

- **TMDB** deepens metadata (overviews, cast, posters) without an LLM — set `TMDB_API_KEY` or configure it in **Admin → Connections**.
- **Radarr / Sonarr** let the curator *propose* adds/removals (always confirm-gated — nothing is written without your explicit OK). Add each service's URL and API key in **Admin → Connections** and test.

```dotenv
# .env — connect *arr so the curator can propose (never silently perform) adds
RADARR_URL=http://your-host:7878
RADARR_API_KEY=YOUR_RADARR_KEY
SONARR_URL=http://your-host:8989
SONARR_API_KEY=YOUR_SONARR_KEY
```

---

## 3. Index your library (first sync)

1. Open **Admin → Libraries** (`/admin/libraries`) and click **Sync library** (or type `/sync` in **Ask the curator** when multi-user mode is off).
2. Watch progress on the **Admin → Libraries** sync card or in the top-bar **Bell → Activity** panel (phase, counts, percent).
3. Confirm counts and sync health in **Admin → Health** (`/admin/health`) or open **Library** (`/library`).

Prefer the terminal?

```bash
curl -s -X POST http://localhost:8788/api/library/sync    # start the index job
curl -s http://localhost:8788/api/library/stats | python3 -m json.tool   # movie/show counts + last sync
```

**Why it's safe to interrupt:** sync state is durable across container restarts. An interrupted job is marked failed; starting sync again resumes from the last valid phase checkpoint (≤72h) instead of redoing finished work.

---

## 4. Let the library get smart (idle enrichment)

Sync indexes identity and whatever Plex/TMDB return immediately. **Motifs**, **themes**, **embeddings**, and **neighbor graphs** fill in afterward via the **idle scheduler**, while the household isn't chatting.

1. Leave Projectionist running (overnight after a first full sync is ideal).
2. Open **Admin → Tasks** (`/admin/tasks`) and confirm `metadata_enrichment`, `semantic_embeddings`, `summary_motifs`, and `plot_neighbors` are enabled.
3. Try **Related titles** (`/explore/related`) once motifs appear — empty chips just mean the motif task hasn't finished a pass yet.

**Why coverage starts sparse:** materialized layers (motifs, neighbors) are built by idle tasks, not at query time — that's what keeps Explore and Chat fast. Full why/what/how: [CURATOR_KNOWLEDGE.md](CURATOR_KNOWLEDGE.md).

---

## 5. Start exploring and curating

Open **Explore** (`/explore`, the default home) to browse your library by mood, holiday/seasonal shelves, and curated connections — or open **Ask the curator** (`/chat`) to ask something real:

- "I love 70s paranoid thrillers — what's missing from my collection?"
- "Show me hidden gems in sci-fi I don't own yet."
- "What should we watch tonight under 2 hours?"
- "Which large files have never been watched?"
- "Explore neo-noir with me based on what I already love."

For playback (Native Play and Plex HLS), Live Studio & Antenna channels, Courses, Lobby Theater, and household sharing, see [HELP.md](HELP.md).

---

## Optional: open it up to the household

Multi-user is **off by default** — a single trusted operator, no login screen. When you're ready to let household members sign in and keep their own chats, watchlists, lists, and ratings separate, enable multi-user under **Admin → Household → Members** (`/admin/household`) and issue one-time `/join` invites from **Admin → Household → Access** (`/admin/access`). Step-by-step: [Wiki → Multi-User](wiki/Multi-User.md). Seerr request routing for members: [Wiki → Seerr](wiki/Seerr.md).

---

## Related documentation

- [HELP.md](HELP.md) — in-app Help (`/help`)
- [CURATOR_KNOWLEDGE.md](CURATOR_KNOWLEDGE.md) — knowledge depth & idle curation
- [CONFIGURATION.md](CONFIGURATION.md) — full settings reference
- [WEB_UI.md](WEB_UI.md) — screens, routes, and controls
- [FAQ.md](FAQ.md) — common questions
- [DOCS_STYLE.md](DOCS_STYLE.md) — how these docs are written
