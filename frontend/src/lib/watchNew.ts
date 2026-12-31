/**
 * Watch controls (design/specs/watch.md): the keyboard map, playback
 * speed steps, the Shift-hold 2× controller, Up next timing and subtitle style.
 * Pure helpers so the keyboard table can be pinned by a unit test.
 */
import { formatClockMs } from "./theaterPlayer";
import { SUBTITLE_DELAY_STEP_SEC } from "./subtitleCues";
import { titleDetailPath } from "./titleLinks";
import {
  WATCH_KEY_SETS,
  WATCH_LONG_SKIP_SECONDS,
  WATCH_SHORTCUTS,
  WATCH_SKIP_SECONDS,
  WATCH_VOLUME_STEP,
} from "./shortcutsKeymap";

export { WATCH_LONG_SKIP_SECONDS, WATCH_SHORTCUTS, WATCH_SKIP_SECONDS, WATCH_VOLUME_STEP };
export const PLAYBACK_SPEEDS = [0.5, 0.75, 1, 1.25, 1.5, 2] as const;
/** Shift must be held alone this long before 2× starts. */
export const SHIFT_HOLD_DELAY_MS = 250;
/** Next episode pill shows from this share of the runtime. */
export const NEXT_PILL_FROM = 0.9;
/** Up next card shows this long before the end when there is no credits marker. */
export const UP_NEXT_LEAD_MS = 30_000;
export const UP_NEXT_COUNTDOWN_S = 8;
export const AUTOPLAY_COUNTDOWN_OPTIONS = [5, 8, 15] as const;
export const AUTOPLAY_STREAK_KEY_PREFIX = "projectionist.autoplay_streak.";

export function resolveAutoplayCountdownSeconds(value: unknown): 5 | 8 | 15 {
  if (value === 5 || value === 8 || value === 15) return value;
  return UP_NEXT_COUNTDOWN_S;
}

export function autoplayStreakKey(profileId: unknown, showId: unknown): string {
  const member = String(profileId ?? "").trim() || "device";
  const show = String(showId ?? "").trim().toLowerCase() || "episode";
  return `${AUTOPLAY_STREAK_KEY_PREFIX}${member}.${show}`;
}

export function loadAutoplayStreak(
  profileId: unknown,
  showId: unknown,
  storage: Pick<Storage, "getItem" | "setItem"> | null | undefined = globalThis.sessionStorage,
): number {
  try {
    const raw = storage?.getItem?.(autoplayStreakKey(profileId, showId));
    const parsed = Number(raw);
    return Number.isInteger(parsed) && parsed > 0 ? parsed : 0;
  } catch {
    return 0;
  }
}

export function persistAutoplayStreak(
  profileId: unknown,
  showId: unknown,
  streak: number,
  storage: Pick<Storage, "getItem" | "setItem"> | null | undefined = globalThis.sessionStorage,
): number {
  const clean = Number.isFinite(streak) && streak > 0 ? Math.floor(streak) : 0;
  try {
    storage?.setItem?.(autoplayStreakKey(profileId, showId), String(clean));
  } catch {
    // sessionStorage unavailable
  }
  return clean;
}

/**
 * True when completing the current episode without user input reaches the
 * member's `still_watching_after` run limit (e.g. 3 -> pause before the 4th).
 */
export function shouldPromptStillWatching({
  streak,
  stillWatchingAfter,
}: {
  streak: number;
  stillWatchingAfter: number;
}): boolean {
  if (!Number.isFinite(stillWatchingAfter) || stillWatchingAfter <= 0) return false;
  const completedPrior = Number.isFinite(streak) && streak > 0 ? Math.floor(streak) : 0;
  return completedPrior + 1 >= Math.floor(stillWatchingAfter);
}

const STILL_WATCHING_IGNORED_KEYS = new Set([
  "Shift",
  "Control",
  "Alt",
  "Meta",
  "CapsLock",
  "Tab",
]);

