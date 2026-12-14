/**
 * Pure helpers for the Phone Remote screen (`remote-phone.html`).
 * Kept DOM-free so every helper is unit-testable with `node --test`.
 */
import type { RoomCommandName, RoomCommandResponse, RoomInfo, RoomNowPlaying, RoomStatus } from "../api/client";

const VALID_STATUSES = new Set<RoomStatus>(["playing", "paused", "idle", "offline"]);

function parseStatus(raw: unknown): RoomStatus {
  const value = String(raw || "").trim().toLowerCase() as RoomStatus;
  return VALID_STATUSES.has(value) ? value : "idle";
}

function parseNowPlaying(raw: unknown): RoomNowPlaying | null {
  if (!raw || typeof raw !== "object") return null;
  const obj = raw as Record<string, unknown>;
  const title = String(obj.title || "").trim();
  const ratingKey = String(obj.rating_key || "").trim();
  if (!title && !ratingKey) return null;
  const yearNum = Number(obj.year);
  const seasonNum = Number(obj.season_number);
  const episodeNum = Number(obj.episode_number);
  const volumeNum = Number(obj.volume);
  return {
    title: title || "Now playing",
    rating_key: ratingKey,
    media_type: obj.media_type ? String(obj.media_type) : undefined,
    year: Number.isFinite(yearNum) && yearNum > 0 ? Math.floor(yearNum) : null,
    subtitle: obj.subtitle ? String(obj.subtitle).trim() : null,
    show_title: obj.show_title ? String(obj.show_title).trim() : null,
    season_number: Number.isFinite(seasonNum) && seasonNum > 0 ? Math.floor(seasonNum) : null,
    episode_number: Number.isFinite(episodeNum) && episodeNum > 0 ? Math.floor(episodeNum) : null,
    episode_title: obj.episode_title ? String(obj.episode_title).trim() : null,
    poster_url: obj.poster_url ? String(obj.poster_url).trim() : null,
    position_ms: Math.max(0, Math.floor(Number(obj.position_ms || 0) || 0)),
    duration_ms: Math.max(0, Math.floor(Number(obj.duration_ms || 0) || 0)),
    server_time_ms: Number.isFinite(Number(obj.server_time_ms))
      ? Math.floor(Number(obj.server_time_ms))
      : undefined,
    state: obj.state ? String(obj.state) : undefined,
    subtitles_on: Boolean(obj.subtitles_on),
    volume: Number.isFinite(volumeNum) ? Math.max(0, Math.min(100, Math.floor(volumeNum))) : 100,
    muted: Boolean(obj.muted),
  };
}

export function normalizeRooms(payload: { rooms?: unknown } | null | undefined): RoomInfo[] {
  const rows = Array.isArray(payload?.rooms) ? payload.rooms : [];
  const rooms: RoomInfo[] = [];
  for (const row of rows) {
    if (!row || typeof row !== "object") continue;
    const item = row as Record<string, unknown>;
    const id = String(item.id || "").trim();
    const name = String(item.name || "").trim();
    if (!id || !name) continue;
    rooms.push({
      id,
      name,
      kind: String(item.kind || "tv"),
      status: parseStatus(item.status),
      session_id: item.session_id ? String(item.session_id) : null,
      started_by: item.started_by ? String(item.started_by).trim() : null,
      can_control: Boolean(item.can_control),
      now_playing: parseNowPlaying(item.now_playing),
    });
  }
  return rooms;
}

export function pickInitialRoomId(rooms: RoomInfo[], preferredId = ""): string {
  const wanted = String(preferredId || "").trim().toLowerCase();
  if (wanted) {
    const exact = rooms.find((room) => room.id.toLowerCase() === wanted);
    if (exact) return exact.id;
  }
  const active = rooms.find((room) => room.status === "playing" || room.status === "paused");
  if (active) return active.id;
  return rooms[0]?.id || "";
}

export function roomStatusLabel(status: RoomStatus): string {
  switch (status) {
    case "playing":
      return "Playing";
    case "paused":
      return "Paused";
    case "offline":
      return "Offline";
    default:
      return "Idle";
  }
}

export function roomStatusTone(status: RoomStatus): "ok" | "warn" | "err" | "mut" {
  switch (status) {
    case "playing":
      return "ok";
    case "paused":
      return "warn";
    case "offline":
      return "err";
    default:
      return "mut";
  }
}

export function formatClockMs(ms: number): string {
  const totalSec = Math.max(0, Math.floor((Number(ms) || 0) / 1000));
  const hours = Math.floor(totalSec / 3600);
  const minutes = Math.floor((totalSec % 3600) / 60);
  const seconds = totalSec % 60;
  const ss = String(seconds).padStart(2, "0");
  if (hours > 0) return `${hours}:${String(minutes).padStart(2, "0")}:${ss}`;
  return `${minutes}:${ss}`;
}

