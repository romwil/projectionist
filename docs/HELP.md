# Help

Projectionist is a private cinema companion for the library you already own. It talks to *your* Plex catalog — not a Netflix top-10 — so every recommendation, comparison, and "what should we watch?" is grounded in titles you actually have. This page is the in-app guide for **Chat**, **Search**, **Explore**, **Live**, **Inbox**, **Related titles**, and — for owners — idle curation, **Lobby Theater**, and Live Studio.

New here? Start on **[Explore](/explore)** — that is home. Ask your curator whenever you want a conversation. On a wide screen the top bar keeps **Explore**, **Live** (when stations are on the air), **Library**, and **Search**. **Ask the curator**, the Inbox bell, and your name sit beside them. Open **You** from your name. On a phone, the bottom bar has the same four tabs plus **Ask**. Badges and achievements (formerly "My Journey") live on **You → Profile**, not the top bar. Everything below shows you the shortest path to a result, then explains how it works so you can trust it.

Deep dive: [PRODUCT.md](PRODUCT.md) · [CURATOR_KNOWLEDGE.md](CURATOR_KNOWLEDGE.md) · [About](/about) · [Privacy](/privacy)

---

## Start here

| Goal | Where |
|------|--------|
| Browse rails & For you (home) | [Explore](/explore) |
| Talk to your curator | [Chat](/chat) |
| Search your collection (and beyond) | [Search](/search) |
| Watch household Live TV | [Live](/live) (when the owner has stations on the air) |
| Play a library title in Projectionist | Tap **Play** on a poster, card, or title sheet — `/watch` |
| Recommendations & notices | [Inbox](/inbox) |
| Badges & achievements | [You → Profile](/settings/profile#badges) |
| Follow and explain title connections | [Related titles](/explore/related) |
| Browse by keyword | [Tags](/explore/tags) |
| Pins | [Watchlist](/watchlist) |
| Save a curator reply | **Save to library** below any curator response, then open [Library](/library) |
| Curated shelves | [Lists & playlists](/lists) |
| Personal prefs | [You](/settings) |
| Install the app | **You**, or the account menu, when this browser offers it. There is no banner and no notification prompt |
| Version & release notes | [About](/about) |
| License | [About](/about#license) · AGPL-3.0-only |
| Data use | [Privacy](/privacy) |

Keyboard cheat sheet: press `?` (outside a text field). Ctrl or Command K opens Search. Slash commands in chat: type `/help`.

---

## For invited members

**You joined from an owner's invite — here's what's yours.** You get your own account on the household's server: your own chat history, taste, watchlist, badges, and Inbox. The owner runs the server and its settings; you never need to touch them.

**What you can do**

- Browse **[Explore](/explore)** (home) and **[Search](/search)**, and press **Play** on a poster to watch in Projectionist.
- Ask your curator in **[Chat](/chat)** for something to watch, in plain language.
- Send a title to someone else in the household — it lands in their **[Inbox](/inbox)**.
- Save a curator reply to your **[Library](/library)** and pin titles to your **Watchlist**.

> **You ask:** "Something funny under 90 minutes that I haven't seen."
>
> **Your curator replies** with a few picks from this household's library, each with a short reason and a **Play** button when the title is in Plex.

**Where your badges live.** **[You → Profile](/settings/profile#badges)**, in the badges section. They are not in the top bar.

**How to sign out.** Open the menu under your name in the top bar and choose **Sign out**, or use **Sign out** at the bottom of **You → Profile**. To sign out a lost phone or a shared TV, use **You → Sign-in & devices → Sign out everywhere else** — this device stays signed in.

**When no chat provider is connected.** Chat needs a language model, and only the owner can connect one. Explore stays home either way. Search, Explore, Library, Inbox, and Play keep working; Chat shows a note that says why and can't reply. If you changed **You → Watching → Start on** to **The curator**, you still land on Chat — it just can't answer yet.

**What stays private.** Your chat transcripts and private memory belong to your account and are never shown to other members. Activity counts never include what you typed. Someone with the server's files or its backups can still read everything, so [Privacy](/privacy) spells out exactly what is stored, what the owner can see, and what removing your account leaves behind.

See also: [Joining the household](#joining-the-household) · [Default page, password, and sessions](#default-page-password-and-sessions)

---

## For everyone — browse & chat

### Chat

**Ask for what you want in plain language.** The curator uses tools against your indexed library, so it answers from titles you own (it won't invent titles you don't have unless you're in a discovery flow that explicitly searches outside your library).

Try one of these — they're good first prompts because each exercises a different skill:

> **"I love 70s paranoid thrillers — what's missing from my collection?"**
> You get a gap analysis: titles that fit the vibe but aren't in your library yet, each with a reason, plus an allowed request/add action where one is available.

> **"What should we watch tonight, something under two hours I haven't seen?"**
> A short, finishable shortlist drawn from *your* shelves, each with a one-line "why this fits" and a **Play** button when the title has a Plex match.

> **"More like *Michael Clayton* — but tenser."**
> Similar titles and thematic cousins from your library, explained.

> **"Which large files have I never watched?"**
> Purge candidates ranked by size and neglect, so you can reclaim space with confidence.

**How to read the answer.** When Chat discusses collection gaps, its poster strip mirrors the *missing* titles being discussed rather than the owned titles it used as context. A gap card is marked **new** or **queued** and can offer an allowed request/add action; **Play** appears only for a true in-library title with a playable Plex identity. The short **reply chips** under a useful response are suggested next turns — tap one (for example *"only comedies"* or *"go older"*) to send it as your next message without retyping.

**Your watch history separates tracked completions from Plex played events.** Open an in-library movie to see **Your watch history**: each completion carries **Certain**, **Likely**, or **Plex played event** evidence and a **Why this count?** explanation. Show pages stay episode-first, with completed episodes, repeat episode completions, and recent activity—never “show watched N times.” Movie cards show a concise tracked-completion count only when Projectionist has evidence tied to your signed-in Plex identity.

> **You ask:** “Did I really rewatch *The Third Man* three times?”
> The curator prefers your tracked completions when coverage exists, names the confidence behind each one, and keeps the older Plex marked-played count as a labeled fallback when coverage does not exist.

**How this works / honest limit:** Projectionist conservatively joins your played history, progress samples, and terminal events into logical viewings. **Certain** means it observed a completion boundary crossing; **Likely** means it reconstructed one from strong evidence; **Plex played event** means Plex reported played without enough progress detail. None proves uninterrupted playback, attention, or who was in front of the screen, and frequency alone never makes a title a favourite.

**Take a result set with you.** Beside the heading for a poster strip, the small rail icon asks your curator to turn those exact title identities into a named curated-list rail; the grid icon saves the set and opens it at `/lists/:id`, with Projectionist's usual poster/list view, sorting, filters, columns, export, and pagination. For example, ask **“Give me ten rainy-night mysteries”**, then use the rail icon to shape a lasting shelf or the grid icon to compare and sort the picks. Results without a stable TMDB or TVDB identity are skipped when a grid is saved, so Projectionist does not guess at replacements.

**How this works / why it matters:** grid view materializes a normal private list instead of a chat-only gallery. That keeps the result reusable from **Lists & playlists** and gives it the same browse controls as other list pages; it also means opening a grid creates a saved list you can rename or delete later.

**Curator personas have nicknames.** The persona picker shows **Nickname — Name** for builtins (for example **The Professor — Academic Critic**). Thread chips and village consults use the nickname only — **The Professor**, **Spark**, **The Steward**, **The Host** — so peer chatter stays short.

**Curator village.** Sometimes your active curator will ask a sibling for a short take — The Professor for cited depth, The Host for mood memory, The Steward for find→request paths, Spark for tonight heat — and quote it as *“I asked {Nickname} and they said…”*. If the sibling needs longer, your curator leaves a message and keeps helping without inventing a quote; when the sibling calls back, their clearly labeled addendum appears in the same thread automatically. You don't have to switch personas to taste those specialties. Youth-mode members don't get village consults.

**Slash commands** (instant, no LLM call): type `/help` for the list. The handy ones:

- `/stats` — movie/show counts and last sync
- `/rate <title>` — star a watched title (e.g. `/rate Inception`)
- `/purge` — large / unwatched / low-taste candidates

Thumbs up / down on curator replies train future recommendations. Personal **reviews** (stars on titles) are separate from those reactions.

**How this works / why it matters:** the curator issues targeted tool calls against a local SQLite index instead of reading your whole catalog every turn — that's what keeps replies fast, cheap, and grounded in what you own.

### Saving a curator reply to your Library

When a recommendation set or explanation is worth returning to, open the **⋮ menu** below that curator response and choose **Save to library**. Projectionist creates a named, private library item, adds a short summary in your active persona's voice, and keeps it to authenticated household members only. Open saved items later from [Library](/library) — rows are searchable, grouped by day, and show which persona shaped the response.

Saved pages preserve the structured text, title cards, reply chips, and any quoted village consult. Links stay **household-only** on your Projectionist account — never a public page. From the same ⋮ menu you can:

- **Copy household link** to the authenticated `/library/:id` route (no public/tokenized links)
- **Share with household** — notify other members so the page lands in their Inbox
- **Export** as **Markdown**, **JSON** (the structured source), or **TXT**
- **Print / PDF** via a clean client-side view
- **Share** through your device share sheet (falls back to Copy link)
- **Chat from here** — opens a *new* conversation seeded with the saved analysis, so you can keep building on the idea without changing the original thread

### Explore

**[Explore](/explore) is cinema browse** over the same SQLite feeds the curator uses. Beside the Tonight strip, **Pick for me** takes a length (under 90 minutes, under 2 hours, or any) and an optional mood (Light, Gripping, Cosy, Strange) and puts one unwatched title on the hero. A mood is only for that pick. Open it to skim:

- **Continue Watching** — titles you started and have not finished. Play, pause, or skip ahead in this app and that spot shows on the rail right away. Plays from another device still arrive from Plex On Deck. This is not a live list of what is on in another room.
- **For you** — the first Explore rail. Unwatched titles with a named link to something this house finished or pinned — same honesty as inbox, never a random similar-title filler. Finishing a TV episode uses that episode’s plot (not a random similar movie). Empty copy: *no named link to something you finished yet.*
- **Recently Added** (movies and shows) and **Recently added episodes** (fresh episode arrivals, not whole series)
- **Recent Releases**
- **Revisit These** — partially watched TV that's been idle 60+ days
- **On This Day**
- A daily-rotating **director filmography** and **genre**, plus a nearby calendar-occasion rail (holidays and observances, including Arbor Day) or a gentle season-of-the-year fallback

When the owner has curated a season, that rail shows a short staff-pick note under each poster. **Chat about this** on those posters opens a conversation beside the rail — you stay on Explore — already knowing the season, the title, and the note.

Want a double-feature pairing? Ask Companion or Concierge in **Chat**. Live channels live on **[Live](/live)**, not this page.

**Chat about a rail.** Most Explore rails offer **Chat about these** — it opens a new conversation seeded with that rail's titles, stable library identities, and the persona *why* when present, so the curator discusses those same in-library picks (not outside search replacements). Posters and title detail also offer **Chat about this** for a single title — same Chat deep link, with a *Let's discuss* opener. Seasonal picks are the exception: their **Chat about this** stays docked on Explore.

**Movies, TV, Related titles, and Tags** sit beside search. Each control is large enough to tap and carries a one-line guide into that part of the library. Search still finds a title by name.

Those discovery rails only appear when your library has enough matching metadata, and their headings open the matching director or genre wall.

### Live

When the household owner turns **Live** on, **[Live](/live)** appears in the top bar after Explore. It's cable-box TV from *your* library — Guide, Watch, and Weather in Projectionist, playing through the same library player as **Play**. If your household has an antenna tuner, its broadcast channels are in the same guide too (see **Antenna channels** below). **Plex → Live TV** (if you have it) is separate Plex gear that Projectionist doesn't manage.

#### Using the Live Guide

Selecting is not tuning. Focus moves freely; the preview (and Share) follow what you select. Playback starts only when you ask.

| Input | Focus | Details | Tune |
|---|---|---|---|
| Touch, wide | tap a cell | `i` badge or long-press opens the sheet | tap the focused cell again, or **Watch** |
| Phone (compact) | — | tap opens the program sheet | **Watch** in the sheet or strip |
| Mouse | hover previews; click focuses | **Details** | double-click, or **Watch** |
| Keyboard | arrows; Page Up/Down ≈ ±1 hour; Home = now | `i` | Enter |
| From Watch | **Guide** button or `G` | — | Esc / **Back to fullscreen** returns |

Share is the icon only — it builds a QR and a `/live/watch?channel=…` link with no session token. Short between-program pads collapse to a hairline; empty rows say so in one sentence.

**Shortest path tonight**

1. Open **[Live](/live)** from the top bar (after Explore).
2. On Live, use **Guide** for the channel × time grid. Tap or click a show to focus it in the preview — then **Watch** (or Enter / a second tap) to tune. On a phone, the first tap opens a sheet with Watch. **Weather** sits at the end of the lineup. A guide you have already seen paints immediately; if a refresh never finishes, Live says so instead of leaving “Filling in the guide…” up.
3. Prefer a dedicated TV window? Tap **Pop out** — Projectionist opens a watch-first window and leaves the original tab on the guide so you aren't running two streams of the same channel.

**While you watch.** Arrow keys change channels; Space / `K` pauses; `C` opens captions when we have a text track; `F` toggles fullscreen. Live captions start at the part of the show that’s on now, not at the top of the file. Tap the video stage to pause or resume. **Paused · tap to play** is only when you paused or autoplay needs a tap — recovering the stream does not flash it. When a station is between shows (Continuity / pad), a quiet lower-third stays on screen with what’s up next and a countdown to the next real title — even after the full cable OSD fades. Ch±, captions, and fullscreen still motion-reveal on idle.

> **Example:** Live’s Guide shows **101 · Chaos Night** with *Heat* at 45%. Tap the cell → Watch opens on that station mid-airing in Projectionist — same living-room player as library Play.

**How it works / honest limits.** Live only appears when stations are on the air. Youth mode may hide some stations by content rating. Members see Live when the owner enabled it for the household — empty states invite you to ask the owner rather than dump Admin steps. With Live Studio on, the guide is about 14 days ahead. If Live Studio is off, it is about a week. Later slots stay named instead of turning into Unknown Airing at the end of the day. When the same file is listed twice with no break between, the guide draws one block; a later repeat after another title or a break stays its own cell.

**Tuning & pause.** Channel changes and cold tunes show the same static + wry **tuning** interstitial as Play seeks. A random movie trailer plays only when a movie is starting on that station — not on every tune, not before a show, and not as the **Between programs** pad (that pad is commercials or a named slate). It plays through with no title and no skip. If the bumper never starts or freezes on the first frame, Live skips it and the lineup continues; a bumper that is already playing is not cut short. Channel controls stay above the overlay. Projectionist picks that trailer for this browser. If you pause and the scheduled program ends while you’re still paused, Projectionist asks clearly: **Rejoin live** (jump to what’s airing now) or **Finish this, then rejoin live** (keep the piece you paused, then catch wherever live has moved — Projectionist owns the schedule, so finishing stretches reality on purpose).

**Weather Channel.** Tune **Weather** at the end of the Live guide (an all-day **Local forecast** block — not another movie grid). On a wide screen the boards take turns: right now, the next 12 hours, the 5-day, the almanac, headlines, and radar. A ticker adds what the board on screen is not already showing. On a tablet the same channel scales down. On a phone it is one scrolling page, with chips for Now, 5-day, Radar, Headlines, and Almanac. Youth members do not see headlines unless the owner allows them. **Change place** to search a ZIP, city and state, or city and country — the choice is saved on your profile. Until you do, you see the household default. Forecast and place search come from Open-Meteo (leaves the LAN — see Privacy). Music plays only when the owner has chosen a folder; if they haven’t, the forecast still runs and says so.

#### Antenna channels

When the owner connects an antenna tuner, local broadcast channels sit in the Live guide beside the Projectionist channels, with their real numbers: **6.1** sorts between station 6 and station 7.

- **Telling them apart.** Each row starts with a small icon: an antenna for broadcast channels, a TV for Projectionist channels. The same icon sits beside **LIVE** while you watch.
- **Show only some.** At the top of the guide, **All · Projectionist · Antenna** narrows the grid; each shows how many channels it has. Press `F` to switch, or open [Live with only antenna channels](/live?filter=ota). Live remembers your choice. The filter only shows when your household has both kinds.
- **No guide yet?** A channel without guide data shows one **Live broadcast** bar. It still plays.
- **Tuners.** Under the guide, a strip shows each tuner: free, in use (and on which channels), or offline, plus how far the guide runs. When every tuner is busy, Watch offers the channels that are already on; joining one never needs a free tuner. Anyone watching the same channel shares one tuner.
- **Away from home.** Antenna TV plays away from home too, at a quality that suits the connection. Pick **High**, **Medium** or **Low** from the player's quality menu if it stutters.
- **Captions.** **CC** shows the station's own captions.

> **Example:** Press `F` until **Antenna** is lit, arrow to **6.1**, and press Enter. The news is on in a few seconds, at the live point. There's no pausing back or starting over: it's live TV.

**Honest limits.** There's no recording (no DVR) and no start-over. If the signal drops, the player says so and tries again; if another tuner gets the same channel, Projectionist switches to it on its own. Some channels (encrypted ATSC 3.0 ones) can't play at all, so the owner can't turn them on. Youth accounts see antenna channels, but a programme rated above the account's limit doesn't play.

### Weekly taste picks

Projectionist still rebuilds personalized unwatched picks about once a week alongside the library digest (taste clusters + your default curator's voice). Those weekly notes feed chat and the newsletter. Explore’s **For you** rail is a different shelf: it only shows unwatched titles with a named link to something this house finished or pinned.

Tune the underlying weights under **You → Your curator → Taste** — raise a cluster, lower another, and tick **Lock so the weekly refresh leaves this one alone** for anything you don't want the automatic refresh to drift. Locked weights stay put; unlocked ones can still learn from reviews and chat feedback.

> **Example:** You lock `noir` high and leave `comedy` unlocked. Next week's chat picks lean hard into noir thrillers you haven't watched, while comedy weights can still soften if you keep rating rom-coms highly.

**How it works / honest limits.** The scheduler fans out one member rail with a hard cap on optional LLM polish (v1 uses persona template voice). Cold taste data means thinner recommendations — rate a few titles or chat first.

### Taste profile

**You → Your curator → Taste** shows the tags Projectionist learned for you (genres, moods, eras). Drag a weight, lock it, or **Reset** an override to fall back to the household taste baseline.

**TV & mid-series stops.** When you rate or abandon a show partway through, Projectionist weighs earlier seasons more heavily than later ones you never watched. Episode ratings (when Plex has them) also nudge taste — so a beloved Season 1 that you dropped in Season 3 does not keep forcing “more like late-series” neighbors.

### Badges & achievements (You → Profile)

Open **[You → Profile](/settings/profile#badges)** for your badges and achievements — the same ground that used to be a top-bar "My Journey" icon. A link at `/my-journey` still works; it redirects here.

- **Badges** — milestones you've earned (rating titles, keeping a chat streak, finishing courses)
- **Challenges** — in-progress goals with a plain `N / target` count
- **Chat streak** — consecutive chat days plus your 30-day conversation count

Youth-mode accounts see youth-safe badges and challenges only. Member-facing copy never says “engagement.”

**Surprise Me with a mood.** Above the dice in chat, tap a mood chip (**Cozy**, **Thrill**, **Laugh**, **Think**, **Escape**) for an instant one-shot pick in that mood — or use the dice for a fully random surprise. Explore’s **Pick for me** uses the same pick, with Light, Gripping, Cosy, and Strange. On a card’s ⋯ menu, **More like this** and **Not for me** save the same taste signal as the title page. The dice stays a random unwatched pick; a named “why” is attached when that random title has a watched-bridge, not used to repeat the same title every click. Mood chips do not overwrite your durable taste profile.

**Scholar footnotes in chat.** When the curator cites sources with footnote-style markdown (`claim[^1]` plus `[^1]: source` definitions), chat renders them as theme-safe footnote refs under the reply.

**Ask to acquire a title.** In chat you can ask The Steward (or your active curator) to walk find → availability → Seerr request with explicit steps. Nothing is requested until you confirm.

**Where can I watch this?** On title detail (and on chat recommendation posters) Projectionist shows a compact availability line: **In your library ✓**, **Requestable** (when Seerr is your request path), or **Not here yet**. It does not look up Netflix, Max, or other external streamers.

**Watchlist pins feel instant.** Adding or removing a pin updates your wall immediately; Projectionist reconciles with Plex Discover in the background when sync is enabled.

### Inbox & notifications

**[Inbox](/inbox)** is behind the top-bar bell. The bell has two tabs: **For you** (recommendations, arrivals, letters, and account notes) and **Needs you** (joins, room knocks, and alerts). Unread items show a badge that counts both. Open a note to read the whole message in the letter reader. Reading it marks it read and leaves it in the list; **Dismiss** still removes it. Newest notes are first. Filter to unread, read, or everything, select the notes on the page, and step through pages of twelve. A curator note includes a reply box in the note, so answering stays on that note. Running work such as a library sync is one quiet line at the bottom of the bell. The sync chime switch lives on **You → Watching → On this device**.

Under **You → Letters & alerts** a matrix chooses where each kind of update reaches you. Columns are **In the app**, **Email**, and **Push**. Rows are **Notes from your curator**, **Weekly letter**, **Arrivals you asked for**, **New in the collection**, **Household messages**, and **Sign-in and security**. The bell always keeps a copy. **Sign-in and security** stays locked on for **In the app** and **Email**. Email shows **Needs owner setup** until the owner has mail configured.

On the same page you can also:

- Set a **Notification email** (or leave blank to use your account email)
- Turn on **Push**, then answer **Get these on this device?** under **Where**. The notice never names a title. The first time a notice would have been sent and this browser was not ready, the bell asks the same question.
- Turn on **This week's letter** — a short, personalized Sunday note in your default curator’s voice (youth-safe when the member is in Youth mode). Each title names a subject, creator, or franchise it shares with something you have watched. If nothing qualifies that week, you don't get a note — no "nothing for you" mail. The owner can also push one early from Admin. Every note ends with how to change or stop it. **Preview my weekly letter** and **Send me a copy** sit below.
- Turn on **Gentle nudges** — a quiet reminder when something you started is waiting. These are never live Plex session alerts.
- **Year in Review** — a private year-end recap of **your Plex plays this year (this account)**, not the household and not only titles played inside Projectionist. Plex marks a title played (`viewedAt`); that is not credits-roll proof. You get a short reel, then a linger sheet: totals, top movie genre vs top TV genre, catalog hours, and the titles that defined the year. Live-observed progress vs Plex-played confidence stays on the reel. A teaser lands in your Inbox in late December and the full reel in early January, once each. Turn on **Year in Review** to get both by email too. Youth members get nothing until it is turned on. **Generate my Year in Review** builds this year’s reel for you.

Dismiss a card when you’re done; **Dismiss all** clears the unread stack.

**Library Pulse** sits at the bottom of Explore, paired side-by-side with the knowledge-coverage strip in a shared footer (they stack on narrow screens). Discovery comes first so the hub opens with titles, not dashboard metrics. Posters show watched / in-progress overlays from Plex sync. **Empty rails usually mean enrichment caches are still cold — not that your library is empty.**

### Searching and browsing the library

**[Search](/search)** is the top-level collection search. Explore’s search box sends you there. Browse filters and **Beyond your collection** live on the same page.

The **search bar** on Search (and the matching bar at the top of Explore) looks across your library by title and plot summary. Type **All** includes movies and TV (and any other types already in the index). A name you type pins that title to the top — *House* before *A House Through Time* — even if Sort is Title. On Search, results update **as you type** — no need to press Enter — and clearing the box restores the full library browse. Explore’s bar still sends you to Search with your query. You can also jump straight into a full, paginated list with the **Browse Movies** and **Browse TV** cards, or the *Movies* / *TV* links on the Recently Added and Recent Releases rails — these show your whole library of that type, not just recent additions.

The browse page uses the same controls as every other wall (sort, direction, type, watch state, year, language, genres, columns, poster/list, CSV). While that wall is still empty, it says **Loading titles** and shows poster-shaped placeholders. Once posters are on screen, that line goes away, including while year, genre, and language lists are still loading. **Language** defaults to **Any**. Pick a language and the wall keeps the current type — movies stay movies, TV stays TV — and shows titles whose original language matches. That bar stays open on Movies, TV, search, tag walls, and the language page, including on iPad Safari. On a title, the language name still opens a results page for that language with the same bar — a wall of posters, not a block of text. Type stays in the **Type** dropdown. Clearing **Language** keeps you on that wall and shows **All languages**. A **Show** selector picks how many titles load at once: **48**, **100**, **500**, or **All**. With a fixed size you page through results with **Previous** / **Next**; **All** loads everything in one go up to a safety ceiling of 5,000 titles and tells you *"Showing first N of M"* when your library is larger than that. Select titles to pin them to your watchlist in bulk (owners can also remove them from the index). **[Library](/library)** has the same **Select page**, pin, and owner **Manage** then **Delete** actions, in grid view and in the owner's table view. **Select page** picks the titles already loaded on screen; **Load more** brings more titles in without dropping that selection.

### Search beyond the collection

Sometimes the thing you want isn't in the library yet. Whenever you've searched, look for **Search beyond your collection** — it's front and center when nothing in your library matched, and a quieter button below your results otherwise. Tap it and Projectionist looks up matching movies or shows from the wider film database (Type **All** searches both), then shows them in a clearly separated **Beyond your collection** section. Those cards are extra for titles you do not own yet — they never replace an owned hit sitting above.

> **You search:** "arrival"
>
> **Your library has nothing** — so **Search beyond your collection for "arrival"** sits right in the empty state. Tap it and *Arrival (2016)* and its neighbors appear under **Beyond your collection**, each with a poster, a link to full details, and — depending on who you are — a way to bring it in.

What the button on each beyond result does depends on your role, and Projectionist never double-adds something you already have:

- **Owners** get **Add to Radarr** (movies) or **Add to Sonarr** (shows), which queues the title for download.
- **Members** see **Ask the owner to add this** when the household adds through Radarr and Sonarr. Only the owner confirms those adds. When the household uses Seerr, members get **Request in Seerr** instead. If the owner set a monthly limit, the request screen shows how many you have left this month, such as **2 of 5 left this month**. If the owner holds requests, a held title says **Waiting for** the owner.
- **Members the owner trusts to add** get the same **Add to Radarr** / **Add to Sonarr** button as the owner. Their add starts right away with no owner confirm, because the owner turned on **Without my confirm** for their account in **Admin → People → Members**. Each add is recorded in the owner's security log. Removing titles stays with the owner.
- **Youth accounts** never get an Add to Radarr or Sonarr button. When the household uses Seerr, they can request a title within their rating limit. The owner chooses whether that request waits for them or goes through. An unrated title is refused. If a request is waiting, it says **Waiting for** the owner. If the owner declines, the bell says so gently. The owner can't turn on adding without a confirm for a Youth account, and turning Youth mode on turns it off.
- Signed-out visitors see a gentle *"Ask owner"* note instead of a button — browsing and discovery stay open on the LAN, but only owners and members can bring titles in.

Anything already in your library (or already queued to download) is shown with an **In library** or **In queue** badge and no add button, so you can see it exists without accidentally requesting a duplicate. If external search isn't available, the button steps aside with a short note rather than failing loudly.

### What knowledge coverage means

"Knowledge coverage" is an **honesty gauge, not a grade of your library.** It reports how much of each **plot-knowledge layer** the curator has filled in so far: overviews and keywords, plot-similarity data, plot patterns, similar-title links, and optional AI-written loglines (plus themes and full synopses when those refreshes run). A high percentage means the curator has rich signals to reason over when it recommends, compares, or explains; a low percentage means the background refresh still has work to do — recommendations may lean on thinner data until it catches up.

**Why it matters:** every "more like *X*" and title-connection answer is only as deep as the layers behind it. Coverage climbs on its own as the server sits idle and background tasks refresh title details, plot-similarity data, plot patterns, and similar-title links. Sparse bars are **expected** right after a big import or an upgrade that improves extraction — they're a to-do list, not a fault. (Owners: nudge specific layers from [Tasks](#refreshing-plot-patterns-after-an-update) and read the full breakdown under [Coverage over time](#coverage-over-time).)

### Related titles

**[Related titles](/explore/related)** is a Connections hop explorer for your library. Start from one title, follow a connection to another, and keep the breadcrumb trail so you can step back through the route you took.

1. Open **Related titles** from Explore or a title's **Connections** rail.
2. Choose a starting title, then set the reach to **One hop** or **Two hops**.
3. Filter by same collection, shared cast & crew, similar plot, or surprisingly similar.
4. Read the reason first on every card — for example, the shared collection, filmmaker, genres, or plot kinship behind the edge.
5. Choose **Follow connection** to make that card the new starting point. Use the breadcrumb trail to return to an earlier title.

The explorer stays inside your library. A missing or short result set usually means the background refresh is still building title links; it does not mean the titles are unrelated.

### Tags

**[Tags](/explore/tags)** remains the keyword-browse surface. Pick a keyword to open a title wall for that term; use Related titles when you want to move from title to title and understand each connection.

### Browse controls, lists, and issue reports

Poster walls default to the visual browse view; **List** view makes scanning metadata and watch state faster. Sort, filters, columns, and CSV export deliberately use the same current query, so a shared link, a visible wall, and an exported research slice all mean the same thing. Watchlist and named collections export their current visible membership; library-query walls keep the same visibility rules as the source query.

Three shelves, three different promises:

- **Watchlist** — a personal "remember this" pin. It can merge local pins with Plex Discover sync. Removing a pin never deletes the title from your library.
- **List** — a durable, named Projectionist shelf such as "70s paranoia" or "family guests," for grouping and revisiting.
- **Playlist** — the same local storage with a different intent: an ordered viewing program such as "Friday double feature." It does not sync to Plex Playlists today.

Use the grip's **Add to list or playlist** chooser to place a title in more than one shelf.

**The ⋮ action grip** is repeated on posters, title-card overlays, and list rows on purpose — so "open details," **Play** in Projectionist when available, **Open in Plex** as overflow, watchlist pinning, list/playlist membership, household recommendations, **Recommend like this in chat**, discovery, and **Report issue** all live in one place whether you browse with mouse, keyboard, or touch. The centered **Play** control appears only when a card is a library title with a playable Plex rating key; it opens `/watch` in this app (phone included — not the `plex://` handoff). External discovery cards never show a dead Play action.

### Play in Projectionist

**Play** starts the title here. **Play in…** sends it to another screen: shared screens in the house, then your own devices. An Apple TV starts at once. A Mac, iPhone, or iPad waits for Play there. **Watch together here** makes this browser tab the screen; closing the tab ends the room. **You → Sign-in & devices** is where those screen names live, including other screens at home you can send to. Join with the code on the screen, or ask. Until the answer is yes, the page does not name the film. The remote shows the title, the join code, and who is here. The host can let guests use the remote. A send during Watch together waits; the host chooses Keep for after this, Switch now, or Remove. A Youth title above the room's limit pauses with the reason. The remote plays, pauses, and skips ten seconds on the live channel. Movies and episodes play as themselves; a show card plays the on-deck or first unwatched episode. Projectionist asks Plex for an HLS transcode and keeps the Plex token on the server.

Dragging the scrubber holds the last frame. Letting go jumps once. The picture stays hidden until that new spot has a real frame. A bigger skip that restarts the stream still shows a short **tuning** interstitial — fuzzy TV static plus a wry living-room line — then the picture crossfades in when frames arrive. Every movie play from the beginning can open with a **random trailer** from the household preroll library — the next play of the same film may lead with a different one. The trailer plays through: no title on screen. Members can skip only when the owner turns that on. A resumed film never gets one. Episodes skip it. Friends watching the same title are not locked to one bumper.

When the stream is waiting for frames after a seek or underrun, an obvious **Buffering** chip appears (not a faint “Loading…”). Brief hiccups stay quiet; the chip hides once a real frame is on screen. If a jump cannot restart, you still get **Couldn’t jump in this title.**

Press and hold the picture (outside the controls) to play at **2x**. Release returns to normal speed and does not pause. A hold does not select the 2x chip or the rest of the page. Space / A / S / D and ±15 stay the same. Live TV does not use 2x — the linear clock stays 1x. **iPad Safari caveat:** Plex HLS without `#EXT-X-ENDLIST` is often treated as live, and Safari may ignore `playbackRate`. Projectionist still sets 2x; the 2x chip appears only when the video actually reports rate 2. If it stays 1, there is no fake chip.

On the player: Space, `k`, or `s` play/pause; `j` / `a` or ← skip back 15 seconds; `l` / `d` or → skip forward 15 seconds; double-click (or double-tap on a phone) the left or right third to skip, the center to go fullscreen; `f` fullscreen; `m` mute; `c` captions. Captions are one overlay — the CC menu can nudge sync by half a second. A tap in the bottom third shows the controls and leaves playback alone; they stay up for the usual few seconds, and a second tap there hides them. **Close** sits on the bar and leaves the player. Escape closes captions, then fullscreen, then leaves the player. **Shrink onto page** keeps the picture and sound going in a small panel on the page you came from, so chat, Explore, and search stay usable. Drag the panel if it sits on something you need. A reload, including after the iPad locks, brings that small player back on the same title at the same spot. **Return to player** opens the full page again; **Close** stops playback and does not come back after a reload. **Pop out of the window** is a separate action under More: it moves Play into its own window. A phone can also use the browser picture-in-picture under More, plus fullscreen, so chat can stay up. Rotate to landscape on a phone or tablet — video fills the usable viewport and the transport (±15, play/pause, scrubber) stays inside the safe area (notch / home indicator) with thumb-sized taps; Safari may ignore the Fullscreen API, in which case Play already fills the screen and **Fullscreen** uses an immersive CSS fallback that keeps custom controls. If you were more than two minutes in, you get **Resume** or **Start over**. If the stream will not start, **Open in Plex** is still there.

**Who is that actor?** Open **⋯** at the top right and press **Title details**. The story, the facts and the cast (guest stars for an episode) open along the bottom, under the controls, and what you're watching plays on. **Leave and open its page** stops it and goes to the full page.

**Wrong or missing subtitles while you watch.** Open **Audio & subtitles** and press **Find more subtitles…**. Projectionist searches OpenSubtitles and Plex and lists the files by name, even when a track in your language is already there. **Matched to your file** means the file was made for the exact video you have, so its timing should fit; try those first. For the others, pick a name that looks like your copy, such as the same edition or “BluRay”. **SDH** also describes sounds. Choose a file and the player switches to it. It is saved for everyone in your household and replaces the saved file in that language. If the words come too early or too late, adjust **Subtitle timing** just below. Files for a different film or episode are left out, so a rare title may have none.

Play keeps going when you switch Mac Spaces or hide the Chrome tab. Prefer pause-on-background for a wall display? Turn on **Pause when in the background** under **You → Watching → On this device** (this browser only; off by default).

### How we watch at night

Household door: **Explore → Continue Watching → Play**. Finish, shrink onto the page, or lock the iPad — Play resumes that title. **Lobby Theater** (`:8791`) and MCP are optional owner tools, not the nightly path.

**Mark as watched — a guided one-tap.** For any title that lives in your Plex library, the grip offers **Mark as watched**. Say you just finished *Heat* on the TV downstairs but forgot to press play in Plex — open the ⋮ menu on its poster and choose **Mark as watched**. Projectionist records the view and tells Plex, using the episode on the card when the poster is an episode, so the poster's watched overlay turns on, the title leaves Continue Watching, and it stops showing up as "unwatched" everywhere it appears. Changed your mind, or marked the wrong one? The same spot now reads **Mark as unwatched** and reverses it. The action only appears on real library titles (the same rule as **Play**) — discovery cards for things you don't own never show it — and, like everything else, it's tied to *your* signed-in Plex context.

**Reporting a title problem — safely.** Anyone who can browse can submit a typed **Report issue** (wrong language, bad video/audio, wrong title, missing subtitles, duplicate, or other) with an optional note. The report captures the title identity and a snapshot of what you saw, then lands in the owner queue at **Admin → Library → Fix-ups**. Members never invoke Radarr or Sonarr commands from a report — this separation protects your files and downloads from accidental changes. An owner decides whether to resolve it or run a supported, logged repair.

### Title detail — Plot knowledge

On a library title, the **Plot knowledge** panel shows which plot layers are present (overview, tagline, logline, and full synopsis when that source exists), motif/keyword/theme chips, and similar-title count. Sparse panels mean the background refresh is still catching up — the same honesty gauge described under [What knowledge coverage means](#what-knowledge-coverage-means).

### What Projectionist remembers about you

The curator keeps two kinds of memory:

- **Shared knowledge** about titles, people, and companies it has researched, with sources cited. This isn't tied to any one account, so a second question about the same subject recalls the earlier cited answer instead of starting over. It's saved as the curator wrote it, so keep personal details out of research questions.
- **Your private memory** — preferences, stated goals, watch intentions, and follow-ups for *your* account only. It's surfaced back to you at the start of a conversation (including a "resume where we left off" nudge) and is never shared with, or applied to, another household member. Youth-mode accounts show a badge in **Profile**. Curator memory is off for Youth accounts unless the owner turns it on, and the owner can review only notes saved after an account entered Youth mode. Turning Youth mode on never opens what the curator remembered before.

**Getting a copy or leaving.** There's no **Download my data** or **Delete my data** button yet. You can delete a conversation from the thread list in **Chat**. To leave, ask the owner to remove your account. [Privacy](/privacy#getting-a-copy-or-leaving) lists what removal deletes and what it leaves behind.

### Youth mode

If your account has **Youth mode** on, Projectionist uses a distinct big-poster layout. On a wide screen the top bar keeps **Browse**, **Live** (when stations are on the air), **Library**, and **Search**. **Ask**, the Inbox bell, and your name sit beside them. On a phone, the bottom bar has the same tabs plus **Ask**. Leaf pages still have a drawer: **Navigate**, then **More**, with **My list** under **More**. Explore and Ask only show titles with a content rating at or below the owner's max — **unrated titles stay hidden**. Try **Pick for me** on Explore for a quick surprise from safe shelves. Runtime and mood chips narrow that one pick; a mood does not change taste.

If the owner sets titles above your limit to **Locked, can ask**, Search and the curator's suggestions can show that title as a dimmed stub with its rating and **Ask** the owner. You cannot play it, open its page, or see a trailer until they say yes. **Hidden** (the default) keeps today's rule: a title above your limit never appears.

**Chat in Youth mode.** Youth chats never use the household's AI model. Unless the owner connects a model that runs at home, chat with the curator is off and tells you so; nothing you type is sent to an AI model. When a home model is connected, the curator stays friendly and age-aware. If the owner turns Youth mode on for your account, you get an inbox notice.

### Joining the household

Households that chose **Public Household** during setup are **invite-only**. Private (LAN) households stay open unless the owner turns invite-only on. The owner creates a one-time **join link** under **Admin → People → Invites & requests** (or approves your **Need an invite?** / **Request access** form on the login page, which creates the same kind of invite). Open the link at **/join** and finish with Plex first, or a username and password on the same token. The link works once.

There is no public guest tour and no self-serve signup. `/tour` sends you back to sign-in.

If you don't have a link yet, use **Need an invite?** on `/login`. The owner sees it in their inbox and in **Admin → People → Invites & requests**.

### Default page, password, and sessions

**Where you land.** **Explore** is home. Set **You → Watching → Start on** to **Explore** or **The curator**, or leave it on **Auto** (same as Explore — the product default). Signing in returns you to whatever page you were trying to open before you had to sign in.

> **You try to open a title while signed out → sign in → you land back on that title**, not on the default page.

**Passkeys.** When the household offers them, **Sign in with a passkey** is first on the login page. Add one under **You → Sign-in & devices → How you sign in**. Name it, then use Face ID, Touch ID, or a security key. A passkey only works on this household's configured address.

**A phone or computer app.** The app opens this household's sign-in page. You sign in there. The app is then set up. The page never puts the device key in the address.

**Another way in.** If you still sign in only with Plex, Projectionist asks you to add a passkey or a password. You can skip that until the date the owner set.

**Linked accounts.** **You → Sign-in & devices → Linked accounts** lists Plex and Seerr. Those are not ways to sign in. A password or household sign-in stays the way in, even when the owner matched a Plex user. Unlinking removes the saved token from this server. Watch history still follows the Plex user your household matched. Connect Plex later only if you want your watchlist, and it cannot replace the user the owner already picked. A password account confirms with its password. A household sign-in confirms while you are signed in.

**Changing your password.** If you signed in with a username and password (not Plex or SSO), **You → Sign-in & devices → Password** lets you set a new one. Changing it signs out every other device that is signed in as you — a shared tablet or a phone you lost stays logged out. If you still sign in only with Plex, the same place lets you **Add a password** so you have another way in.

**Sign out everywhere.** **You → Sign-in & devices → Sign out everywhere else** ends every other signed-in session for your account without changing your password. This device stays signed in.

**Signed out by itself.** A browser that hasn't opened Projectionist for a while signs out: 7 days for owners, 30 for everyone else. Using it starts the time again. Paired TVs and phones are not affected.

**Owner code.** If you run the household, you can add a code from an authenticator app, so a stolen Plex password isn't enough to get in. Set it up under **You → Sign-in & devices → Owner code**, and keep the recovery codes somewhere safe. Then choose when it's asked for under **Admin → People → Sign-in**, on **Owner code after Plex or SSO**:

- **Off** (the way it starts): Plex and SSO sign you in on their own.
- **Owners who have one**: they type it after Plex or SSO, and to let another browser or TV sign in as them.
- **Every owner**: as above, and an owner without a code can only sign in from home until they set one up.

An owner's username and password always needs a code, whichever you choose. Each code works once, so wait for the next one if you just used it. Members are not asked.

Once the setting is on, changing it takes your own code. Turning it down takes one you set up at least a day ago.

**Lost your sign-in code?** If you no longer have the app or a recovery code, whoever runs the server can make a one-time code for you:

```bash
docker exec -u projectionist projectionist python -m projectionist.sign_in_code reset "Your name"
```

It works for 15 minutes. Sign in as you normally do, with your password, Plex or SSO, and type it where Projectionist asks for your code. That removes the old code and signs you out everywhere. Then set up a new one. It does nothing without your own sign-in, and there is no web page for it.

**Forgot your password?** Ask the household owner. They can set a new one for you from **Admin → People → Members → Reset password**, without needing your old one. There's no reset link on the login page and no email reset. If you sign in with Plex or SSO, there's no Projectionist password to forget — recover that account with Plex or your SSO provider.

**Are you the owner, and locked out?** See [Owner recovery](#owner-recovery) in the owner section of this guide (it needs access to the container's settings).

**Practise getting back in.** **Admin → People → Sign-in** can check a recovery code without using it up, and shows the reset command to run on the server. Try it while things are calm.

---

## License

Projectionist’s **code** is licensed under the GNU Affero General Public License v3.0 only (`AGPL-3.0-only`). The source is the [GitHub repo](https://github.com/romwil/projectionist). Releases **through 1.36.2** were MIT — those shipped Hub tags stay MIT.

Unraid Community Applications and Docker Hub stay a **free self-host** household app. If you run a modified copy for other people over a network, you must offer them the corresponding source.

The name **Projectionist** and the logo stay Will’s. The license is not a grant to call a fork “Projectionist.”

See [About](/about#license) for the in-app note.

---

## For owners — curation & scheduler

Owners (or single-workspace installs with no login) also configure sync and idle enrichment. This half is hidden from members, so API and config depth is welcome here.

### Library playability (Watching → Playability)

**Quality ceiling** is on **Admin → Watching → How it plays**. The default is 1080p. The playability report lists titles above that target, with the count, the resolution, the codec, the size, and the path. **Make a 1080p copy** queues that one title on the overnight copy pass, using the copy settings already in place. It does not copy the library. **Mark as replaced** takes the title off that list. The planner then treats it as replaced. Only the owner can change the ceiling.

**[Admin → Watching → Playability](/admin/watching/playability)** shows **Library playability** for the owner. It does not start when you open Admin, when the server starts, or when the library is scanned. **Check a title** searches the library and says how that title would play on a chosen device, and why. It does not start a stream, and it does not show file paths. **Refresh report** plans from the stream list Plex already has (container, codecs, profile, level, bit depth) and shows those shares while it is still running. ffprobe then confirms the files in the background, one at a time. The tiers are serve the file, remux, audio-only, captions that are not ready yet, picture captions, ask the media source to transcode, or not playable through the engine. The report does not transcode, and it does not change the next Play. When Play through Projectionist is on, an audio-only title plays from Projectionist: the picture is copied and the sound is converted. A remux publishes its playlist while that copy is still running, so Play does not wait until the copy finishes. A title whose picture this device cannot play still uses the usual player.

**Copies beside your files** is on **Admin → Watching → Copies made ahead**. A copy sits next to its original, with the same name and a `.projectionist` extension (for example `Example Show - S01E02 - Example.projectionist`). It's a normal MP4: rename it to `.mp4` and any player opens it. Plex, Jellyfin, Emby and Kodi skip it, and the folder's `.plexignore` gets a `*.projectionist` line (your own lines stay). A copy starts almost at once and carries the main sound track plus the languages you chose on **You → Watching**; any other track plays from the original. A copy is deleted when its original is replaced or removed, but never while someone is watching it. Projectionist needs write access to your library folders to save one.

- **Make copies overnight** (off until you turn it on) makes a 1080p version of titles some screens can't play as they are. Titles above 1080p go first, then the most-watched. One is made at a time, from 1:00 a.m. to 6:00 a.m., and it stops when someone starts watching.
- **Next-episode copies.** With Native Play on, starting an episode gets the next one ready for the same device. If it only needs new audio or a new container, that is saved as a copy too.
- **Disk budget** (200 GiB unless you change it) covers both. Overnight copies use up to 90% of it and never delete another copy to fit, unless you asked for that title: then next-episode copies can go. When a next-episode copy needs room, the least recently played next-episode copies go first.
- **Saved copies** lists each file with its size. **Remove copy** deletes one.

**Before the film** is **Admin → Watching → Before the film**. Play pre-rolls and Live pre-rolls are independent: an owner can run one and not the other. A resumed film never gets a pre-roll.

**Admin → System → Network** has **Away address** for the owner. That is the address people use when they are not on the home network. Playback links stay relative, so the same film works at home and away. Leave it blank until you have one. A path, a query, or a username in the address is refused. **Play through Projectionist** is on **Admin → Watching → How it plays**, and the line under the switch says it affects everyone in the household. **You → Watching** keeps **Pause when in the background**, **Text size**, **Look**, and **Start on**.

```bash
curl -s -X PUT http://your-host:8788/api/network/public-base-url \
  -H "Authorization: Bearer YOUR_OWNER_CREDENTIAL" \
  -H "Content-Type: application/json" \
  -d '{"public_base_url":"https://films.example.com"}'
```

A line under each device says what a GPU would change, in the form “A GPU with Quick Sync would let N titles play without Plex.” N is only the titles whose video that device cannot play. The same bucket is split by codec, level, and bit depth, and it says how many of those titles are above 1080p or HDR. Safari’s N and Apple TV’s N are the two counts that decide whether a GPU is worth it. Audio-only and picture captions are counted on their own. The shares appear from the stream list Plex already has, before the file check finishes.

```bash
curl -s -H "Authorization: Bearer YOUR_OWNER_CREDENTIAL" \
  "http://your-host:8788/api/playback/playability?view=progress" \
  | python3 -m json.tool
```

The report is not on a timer. While it runs, that request includes how many titles were planned from Plex metadata, how many ffprobe has confirmed, each device’s shares, and whether it is still running. It does not include every title. Opening a tier loads a page of names. One title looks like this: a name, a tier such as `remux`, the label “Remux,” and the reason the planner recorded. There is no file path in the answer.

### Curator persona (Admin → People → Curators)

Tune **name**, **identity**, **presets**, and **behavior sliders** — how the curator sounds when it recommends from your library. Builtin presets carry locked **nicknames** (The Professor, Spark, The Steward, The Host, The Ledger); the picker and Admin cards show **Nickname — Name**. This page is intentionally **not** a prompt editor: you cannot view or rewrite internal system prompts, tool lists, or function schemas from Admin. Capability wiring (search, gaps, acquisition, village consults, bad-media replace, etc.) is maintained in Projectionist releases.

If an older install still has a legacy custom prompt, Admin shows a one-click **reset to slider-based persona** instead of exposing the raw text.

### Library folders (Investigate / ffmpeg)

Bind the host TV and movie libraries **read-write** into the container (`/tv` and `/movies`, or the same host path). Investigate Apply renames episode files on disk — a read-only bind will fail. Set **Admin → System → Advanced** (`tv_root` / `movies_root`), or host env `PROJECTIONIST_TV_MEDIA` / `PROJECTIONIST_MOVIE_MEDIA` (those win when set). Unraid/the maintainer host defaults: `/mnt/user/data/media/tv` and `/mnt/user/data/media/movies`.

### Investigate episodes (wrong file vs wrong show)

**Admin → Library → Fix-ups → Investigate episodes** checks what is *inside* the file. Scene names and Sonarr `SxxEyy` are a claim, not evidence.

Type a show title to filter the list (keyboard arrows + Enter work), then optionally pick a season for a long series. Season defaults to **All seasons**; the season list only offers seasons that have files in Sonarr (Plex’s season count can be ahead of what’s on disk). With vision on (default when the chat LLM accepts images), fusion uses **five** stills (they leave the LAN to the chat LLM), runtime, and OpenSubtitles **hash** lookups (the hash leaves the LAN when a key is configured — not the video file). Prefer a season scope on long series so vision’s episode catalog is not truncated. **Apply** remaps same-show rows only (rename on disk, Sonarr ManualImport onto the proposed episode, Plex refresh). Undo covers the last apply batch.

**Reading the review table:** **Certain** means two independent signals agree and starts selected; **Likely** from OpenSubtitles or confident vision also starts selected; **Uncertain** stays off. A **runtime-only Likely** (unique duration, no hash or vision episode vote) starts unchecked — expand **Open stills** and compare to TMDB before checking Apply. If vision confirms the show but not the episode, that row stays Uncertain until OpenSubtitles or a manual stills-vs-TMDB check. Add an OpenSubtitles key in Admin → System → Connections. If every row is Uncertain, confirm that key (or `PROJECTIONIST_OPENSUBTITLES_API_KEY` on the host, which wins when set), leave vision on, then verify stills rather than Apply blindly. Identify (ACRCloud) is optional show-level audio — configure it under **Admin → Library → Fix-ups** or via host env; it does not pick season/episode.

**Worked example — right show, wrong episode:** the filename says *Expedition Unknown* S17E5, but playback is a different episode of the same series. Leave vision on, scope **Season 17** (not a higher empty season), then Apply only rows where file stills match the proposed TMDB stills. Runtime alone is a weak signal when most episodes are the same length — that is why runtime-only Likely does not auto-check. Identify (below) may confirm the series and still leave the row Uncertain — that is expected.

**Limits today:** one show per job (up to 80 files); no library-wide sweep; Apply will not quietly attach a file to a different series without an opt-in path. Prefer Investigate’s remap over “unmonitor and search again” in Sonarr — a new download can bring the same wrong release back. Vision stills, Identify clips, and OpenSubtitles hash lookups are the Investigate egress paths — see [Privacy](/privacy).

### Identify (ACRCloud)

**Admin → Library → Fix-ups** has Identify settings and a **Test Identify** control next to Investigate. When Identify is on, a 12-second clip leaves the LAN so ACRCloud can listen. A miss does not rename files. **Test Identify** sends a silent clip (or a chosen file) and always reports that it did not rename anything — use it to check keys, not to fix a filename.

Identify is usually **show-level** (theme or score). It does **not** pick season or episode. Use it when the file might be the wrong series entirely; use Investigate vision and OpenSubtitles hash when the series is right but the episode slot is wrong.

### After sync

1. Run **Sync library** from **Admin → Library → Plex libraries & sync** (`/admin/library/plex`) — mapping and the refresh control live on the same page. Bookmarks to `/admin/libraries` and `/admin/sync` redirect there. (Or type `/sync` in chat when multi-user is off.) When Plex collections are on, that page explains that the curator proposes a collection in Chat, and **Open Chat**.
2. Leave the server **idle** so scheduled tasks can refresh title details, plot-similarity data, plot patterns, and similar-title links.
3. Open **Admin → System → Tasks** (`/admin/system/tasks`) — confirm knowledge tasks are enabled; adjust cadence after large imports. **Rebuild members’ For-you rails now** sits on that page. Each task has **Last runs**.
4. Open **Admin → Library → Collections & knowledge** (`/admin/library/knowledge`) — start with **name mappings**; a title appears under **Couldn't fill in** only after automatic lookup failed.

### Needs attention

**Admin → Home** opens with four stats, one **Needs you** list, and one health strip. The list groups everything that wants you this week by cause: people who asked to join (urgent once someone has waited two days), join links that expired or expire within a day, an owner password from the container that didn't apply, automatic backups that are off or more than three days old, an off-box copy that is on but older than 36 hours, a saved key the server can no longer read, a connection that was verified but whose key is now missing, scheduled tasks that failed or were quarantined, setup steps you haven't done or skipped, and an unfinished weekly check-up. Each row links to the page that fixes it. **Dismiss** hides a row until that cause gets worse. **Decline all** asks once, then clears every waiting join request. When the list is empty, it says so — there is no separate panel to check. Hours watched this week, the most-watched title, and the last 14 days come from the watch ledger.

**Red rows come to you.** The red rows (backups, saved keys, people who have waited days to join, the owner password from the container) are also sent to every owner by email, Apprise, and Web Push when that browser is ready, each kind at most once a day while it stays red. Nothing goes to the inbox; the row is already on Home. Turn a kind off under **Admin → Letters & alerts → Owner alerts**, which also shows when each was last sent. Nothing is sent until outbound email, Apprise, or Web Push is set up. **This only works while Projectionist runs:** if the server or the machine is down, nothing is sent. Noticing that is up to you, with a monitor of your choice (an uptime checker pointed at `/api/health`, for example).

### Off-box backups

Projectionist makes a backup every day (settings and the database) and keeps seven in its own data folder. That folder is on the same disk as everything else, so a failed disk takes the backups with it. **Admin → System → Health → Backups → Off-box copy** copies each daily backup to a folder on other storage: a second disk, a share on another machine, a NAS.

1. Give the container a folder on that storage, read-write. On Unraid, add a path to the container (for example host `/mnt/disks/backup/projectionist` mapped to `/backups`). With `scripts/unraid-rollout.sh`, set `PROJECTIONIST_BACKUP_BINDS=<host folder>:/backups` in its `.env`.
2. Type the container path (`/backups`) and press **Check destination**. It checks that the folder exists, that Projectionist can write there, and that there's room for two copies.
3. Tick **Copy the daily backup**, choose how many copies to keep (14 by default), and press **Save**. **Copy now** makes one straight away.

Each copy is written under a temporary name, read back and checked (every file in the zip, then SQLite's integrity check on the database), and only then given its real name. Old copies beyond the number you keep are deleted from that folder. The row shows the last good copy; when it's more than 36 hours old, it turns red and **Needs attention** says so, with the last error.

**Restore** takes an off-box copy the same way as a daily one: stop Projectionist and run `python -m projectionist.backups restore --data-dir /config --from /backups/<file>.zip --yes` in a one-off container with both folders mounted. Accounts you removed and data members deleted stay gone. Keep `PROJECTIONIST_SECRETS_KEY` with your backups, or saved service keys can't be read after a restore.

**Honest limits.** The copy runs inside Projectionist, so it stops when Projectionist stops. It doesn't encrypt the files: protect that folder like the data folder. Watching for a server that is down is up to you, with a monitor of your choice.

### Weekly check-up

**Admin → System → Health → Weekly check-up** is a checklist you work through once a week — about 20 minutes, in this order:

1. **Named kinship on opened titles** (the number to watch — catch-up is the lever; Similar cache % is not useful relatedness)
2. **Open issues**
3. **Purge pressure**
4. **Tasks catch-up**

A step ticks itself when the number already says you're fine (kinship at 50% or better, no open issues, nothing to purge). Otherwise open the linked page, then mark the step **Reviewed**. **Run catch-up** queues Warm Explore and the related idle tasks one after another. When every step is done, **Mark this week done** stamps the week. The marks are saved on this server per ISO week (Monday to Sunday), so a new week starts fresh and **Undo** reopens a step without losing last week's stamp. Home’s Needs attention list links here when this week’s check-up is still open.

Similar-cache % can look full while Named kinship stays low; empty More Like This shelves queue idle catch-up. After overnight idle, re-read coverage:

```bash
# production LAN (authoritative). Quote with_explainable_neighbors_opened_pct.
# Global Similar cache / Named kinship can look full while opened titles stay sparse.
curl -s http://<host>:8788/api/library/knowledge-coverage | python3 -m json.tool
curl -s http://<host>:8788/api/library/kinship-miss | python3 -m json.tool
```

### Setup checklist

**Admin → Home** opens with **Finish setting up** until the nine household items are done or the owner hides the card. Done items are ticked (Plex, curator, household); each open item has one button to the place that finishes it. **Hide for now** is stored per owner and the card comes back if something regresses, such as backups stopping. The bell no longer carries this reminder.

**Admin → System → Health → Setup & stewardship** replaces the old **Re-run setup** button. It lists what a well-kept server has: Plex connected, libraries chosen, a curator connection (optional), a dedicated secrets key, a household invite (optional), a recent backup, and mail (optional). Each step is checked against the server, not ticked by hand — connecting Plex is what marks Plex done. You can **Skip** an optional step (and **Restore** it later); the choice is saved on this server. **Open the first-run wizard** is still at the bottom if you want the guided flow again.

### Secrets & connections

The **Secrets & connections** card on **Admin → System → Connections** shows, for each service, whether its saved key can actually be read with this server's secrets key. **Connected** means the key decrypts and the service passed its last test. **Key can't be read** means a key is saved but this server can't decrypt it — usually the secrets key changed (a restore onto a new box, or `PROJECTIONIST_SECRETS_KEY` removed). Re-enter that key under **Admin → System → Connections**. **Marked connected, no key** means the service was verified before but no key is saved now. **Key saved, not tested** means run **Test** once. On **Admin → System → Connections**, **Save** stores what you typed without contacting the service, and **Test** checks it and saves it when it passes. A failed Test says **Not saved**; use Save if you want to keep the key anyway. The card shows the last test time when there is one. It never contacts the services itself; use **Test** on Connections for that. It also tells you whether the server uses a dedicated secrets key or one derived from the session secret — set `PROJECTIONIST_SECRETS_KEY` so a restore keeps your keys readable.

### Tasks catch-up

**Admin → System → Tasks** opens on **Catch-up**: a short list of what needs a look — anything running, failed or quarantined tasks, Warm Explore, overdue tasks, and tasks skipped for a reason. Healthy, disabled, and on-schedule tasks live under **All tasks (Advanced)**, which is the full console with sorting and cadence controls. **Warm Explore** stays in the page header. Link straight to the full list with `/admin/system/tasks?view=all` (old `/admin/tasks?view=all` still opens).

### Security log

**Admin → System → Health → Security log** is the household's security trail: sign-ins (and failed sign-ins), password changes and resets, sign-out-everywhere, invites created, redeemed, and revoked, access requests approved or denied, role, Youth, disable, and delete changes, settings saves, secret reveals, MCP key changes, and backup downloads. Filter by event or by person. Only owners can open it — members and Youth accounts get a 403.

**How this works:** each row records who did it, who it was for, when, and whether it succeeded. A settings save lists the **names** of the settings that changed, never their values. Passwords, tokens, and keys are never written to the log. The log keeps the most recent 20,000 rows on this server.

```bash
# Owner session cookie required — last 20 failed sign-ins
curl -s -b cookies.txt "http://localhost:8788/api/admin/security-audit?event=sign_in_failed&limit=20" | python3 -m json.tool
# → {"items": [{"event": "sign_in_failed", "actor_id": null, "outcome": "denied", "detail": {"method": "local", "username": "...", "status": 401}}], "total": 3, ...}
```

### On-box activity

The weekly check-up ends with a line like *"On this server, last 7 days: 42 chat turns · 9 plays · 3 from a pick."* Those counts come from the interaction stream on this server. A chat turn records the outcome, how many cards and tools it used, and how long it took — never the words. A play counts as **from a pick** only when you pressed Play on a card the curator showed you in chat, or on a title someone in the household recommended to you. A play is never credited to a pick based on Plex history alone. Nothing is sent to us or to any analytics service. Rows are kept 90 days, and a member's export and purge include their own rows.

There is no in-app switch for this yet. To stop recording on the host, set the `telemetry_enabled` flag to `false` (the app reads it on every event, so no restart is needed):

```bash
# On the host, with the container's /config mounted at ./config.
# Open the existing database read-write. sqlite3 creates a file when the
# path is missing, so a 0-byte projectionist.db is not used in place of
# curatorx.db. Inside the container, run this as
# docker exec -u projectionist (or -u 1000), never as root.
DB=./config/projectionist.db
if [ ! -s "$DB" ]; then DB=./config/curatorx.db; fi
sqlite3 "file:${DB}?mode=rw" \
  "INSERT OR REPLACE INTO curator_system_config (config_key, config_value) VALUES ('telemetry_enabled', 'false');"
```

### Library knowledge

**Name mappings are the human queue.** When Chat or Explore repeatedly sees an unrecognized genre or tag name, Projectionist queues it for your review without interrupting the request. Rows lead with the **human title** (never a bare library id). **Save mapping** teaches this installation the recognized name; **Reject** clears the suggestion without changing built-in definitions.

A plot or title detail that is simply **not fetched yet** is not an exception — the scheduled tasks retrieve it in the background, paced (and retried with backoff) so big libraries do not flood Wikipedia or OMDb, and small ones fill in on the first pass. A title appears under **Couldn't fill in** only after lookup was tried, retried, and failed (for example nothing found upstream, or an unknown TMDB id); the row says why. **Try again now** looks once more; **Reject** clears it. **Requested details** are titles you or a member asked about that still could not be filled. Built-in definitions are never changed automatically.

Related titles lets owners mark a surprising match as **Not similar**; Activity shows that event as **Marked not similar**. This removes the saved similarity link so a future refresh can learn from the correction.

```bash
# Library knowledge summary (owner host)
curl -s http://localhost:8788/api/admin/knowledge-ops/summary | python3 -m json.tool
# Pending facet + all augmentations, 7/30d signal volume, funnel counts
```


Owners can live-tail the durable application log from **Admin → System → Logs** (`/admin/system/logs`; old `/admin/logs` still opens). Filter by level (DEBUG / INFO / WARNING / ERROR) or logger name (for example `projectionist.web` or `uvicorn`), and use **Follow** to auto-scroll — scrolling up pauses the tail so you can read older lines.

The same file Docker/Unraid writes under your config volume:

| Install | Path on disk |
|---------|----------------|
| Docker / Unraid bind mount | `{appdata}/config/logs/projectionist.log` (inside the container: `/config/logs/projectionist.log`) |
| Local `DATA_DIR` | `{DATA_DIR}/logs/projectionist.log` |

Stdout still goes to the container log (`docker logs`); the file exists so the in-app viewer (and host tools) can read history after rotation. Rotation keeps the active file around 5 MiB with a few backups so the volume does not grow without bound. Treat the viewer as private: common API keys and tokens are redacted best-effort, but lines can still include paths and request detail.

Knowledge-related tasks: `metadata_enrichment`, `semantic_embeddings`, `summary_motifs`, `plot_neighbors`, `title_relations_refresh`, optional `llm_logline_enrichment`.

Kick off a sync from the terminal if you prefer (single-owner install shown):

```bash
# Start a library index job on the owner host
curl -s -X POST http://localhost:8788/api/library/sync
# Watch counts climb
curl -s http://localhost:8788/api/library/stats | python3 -m json.tool
```

### Register on disk (Radarr)

Movies already in Plex but missing from Radarr (by TMDB id) can be registered without starting a download search. **Register up to 25 in Radarr** on **Admin → Library → Requests** (`/admin/library/requests`) queues those titles and shows each one as queued, in flight, registered, already in Radarr, path conflict, or failed. A path conflict means Radarr already owns that folder under a different TMDB id — that is an identification mismatch, not “not in Plex.” Submitting the batch is not “done” — watch the card until remaining titles finish. **Cancel remaining** skips titles that have not started; a title already talking to Radarr is left to finish. Titles without a TMDB id need a Plex rematch first.

**Rematch studio** on the same page compares Plex GUID, Radarr TMDB, and the folder (Presence / Savages). Same title vs path conflict stays honest — FileBot, Plex Match, and Gracenote are not investigators. Failed register or Sonarr search rows offer **Rematch**, **Skip**, **Retry**, or **Investigate** with human copy, not a JSON dump.

### Weekly household letter

Once a week a short **letter about the house** lands in the owner’s inbox — the same inbox as every other notification. It names unwatched hours, dead weight that has sat more than 90 days, and what the disks hold. It never starts a purge. If you want the house lighter, open **Health** and confirm each title.

Turn the letter on or off under **Admin → Letters & alerts → Letters**. It is on by default. **Also email it to me** is a separate switch: off keeps the letter in the inbox only, and it cannot be turned on until outbound mail is set up under **Email & push**. With mail off the letter still arrives in your inbox. **Preview this week’s** shows this week’s text first, and **Put this week’s letter in my inbox now** sends one on demand. The scheduled send skips a week when the library has not been synced yet.

The old **Admin → House** page is gone. Its gift queue, seasonal preview/veto, and trust diary are not coming back as a page: edit seasonal shelves from **Admin → Live & Lobby → Holidays & seasons** (see below), and use **Health** and **Tasks** for care and history.

```bash
# Owner host — this week's letter text and the two switches
curl -s http://localhost:8788/api/admin/weekly-letter | python3 -m json.tool
```

```bash
# Owner host — start, watch per-title status, optional cancel
curl -s -X POST http://localhost:8788/api/admin/radarr/register-existing -H 'Content-Type: application/json' -d '{"limit":25}'
curl -s http://localhost:8788/api/admin/radarr/register-existing/status
curl -s -X POST http://localhost:8788/api/admin/radarr/register-existing/cancel
# Rematch studio
curl -s http://localhost:8788/api/admin/rematch/scan
```

The same live card (phase, queued / running / completed / failed, current item, last error, cancel remaining) appears on **Send weekly newsletter**, **Generate my Year in Review**, and **This week in your library → Generate now**. Library sync, Sonarr Find all missing, Live jobs, and Tasks already had their own progress rails — those stay.

### Find all missing (Sonarr)

Sonarr’s **Wanted** list is not the source of truth here. **Find all missing** on **Admin → Library → Requests** (`/admin/library/requests`) re-derives gaps from every monitored series’ episode records: aired, monitored, no file. Specials (S00) stay off unless you turn **Include specials** on. The card compares “Library scan found M; Sonarr Wanted lists N”, then you **pick which shows to search**: tick the checkbox on each show row (or **Select all** / **Deselect all**) and press **Search selected (N)**. Nothing is ticked after a scan, and the button stays disabled at zero, so a stray click cannot queue the whole backlog. Only the ticked shows’ episodes are submitted as Sonarr `EpisodeSearch` commands in batches of about 50 — it does not fire `MissingEpisodeSearch` (that uses Wanted). **Search all missing…** is the deliberate whole-scan path and asks for confirmation first.

Submitting to Sonarr is only the first step. Sonarr then runs those commands from its own command queue, often a few at a time — many EpisodeSearch commands can rate-limit Sonarr, which is why the card watches that queue instead of firing Wanted’s MissingEpisodeSearch. Counts are queued, running, completed, and failed (command-level — not SABnzbd / download-client aborts). **Cancel remaining** stops Projectionist from sending more batches and deletes queued (not yet started) EpisodeSearch commands. A command that is already running is left to finish.

```bash
# Owner host — scan, watch status (including Sonarr command counts), search, optional cancel
curl -s -X POST http://localhost:8788/api/admin/sonarr/missing/scan -H 'Content-Type: application/json' -d '{"include_specials":false}'
curl -s http://localhost:8788/api/admin/sonarr/missing/status
curl -s -X POST http://localhost:8788/api/admin/sonarr/missing/search -H 'Content-Type: application/json' -d '{"episode_ids":[101,102,103]}'
# Whole last scan must be explicit; an empty body is rejected (400), never "all"
# curl -s -X POST .../api/admin/sonarr/missing/search -H 'Content-Type: application/json' -d '{"search_all":true}'
# After submit, status.phase is "executing" until Sonarr finishes the commands
curl -s -X POST http://localhost:8788/api/admin/sonarr/missing/cancel
```

### Search beyond the collection — how acquisition works

**TMDB is optional and off.** Facts about your titles come from your media server, then Wikidata, Wikipedia and TVmaze. TMDB's terms rule out use with AI and allow its data to be kept for six months, so the curator never sees it and nothing is stored from it. To use it for pictures and search of titles you don't own, turn it on in **Admin → System → Connections → TMDB**.

**Older TMDB data.** Versions before this one kept plots, people and picture addresses from TMDB. After the update your library is read again by itself, which takes about a day for a few thousand titles; until a title is read, its old facts stay. **Admin → System → Health → Older TMDB data** counts what is left and says by when it has to go. Nothing is deleted until you press **Delete it** and confirm. Your files, watch history, ratings, lists and chats stay. One-line plots that a model wrote from TMDB's text are deleted too, and written again in the background if you have a language model, which uses its tokens. Backups made before the clean-up still hold the old data: let them age out, or delete them.

The member-facing **Search beyond your collection** action (see the member half above) is backed by an authenticated endpoint that queries Wikidata (or TMDB when you turn it on), de-dupes the hits against your library and Radarr/Sonarr queue, and returns cards flagged with `in_library` / `in_radarr` / `in_sonarr` / `already_queued`. It needs no key.

```bash
# Search beyond the library for a movie (owner host); shows dedupe flags
curl -s "http://localhost:8788/api/search/external?q=arrival&media_type=movie&limit=5" \
  | python3 -m json.tool
# → {"query": "arrival", "returned": 5, "items": [{"title": "Arrival", "in_library": false, "already_queued": false, ...}]}
```

The add/request buttons on beyond results reuse the same **propose → confirm** acquisition flow as the rest of the app, so it's role-aware without new plumbing:

- **Owners** propose `add_radarr` (by `tmdb_id`) or `add_sonarr` (by `tvdb_id`, which series results carry). Requires Radarr/Sonarr configured with a valid root folder.
- **Members** are refused `add_radarr` / `add_sonarr` (403, "Only the household owner can add titles…") at propose, at confirm, and in chat, unless you turned on **Without my confirm** for them in **Admin → People → Members** (`PATCH /api/users/{id}` with `{"autoconfirm_adds": true}`, owner-only, adult members only, off by default). With it on, their own click proposes and confirms in one step, and in chat the curator's `add_to_radarr` / `add_to_sonarr` adds right away with no confirm card. Every such add writes an `autoconfirm_add` row to the security log with the member, the service, and the title. It never records their chat or memory. `remove_from_arr`, collections, and the other owner tools stay owner-only. Youth accounts are refused the setting (409), and turning Youth mode on clears it; the Youth rating ceiling still applies.
- **Members** propose `request_seerr`. **Admin → Library → Requests** sets whether adult requests go straight to Seerr or wait for you, a monthly limit per member (None, 5, 10, or 20, resetting on the 1st), and whether Youth requests always wait or may go through when the rating allows. Owners are never limited. Held requests show in Needs you with **Send to Seerr** and **Decline**. With `seerr.require_linked_user_for_requests` on, the member must have a linked Seerr account.
- Signed-out callers get no write path at all; the API rejects acquisition just as it does elsewhere.

Owned or already-queued titles are returned for context (so members see they exist) but never carry an add/request button. This is a read-only discovery surface: nothing is downloaded until someone with the right role confirms the proposal.

### Watched state & Plex sync

When anyone in the household uses **Mark as watched / unwatched** from a poster's ⋮ grip (or the button on a title's detail page), Projectionist does two things: it updates the title's `view_count` / `last_viewed_at` in its own index, and it pushes the change to your Plex server. The Plex write uses the Plex "scrobble" endpoint (`/:/scrobble` to mark watched, `/:/unscrobble` to clear it) against the same server URL and token the connector already uses for sync and deep links — no new Plex credential is introduced.

Plex's movie `viewCount` remains a per-user **completed-or-marked-played event** counter. Organic playback can mark played at a percentage/credits rule, while manual or synced watched actions can affect the same number. Projectionist **does ingest Plex history** into the watch tracker. It preserves the Plex aggregate as `plex_played_event_count` / the no-coverage fallback and adds user-scoped `tracked_completions`, `completion_confidence`, `logical_viewings`, `sittings_observed`, `last_tracked_completion_at`, and `tracker_coverage` beside it. When `tracker_coverage` is not `none`, agent policy prefers `tracked_completions` and `sittings_observed` (`play_sessions` matches sittings observed) and must not flatten those into “watched twice.” When coverage is `none` for a title, `play_sessions` stays unknown for that title — not because history is uningested. Otherwise it keeps the older `completed_watches`, `rewatch_count`, `watch_state`, `partial`, and `watch_progress_percent` semantics. TV remains episode-first: show summaries report unique episodes completed, total/repeat episode completions, in-progress episodes, and recent activity—not a fabricated show-level rewatch count.

The confidence model is intentionally conservative: `certain` means a mapped user's logical viewing crossed the 90% tracker boundary in observed progress, `likely` means a terminal completion was reconstructed from monotonic evidence, and `plex_event_only` means Plex emitted a unique played/scrobble/history event without enough progress evidence. Even `certain` does not prove uninterrupted or attentive viewing.

Which Plex identity gets the write depends on how the member signed in: if they authenticated with **Sign in with Plex**, their own account token is used so the watched flag lands on *their* Plex profile. If no per-account token is available, Projectionist falls back to the server `plex_token`, which applies watched state to the admin/account that owns that token — effectively household-wide. Signed-out callers cannot change watched state while multi-user is on.

If Plex is unreachable or not configured, the local index is still updated and the member sees an honest note (for example *"saved locally; Plex sync failed"*) rather than a silent failure.

```bash
# The scrobble call Projectionist makes on your behalf (movie ratingKey 12345)
curl -s "http://localhost:32400/:/scrobble?identifier=com.plexapp.plugins.library&key=12345&X-Plex-Token=$PLEX_TOKEN"
```

### Coverage over time

| Signal | Expectation |
|--------|-------------|
| Overviews / keywords | Climb via sync + metadata trickle |
| Plot similarity data | Trickle to near-full coverage |
| Motifs | Appear after `summary_motifs` runs; re-run it after upgrades that improve motif extraction |
| Similar titles | Similarity links can lag plot-similarity data — patience or a tighter `plot_neighbors` cadence |
| LLM loglines | Sparse by design |
| Themes / long synopsis | Appear only after those optional enrichers run |

**Where to read coverage in the app**

- **Admin → Library → Collections & knowledge** — full **Knowledge coverage** panel (% with overview, motifs, keywords, neighbors, loglines; themes/synopsis when present). Hash-fallback embeddings are labeled when that is the actual model.
- **Admin → System → Tasks** and **Explore** — compact honesty strip so sparsity stays visible while you tune cadence. The same hash-fallback line appears on the strip.

Read the same numbers over HTTP when you're scripting a health check:

```bash
# Owner host — coverage percentages the Health panel renders
curl -s http://localhost:8788/api/library/knowledge-coverage | python3 -m json.tool
# → {"overview_pct": 98, "embeddings_pct": 91, "motifs_pct": 63, "neighbors_pct": 44, "loglines_pct": 7}
```

(The same object is nested under `GET /api/library/stats`.) Honest empty **More Like This** or **Related titles** notes mean caches are cold. Owners get a deep link to Tasks; members see the note only.

### Refreshing plot patterns after an update

Plot patterns are materialized rows, not live query results. When a release improves their quality, open **Admin → System → Tasks** (`/admin/system/tasks`; old `/admin/tasks` still opens) and run `summary_motifs` once (or wait for its next idle run). The task safely replaces only those derived rows from the existing layered plot text; no full library reindex is needed.

### Telemetry & tuning

Admin shows last-run outcome, durable run history, measured items/hour, owner-set intervals/batch, and ETA (measured when history exists). Auto-tune may adjust batch/interval for trickle tasks within safe caps — you can still override. **Next run** can read “catching up” (a trickle task that finished a full batch with backlog left runs again in minutes, not a full interval), “retrying after interruption” (a chat request stopped it), or “backing off” (a dependency like Plex keeps failing); your configured interval is unchanged. Heavy library-wide tasks run on a worker thread, so they no longer freeze pages while they work. See [CURATOR_KNOWLEDGE.md — Idle tasks](CURATOR_KNOWLEDGE.md#idle-tasks--purpose-trickle-auto-tune).

### Issue queue and repair policy

Open **Admin → Library → Fix-ups** to triage reports by status. Read the member's note and title identity first, then either resolve/reject the report or run a repair **only when the target is clear**. An owner may opt in to automatic repair for explicitly trusted issue codes, but the default is off. **Still unmatched** lists Radarr and Sonarr misses the rematch list still holds, with the same repair actions.

The safety model is deliberately conservative: auto-repair is an owner policy over narrow, logged playbooks — not a rule that every report should redownload or remove something. Supported high-confidence cases may identify a title already managed by the corresponding *arr service, mark a known bad file where the connector supports it, and request a search. Projectionist does **not** guess a title, delete arbitrary files, correct a bad metadata match blindly, or guarantee subtitles merely because a search was requested. If identity is incomplete, the title isn't managed, or the connector can't act safely, the issue records a clear skip/failure reason. Review the repair log after each run.

### Library-health hero & issue badge

**Admin → System → Health** opens with a **Weekly check-up**: about 20 minutes, in order — **Named kinship on opened titles** → **open issues** → **purge pressure** → **Tasks catch-up**. Similar cache % is not useful relatedness. Coverage charts live on **Admin → Library → Collections & knowledge**, and **Films with no related titles** opens to the titles someone opened to a blank More Like This. Tiles also include **Titles indexed**, **Unwatched**, and **Rating coverage**. Each tile links into the page that fixes it. Weekly digest stat cards are drillable the same way. The Admin rail carries the open-issue count as a badge next to **Health**. **Server speed** lists typical and slowest response in each area. **Watch ledger** counts watch events and linked accounts, never titles. **Repair account links** asks first, then refreshes those links.

The hero reuses the same aggregations the rest of Health already loads — nothing new is fetched per tile. The open-issue count comes from the existing queue:

```bash
# Owner host — the same open-issue count the badge shows
curl -s "http://localhost:8788/api/media-issues?status=open" | python3 -m json.tool
# → {"count": 3, "issues": [ ... ]}
```

### Delete from Projectionist library (index vs full remove)

Owner delete from a title detail page, browse multi-select, or the toolbar on Library, an Explore section, a filtered Explore list (genre, country, and the like), or a tag list opens a removal dialog. Select page works in poster or grid view and in list or table view. By default you type `DELETE` before it proceeds. Choose a **removal scope**:

- **Index only** (default) — drops the Projectionist library index row. Plex files stay; the title can reappear on the next library sync.
- **Full remove** — asks Radarr or Sonarr to delete the managed title **with files** and **add an import exclusion** (so list syncs do not re-add it). When the title is not in either app, files this container can already see are unlinked, or Plex deletes the on-disk media, then the Plex library entry and Projectionist index go. After those files were unlinked, a Plex 404 still drops the index — the media is gone, so the row must not stay. A no-op (not in *arr, not deleted via Plex, and nothing unlinked) leaves the index row — it is not marked Removed with 0 B.

**Don’t ask again** on that dialog turns the typed word off for later removals (`ask_delete_confirmation`, owner-only). **Admin → Library → Clean-up** shows **Ask me to type DELETE before removing titles**. It starts checked. Unchecked, the dialog still offers Index only or Full remove, still shows the warning and the titles, and still does not remove anything until you confirm there. The grid Delete button opens that dialog either way. Check the Admin box again to require the typed word.

On a **TV show** title detail page, owners also see **Seasons & episodes** (counts and per-episode rows from the library index). From that list you can fully remove one **season** or one **episode** (typed `DELETE`) — Sonarr deletes the matching episode files when it has them; otherwise Plex deletes those episodes from disk. Plex metadata is cleaned up, and Projectionist drops only the episode rows that actually left. Season/episode remove does not add an import exclusion for the whole show.

Full remove is owner-only (same gate as index delete). Youth-mode members never see it. If Radarr or Sonarr is not configured, or the service returns another error, Projectionist leaves the index row alone and reports that title as failed. A title that is simply not in Radarr or Sonarr is different: the summary notes that absence, then Projectionist unlinks media files this container can already see, or asks Plex to delete the item from disk. Those titles show **Removed via Plex** or **Removed from disk**, not a fake 0 B Removed. If neither local files nor Plex actually deleted anything, the title is listed under Could not fully remove and the index row stays. It does not add an import exclusion for a title those apps do not have. A permission error while deleting files, or a Plex reject, still fails that title and leaves the index row. Index only is unchanged.

```bash
# Index-only (default) — same as today's delete
curl -s -X POST http://localhost:8788/api/library/items/delete \
  -H 'Content-Type: application/json' \
  -d '{"rating_keys":["RATING_KEY"],"mode":"index"}'

# Full remove — *arr files + exclusion, or Plex on-disk when not in *arr, then index
curl -s -X POST http://localhost:8788/api/library/items/delete \
  -H 'Content-Type: application/json' \
  -d '{"rating_keys":["RATING_KEY"],"mode":"full"}' | python3 -m json.tool
# → {"mode":"full","deleted":1,"results":[...],"errors":[]}
```

**How it works / honest limits.** When the title is in Radarr or Sonarr, file deletion goes through those apps (`deleteFiles` / episode-file delete + an import exclusion for whole-title remove). Plex cleanup then drops library metadata (files are already gone via *arr). When the title is not in either app, Projectionist first unlinks files whose paths are already on the library row, in the *arr snapshot, or on the Plex item (show episode files included) if this container can see them. If those paths are not visible here, it asks Plex to delete the item from disk — Plex can see host paths this container often cannot. It does not search the disk for other copies. After local files were unlinked, a Plex 404 still drops the index. A true no-op (not in *arr, nothing unlinked, and Plex unavailable, missing, or rejected) leaves the index and does not claim the title was Removed. Missing sizes on a successful Plex delete may show **Size unknown** instead of pretending 0 B was measured. Before a managed *arr delete, Projectionist snapshots file paths and sizes from *arr (and infers parent folders from those known paths) so the owner summary and logs can show what was removed — it does not walk the disk outside those paths. When *arr reports a title folder but no episode file list or size, the summary says so (and may show a library-index size estimate) instead of claiming **0 B freed**. Health's **Storage Intelligence** purge defaults to this **full remove** path (same *arr + Plex-on-disk fallback + index stack). Choose **Index only** in the purge confirm dialog when you want an undoable Projectionist-index prune without touching disk.

```bash
# Season / episode remove (owner) — files via Sonarr, or Plex on-disk when not in Sonarr
curl -s -X POST http://localhost:8788/api/library/tv/remove \
  -H 'Content-Type: application/json' \
  -d '{"scope":"season","show_id":123,"season_number":1}' | python3 -m json.tool

curl -s -X POST http://localhost:8788/api/library/tv/remove \
  -H 'Content-Type: application/json' \
  -d '{"scope":"episode","show_id":123,"episode_rating_key":"EPISODE_RATING_KEY"}' | python3 -m json.tool
```

### Purge candidates & index undo

The **Purge candidates & index undo** panel sits **directly under** the purge grid on **Admin → Library → Clean-up**. It does two separate jobs: **Refresh purge candidates** rebuilds the suggestions (stale, unwatched, or low-signal titles) without deleting anything, and **Undo** restores Projectionist index rows from earlier **index-only** deletes.

**Storage Intelligence** lists **movies and TV shows** in one grid (Type column) with **All / Movies / TV** filter tabs. Show sizes come from episode rollups in the library index (sum of episode file sizes), refreshed for the visible page when *arr is configured. The panel pages **20** rows at a time over a buffered list of up to **100** candidates; after you purge or keep titles, Projectionist tops the buffer back up in the background when it dips below **80**. **Keep** dismisses a title from future suggestions without deleting anything. Opening a title from the grid and fully removing it shows the same file/folder/freed summary as bulk purge.

**Index-only** purge deletes are reversible: Projectionist records them in an action log with a snapshot of the exact index rows removed, so you can restore those rows. **Full remove** (the Health purge default) deletes files via *arr (or Plex on-disk when the title is not in *arr) and is **not** undoable — it does not appear as a reversible action and cannot put media back on disk. After a successful *arr full remove, titles are also recorded in Projectionist's acquisition exclusions so they are not recommended or re-added through the app. Titles removed only via Plex or local disk are not added to that exclusion list. The owner sees a scrollable summary of files, folders, and storage freed.

```bash
# Index-only purge delete (undoable) — omit mode or use "full" for disk remove
curl -s -X POST http://localhost:8788/api/library/purge-candidates/delete \
  -H 'Content-Type: application/json' \
  -d '{"rating_keys":["RATING_KEY"],"mode":"index"}' | python3 -m json.tool

# List recent index-only grooming actions (most recent first)
curl -s http://localhost:8788/api/admin/grooming/actions | python3 -m json.tool
# → {"actions": [{"id": "…", "action_type": "purge_delete", "item_count": 12,
#                 "summary": "Deleted 12 purge candidates (index only)", "undone_at": null}]}

# Undo one — restores the snapshotted index rows (not disk files)
curl -s -X POST http://localhost:8788/api/admin/grooming/actions/ACTION_ID/undo
```

Use the **Purge candidates & index undo** panel on **Admin → Library → Clean-up** for the same thing without a terminal.

**How it works / honest limits.** Undo restores Projectionist **index rows** from index-only purge deletes (title details, plot knowledge, and similarity links); regenerable derived data such as plot-similarity data is rebuilt by the normal scheduled tasks, so it is not snapshotted. Undo does **not** restore disk files or reverse a full purge — full remove already deleted media through Radarr/Sonarr or Plex. Once an action is undone it is marked `undone_at` and can't be undone twice.

### Collections & courses (publish a list to members)

Any curated list can become a members-visible **collection**, and an ordered **course** with a short note per step (e.g. a "Kurosawa 101" watch-through). Members can view what you publish; only the owner publishes. Members track course step progress on the published collection or course in **Library**.

- Create or open a list under **Lists**, set its kind to **course** if you want an ordered sequence, and use the owner **Course authoring** panel to reorder items and add a per-step note.
- Toggle **Publish** to make it visible to members under **Collections**; toggle it off to make it private again.

**Taking a course.** Open a course from **Lists** (your own, or one the household published):

- Titles are grouped into **modules**. Each module shows how many you've watched and a **Mark studied** button for when you've worked through it.
- Each title shows **Watched** or **In progress** from your own watch history (nobody else's), its note in full, **Play** or **Resume**, and **Discuss**, which opens chat with the course, the title and its note. If the conversation changes how you'd describe the title, the Curator offers to update the note in your own copy; it never edits a published course for everyone.
- The progress bar and **Continue course** sit at the top; Continue plays the next title you haven't finished.
- A course with no modules or notes shows **Ask the Curator to organize this course**, which asks the Curator to add both.

```bash
# Publish a list to members (owner-only)
curl -s -X PATCH http://localhost:8788/api/lists/LIST_ID \
  -H 'Content-Type: application/json' -d '{"visibility": "published"}'

# Add a step note and set its order
curl -s -X PATCH http://localhost:8788/api/lists/LIST_ID/items/ITEM_ID \
  -H 'Content-Type: application/json' -d '{"note": "Start here", "position": 1}'

# What members see
curl -s http://localhost:8788/api/collections | python3 -m json.tool
```

**How it works / honest limits.** Publishing sets a list's `visibility` to `published` and stamps `published_at`; the members read path (`GET /api/collections`) only ever returns published lists. Course sequencing reuses the existing item `position`; the `note` is per-step prose. Members can read published collections but cannot publish, reorder, or edit them.

### Weekly digest — "This week in your library"

Projectionist assembles an in-app **weekly digest** — new additions, library counts, knowledge coverage, open issues, and purge-candidate pressure — as a snapshot you can read on **Admin → Letters & alerts → Letters** (under More weekly work). **Admin → System → Health** links there. A scheduled `weekly_digest` task refreshes it once per weekly bucket; you can also **Generate now**.

Members who opt in under **You → Letters & alerts** also get a personalized **weekly newsletter** (inbox + email when mail is configured). Owners can push that newsletter early from **Admin → Letters & alerts → Letters** (the owner’s own **weekly household letter** is controlled on the same page) (just me / selected members / everyone opted in), or send a self-only copy from **You → Letters & alerts**. A separate **monthly collection-curation** update goes to owners on the same transport. Gap / watchlist **arrival** notifications fire when matching titles land in the library. Opt-in **enthusiast nudges** ride a weekly `enthusiast_nudge` task (same transport; requires `nudge_opt_in`). **Year in Review** rides late-December tease / early-January drop tasks (`year_in_review_tease`, `year_in_review_drop`) and tells each member once per note. Adults get it in the Inbox by default; email, and any delivery to Youth members, is opt-in; generate and drop backfill that member’s Plex play history for the calendar year (optional Tautulli when configured — never required). Members turn email on under **You → Letters & alerts**, and owners can generate a self-only test reel from **Admin → Letters & alerts → Year in review** (or **Generate my Year in Review** under **You → Letters & alerts**). The **member weekly For-you rail** rides the same weekly cadence (`member_weekly_rail`); owners can force a rebuild:

```bash
curl -s -X POST http://localhost:8788/api/admin/weekly-rail/generate | python3 -m json.tool
```

```bash
# Push the weekly newsletter now (owner session cookie required)
# scope: self | users | all — users also needs user_ids
curl -s -X POST http://localhost:8788/api/admin/weekly-newsletter/generate \
  -H 'Content-Type: application/json' \
  -d '{"scope":"all"}' | python3 -m json.tool

curl -s -X POST http://localhost:8788/api/admin/weekly-newsletter/generate \
  -H 'Content-Type: application/json' \
  -d '{"scope":"self"}' | python3 -m json.tool

# Generate + notify your own Year in Review (owner session)
curl -s -X POST http://localhost:8788/api/admin/year-in-review/generate \
  -H 'Content-Type: application/json' \
  -d '{"scope":"self","notify":true}' | python3 -m json.tool

# Watch-tracker health (no titles / identity keys)
curl -s http://localhost:8788/api/admin/watch-tracker/status | python3 -m json.tool

curl -s -X POST http://localhost:8788/api/admin/weekly-newsletter/generate \
  -H 'Content-Type: application/json' \
  -d '{"scope":"users","user_ids":["USER_ID_1","USER_ID_2"]}' | python3 -m json.tool
```

Weekend / holiday **Seasonal picks** on Explore prefer anniversary-scanner rows when available (no calendar connector).
```bash
# Read the latest digest (owner-only)
curl -s http://localhost:8788/api/admin/weekly-digest | python3 -m json.tool

# Force a fresh snapshot for the current week
curl -s -X POST http://localhost:8788/api/admin/weekly-digest/generate
```

**How it works / honest limits.** The owner weekly digest remains an in-app snapshot keyed to a fixed 7-day bucket. Security notices for a new sign-in go to the owner’s inbox, and to that person by email when an address is set. Under **Admin → Letters & alerts → Owner alerts**, the owner chooses Email, Push, or Both for those notices. Member newsletters and arrival alerts reuse the shared notification inbox; email only sends when **Admin → Letters & alerts → Email & push** is enabled and the member has opted in. On-demand newsletter pushes still respect newsletter opt-in and each member’s inbox/email channel prefs — opted-out people are skipped, not forced.

### Email & push (SMTP + Resend)

Configure outbound mail under **Admin → Letters & alerts → Email & push**. Choose **SMTP** or **Resend**, set from-address / template fields (subject prefix, footer, logo URL), and use **Send test email**. Push the weekly newsletter early (yourself, selected members, or everyone opted in) under **Admin → Letters & alerts → Letters**, and generate a Year in Review test reel under **Year in review**. Secrets are stored in `settings.json` with mode `0600`, like other API keys.

```bash
# Inspect masked mail settings (owner session cookie required)
curl -s http://localhost:8788/api/settings | python3 -c "import sys,json; print(json.load(sys.stdin).get('mail'))"

# Test send (uses your notification email if to_email is omitted)
curl -s -X POST http://localhost:8788/api/admin/mail/test \
  -H 'Content-Type: application/json' \
  -d '{"to_email":"you@example.com"}'
```

**How it works / honest limits.** One provider is active at a time (`smtp` or `resend`). Empty password / API-key fields on save keep the previously stored secret. Without mail configured, notifications still appear in the in-app inbox.

**Links in email.** Newsletter, arrival, nudge, and Year in Review emails end with **See these in your inbox** and **Stop these emails**. The owner's house letter links to **Admin → Letters & alerts → Letters**. Invite emails name you as the inviter and say when the link expires. These links are absolute only when a household domain is set (`household_domain` in `settings.json`, which the Public Household setup writes). Without one, the email says to open Projectionist on your home network and turn mail off in **You → Letters & alerts**. Mail also carries a `List-Unsubscribe` header pointing at that page. It is not one-click: the reader signs in and flips the toggle, so no token ever sits in a URL.

### Apprise (Discord, Telegram, push, …)

Projectionist can fan out the same alerts through [Apprise](https://github.com/caronc/apprise) URLs.

- **Your own destinations (owner only):** under **You → Letters & alerts**, open **Your push destinations** and add a destination with the builder (Discord, Telegram, Slack, email, Pushover, Gotify, ntfy) or paste any Apprise URL. Use **Test** on a row to verify it.
- **Installation / household:** under **Admin → Letters & alerts → Email & push**, enable installation push URLs (and optional config / tag) for household-wide destinations. Members who opt into Apprise receive those. Empty URL/config fields on save keep the previously stored secrets.
- **Why members can't add URLs:** an Apprise URL makes the server open a connection to whatever host it names, including services on your LAN. Member accounts can't save or test Apprise URLs, and any URLs a member saved earlier are ignored at send time. Their inbox and email alerts are unchanged.

```bash
# Inspect masked Apprise settings (owner session cookie required)
curl -s http://localhost:8788/api/settings | python3 -c "import sys,json; print(json.load(sys.stdin).get('apprise'))"

# Test notify (uses saved install URLs/config, or pass urls override)
curl -s -X POST http://localhost:8788/api/admin/apprise/test \
  -H 'Content-Type: application/json' \
  -d '{}'

# Owner: test one personal destination URL (members get 403)
curl -s -X POST http://localhost:8788/api/auth/me/apprise/test \
  -H 'Content-Type: application/json' \
  -d '{"url":"json://localhost/hook"}'
```

**How it works / honest limits.** Apprise ships with the web extras (`pip install '.[web]'`). Email still uses Admin → Letters & alerts → Email & push; push does not replace SMTP/Resend. Without any URLs configured, inbox delivery is unchanged.

### Youth gate & access requests

Under **Admin → People → Youth**, set **Maximum content rating** (default `PG-13`). Youth-mode members never see empty/`content_rating` titles or anything above that max — browse, feeds, title detail, and chat cards all fail closed. Household accounts are **owner** or **member** (legacy guest rows map to member). Flag an account as Youth from **Admin → People → Members**.

**Above a Youth member's limit** stays **Hidden** unless you choose **Locked, can ask**. Locked shows a stub on Search and curator suggestions only: title, year, rating, dimmed art, and Ask. Title pages, play, trailers, and files stay closed. A Youth member asks; you get a Needs you row and answer **Allow once**, **Not this one**, or **Ask me later**. Allow once opens that title for that member for **24 hours**, **48 hours**, or **until watched**. Live exceptions are listed on the same page and can be taken back. Unrated library titles still stay hidden.

Turning **Set Youth mode** on for an existing account opens a confirm dialog. On confirm, that member gets an inbox notice and the change lands in **Admin → System → Health → Security log** (who, when, which account). Turning it off needs no confirm. The same rule holds over HTTP: `PATCH /api/users/{id}` with `{"is_youth": true}` returns **409** unless the body also carries `"confirm_youth": true`, and nothing changes.

Two more Youth settings live on **Admin → People → Youth**:

- **Let the curator remember things for Youth accounts** (`youth.memory_enabled`, default off). Off means the curator neither reads nor saves memory for Youth accounts: no memory notes in the prompt, no memory tools, and ratings or preference signals don't add personal notes. On means **Admin → People → Youth** can review notes saved after an account entered Youth mode. Memory from before Youth mode is never shown, even after you turn this on.
- **Youth chat model** (`youth.chat_route`): `none` (default) or `local`. With `none`, Youth chat makes no model call and shows a short explanation. With `local`, set **Local model address** (`youth.local_base_url`, an OpenAI-compatible `/v1` URL such as `http://ollama:11434/v1`) and **Local model name** (`youth.local_model`). The address must be a private IP, `localhost`, a container name, or a `.local` / `.lan` / `.home.arpa` / `.internal` host. Anything else is refused and Youth chat explains that it is not set up. Youth chat never falls back to the household model, and with a local route its library search uses on-box embeddings, not the household embedding endpoint.

```bash
# Inspect current youth gate (owner session cookie)
curl -s http://localhost:8788/api/settings | jq '.youth'

# Turn Youth mode on for an existing account (owner; confirm is required)
curl -s -X PATCH http://localhost:8788/api/users/USER_ID \
  -H 'Content-Type: application/json' \
  -d '{"is_youth":true,"confirm_youth":true}'

# List pending Projectionist access requests (not Seerr)
curl -s http://localhost:8788/api/admin/access-requests?status=pending

# Approve → creates a one-time /join invite (share the returned token/URL)
curl -s -X POST http://localhost:8788/api/admin/access-requests/REQUEST_ID/approve \
  -H 'Content-Type: application/json' \
  -d '{"role":"member","is_youth":false,"allowed_methods":["plex","local"]}'

# Or create an invite directly
curl -s -X POST http://localhost:8788/api/admin/invites \
  -H 'Content-Type: application/json' \
  -d '{"role":"member","allowed_methods":["plex","oidc","local"]}'
```

### Invites & access requests

Household join is **invite-only by default** when multi-user is on. Create invites (or approve requests) under **Admin → People → Invites & requests** — choose role, Youth mode, and allowed sign-in methods, then copy the `/join?token=…` link (email is sent when Mail is configured and an address is present). **Their Plex user** picks who on the Plex server this person is. A user already linked to another member is shown and cannot be picked. **No Plex user** lets them connect one later. Connecting later cannot replace the owner’s pick. Revoke unused invites from the same page.

Visitors can still submit **Request access** on `/login` (`POST /api/access-requests`). Approvals notify you via the inbox (`access-request` kind) and email when mail is configured. Denying a request soft-blocks that email (and any known identity) from redeeming later invites. Seerr stays for post-member *media* requests only.

To restore pre-1.26 LAN-open auto-provision (any reachable Plex/SSO identity becomes a member), enable **Open auto-provision** under Admin household settings (`features.open_auto_provision`), or turn off **Require invite** (`features.invite_only`).

### Member accounts — role changes and password resets

The members table on **Admin → People → Members** confirms before it does anything destructive or hard to undo: changing a member's role (especially promoting to owner) and removing a member both open a confirm dialog first, naming who and what before you commit.

For a member who signed in with a username and password (not Plex or SSO) and is locked out, **Reset password** on that member's row sets a new password for them without needing their old one. They are signed out of every existing session the next time they load the app, the same as if they had changed their own password.

```bash
# Owner session cookie required; 400 for Plex/SSO accounts (nothing to reset)
curl -s -X POST http://localhost:8788/api/users/USER_ID/reset-password \
  -H 'Content-Type: application/json' \
  -d '{"new_password":"a-new-shared-secret"}'
```

### Owner recovery

If you are the owner and forgot your Projectionist password, you recover from the container, not the login page. Projectionist has no email reset and no recovery key.

**Worked example.** You made the owner account in the setup wizard with the username `will`, and you can't remember its password.

1. Set two environment variables on the container (Unraid: edit the container template; Compose: the `environment:` block):

   ```yaml
   environment:
     PROJECTIONIST_OWNER_USERNAME: will              # your owner username, exactly
     PROJECTIONIST_OWNER_PASSWORD: a-new-long-password  # 8+ characters
   ```

2. Restart the container. At startup Projectionist finds the owner named `will` and sets its password to the new one. The Security log records a password reset with method `env`.
3. Sign in as `will` with the new password.
4. Remove `PROJECTIONIST_OWNER_PASSWORD` afterward if you don't want the container to keep resetting it on every restart. Leaving it set is also fine: it stays the owner's password.

**How it works / honest limits.**

- The username must match an existing **owner** account. If it matches nobody and an owner already exists, nothing changes. **Admin → Home → Needs you** then shows *"Owner password from the container didn't apply"*, and the container log has a warning.
- If it matches a **member**, that member is not promoted while another owner exists.
- An owner who signs in only with Plex or SSO has no Projectionist password. Recover that account through Plex or your SSO provider. If that account is gone for good, a second owner (if you made one) can promote someone from **Admin → People → Members**.
- If no owner exists at all, a fresh sign-in can't claim the server. Set `PROJECTIONIST_OWNER_PASSWORD` and restart. The lock page asks for that passcode, then setup creates the owner. The next login does not become owner. See [Configuration](https://github.com/romwil/projectionist/blob/main/docs/CONFIGURATION.md).

### Memory & privacy controls (owner)

Members have no export or delete button yet. Each signed-in account can export or purge part of its own data through the API; an owner can't run it for someone else.

```bash
# Export the signed-in account (JSON). Use that account's session cookie.
curl -s -b 'curatorx_session=YOUR_SESSION' \
  http://localhost:8788/api/me/memory > my-projectionist-export.json

# Permanently delete the same set: private notes, chat threads and messages,
# saved pages, preference facts, mapped watch evidence, and activity counts.
curl -s -b 'curatorx_session=YOUR_SESSION' -X DELETE \
  http://localhost:8788/api/me/memory
```

**Honest limits.** Export and purge cover the same set, but it is not everything. The export leaves out the profile, watchlist, lists, reviews, inbox, and taste profile, and the Markdown format lists thread titles without messages. Removing an account in **Admin → People → Members** runs the purge, then deletes the profile and everything tied to it. Reviews, rating prompts, pending confirmations, the join request, invite emails, the avatar file, shared repository insights, and the security log stay. So do existing backups. The full table is in [Privacy](/privacy#export-and-removal-exactly). For **Youth-mode** accounts only, an owner may review that account's memory for moderation from the **Admin → People → Youth** dashboard, which lists Youth-flagged accounts and the notes saved since each entered Youth mode (Youth memory is off by default, so this is often empty). The same data is available over HTTP (`GET /api/users/{id}/memory`, owner-only); adult member memory is not readable in the app, and the endpoint fails closed — it returns memory only for accounts actually flagged Youth, and only notes saved since that account's Youth mode started. Turning Youth mode on for an adult account needs a confirm, tells them, and is written to the security log; it never opens what the curator remembered before. Full data map: [Privacy](/privacy).

### LLM vs free sources

Chat needs an LLM (or Ollama). Library sync, facts from Wikidata, motifs from existing text, keyword→theme mapping, and neighbor materialization do **not** require inventing plot with GPT. Prefer free layers first — details in the [knowledge guide](CURATOR_KNOWLEDGE.md#what-requires-llm-vs-free-sources).

### Long synopsis (Wikipedia by default)

Wikipedia is the default long-synopsis source because it's free, needs no API key, and deepens plot text without an LLM. Fresh installs start trickle-filling automatically (first-start bootstrap may run `long_synopsis_enrichment` once if it has never run).

```jsonc
// {DATA_DIR}/settings.json
{
  "long_synopsis_source": "wikipedia"  // default | "omdb" | "auto" | "off"
}
```

- Default is already `wikipedia` when the setting is missing/unset.
- To stop the trickle, set `long_synopsis_source` to `off` (or `PROJECTIONIST_LONG_SYNOPSIS_SOURCE=off`). Empty / `none` / `disabled` also disable it.
- For OMDb (or `auto` fallback), set `omdb_api_key` / `OMDB_API_KEY` and `long_synopsis_source` to `omdb` or `auto`.
- Themes: `keyword_theme_tagging` needs no key. Themes can enrich title knowledge and connection explanations once the task has run.

**First-start bootstrap:** after the idle scheduler starts, never-run foundational tasks (`metadata_enrichment` if backlog, `summary_motifs`, `keyword_theme_tagging`, synopsis when enabled, embeddings only if the store is empty) run once in sequence so coverage doesn't wait days. See [CURATOR_KNOWLEDGE.md](CURATOR_KNOWLEDGE.md#first-start-idle-bootstrap).

### Researching a specific title

When you ask for more plot, cast, crew, or context, the curator can use configured official media APIs rather than guessing from a thin local card: Wikidata for facts and credits, Wikipedia for plots and background, TVmaze for series (none needs a key), and optional OMDb or TVDB when the owner configures their keys. It reports which sources answered and what remains unavailable. Answers that used Wikipedia link the page they came from. This is media research — not general-purpose open-web browsing or HTML scraping.

Research it has done before is kept in a **persistent, source-cited knowledge store**. Before saying it has nothing, the curator checks what it already knows about a title, person, or company, and refreshes that knowledge when it's gone stale. It cites its sources in the reply.

### MCP (external tools)

Projectionist can expose your **indexed library** to external tools over MCP, gated by which key is presented:

| Key | Typical env | Purpose |
|-----|-------------|---------|
| Privacy MCP key | `PROJECTIONIST_MCP_API_KEY` | Read-oriented library intelligence with a **public content** schema |
| Full / in-stack MCP key | `PROJECTIONIST_MCP_FULL_API_KEY` | Deeper internal fields + confirm-gated *arr propose tools for trusted LAN automation |

Generate/rotate both in **Admin → System → Advanced** (or set the env vars); the keys must differ. Privacy mode never exposes `X-Plex-Token` media URLs, `rating_key`, or secrets. Details and the exposure model: [MCP.md](MCP.md) and [Privacy](/privacy).

## Lobby Theater (owners)

**Lobby Theater** is a second HTTP listener for wall-mounted kiosks — not part of the main SPA on `:8788`. It shows live Plex **now playing** when sessions exist; otherwise an idle **now available** poster carousel sourced from your indexed library.

**Off until you turn it on.** A fresh install does not listen on the theater port. Turn on **Enable lobby display** under Admin → Live & Lobby → Lobby screen, save, and restart the container; the theater port opens on the next start. `PROJECTIONIST_THEATER_DISABLE=1` keeps it closed regardless.

**Tune (Admin → Live & Lobby → Lobby screen):** orientation, audience filter, idle mode (`empty` vs `now_available`), multi-poster layout, header mode (dynamic feed labels vs static text), and rotate interval. Save persists to `settings.json`; once the theater is listening, the watcher picks up changes on the next tick.

**Open the kiosk:** `http://<host>:8791/` (default theater port — map it LAN-only in Docker/Unraid). Add a feed for the idle deck:

| Feed | URL example |
|------|-------------|
| Recently added (default) | `/?feed=recently_added` or `/` |
| Recently released | `/?feed=recently_released` |
| Trending / popular | `/?feed=trending` or `/?feed=popular` |

When `header_mode` is **dynamic**, idle boards show **RECENTLY ADDED**, **RECENTLY RELEASED**, or **TRENDING**; **now playing** always shows **NOW PLAYING**. With **static** header mode, the top plate shows your custom label (e.g. venue name) and the active feed or **NOW PLAYING** appears as a caption at the bottom of the poster, above the progress bar when something is playing.

**Security:** Theater routes are unauthenticated but **LAN-gated** (RFC1918 / loopback / Docker bridge). Never expose `:8791` on a public VIP or through Cloudflare/NPM. See [SECURITY.md](SECURITY.md).

**Ops notes:** Multiple kiosks with different `?feed=` values share one Plex poll per watcher tick; poster responses use ETag/304 and a shared cache under `{DATA_DIR}/theater-poster-cache`. Maintainer rollout: [docs/ops/HOST.md](ops/HOST.md).

---

## Live channels (owners)

Live turns your library into always-on channels that household members watch in Projectionist **[Live](/live)** (Guide / Watch / Weather). With **Live Studio** on, each channel’s programme is kept about 14 days ahead. Playback uses the same library Play path as `/watch`. If you already have antenna / HDHomeRun Live TV in Plex, keep it; that stack stays yours.

**Guide length.** With **Live Studio** on, each channel’s programme is kept about 14 days ahead. Later slots stay titled instead of **Unknown Airing**, and playback does not end just because the evening slice ran out. If Live Studio is off, the older schedule still fills about a week and rolls when fewer than two days remain. If the library really has only one playable item, that title still repeats.

**Turn it on and program a channel (Admin → Live & Lobby → Channels):**
1. **Turn on Live.** Use the **Live channels** switch; you can turn it off any time and your channels are kept.
2. **Turn on Live Studio** if it is off. Today’s channels come across with the same numbers and names. The Board then lists every channel.
3. **Make a channel.** Press **New channel** and name it, or **Ask the curator for a channel** with one sentence. Open the channel. **Pool** is what it may play: **Lists**, **Shows**, **Collections**, **Movies by filter**, **Recently added**, or **Ask the curator**, with order **In order**, **Rotate**, **Shuffle**, or **Newest**. **Schedule** is the week. **Programme** is what will actually air; **Rebuild** fills it again. **Look & health** holds station IDs, that channel’s filler and breaks, who can watch, and viewing. Titles in your **NoLive** Plex collection are skipped during channel fill (the skip list is on **Filler & station IDs**).
4. **Go on air.** The channel appears on **[Live](/live)**. Drag channels on the Board to reorder them; the number follows the order. **Rebuild all** rebuilds every channel on air and leaves the next 6 hours and anything pinned.

**Holiday shelves.** Explore’s seasonal shelves are edited on **Admin → Live & Lobby → Holidays & seasons**, not under the channel board. Live links there and keeps channel settings. **Ask the curator** (later **Ask the curator to redo**) proposes a theme and a mix — Classic, Family, New this year, Deep cut, and one After bedtime — each with a short note and why it matched. Nothing replaces the shelf until you **Use this shelf**. **Redo** asks again. **Keep the current shelf** leaves the shelf alone. A pick with an empty note does not ship. Youth members do not see After bedtime. Drag a card, or use **↑ / ↓**, to reorder. **Not a fit** keeps a title off the next proposal. **+ Add a title from the library** puts one at the front. The theme shows on the Explore rail header. The other tabs on the same page are **Dates**, **On Live**, and **Matching**.

**Filler & station IDs.** The ready check, **Filler between shows**, gap fill, **Skip titles in this collection** (default NoLive), and captions for new channels live on **Admin → Live & Lobby → Filler & station IDs**. Weather Channel music lives on **Weather Channel**. Setup no longer asks for a separate broadcast address, image, or API key, and it does not start another container or rebuild a Plex tuner.

**Preroll bumpers (Play + Live):** Bind a host folder of short videos at `/preroll` — the maintainer host default `/mnt/user/data/media/preroll`. Unraid CA / Compose / `rollout.sh` all accept `PROJECTIONIST_PREROLL_MEDIA`. **Admin → Watching → Before the film** turns Play pre-rolls on or off, picks the whole folder or one subfolder, and can let members skip. **Admin → Live & Lobby → Filler & station IDs → Before films on Live** is a separate switch and clip choice. Each movie play from the beginning draws a random video from that library. Live draws one only when the guide says a movie is starting now or about to air (within a few minutes); a show or a movie already underway does not. **Between programs** uses commercials or a named slate, not a bumper. Bumpers do not show a title. Each browser picks on its own (there is no shared bumper clock). If a Live bumper never starts or freezes on the first frame, it times out and the lineup continues; channel controls stay above the overlay. Missing folder, empty folder, unreadable clips, or the switch off → the picture starts with no bumper (HTTP 204). Health and Admin Home say so when Play pre-rolls are on and no clip can be read.

**Weather place:** Household default is `PROJECTIONIST_WEATHER_PLACE` / `PROJECTIONIST_WEATHER_LAT` / `PROJECTIONIST_WEATHER_LON`. Anyone can override it from the Weather Channel (**Change place**) or **You → Profile**. Search accepts a ZIP, city and state, or city and country and calls Open-Meteo geocoding once (see Privacy). Saving stores the label and coordinates on that user’s profile. Later forecasts reuse those coordinates.

**Weather Channel music:** Admin → **Live & Lobby → Weather Channel**. Type a folder this container can see, or pick one in the browser. Narration, webcams, and headlines are on the same page. Tracks play in random order. The page shows the server’s own note when the folder is missing or empty. **Shared in** marks Docker bind mounts (for example `/preroll`, `/movies`, `/tv`, and any other mount the process can detect). The browser does not offer the rest of the container filesystem. When the folder is unset or empty, the channel says so and plays the forecast without music.

**Weather headlines:** On that same Weather card, **Show headlines** is on until you turn it off. Off removes the headlines board and stops the news fetches. **Youth members can see headlines** is off until you allow it. Local headlines stay a news search for the place. An owner-chosen feed list is not available yet.

**Break length.** On **Filler & station IDs**, set **Gap fill (minutes)** toward :00/:30 cuts; **0** means back-to-back. After a library sync, channels refill automatically when **Rebuild channels after a library sync** is on. Per-channel mid-programme breaks are on that channel’s **Look & health** (see Live Studio below).

While a Live job is running, a sticky rail says what is working and other mutating Live buttons stay off — you can still refresh status and edit forms.

### Live Studio (owners)

With **Live Studio** on (Admin → Live & Lobby → Channels), each channel has a Studio page: **Pool**, **Schedule**, **Programme** and **Look & health**. Clients read the contract in [LIVE_STUDIO_API.md](LIVE_STUDIO_API.md).

**Between programmes** (Look & health), all off until you turn them on:

- **Station IDs.** The channel's card (logo or initials, name, what's next) for 5 seconds before each programme, or once an hour.
- **Filler.** The filler folders this channel uses, and **Trailers** from your preroll folder. With Filler off, gaps show an up-next card.
- **Breaks.** **Light** (about one a half hour, a minute long, programmes of 20 minutes or more) or **Classic TV** (about every 9 minutes, two minutes long). No break in the first or last 3 minutes; the first falls after the intro when the episode has one. Changes apply to airings built after them; **Rebuild** to apply them now.

**Who can watch.** **Everyone**, or **Chosen members**. A member who isn't chosen doesn't see the channel in the guide and gets no notes about its specials. Owners always see every channel; youth members also need a youth-safe channel.

**Viewing.** For the last 30 days: who watched, at what hours, how many stayed for the next programme, which part of the day loses the most viewers, and the most-watched programmes. It counts each member's first tune into a programme, kept 90 days ([PRIVACY.md](PRIVACY.md)).

**Logos.** A channel without an uploaded logo gets one drawn for it, so the guide and the Apple apps always show a logo.

### Antenna (owners)

**Admin → Live & Lobby → Antenna** connects a network tuner so its broadcast channels play in Live. Turn on **Antenna channels** on that page first. Nothing records, and nothing leaves your network unless you turn on one of the outside services below.

**Set it up (about five minutes):**

1. **Find a tuner.** Projectionist searches your network and lists what answers: HDHomeRun tuners, and servers that speak the HDHomeRun language (Threadfin, Dispatcharr, xTeVe). In Docker's default bridge networking the broadcast search can't see your LAN, so it sweeps a network range instead; enter yours (for example `192.168.1.0/24`) if it doesn't guess right. You can always **Add by address**, **Add an M3U source** (a playlist plus an optional XMLTV guide), or **Add Tvheadend** (address, user name and password) for USB, PCIe and DVB tuners Tvheadend runs.
2. **Adopt.** Projectionist saves the tuner and names it; rename it under **More**.
3. **Scan channels.** HDHomeRun and Tvheadend tuners scan for broadcast channels (3–6 minutes). A scan uses every tuner on the device, so anyone watching antenna TV on it is stopped first. You get a notification with what it found.
4. **Choose channels.** New main and HD channels start on; subchannels (`.2`, `.3`, …) start off so a scan doesn't add a dozen shopping channels. Turn channels on or off, rename them (click the name), and give them a logo (click the logo tile: upload an image or paste a link). **Turn on all HD** and **Turn off subchannels** do it in bulk. A scan never changes your names, numbers or logos.
5. **Add a guide.** Every antenna channel gets the station's own broadcast guide (PSIP) with no setup, usually a day or two ahead. For a fuller guide, add Schedules Direct (about 14 days, a paid subscription), the HDHomeRun guide (with a SiliconDust DVR subscription), or an XMLTV address from a grabber you run yourself. Tvheadend and M3U sources bring their own guide address.

**Keep an eye on it.**

- **Tuner card.** Online or offline (and since when), how many tuners are in use and on which channels, the live signal and quality on each busy tuner, and firmware updates. **More → Check now** asks the tuner straight away.
- **Notifications.** You get a notification when a tuner has been offline for 15 minutes (and when it's back), when a channel loses its signal, and when a scan finishes. They go to your inbox (and Apprise, if you use it), never email.
- **Failover.** If two tuners carry the same channel and one drops mid-show, the stream moves to the other without stopping anyone. An offline tuner is skipped when someone tunes.
- **Streams.** The Streams panel lists every antenna stream: channel, tuner, who's watching (at home or away, and at which quality), how long it's been on, and ffmpeg's log, with **Stop**. It also shows encoders in use against the limit.
- **Guide refresh.** The Antenna page says when the guide last refreshed and when the next run is due. It runs every 6 hours on its own; **Refresh now** on the Guide card still works.
- **Youth.** A programme above a Youth account’s rating stays hidden. **Admin → People → Youth** chooses whether unrated antenna programmes play.
- **Home network.** Extra ranges that count as home, and whether a tuner on a public address may be adopted, live on **Admin → System → Network**.
- **Motion.** **Balanced** (30 frames a second) suits news and most shows. **Full motion** (60) is smoother for sports and costs about twice the CPU. New streams use the choice.
- **Health.** [Health](/health) has an Antenna line: tuners online and how far the guide runs.

**How it works.** Browsers can't play broadcast video (MPEG-2 with AC-3 audio), so every antenna stream is transcoded to H.264 on this server. One tuner read feeds everyone on that channel, and each quality in use (High 720p, Medium 540p, Low 360p) is one encoder. Software encoding takes about two CPU cores per stream, so the default is 2 encoders at once; raise `max_concurrent_streams` only if the host has the headroom. Viewers away from home share an upload budget (10 Mb/s by default) and each member can watch 2 antenna channels away at once.

```json
{
  "live_ota": {
    "max_concurrent_streams": 2,
    "profile": "balanced",
    "remote_upload_budget_mbps": 10,
    "lan_cidrs": ["192.168.50.0/24"]
  }
}
```

Those keys live in `settings.json`; every one is listed in [CONFIGURATION.md](CONFIGURATION.md#live-antenna). `lan_cidrs` adds ranges that count as home (for example a second VLAN). Behind a reverse proxy or tunnel, don't cache or buffer `.m3u8` playlists ([DOCKER.md](DOCKER.md#live-antenna-tuners-and-networking)).

**Honest limits (Antenna).** No DVR, no start-over, no pause beyond a few seconds. Encrypted ATSC 3.0 channels and ATSC 3.0 AC-4 audio can't play. Hardware encoding isn't used yet. Projectionist reads the tuner itself; it doesn't set up Plex Live TV or emulate an HDHomeRun for Plex. Drivers and how to add one: [LIVE_OTA_DRIVERS.md](LIVE_OTA_DRIVERS.md).

**Honest limits.** Projectionist does not attach HDHomeRun / XMLTV devices to Plex or rebuild Plex Live TV tuners. If a station won’t play, open the channel in Live Studio, **Rebuild**, and confirm the title still has a playable Plex rating key.

---

## Not in product (Phase 6 leftovers)

Gift queue, trust diary, and Admin House seasonal veto/preview are **parked** — they are not household doors. See [DELIGHT-WISHLIST.md](DELIGHT-WISHLIST.md#parked-inventory-do-not-resurrect-as-the-plan). Living product sequencing lives in [PRODUCT.md](PRODUCT.md); living delight sequencing lives in the wishlist’s persona roadmap.

---

## Related documentation

| Doc | Audience |
|-----|----------|
| [PRODUCT.md](PRODUCT.md) | Surface map, SWOT, top 10, parked Live non-goals |
| [CURATOR_KNOWLEDGE.md](CURATOR_KNOWLEDGE.md) | Why / what / how of library knowledge |
| [ONBOARDING.md](ONBOARDING.md) | First-run wizard & sync |
| [WEB_UI.md](WEB_UI.md) | Routes & chat features |
| [FAQ.md](FAQ.md) | Short Q&A |
| [PRIVACY.md](PRIVACY.md) | What's stored, what leaves the box, export/purge |
| [ARCHITECTURE.md](ARCHITECTURE.md) | Scheduler & Explore APIs |
| [DATA_MODEL.md](DATA_MODEL.md) | Tables & provenance |
| [CONFIGURATION.md](CONFIGURATION.md) | Settings reference |
| [DOCS_STYLE.md](DOCS_STYLE.md) | How these docs are written |

