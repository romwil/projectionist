/**
 * Live Guide UX helpers: cell times, hairline fillers, theme lines, horizon,
 * focus vs tune, and preview settle. Pure so unit tests stay cheap.
 */

import type { JsParam } from "../api/types";
import {
  formatGuideProgramTimeRange,
  formatWallTime,
  guideProgramAccessibleName,
  guideChannelLabel,
} from "./liveChannels.js";
import { formatProgramEpisodeLabel, programTitle } from "./liveProgramDetail.js";

/** Sub-15-minute flex pads collapse to a hairline marker (EXP-008). */
export const HAIRLINE_FILLER_SECONDS = 15 * 60;

/** Initial guide window; extend by EXTEND near the right edge up to CAP. */
export const GUIDE_HORIZON_INITIAL_HOURS = 6;
export const GUIDE_HORIZON_EXTEND_HOURS = 3;
export const GUIDE_HORIZON_CAP_HOURS = 12;

/** Preview / hover settle before swapping art (R2). */
export const GUIDE_PREVIEW_SETTLE_MS = 150;

/** Compact layout breakpoint: the phone boards below 768 px (design/specs/live-guide.md). */
export const GUIDE_COMPACT_MAX_PX = 767;

/**
 * Board geometry (design/boards/live-guide). The scale is fixed per layout: extra
 * width shows more time, it never enlarges cells.
 * iPad/desktop: 166 px per 30 min, 52 px rows, 170 px channel column.
 * Phone: 140 px per 30 min, 58 px rows, 92 px channel column.
 */
export const GUIDE_GEOMETRY = {
  wide: { pxPerHour: 332, rowPx: 52, railPx: 170 },
  compact: { pxPerHour: 280, rowPx: 58, railPx: 92 },
} as const;

/** Cells sit 2 px inside their time span (4 px between neighbours, 2 px above and below). */
export const GUIDE_CELL_INSET_PX = 2;

export type GuideCellSize = "full" | "title" | "sliver";

/** ≥ 120 px: title + time; 64–119 px: title only; < 64 px: a solid sliver with a tooltip. */
export function guideCellSize(widthPx: number): GuideCellSize {
  const w = Number(widthPx);
  if (!Number.isFinite(w) || w < 64) return "sliver";
  return w >= 120 ? "full" : "title";
}

/** Scroll near-edge threshold as a fraction of scrollWidth before extending. */
export const GUIDE_EXTEND_EDGE_RATIO = 0.82;

/**
 * In-progress airings that start before the visible window (or before now)
 * read as `◂ ends 10:50` instead of a start time that scrolled off.
 */
export function formatGuideCellTime(
  program: JsParam,
  {
    nowMs = Date.now(),
    windowStartSec = null,
    locales,
  }: { nowMs?: number; windowStartSec?: number | null; locales?: Intl.LocalesArgument } = {},
): string {
  if (!program || typeof program !== "object") return "";
  const start = Number(program.start ?? program.started_at);
  const stop = Number(program.stop ?? program.ends_at);
  if (!Number.isFinite(stop)) return formatGuideProgramTimeRange(program, locales);
  const nowSec = nowMs / 1000;
  const clipEdge =
    Number.isFinite(Number(windowStartSec)) && Number(windowStartSec) > 0
      ? Number(windowStartSec)
      : nowSec;
  const inProgress =
    Number.isFinite(start) && start < clipEdge && stop > nowSec;
  if (inProgress) {
    const ends = formatWallTime(stop);
    return ends ? `◂ ends ${ends}` : formatGuideProgramTimeRange(program, locales);
  }
  return formatGuideProgramTimeRange(program, locales);
}

/** True when a flex pad is short enough to paint as a hairline marker. */
export function isHairlineGuideFiller(program: JsParam): boolean {
  if (!program || typeof program !== "object") return false;
  if (!(program.isFlex || program.is_flex)) return false;
  const start = Number(program.start ?? program.started_at);
  const stop = Number(program.stop ?? program.ends_at);
  if (!Number.isFinite(start) || !Number.isFinite(stop) || stop <= start) return false;
  return stop - start < HAIRLINE_FILLER_SECONDS;
}

/** One sentence when a guide row has nothing scheduled. */
export function guideEmptyRowSentence(channel: JsParam): string {
  const notice = String(channel?.poolNotice || channel?.pool_notice || "").trim();
  if (notice) return notice;
  const kind = String(channel?.kind || channel?.source || "").trim().toLowerCase();
  if (kind === "youth" || channel?.youth_skipped || channel?.youthSkipped) {
    return "Hidden for Youth mode — nothing to show on this row.";
  }
  const name = String(channel?.name || "This channel").trim() || "This channel";
  return `${name} has nothing scheduled in this window.`;
}

/**
 * Channel theme promise for the preview header.
 * Prefer an explicit theme line; else compose from genre + decade filters.
 */