/** Any non-modifier, non-Tab key press continues from the "Still watching?" card. */
export function isStillWatchingContinueKey(event: KeyLike | null | undefined): boolean {
  if (!event || event.metaKey || event.ctrlKey || event.altKey) return false;
  const key = String(event.key ?? "");
  if (!key) return false;
  return !STILL_WATCHING_IGNORED_KEYS.has(key);
}

export type WatchKeyAction =
  | { type: "toggle" }
  | { type: "skip"; seconds: number }
  | { type: "volume"; delta: number }
  | { type: "mute" }
  | { type: "captions" }
  | { type: "fullscreen" }
  | { type: "escape" }
  | { type: "speed2x" }
  | { type: "speedStep"; direction: 1 | -1 }
  | { type: "next" }
  | { type: "subtitleDelay"; delta: number };

type KeyLike = {
  key?: string | null;
  shiftKey?: boolean | null;
  ctrlKey?: boolean | null;
  metaKey?: boolean | null;
  altKey?: boolean | null;
};

function matchesKey(list: readonly string[], key: string): boolean {
  return list.includes(key);
}

/** The full Watch keyboard map. Returns null for keys the player ignores. */
export function watchKeyAction(event: KeyLike): WatchKeyAction | null {
  if (event?.metaKey || event?.ctrlKey || event?.altKey) return null;
  const k = String(event?.key ?? "");
  const shift = Boolean(event?.shiftKey);
  if (matchesKey(WATCH_KEY_SETS.toggle, k)) return { type: "toggle" };
  if (shift && matchesKey(WATCH_KEY_SETS.longSkipBack, k)) {
    return { type: "skip", seconds: -WATCH_LONG_SKIP_SECONDS };
  }
  if (shift && matchesKey(WATCH_KEY_SETS.longSkipForward, k)) {
    return { type: "skip", seconds: WATCH_LONG_SKIP_SECONDS };
  }
  if (matchesKey(WATCH_KEY_SETS.skipBack, k)) {
    return { type: "skip", seconds: -WATCH_SKIP_SECONDS };
  }
  if (matchesKey(WATCH_KEY_SETS.skipForward, k)) {
    return { type: "skip", seconds: WATCH_SKIP_SECONDS };
  }
  if (matchesKey(WATCH_KEY_SETS.volumeUp, k)) {
    return { type: "volume", delta: WATCH_VOLUME_STEP };
  }
  if (matchesKey(WATCH_KEY_SETS.volumeDown, k)) {
    return { type: "volume", delta: -WATCH_VOLUME_STEP };
  }
  if (matchesKey(WATCH_KEY_SETS.mute, k)) return { type: "mute" };
  if (matchesKey(WATCH_KEY_SETS.captions, k)) return { type: "captions" };
  if (matchesKey(WATCH_KEY_SETS.fullscreen, k)) return { type: "fullscreen" };
  if (matchesKey(WATCH_KEY_SETS.escape, k)) return { type: "escape" };
  if (matchesKey(WATCH_KEY_SETS.speed2x, k)) return { type: "speed2x" };
  if (matchesKey(WATCH_KEY_SETS.speedUp, k)) return { type: "speedStep", direction: 1 };
  if (matchesKey(WATCH_KEY_SETS.speedDown, k)) return { type: "speedStep", direction: -1 };
  if (matchesKey(WATCH_KEY_SETS.next, k)) return { type: "next" };
  if (matchesKey(WATCH_KEY_SETS.subtitleEarlier, k)) {
    return { type: "subtitleDelay", delta: -SUBTITLE_DELAY_STEP_SEC };
  }
  if (matchesKey(WATCH_KEY_SETS.subtitleLater, k)) {
    return { type: "subtitleDelay", delta: SUBTITLE_DELAY_STEP_SEC };
  }
  return null;
}

/** One step up or down the speed list from the nearest listed speed. */
export function stepPlaybackSpeed(current: number, direction: 1 | -1): number {
  const rate = Number.isFinite(current) && current > 0 ? current : 1;
  let index = 0;
  let best = Infinity;
  PLAYBACK_SPEEDS.forEach((speed, i) => {
    const gap = Math.abs(speed - rate);
    if (gap < best) {
      best = gap;
      index = i;
    }
  });
  const next = Math.max(0, Math.min(PLAYBACK_SPEEDS.length - 1, index + direction));
  return PLAYBACK_SPEEDS[next];
}

