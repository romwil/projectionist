import { getAuthMe, patchAuthMe } from "./client";
import { clearAuthSnapshot } from "../lib/authGate.js";
import type {
  AutoplayCountdownSeconds,
  PlaybackDefaultQuality,
  PlaybackPrefs,
  PlaybackPrefsPatch,
  PlaybackSubtitleBackground,
  PlaybackSubtitleColor,
  PlaybackSubtitlePosition,
  PlaybackSubtitleSize,
} from "./types";

export type SubtitlePosition = PlaybackSubtitlePosition;
export type SubtitleSize = PlaybackSubtitleSize;
export type SubtitleColor = PlaybackSubtitleColor;
export type SubtitleBackground = PlaybackSubtitleBackground;
export type DefaultQuality = PlaybackDefaultQuality;
export type { AutoplayCountdownSeconds, PlaybackPrefs, PlaybackPrefsPatch };

export const AUTOPLAY_COUNTDOWN_OPTIONS: ReadonlyArray<{
  value: AutoplayCountdownSeconds;
  label: string;
}> = [
  { value: 5, label: "5 s" },
  { value: 8, label: "8 s" },
  { value: 15, label: "15 s" },
];

export const SUBTITLE_POSITION_OPTIONS: ReadonlyArray<{ value: SubtitlePosition; label: string }> =
  [
    { value: "bottom", label: "Bottom" },
    { value: "top", label: "Top" },
  ];

export const SUBTITLE_SIZE_OPTIONS: ReadonlyArray<{ value: SubtitleSize; label: string }> = [
  { value: "small", label: "Small" },
  { value: "medium", label: "Medium" },
  { value: "large", label: "Large" },
];

export const SUBTITLE_COLOR_OPTIONS: ReadonlyArray<{ value: SubtitleColor; label: string }> = [
  { value: "white", label: "White" },
  { value: "yellow", label: "Yellow" },
  { value: "cyan", label: "Cyan" },
  { value: "green", label: "Green" },
];

export const SUBTITLE_BACKGROUND_OPTIONS: ReadonlyArray<{
  value: SubtitleBackground;
  label: string;
}> = [
  { value: "box", label: "Box" },
  { value: "solid", label: "Solid" },
  { value: "outline", label: "Outline" },
];

export const SUBTITLE_LANGUAGE_OPTIONS: ReadonlyArray<{ value: string; label: string }> = [
  { value: "en", label: "English" },
  { value: "es", label: "Spanish" },
  { value: "fr", label: "French" },
  { value: "de", label: "German" },
  { value: "it", label: "Italian" },
  { value: "pt", label: "Portuguese" },
  { value: "ja", label: "Japanese" },
  { value: "ko", label: "Korean" },
  { value: "zh", label: "Chinese" },
  { value: "nl", label: "Dutch" },
  { value: "sv", label: "Swedish" },
  { value: "pl", label: "Polish" },
  { value: "auto", label: "Match audio language" },
];

export const AUDIO_LANGUAGE_OPTIONS: ReadonlyArray<{ value: string; label: string }> = [
  { value: "original", label: "Original" },
  { value: "en", label: "English" },
  { value: "es", label: "Spanish" },
  { value: "fr", label: "French" },
  { value: "de", label: "German" },
  { value: "it", label: "Italian" },
  { value: "pt", label: "Portuguese" },
  { value: "ja", label: "Japanese" },
  { value: "ko", label: "Korean" },
  { value: "zh", label: "Chinese" },
];

export const STILL_WATCHING_OPTIONS: ReadonlyArray<{ value: number; label: string }> = [
  { value: 0, label: "Off" },
  { value: 2, label: "After 2 episodes" },
  { value: 3, label: "After 3 episodes" },
  { value: 4, label: "After 4 episodes" },
  { value: 5, label: "After 5 episodes" },
  { value: 6, label: "After 6 episodes" },
];

export const QUALITY_OPTIONS: ReadonlyArray<{ value: DefaultQuality; label: string }> = [
  { value: "auto", label: "Auto" },
  { value: "original", label: "Original" },
  { value: "2160p", label: "4K (2160p)" },
  { value: "1080p", label: "1080p" },
  { value: "720p", label: "720p" },
  { value: "480p", label: "480p" },
];

