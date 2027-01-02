/** Rooms, Play in…, and the live-channel remote. The room list is names only. */

export type RoomRow = {
  id: string;
  name: string;
  kind: string;
};

export type SendTarget = {
  id: string;
  label: string;
  kind: string;
  shared_screen: boolean;
  own: boolean;
  group: string;
  starts_now: boolean;
  waits_for_play: boolean;
  is_youth: boolean;
  above_limit: boolean;
  needs_accept: boolean;
};

const KIND_ORDER: Record<string, number> = { tv: 0, mac: 1, iphone: 2, ipad: 3 };

export function sendTargetRows(payload: { targets?: unknown } | null | undefined): SendTarget[] {
  const rows = Array.isArray(payload?.targets) ? payload.targets : [];
  const targets: SendTarget[] = [];
  for (const row of rows) {
    if (!row || typeof row !== "object") continue;
    const item = row as Record<string, unknown>;
    const id = String(item.id || "").trim();
    const label = String(item.label || "").trim();
    if (!id || !label) continue;
    const kind = String(item.kind || "tv").trim().toLowerCase() || "tv";
    targets.push({
      id,
      label,
      kind,
      shared_screen: Boolean(item.shared_screen),
      own: Boolean(item.own),
      group: String(item.group || (item.own ? "yours" : "house")),
      starts_now: Boolean(item.starts_now),
      waits_for_play: Boolean(item.waits_for_play),
      is_youth: Boolean(item.is_youth),
      above_limit: Boolean(item.above_limit),
      needs_accept: Boolean(item.needs_accept),
    });
  }
  targets.sort((a, b) => {
    const house = Number(a.group === "yours") - Number(b.group === "yours");
    if (house) return house;
    const kind = (KIND_ORDER[a.kind] ?? 9) - (KIND_ORDER[b.kind] ?? 9);
    if (kind) return kind;
    return a.label.localeCompare(b.label);
  });
  return targets;
}

export function sendTargetHint(target: SendTarget) {
  if (target.above_limit) return "above her limit";
  if (target.starts_now) return "Starts now";
  return "Press Play there";
}

export function playInSentSentence(target: SendTarget, status: string, detail: string) {
  const said = String(detail || "").trim();
  if (said) return said;
  if (status === "queued_for_room") return "Sent to the room. It's up next; the host decides when.";
  if (status === "waiting") return "Asked. Waiting for a yes.";
  if (target.starts_now) return `Starting in the ${target.label}.`;
  return `Sent. Open Projectionist on ${target.label} within 10 minutes.`;
}

export function playInFailSentence(message: string) {
  const text = String(message || "").trim();
  if (/ran out|expired/i.test(text)) return "That send ran out. Send it again.";
  if (/removed/i.test(text)) return "That screen was removed.";
  if (/cannot play|above/i.test(text)) return "That title cannot play on that screen.";
  return text || "That screen cannot take this send.";
}

export type SessionClock = {
  position_ms: number;
  server_time_ms: number;
  state: string;
};

export function capabilityOn(payload: unknown, name: string) {
  const bag = (payload as { capabilities?: Record<string, unknown> } | null)?.capabilities;
  const raw = bag?.[name];
  const value = typeof raw === "number" ? raw : Number(raw || 0);
  return Number.isFinite(value) && value >= 1;
}

/** The household list is the screen's name. Playback fields are dropped. */
export function roomRows(payload: { rooms?: unknown } | null | undefined): RoomRow[] {
  const rows = Array.isArray(payload?.rooms) ? payload.rooms : [];
  const rooms: RoomRow[] = [];
  for (const row of rows) {
    if (!row || typeof row !== "object") continue;
    const item = row as Record<string, unknown>;
    const id = String(item.id || "").trim();
    const name = String(item.name || "").trim();
    if (!id || !name) continue;
    rooms.push({ id, name, kind: String(item.kind || "tv") });
  }
  return rooms;
}

export function joinSentence(status: string) {
  if (status === "pending") return "Waiting for a yes. Nothing about the film is shown yet.";
  if (status === "declined") return "Not now.";
  return "";
}

export function estimatePlayhead(
  positionMs: number,
  serverTimeMs: number,
  nowMs: number,
  state: string,
) {
  if (String(state || "") !== "playing") return Math.max(0, Math.floor(positionMs));
  const elapsed = Math.max(0, Math.floor(nowMs) - Math.floor(serverTimeMs));
  return Math.max(0, Math.floor(positionMs) + elapsed);
}