export function formatRemainingMs(positionMs: number, durationMs: number): string {
  const duration = Math.max(0, Number(durationMs) || 0);
  if (duration <= 0) return "";
  const remaining = Math.max(0, duration - Math.max(0, Number(positionMs) || 0));
  return `-${formatClockMs(remaining)}`;
}

export function scrubberPercent(positionMs: number, durationMs: number): number {
  const duration = Math.max(0, Number(durationMs) || 0);
  if (duration <= 0) return 0;
  const pos = Math.max(0, Math.min(duration, Number(positionMs) || 0));
  return Math.round((pos / duration) * 1000) / 10;
}

export function formatNowPlayingMeta(
  nowPlaying: RoomNowPlaying | null | undefined,
  startedBy?: string | null,
): string {
  if (!nowPlaying) return "";
  const parts: string[] = [];
  if (nowPlaying.subtitle) {
    parts.push(nowPlaying.subtitle);
  } else if (nowPlaying.year) {
    parts.push(String(nowPlaying.year));
  }
  const starter = String(startedBy || "").trim();
  if (starter) {
    parts.push(`started by ${starter}`);
  }
  return parts.join(" · ");
}

export function mapRemoteKeyToCommand(key: string): RoomCommandName | null {
  switch (key) {
    case "ArrowUp":
      return "up";
    case "ArrowDown":
      return "down";
    case "ArrowLeft":
      return "left";
    case "ArrowRight":
      return "right";
    case "Enter":
      return "ok";
    case "Backspace":
      return "back";
    case " ":
      return "toggle";
    default:
      return null;
  }
}

export function applyCommandResultToRoom(room: RoomInfo, result: RoomCommandResponse): RoomInfo {
  const nextStatus = result.status ? parseStatus(result.status) : room.status;
  if (nextStatus === "idle" && result.now_playing === null) {
    return {
      ...room,
      status: "idle",
      session_id: null,
      now_playing: null,
    };
  }
  const nextNowPlaying =
    result.now_playing !== undefined
      ? parseNowPlaying(result.now_playing)
      : room.now_playing
        ? {
            ...room.now_playing,
            position_ms:
              typeof result.position_ms === "number"
                ? Math.max(0, Math.floor(result.position_ms))
                : room.now_playing.position_ms,
            subtitles_on:
              typeof result.subtitles_on === "boolean"
                ? result.subtitles_on
                : room.now_playing.subtitles_on,
            volume:
              typeof result.volume === "number" ? result.volume : room.now_playing.volume,
            muted: typeof result.muted === "boolean" ? result.muted : room.now_playing.muted,
            state: result.state || room.now_playing.state,
          }
        : null;
  return {
    ...room,
    status: nextStatus,
    session_id: result.session_id !== undefined ? result.session_id : room.session_id,
    now_playing: nextNowPlaying,
  };
}

export function friendlyCommandFeedback(
  command: RoomCommandName,
  result: RoomCommandResponse,
): string {
  switch (command) {
    case "play":
      return "Playing";
    case "pause":
      return "Paused";
    case "toggle":
      return result.status === "paused" ? "Paused" : "Playing";
    case "seek-10":
      return "Back 10 seconds";
    case "seek+10":
      return "Forward 10 seconds";
    case "seek":
    case "seek_delta":
    case "skip":
      return typeof result.position_ms === "number"
        ? `Jumped to ${formatClockMs(result.position_ms)}`
        : "Position updated";
    case "subtitles":
      return result.subtitles_on ? "Subtitles on" : "Subtitles off";
    case "mute":
      return result.muted ? "Muted" : `Volume ${result.volume ?? 100}%`;
    case "volume_up":
    case "volume_down":
    case "volume":
      return `Volume ${result.volume ?? 100}%`;
    case "next":
      return result.now_playing?.title ? `Up next: ${result.now_playing.title}` : "Skipped to next";
    case "stop":
      return "Stopped playback";
    case "ok":
      return "Selected";
    case "back":
      return "Back";
    case "up":
    case "down":
    case "left":
    case "right":
      return `Moved ${command}`;
    default:
      return "Sent";
  }
}

export function friendlyCommandError(error: unknown, roomName?: string): string {
  const raw =
    error instanceof Error
      ? error.message
      : typeof error === "string"
        ? error
        : "";
  const cleaned = raw.trim();
  if (cleaned) return cleaned;
  return roomName ? `Could not reach ${roomName}.` : "Command could not be sent.";
}