/** "2": 2× on, press again for 1×. */
export function toggleDoubleSpeed(current: number): number {
  return current === 2 ? 1 : 2;
}

export function speedLabel(rate: number): string {
  return `${Number(rate)}×`;
}

export function clampVolume(value: number): number {
  if (!Number.isFinite(value)) return 1;
  return Math.round(Math.max(0, Math.min(1, value)) * 100) / 100;
}

type Timers = {
  setTimer?: (fn: () => void, ms: number) => unknown;
  clearTimer?: (id: unknown) => void;
};

/**
 * Shift held alone for {@link SHIFT_HOLD_DELAY_MS} plays at 2× until release.
 * Any other key during the wait cancels it, so Shift+arrow chords never blip.
 */
export function createShiftHold({
  delayMs = SHIFT_HOLD_DELAY_MS,
  onStart,
  onEnd,
  setTimer = (fn, ms) => setTimeout(fn, ms),
  clearTimer = (id) => clearTimeout(id as ReturnType<typeof setTimeout>),
}: { delayMs?: number; onStart: () => void; onEnd: () => void } & Timers) {
  let pending: unknown = null;
  let active = false;
  let spoiled = false;

  function cancelPending() {
    if (pending != null) clearTimer(pending);
    pending = null;
  }

  function release() {
    cancelPending();
    spoiled = false;
    if (active) {
      active = false;
      onEnd();
    }
  }

  return {
    keyDown(event: KeyLike & { repeat?: boolean }) {
      if (event?.key === "Shift") {
        if (event.repeat || pending != null || active || spoiled) return;
        pending = setTimer(() => {
          pending = null;
          active = true;
          onStart();
        }, delayMs);
        return;
      }
      if (pending != null) {
        cancelPending();
        spoiled = true;
      } else if (active) {
        active = false;
        spoiled = true;
        onEnd();
      }
    },
    keyUp(event: KeyLike) {
      if (event?.key === "Shift") release();
    },
    blur: release,
    isActive: () => active,
  };
}

export type MarkerRange = { start_ms: number; end_ms: number };
export type PlaybackMarkers = {
  intro?: MarkerRange | null;
  credits?: MarkerRange | null;
};

export type UpNextState = { pill: boolean; card: boolean };

/** Extract a valid credits start offset (ms) from a session's markers block. */
export function upNextCreditsMs(markers: PlaybackMarkers | null | undefined): number | null {
  const start = Number(markers?.credits?.start_ms);
  return Number.isFinite(start) && start > 0 ? start : null;
}

/** True while the playhead sits inside an intro marker (`start_ms <= nowMs < end_ms`). */
export function skipIntroVisible({
  nowMs,
  intro,
}: {
  nowMs: number;
  intro?: MarkerRange | null;
}): boolean {
  if (!intro || !(nowMs >= 0)) return false;
  const start = Number(intro.start_ms);
  const end = Number(intro.end_ms);
  if (!Number.isFinite(start) || !Number.isFinite(end) || !(end > start) || start < 0) {
    return false;
  }
  return nowMs >= start && nowMs < end;
}

/** Format episode season/episode badge as `S{season} · E{episode}` when both exist. */
export function upNextEpisodeCode(
  next: { season?: number | null; episode?: number | null } | null | undefined,
): string {
  if (!next || next.season == null || next.episode == null) return "";
  const season = Number(next.season);
  const episode = Number(next.episode);
  if (!Number.isFinite(season) || !Number.isFinite(episode)) return "";
  return `S${season} · E${episode}`;
}

/** When the Next episode pill and the Up next card show. */
export function upNextState({
  nowMs,
  durationMs,
  hasNext,
  creditsMs = null,
}: {
  nowMs: number;
  durationMs: number;
  hasNext: boolean;
  creditsMs?: number | null;
}): UpNextState {
  if (!hasNext || !(durationMs > 0) || !(nowMs >= 0)) return { pill: false, card: false };
  const credits = creditsMs != null && creditsMs > 0 && creditsMs < durationMs ? creditsMs : null;
  const pillFrom = Math.min(durationMs * NEXT_PILL_FROM, credits ?? Infinity);
  const cardFrom = credits ?? Math.max(0, durationMs - UP_NEXT_LEAD_MS);
  return { pill: nowMs >= pillFrom, card: nowMs >= cardFrom };
}