export function formatPlayhead(ms: number) {
  const total = Math.max(0, Math.floor(Number(ms) / 1000));
  const hours = Math.floor(total / 3600);
  const minutes = Math.floor((total % 3600) / 60);
  const seconds = total % 60;
  const ss = String(seconds).padStart(2, "0");
  if (hours > 0) return `${hours}:${String(minutes).padStart(2, "0")}:${ss}`;
  return `${minutes}:${ss}`;
}

export function playheadNow(clock: SessionClock | null, nowMs = Date.now()) {
  if (!clock) return 0;
  return estimatePlayhead(clock.position_ms, clock.server_time_ms, nowMs, clock.state);
}

export function openSessionBody(screenId: string, ratingKey: string) {
  return {
    screen_id: String(screenId || "").trim(),
    rating_key: String(ratingKey || "").trim(),
    level: "off",
  };
}

export type RemoteRole = "owner" | "guest" | "screen";

export function remoteRole(
  session: { owner_id?: unknown; guests?: unknown } | null | undefined,
  userId: string,
): RemoteRole {
  const id = String(userId || "");
  if (id && id === String(session?.owner_id || "")) return "owner";
  const guests = Array.isArray(session?.guests) ? session.guests.map(String) : [];
  if (id && guests.includes(id)) return "guest";
  return "screen";
}

/** Guests use the remote only after the starter allows it. */
export function mayUseRemote(role: RemoteRole, guestsMayRemote: boolean) {
  if (role === "guest") return Boolean(guestsMayRemote);
  return true;
}

export function transportCommand(command: "play" | "pause" | "skip" | "end", seconds = 0) {
  if (command === "skip") return { command, s: Math.trunc(seconds) };
  return { command };
}

export function sessionLiveUrl(sessionId: string, pageUrl = "http://127.0.0.1/") {
  const page = new URL(pageUrl);
  const protocol = page.protocol === "https:" ? "wss:" : "ws:";
  return `${protocol}//${page.host}/api/sessions/${encodeURIComponent(sessionId)}/live`;
}

/** A join link a guest can scan. The code stays off the session object. */
export function joinShareUrl(origin: string, roomId: string, code: string) {
  const base = String(origin || "").replace(/\/$/, "");
  const room = String(roomId || "").trim();
  const ticket = String(code || "").trim();
  if (!base || !room || !ticket) return "";
  return `${base}/settings/rooms?room=${encodeURIComponent(room)}&code=${encodeURIComponent(ticket)}`;
}

export function personInitial(name: string) {
  const text = String(name || "").trim();
  return text ? text.charAt(0).toUpperCase() : "";
}

/** The Youth hold, in the existing room wording. A ceiling is a rating, not a person. */
export function heldSentence(held: boolean, ceiling = "") {
  if (!held) return "";
  const limit = String(ceiling || "").trim();
  if (limit) return `Paused: this title is above the room's ${limit} limit.`;
  return "This room is paused for the rating limit.";
}

export type CaptionCue = {
  start_ms: number;
  end_ms: number;
  text: string;
};

export function captionCues(payload: unknown): CaptionCue[] {
  const rows = Array.isArray((payload as { cues?: unknown } | null)?.cues)
    ? (payload as { cues: unknown[] }).cues
    : [];
  const cues: CaptionCue[] = [];
  for (const row of rows) {
    if (!row || typeof row !== "object") continue;
    const item = row as Record<string, unknown>;
    const start = Number(item.start_ms);
    const end = Number(item.end_ms);
    const text = String(item.text || "").trim();
    if (!text || !Number.isFinite(start) || !Number.isFinite(end) || end < start) continue;
    cues.push({ start_ms: Math.max(0, Math.floor(start)), end_ms: Math.floor(end), text });
  }
  return cues;
}

export function cueAtPlayhead(cues: CaptionCue[], positionMs: number) {
  const at = Math.max(0, Math.floor(Number(positionMs) || 0));
  for (const cue of cues) {
    if (at >= cue.start_ms && at < cue.end_ms) return cue.text;
  }
  return "";
}

export function curatorNoteFrom(payload: unknown) {
  if (!payload || typeof payload !== "object") return "";
  const bag = payload as Record<string, unknown>;
  return String(bag.curator_note || bag.note || "").trim();
}

export type HerePerson = { id: string; name: string };

/** Initials for people already in the room. Unknown ids stay off the list. */
export function peopleHere(ids: string[], names: Record<string, string>): HerePerson[] {
  const seen = new Set<string>();
  const people: HerePerson[] = [];
  for (const raw of ids) {
    const id = String(raw || "").trim();
    if (!id || seen.has(id)) continue;
    seen.add(id);
    const name = String(names[id] || "").trim();
    if (!name) continue;
    people.push({ id, name });
  }
  return people;
}
