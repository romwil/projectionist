# Shared playback sessions

A playback session is a **room**, not a private stream: one screen plays, the person who started it owns the intent, and other devices can join — as a remote, as a handheld caption display, or as a companion that knows exactly where the film is.

**Status:** Shipped on server and web (`SES-001` through `SES-009` done; track levels and detours wait on [TRACKS.md](TRACKS.md), and push notifications wait on `NAT-006`). Item IDs (`SES-…`) are tracked in [docs/roadmap/](roadmap/README.md).
**Audience:** Developers / contributors; members and owners for the behavior.
**Related:** [PLAYBACK_ENGINE.md](PLAYBACK_ENGINE.md) · [TRACKS.md](TRACKS.md) · [TIMELINE.md](TIMELINE.md) · [NATIVE_CLIENTS.md](NATIVE_CLIENTS.md) · [PRIVACY.md](PRIVACY.md)

Jump to: [The idea](#the-idea) · [Home and away](#home-and-away) · [Roles](#who-is-in-a-session) · [What a guest can do](#what-a-joined-device-can-do) · [Realtime](#the-realtime-channel) · [Handheld captions](#handheld-captions) · [Privacy](#privacy-and-youth) · [Items](#roadmap-items)

---

## The idea

> **Friday night.** You start *Heat* on the living-room Apple TV from your phone. The phone becomes a rich remote. Your partner opens Projectionist on theirs and taps **Join Living Room** — they get captions in their hand without turning them on for the room. Twenty minutes in, you swipe up and ask your curator, “who was that in the car just now?” — and it already knows you are at 0:21:40.

A device at home and a device away from home do not share one origin. [Home and away](#home-and-away) is how a client learns both, while the playlist itself stays relative.

Three ideas carry that evening:

1. **The session is the unit.** Position, state, chosen tracks, and the interaction level belong to the session, not to a device. Any joined device reads the same truth.
2. **The initiator owns the intent.** Whoever started playback chose movie night or film class. They set the [track level](TRACKS.md#levels) and can change it mid-film. Guests never change what the shared screen shows.
3. **Every device can be a second screen.** Phones, tablets, and laptops join through the same API. The Apple apps are the first rich client, not the only one.

---

## Who is in a session

| Role | Who | Can |
|------|-----|-----|
| **Owner** (of the session) | The member who started playback — on the TV, by throw, or from a phone | Everything: transport, track level, captions on the big screen, end session, invite |
| **Guest** | A signed-in household member who joined | Remote transport (if the owner allows), handheld captions, their own private curator chat with the session’s time context |
| **Screen** | The device rendering the picture (Apple TV, a browser tab) | Plays the stream, renders big-screen overlays, reports position |

A session has exactly one screen. Moving playback to another screen is a **handoff**: `POST /api/sessions/{id}/handoff` keeps the id, position, and level, and the old screen can no longer read it. The capability `session_handoff` is `1`.

The household’s screens that can host are visible as **rooms** (“Living Room”) to every signed-in member (`GET /api/rooms`, **Settings → Rooms**): Apple TV, Mac, iPad, and a live browser tab. An iPhone joins; it does not host. *What is playing* in a room is visible only to the session owner and joined guests. Joining needs either the owner’s approval in the moment, or the code on the screen. A Youth member still asks first, even with the code. On the web, open `/remote` (`/rooms/{roomId}/remote` or `/remote/{sessionId}`) to use your phone or browser as a second-screen remote with handheld captions. **Play** starts the title here. **Play in…** sends it to another screen (`GET /api/devices/send-targets`). **Watch together here** makes this browser tab the screen (`POST /api/screens/tabs`).

---

## What a joined device can do

| Capability | Owner | Guest | Notes |
|------------|-------|-------|-------|
| Play / pause / seek / skip ±15 / 2× | ✓ | ✓ when the owner allows remote for guests | 2× on library titles only; Live keeps the guide clock |
| Change big-screen captions / audio | ✓ | — | Guests use handheld captions instead |
| Handheld captions | ✓ | ✓ | Per device; never changes the room |
| Track level (Off / Moments / Pop-ups / Class) | ✓ | — | See [TRACKS.md](TRACKS.md#levels) |
| Curator chat with “now” context | ✓ | ✓ (their own curator, private) | The question carries `session_id` + position; see [TIMELINE.md](TIMELINE.md#asking-about-now) |
| Detours (pause → clip → return) | ✓ starts / approves | sees on the big screen | Part of Class / Study tracks |
| End session / hand off | ✓ | — | |

---

## The realtime channel

Joined devices need sub-second state. Polling `GET /api/devices/me/intent` is right for a throw; it is wrong for a remote.

- **Transport:** a WebSocket per joined device at `/api/sessions/{id}/live`. The same commands are accepted at `POST /api/sessions/{id}/commands`. The socket sends the current state on connect. Every accepted command comes back as an event with `server_time_ms`, and every joined socket hears it. A browser socket must come from this household. A device key may join. The server rechecks the member’s role on every command.
- **Events (server → devices):** `state` (playing / paused / buffering / ended), `position` heartbeat (~1 s while playing, plus on every seek), `track` (current level, next cue id), `cue` (a [track cue](TRACKS.md#cues) is due), `detour` (start / end), `members` (who joined), `ended`.
- **Commands (device → server → screen):** `play`, `pause`, `seek {ms}`, `skip {s}`, `rate {1|2}`, `captions {id|off}`, `level {…}`, `detour.accept`, `end`. The server authorizes every command against the session role table above, then relays to the screen.
- **Clock:** events carry server time; devices estimate the playhead from the last `position` + elapsed time, so handheld captions and cue timing stay within a few hundred milliseconds of the picture.

---

## Handheld captions

A guest (or the owner) can read captions on their own device while the room watches clean.

- The device fetches the session’s caption feed at `GET /api/sessions/{id}/captions`. The cues are the household subtitle file. Language is per request. The room's caption command is unchanged.
- **How this works:** the cues are the same text the screen would use; nothing is generated per person. **Honest limit:** if the screen buffers, a device still has the file's clock and estimates the playhead from the live channel. The capability `session_captions` is `1`.

---

## Privacy and youth

- **Taste stays personal.** A guest’s curator chat in a session is the guest’s own conversation and memory, with the same rules as Chat today. The session owner never sees a guest’s questions.
- **Youth.** A session started by a Youth member carries the rating ceiling: track content, detour clips, and curator answers are Youth-safe. An adult guest joining a Youth session sees the session as it is; they do not loosen it.
- **A Youth member joining an adult’s session asks first** (decided 2026-11-18). A join code does not skip that ask. The owner sees **“<Name> wants to join. Approving limits this room to <ceiling>.”** with **Approve** / **Not now**. The approval is stored and shown in Settings → Room approvals. The web app can get a content-free notice; Apple push waits on the relay.
  - **Approve** tightens the whole session to the Youth member’s rating ceiling for as long as they are joined. If the title already playing is above that ceiling, playback pauses until the next title. The prompt can name the title and the rating, because the owner started it.
  - **Not now** declines the join. The Youth member sees a plain sentence and nothing about what is playing.
  - When the Youth member leaves, the ceiling stays until the next title.
- **No new exports.** Session state is ephemeral; position reporting continues to feed Continue Watching and the watch tracker exactly as library Play does today.

---

## Home and away

A device on the home network and a device somewhere else need different origins. The owner sets the away address — the public base URL — in **Admin → Household → Playback**. A signed-in `GET /api/features` publishes both:

```json
"addresses": { "home": "http://10.0.0.8:8788", "away": "https://films.example.com" }
```

Home is the origin of a request that arrived from the home network (a private address, loopback, a link-local address, or a `.local` / `.lan` / `.home.arpa` / `.internal` name). Projectionist remembers the latest one until the process restarts. Away is the owner’s address, or `""` until they set one. A signed-out client receives the capability and not the addresses.

```bash
curl -s -X PUT http://your-host:8788/api/network/public-base-url \
  -H "Authorization: Bearer YOUR_OWNER_CREDENTIAL" \
  -H "Content-Type: application/json" \
  -d '{"public_base_url":"https://films.example.com"}'
```

Engine playlist and segment URLs stay relative (`/api/playback/sessions/…`, `av/stream.m3u8`, `seg_0001.m4s`). The client joins them to the address it is using. The away address is never written into a playlist.

**How this works.** The capability `household_addresses` is `1` on every features response. The two strings are only on the signed-in payload. **Honest limit.** After a restart, home is empty until someone opens Projectionist on the home network. The away address is an origin: a path, a query, or a username in the URL is refused.

## The session object

A session belongs to the member who started it, on one screen. It carries a position, a state (`playing`, `paused`, `buffering`, `ended`), and a level (`off`, `moments`, `popups`, `class`).

```bash
curl -s -X POST http://your-host:8788/api/sessions \
  -H "Authorization: Bearer YOUR_CREDENTIAL" \
  -H "Content-Type: application/json" \
  -d '{"screen_id":"ROOM_ID","rating_key":"123","level":"off"}'
```

The starter can change the level, decide whether guests may use the remote, and end the session. The member signed in on the screen can read it and report position. A guest can read it after joining. Any other member gets 404, including the title. Starting another session on the same screen ends the previous one.

A member joins the room with `POST /api/rooms/{id}/join`. The code from `GET /api/sessions/{id}/code` (the starter, or the member signed in on the screen) joins at once. Without a code, the starter sees a request and answers `approve` or `not_now`. A declined member is not told what is playing. Guests may pause, seek, and play at double speed only after the starter allows the remote. They cannot change the level, the room's captions, or end the session.

**How this works.** The capability `session_object` is `1`. The capability `session_join` is `1`. **Honest limit.** The object is kept in memory and is gone after a restart. It does not by itself move the picture; the screen still plays the engine playlist. A wrong code stops answering after a few tries.

## Rooms

A room is a named screen in the household. Every signed-in member can read the list. Apple TV, Mac, and iPad can host. An iPhone is not a room. A live browser tab can host a room it starts; closing the tab ends that room. A removed screen is not a room.

```bash
curl -s -H "Authorization: Bearer YOUR_CREDENTIAL" \
  http://your-host:8788/api/rooms
```

```json
{ "rooms": [{ "id": "…", "name": "Living Room", "kind": "tv" }] }
```

The household owner, or the member signed in on that screen, can rename it with `PATCH /api/rooms/{id}` and `{"name": "Den"}`.

**How this works.** The capability `rooms` is `1`. `send_targets` is `1`. `browser_tab_host` is `1`. The list is only the name. A shared screen is one the household set up as a TV; the kind label alone does not make a screen shared. **Honest limit.** What is playing is not on this list. Play in… does not list a browser tab. A send never interrupts a Watch together: it queues, and the host decides. Sends expire after about 10 minutes. `GET /api/devices` stays own-only for members.

## Roadmap items

| ID | Item | Depends on |
|----|------|------------|
| SES-001 | Device credentials for phones and tablets (done with NAT-002). Every web sign-in path can end in a device credential | pairing (shipped) |
| SES-002 | Rooms registry (named screens per household) + visibility rules (done: `GET /api/rooms`, `rooms` is 1) | SES-001 |
| SES-003 | Session object (owner, screen, position, level) on top of engine sessions (done: `session_object` is 1) | ENG-003 |
| SES-004 | Realtime channel (`/api/sessions/{id}/live`), command authorization, clock model (done: `shared_sessions` is 1) | SES-003 |
| SES-005 | Join flow (owner approval or on-screen code) + guest permissions (done: `session_join` is 1) | SES-004 |
| SES-006 | Handheld captions (done: `session_captions` is 1) | SES-004, ENG-004 |
| SES-007 | Handoff between screens (same session, new screen) (done: `session_handoff` is 1) | SES-004 |
| SES-008 | Web client as a second screen (done: Settings → Rooms, Play in…, Phone Remote at `/remote`, `/rooms/:roomId/remote`, and `/remote/:sessionId`) | SES-005 |
| SES-009 | Youth join approval: owner notification, Approve tightens the session ceiling, Not now declines (done: `youth_join` is 1; push waits) | SES-005, TRK-003 |

## See also

- [TRACKS.md](TRACKS.md) — what plays *with* the film: Moments, Pop-ups (Booth Notes), Class / Study
- [TIMELINE.md](TIMELINE.md) — how “who is in the car?” is answered at a position
- [NATIVE_CLIENTS.md](NATIVE_CLIENTS.md) — device credentials and capability negotiation