/** Remaining time under the scrubber: "−0:41:46". */
export function formatRemainingMs(nowMs: number, durationMs: number): string {
  if (!(durationMs > 0)) return "–:––";
  return `−${formatClockMs(Math.max(0, durationMs - Math.max(0, nowMs)))}`;
}

/** Scrubber hover: the time under the pointer. */
export function hoverTimeMs(
  pointerX: number,
  left: number,
  width: number,
  durationMs: number,
): number {
  if (!(width > 0) || !(durationMs > 0)) return 0;
  const ratio = Math.max(0, Math.min(1, (pointerX - left) / width));
  return Math.round(ratio * durationMs);
}

export type SubtitleSize = "s" | "m" | "l";
export type SubtitlePosition = "bottom" | "top";
export type SubtitleColor = "white" | "yellow" | "cyan" | "green";
/** box: today's translucent box · solid: opaque box · outline: no box, heavy edge. */
export type SubtitleBackground = "box" | "solid" | "outline";
export type SubtitleStyle = {
  size: SubtitleSize;
  position: SubtitlePosition;
  color: SubtitleColor;
  background: SubtitleBackground;
};

export const SUBTITLE_COLORS: SubtitleColor[] = ["white", "yellow", "cyan", "green"];
export const SUBTITLE_BACKGROUNDS: SubtitleBackground[] = ["box", "solid", "outline"];

export const DEFAULT_SUBTITLE_STYLE: SubtitleStyle = {
  size: "m",
  position: "bottom",
  color: "white",
  background: "box",
};
export const SUBTITLE_STYLE_KEY_PREFIX = "projectionist.subtitle_style.";
/** Subtitle px at a 1440-wide picture (scaled with the picture). */
export const SUBTITLE_SIZE_PX: Record<SubtitleSize, number> = { s: 22, m: 30, l: 40 };

type StorageLike = Pick<Storage, "getItem" | "setItem"> | null | undefined;

export function subtitleStyleKey(profileId: unknown): string {
  const id = String(profileId ?? "").trim();
  return `${SUBTITLE_STYLE_KEY_PREFIX}${id || "device"}`;
}

export function normalizeSubtitleStyle(raw: unknown): SubtitleStyle {
  const value = (raw && typeof raw === "object" ? raw : {}) as Record<string, unknown>;
  const size = value.size === "s" || value.size === "l" ? value.size : "m";
  const position = value.position === "top" ? "top" : "bottom";
  const color = SUBTITLE_COLORS.includes(value.color as SubtitleColor)
    ? (value.color as SubtitleColor)
    : "white";
  const background = SUBTITLE_BACKGROUNDS.includes(value.background as SubtitleBackground)
    ? (value.background as SubtitleBackground)
    : "box";
  return { size, position, color, background };
}

/** Per-profile subtitle size, position, color and background, remembered across titles. */
export function loadSubtitleStyle(
  profileId: unknown,
  storage: StorageLike = globalThis.localStorage,
): SubtitleStyle {
  try {
    const raw = storage?.getItem?.(subtitleStyleKey(profileId));
    return raw ? normalizeSubtitleStyle(JSON.parse(raw)) : { ...DEFAULT_SUBTITLE_STYLE };
  } catch {
    return { ...DEFAULT_SUBTITLE_STYLE };
  }
}

const ACCOUNT_SIZE: Record<string, SubtitleSize> = { small: "s", medium: "m", large: "l" };
const PLAYER_SIZE: Record<SubtitleSize, "small" | "medium" | "large"> = {
  s: "small",
  m: "medium",
  l: "large",
};

