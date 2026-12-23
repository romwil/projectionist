import type { PlaybackAudioTrack } from "../api/types";

export type AudioTrack = PlaybackAudioTrack;

export const AUDIO_TRACK_KEY_PREFIX = "projectionist.audio_track.";

type StorageLike = {
  getItem?: (key: string) => string | null;
  setItem?: (key: string, value: string) => void;
  removeItem?: (key: string) => void;
} | null;

const LANGUAGE_LABELS: Record<string, string> = {
  en: "English",
  eng: "English",
  es: "Spanish",
  spa: "Spanish",
  fr: "French",
  fra: "French",
  fre: "French",
  de: "German",
  deu: "German",
  ger: "German",
  it: "Italian",
  ita: "Italian",
  ja: "Japanese",
  jpn: "Japanese",
  ko: "Korean",
  kor: "Korean",
  pt: "Portuguese",
  por: "Portuguese",
  zh: "Chinese",
  zho: "Chinese",
  chi: "Chinese",
  ru: "Russian",
  rus: "Russian",
  hi: "Hindi",
  hin: "Hindi",
  sv: "Swedish",
  swe: "Swedish",
  nl: "Dutch",
  nld: "Dutch",
  dut: "Dutch",
  pl: "Polish",
  pol: "Polish",
  da: "Danish",
  dan: "Danish",
  no: "Norwegian",
  nor: "Norwegian",
  fi: "Finnish",
  fin: "Finnish",
  tr: "Turkish",
  tur: "Turkish",
  ar: "Arabic",
  ara: "Arabic",
};

function defaultStorage(): StorageLike {
  try {
    return globalThis.localStorage;
  } catch {
    return null;
  }
}

export function formatAudioChannelLabel(channels?: number | null, layout?: string | null): string {
  const count = Number(channels || 0);
  if (count === 1) return "Mono";
  if (count === 2) return "Stereo";
  if (count === 6) return "5.1";
  if (count === 8) return "7.1";
  if (count > 2) return `${count} ch`;
  const raw = String(layout || "")
    .trim()
    .toLowerCase();
  if (!raw) return "";
  if (raw.includes("7.1")) return "7.1";
  if (raw.includes("5.1")) return "5.1";
  if (raw.includes("stereo") || raw === "2.0") return "Stereo";
  if (raw.includes("mono") || raw === "1.0") return "Mono";
  return String(layout || "").trim();
}

export function isCommentaryTrack(track: Pick<AudioTrack, "title"> | null | undefined): boolean {
  return /\bcommentary\b/i.test(String(track?.title || ""));
}

function resolveLanguageLabel(track: Pick<AudioTrack, "language" | "language_code">): string {
  const direct = String(track.language || "").trim();
  if (direct && direct.toLowerCase() !== "und" && direct.toLowerCase() !== "unknown") {
    const mapped = LANGUAGE_LABELS[direct.toLowerCase()];
    return mapped || direct;
  }
  const code = String(track.language_code || "")
    .trim()
    .toLowerCase();
  if (code && LANGUAGE_LABELS[code]) return LANGUAGE_LABELS[code];
  if (code && code !== "und") return code.toUpperCase();
  return "Unknown";
}

/**
 * Format an audio track label as `"Language · channels"` (e.g. `"English · 5.1"`,
 * `"Japanese · Stereo"`, `"English · 7.1"`), appending `" · Commentary"` when the
 * stream title indicates commentary.
 */
export function formatAudioTrackLabel(track: AudioTrack): string {
  const language = resolveLanguageLabel(track);
  const channels = formatAudioChannelLabel(track.channels, track.channel_layout);
  const base = channels ? `${language} · ${channels}` : language;
  if (isCommentaryTrack(track)) {
    return `${base} · Commentary`;
  }
  return base;
}