const VALID_POSITIONS = new Set<string>(["bottom", "top"]);
const VALID_SIZES = new Set<string>(["small", "medium", "large"]);
const VALID_COLORS = new Set<string>(["white", "yellow", "cyan", "green"]);
const VALID_BACKGROUNDS = new Set<string>(["box", "solid", "outline"]);
const VALID_QUALITIES = new Set<string>(["auto", "original", "2160p", "1080p", "720p", "480p"]);
const VALID_AUTOPLAY_COUNTDOWNS = new Set<number>([5, 8, 15]);
const SUB_LANG_RE = /^(auto|[a-z]{2,3})$/;
const AUDIO_LANG_RE = /^(original|[a-z]{2,3})$/;

export function defaultPlaybackPrefs(isYouth = false): PlaybackPrefs {
  return {
    subtitles_default: false,
    subtitle_language: "en",
    subtitle_position: "bottom",
    subtitle_size: "medium",
    subtitle_color: "white",
    subtitle_background: "box",
    audio_language: "original",
    autoplay_next: !isYouth,
    autoplay_countdown_s: 8,
    still_watching_after: 3,
    default_quality: "auto",
  };
}

export function normalizePlaybackPrefs(raw: unknown, isYouth = false): PlaybackPrefs {
  const base = defaultPlaybackPrefs(isYouth);
  if (!raw || typeof raw !== "object") return base;
  const obj = raw as Record<string, unknown>;

  if (typeof obj.subtitles_default === "boolean") {
    base.subtitles_default = obj.subtitles_default;
  }
  if (typeof obj.subtitle_language === "string") {
    const lang = obj.subtitle_language.trim().toLowerCase();
    if (SUB_LANG_RE.test(lang)) base.subtitle_language = lang;
  }
  if (typeof obj.subtitle_position === "string" && VALID_POSITIONS.has(obj.subtitle_position)) {
    base.subtitle_position = obj.subtitle_position as SubtitlePosition;
  }
  if (typeof obj.subtitle_size === "string" && VALID_SIZES.has(obj.subtitle_size)) {
    base.subtitle_size = obj.subtitle_size as SubtitleSize;
  }
  if (typeof obj.subtitle_color === "string" && VALID_COLORS.has(obj.subtitle_color)) {
    base.subtitle_color = obj.subtitle_color as SubtitleColor;
  }
  if (
    typeof obj.subtitle_background === "string" &&
    VALID_BACKGROUNDS.has(obj.subtitle_background)
  ) {
    base.subtitle_background = obj.subtitle_background as SubtitleBackground;
  }
  if (typeof obj.audio_language === "string") {
    const alang = obj.audio_language.trim().toLowerCase();
    if (AUDIO_LANG_RE.test(alang)) base.audio_language = alang;
  }
  if (typeof obj.autoplay_next === "boolean") {
    base.autoplay_next = obj.autoplay_next;
  }
  if (
    typeof obj.autoplay_countdown_s === "number" &&
    Number.isInteger(obj.autoplay_countdown_s) &&
    VALID_AUTOPLAY_COUNTDOWNS.has(obj.autoplay_countdown_s)
  ) {
    base.autoplay_countdown_s = obj.autoplay_countdown_s as AutoplayCountdownSeconds;
  }
  if (
    typeof obj.still_watching_after === "number" &&
    Number.isInteger(obj.still_watching_after) &&
    obj.still_watching_after >= 0 &&
    obj.still_watching_after <= 10
  ) {
    base.still_watching_after = obj.still_watching_after;
  }
  if (typeof obj.default_quality === "string" && VALID_QUALITIES.has(obj.default_quality)) {
    base.default_quality = obj.default_quality as DefaultQuality;
  }
  return base;
}

export interface MyPlaybackContext {
  playback: PlaybackPrefs;
  isYouth: boolean;
  isOwner: boolean;
}

export async function getMyPlaybackPrefs(): Promise<MyPlaybackContext | null> {
  const payload = await getAuthMe();
  const user = (payload as { user?: Record<string, unknown> } | null)?.user;
  if (!user) return null;
  const isYouth = Boolean(user.is_youth);
  const isOwner = user.role === "owner";
  return {
    playback: normalizePlaybackPrefs(user.playback, isYouth),
    isYouth,
    isOwner,
  };
}

export async function patchMyPlaybackPrefs(
  patch: PlaybackPrefsPatch,
  isYouth = false,
): Promise<PlaybackPrefs> {
  const response = (await patchAuthMe({ playback: patch })) as {
    user?: Record<string, unknown>;
  } | null;
  clearAuthSnapshot();
  const user = response?.user;
  return normalizePlaybackPrefs(user?.playback, Boolean(user?.is_youth ?? isYouth));
}