/** Map account playback subtitle fields onto the player's style. */
export function subtitleStyleFromPlayback(playback: unknown): SubtitleStyle {
  const value = (playback && typeof playback === "object" ? playback : {}) as Record<string, unknown>;
  return normalizeSubtitleStyle({
    size: ACCOUNT_SIZE[String(value.subtitle_size || "")] || "m",
    position: value.subtitle_position,
    color: value.subtitle_color,
    background: value.subtitle_background,
  });
}

export function playbackPatchFromSubtitleStyle(style: SubtitleStyle) {
  return {
    subtitle_size: PLAYER_SIZE[style.size],
    subtitle_position: style.position,
    subtitle_color: style.color,
    subtitle_background: style.background,
  };
}

export function persistSubtitleStyle(
  profileId: unknown,
  style: Partial<SubtitleStyle>,
  storage: StorageLike = globalThis.localStorage,
): SubtitleStyle {
  const next = normalizeSubtitleStyle({ ...loadSubtitleStyle(profileId, storage), ...style });
  try {
    storage?.setItem?.(subtitleStyleKey(profileId), JSON.stringify(next));
  } catch {
    // localStorage unavailable
  }
  return next;
}

export type WatchTitleBlock = { kicker: string; title: string; year: string; meta: string };

export function formatWatchDuration(ms: number | null | undefined): string {
  const numeric = Number(ms);
  if (!Number.isFinite(numeric) || !(numeric > 0)) return "";
  const minutes = Math.round(numeric / 60_000);
  if (!(minutes > 0)) return "";
  if (minutes < 60) return `${minutes} min`;
  const h = Math.floor(minutes / 60);
  const m = minutes % 60;
  return m ? `${h} h ${m} min` : `${h} h`;
}

/**
 * Top-scrim title block. Movie: title + year, meta = runtime. Episode: kicker =
 * show, title = "S2 E5 · Episode title", meta = runtime.
 */
export function watchTitleBlock(
  session: Record<string, any> | null | undefined,
  durationMs = 0,
): WatchTitleBlock {
  const runtime = formatWatchDuration(Number(durationMs) || Number(session?.duration_ms) || 0);
  const title = String(session?.title ?? "").trim();
  const show = String(session?.show_title ?? "").trim();
  if (show) {
    const season = Number(session?.season);
    const episode = Number(session?.episode);
    const numbered =
      Number.isFinite(season) &&
      Number.isFinite(episode) &&
      session?.season != null &&
      session?.episode != null;
    const line = numbered ? `S${season} E${episode}${title ? ` · ${title}` : ""}` : title || show;
    return { kicker: show, title: line, year: "", meta: runtime };
  }
  const year = session?.year ? String(session.year) : "";
  return { kicker: "", title: title || "Play", year, meta: runtime };
}

export const TITLE_RELATED_HASH = "#related";

export function isRelatedRailHash(hash: unknown): boolean {
  return (
    String(hash ?? "")
      .trim()
      .toLowerCase() === TITLE_RELATED_HASH
  );
}

export function movieEndCardHeading(title: unknown): string {
  const clean = String(title ?? "").trim();
  return clean ? `You finished ${clean}` : "You finished this title";
}

export function movieEndCardDestinations(
  item:
    | {
        tmdb_id?: string | number | null;
        rating_key?: string | number | null;
        plex_rating_key?: string | number | null;
      }
    | null
    | undefined,
): { titlePath: string; moreLikeThisPath: string } {
  const titlePath =
    titleDetailPath({
      media_type: "movie",
      tmdb_id: item?.tmdb_id ?? undefined,
      rating_key: item?.rating_key != null ? String(item.rating_key) : undefined,
      plex_rating_key: item?.plex_rating_key != null ? String(item.plex_rating_key) : undefined,
    }) || "";
  return {
    titlePath,
    moreLikeThisPath: titlePath ? `${titlePath}${TITLE_RELATED_HASH}` : "",
  };
}

export function shouldShowNewMovieEndCard({
  ended,
  mediaType,
  hasError = false,
}: {
  ended: boolean;
  mediaType?: string | null;
  hasError?: boolean;
}): boolean {
  return Boolean(ended && mediaType === "movie" && !hasError);
}