export function guideThemeLine(channel: JsParam): string {
  if (!channel || typeof channel !== "object") return "";
  const explicit = String(
    channel.theme_line || channel.themeLine || channel.theme || "",
  ).trim();
  if (explicit) return explicit;
  const filters = channel.craft_filters || channel.craftFilters || {};
  const themes = Array.isArray(filters.themes) ? filters.themes.filter(Boolean) : [];
  const theme = String(themes[0] || channel.motif || "").trim();
  const genres = Array.isArray(filters.genres)
    ? filters.genres.filter(Boolean)
    : filters.genre
      ? [filters.genre]
      : [];
  const genre = String(genres[0] || "").trim();
  const decadeRaw = filters.decade ?? channel.decade;
  const decade = decadeRaw == null || decadeRaw === "" ? null : Number(decadeRaw);
  const decadeLabel =
    Number.isFinite(decade) && (decade as number) > 1800
      ? `${decade}s`
      : "";
  const name = String(channel.name || "").trim();
  const bits: string[] = [];
  if (genre) bits.push(genre.toLowerCase().endsWith("s") ? genre : `${genre}`);
  if (decadeLabel) bits.push(decadeLabel);
  if (!bits.length && !theme) return "";
  const promise = bits.length
    ? bits.join(", ")
    : theme;
  if (name && promise) return `${name} — ${promise}`;
  return promise || theme || name;
}

/** Next hours to request when scrolling near the right edge (capped). */
export function nextGuideHorizonHours(currentHours: number): number | null {
  const current = Number(currentHours);
  if (!Number.isFinite(current) || current >= GUIDE_HORIZON_CAP_HOURS) return null;
  return Math.min(GUIDE_HORIZON_CAP_HOURS, current + GUIDE_HORIZON_EXTEND_HOURS);
}

/** ScrollLeft that puts the now-line about one-fifth into the visible width. */
export function jumpToNowScrollLeft({
  nowX,
  viewportWidth,
}: {
  nowX: number;
  viewportWidth: number;
}): number {
  const vw = Math.max(0, Number(viewportWidth) || 0);
  const x = Number(nowX) || 0;
  return Math.max(0, x - vw / 5);
}

/** Accessible name including year when present (design a11y contract). */
export function guideCellAccessibleName(
  channel: JsParam,
  program: JsParam,
  {
    nowMs = Date.now(),
    windowStartSec = null,
  }: { nowMs?: number; windowStartSec?: number | null } = {},
): string {
  const title = programTitle(program) || String(program?.title || "").trim();
  const timeRange = formatGuideCellTime(program, { nowMs, windowStartSec });
  const episode = formatProgramEpisodeLabel(program);
  const year = Number(program?.year);
  const yearLabel = Number.isFinite(year) && year > 1000 ? String(year) : "";
  const nowSec = nowMs / 1000;
  const start = Number(program?.start ?? program?.started_at);
  const stop = Number(program?.stop ?? program?.ends_at);
  const onNow =
    Number.isFinite(start) && Number.isFinite(stop) && start <= nowSec && stop > nowSec
      ? "on now"
      : "";
  return guideProgramAccessibleName(
    guideChannelLabel(channel),
    title,
    timeRange,
    yearLabel,
    episode,
    program?.rating || program?.content_rating,
    onNow,
  );
}

/** Compact vs wide from a viewport width. */
export function isGuideCompact(widthPx: number): boolean {
  return Number(widthPx) <= GUIDE_COMPACT_MAX_PX;
}

/**
 * SELECT ≠ TUNE: a second activation on the same focused cell (or Enter /
 * double-click / Watch) tunes; the first only focuses.
 */
export function shouldTuneOnCellActivate({
  focusedKey,
  cellKey,
  forceTune = false,
}: {
  focusedKey: string;
  cellKey: string;
  forceTune?: boolean;
}): boolean {
  if (forceTune) return true;
  return Boolean(focusedKey) && focusedKey === cellKey;
}

/** Stable focus key for a guide cell. */
export function guideFocusKey(channelId: unknown, program: JsParam, col = 0): string {
  const id = String(channelId || "").trim();
  const start = program?.start ?? program?.started_at ?? col;
  const title = String(program?.title || "").trim();
  return `${id}:${start}:${title}`;
}

/**
 * How much of a wheel/trackpad step over the guide the page should take.
 * A mostly-vertical swipe the grid can't scroll any further (it only scrolls
 * sideways, or it's at its top/bottom) goes to the page; otherwise 0 and the
 * grid scrolls natively. Without this, a Mac trackpad swipe latched onto the
 * sideways-scrolling grid and the page above could only be reached by keys.
 */
export function guideWheelPageDelta({
  deltaX,
  deltaY,
  scrollTop,
  scrollHeight,
  clientHeight,
}: {
  deltaX: number;
  deltaY: number;
  scrollTop: number;
  scrollHeight: number;
  clientHeight: number;
}): number {
  if (!deltaY || Math.abs(deltaY) <= Math.abs(deltaX)) return 0;
  const maxTop = Math.max(0, scrollHeight - clientHeight);
  if (deltaY < 0 && scrollTop > 0) return 0;
  if (deltaY > 0 && scrollTop < maxTop - 1) return 0;
  return deltaY;
}