export function normalizeAudioTracks(
  rawTracks: unknown,
  selectedId?: string | number | null,
): AudioTrack[] {
  if (!Array.isArray(rawTracks)) return [];
  const wanted = selectedId == null ? "" : String(selectedId).trim();
  const out: AudioTrack[] = [];
  for (const item of rawTracks) {
    if (!item || typeof item !== "object") continue;
    const row = item as Record<string, unknown>;
    const id = String(row.id ?? row.index ?? "").trim();
    if (!id) continue;
    const selected = wanted ? id === wanted : Boolean(row.selected);
    const status = String(row.status || (row.ready === false ? "idle" : "ready"));
    out.push({
      id,
      index: typeof row.index === "number" ? row.index : undefined,
      language: String(row.language || "").trim(),
      language_code: String(row.language_code || "").trim(),
      channels: Number(row.channels || 0) || 0,
      channel_layout: String(row.channel_layout || "").trim(),
      codec: String(row.codec || "").trim(),
      title: String(row.title || "").trim(),
      default: Boolean(row.default),
      selected,
      needs_transcode: Boolean(row.needs_transcode),
      status,
      ready: row.ready == null ? status === "ready" : Boolean(row.ready),
    });
  }
  if (out.length > 0 && !out.some((t) => t.selected)) {
    const fallback = out.find((t) => t.default) || out[0];
    fallback.selected = true;
  }
  return out;
}

/** Local storage key scoped per member and title rating key. */
export function audioTrackStorageKey(memberId: unknown, ratingKey: unknown): string {
  const title = String(ratingKey ?? "").trim();
  if (!title) return "";
  const member = String(memberId ?? "").trim() || "device";
  return `${AUDIO_TRACK_KEY_PREFIX}${encodeURIComponent(member)}:${encodeURIComponent(title)}`;
}

export function loadSavedAudioTrack(
  memberId: unknown,
  ratingKey: unknown,
  storage: StorageLike = defaultStorage(),
): string {
  const key = audioTrackStorageKey(memberId, ratingKey);
  if (!key) return "";
  try {
    return String(storage?.getItem?.(key) || "").trim();
  } catch {
    return "";
  }
}

export function persistSavedAudioTrack(
  memberId: unknown,
  ratingKey: unknown,
  trackId: unknown,
  storage: StorageLike = defaultStorage(),
): string {
  const next = String(trackId ?? "").trim();
  const key = audioTrackStorageKey(memberId, ratingKey);
  if (!key) return next;
  try {
    if (!next) {
      storage?.removeItem?.(key);
    } else {
      storage?.setItem?.(key, next);
    }
  } catch {
    // localStorage unavailable
  }
  return next;
}

type HlsAudioTrackLike = {
  id?: number;
  name?: string;
  lang?: string;
  url?: string;
};

/**
 * Find the hls.js `audioTracks` index matching a server `AudioTrack`.
 */
export function matchHlsAudioTrackIndex(
  hlsTracks: ReadonlyArray<HlsAudioTrackLike> | null | undefined,
  target: AudioTrack,
  allTracks: ReadonlyArray<AudioTrack>,
): number {
  if (!Array.isArray(hlsTracks) || hlsTracks.length === 0) return -1;
  const marker = `/audio/${encodeURIComponent(target.id)}/`;
  const byUrl = hlsTracks.findIndex((t) => String(t?.url || "").includes(marker));
  if (byUrl !== -1) return byUrl;
  const rawMarker = `audio/${target.id}/`;
  const byRel = hlsTracks.findIndex((t) => String(t?.url || "").includes(rawMarker));
  if (byRel !== -1) return byRel;
  const pos = allTracks.findIndex((t) => t.id === target.id);
  if (pos !== -1 && pos < hlsTracks.length && hlsTracks.length === allTracks.length) {
    return pos;
  }
  const wantedLabel = formatAudioTrackLabel(target).toLowerCase();
  const byName = hlsTracks.findIndex(
    (t) => String(t?.name || "").trim().toLowerCase() === wantedLabel,
  );
  if (byName !== -1) return byName;
  const code = String(target.language_code || "").trim().toLowerCase();
  if (code) {
    const byLang = hlsTracks.findIndex(
      (t) => String(t?.lang || "").trim().toLowerCase() === code,
    );
    if (byLang !== -1) return byLang;
  }
  return -1;
}
