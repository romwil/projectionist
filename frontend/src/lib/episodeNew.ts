/** Episode page (new look): pure helpers. Progress is always this member's own. */
import type { JsParam } from "../api/types";
import { normalizeIsoDate } from "./airDates";

export type MemberProgress = { offset_ms?: number; duration_ms?: number; completed?: boolean };

export function episodeEyebrow(season: unknown, episode: unknown) {
  const s = Number(season);
  const e = Number(episode);
  const parts: string[] = [];
  if (Number.isFinite(s) && season != null) parts.push(`Season ${s}`);
  if (Number.isFinite(e) && episode != null) parts.push(`Episode ${e}`);
  return parts.join(" · ");
}

export function episodeShortCode(season: unknown, episode: unknown) {
  const parts: string[] = [];
  if (season != null && Number.isFinite(Number(season))) parts.push(`S${Number(season)}`);
  if (episode != null && Number.isFinite(Number(episode))) parts.push(`E${Number(episode)}`);
  return parts.join(" · ");
}

/** 0–100 of the member's progress; 100 when finished. */
export function progressPercent(
  progress: MemberProgress | null | undefined,
  runtimeMinutes?: unknown,
) {
  if (!progress) return 0;
  if (progress.completed) return 100;
  const offset = Number(progress.offset_ms) || 0;
  const duration = Number(progress.duration_ms) || (Number(runtimeMinutes) || 0) * 60_000;
  if (offset <= 0 || duration <= 0) return 0;
  return Math.max(1, Math.min(99, Math.round((offset / duration) * 100)));
}

export function resumeLabel(resume: JsParam) {
  if (!resume) return "Play";
  const left = Number(resume.minutes_left);
  return Number.isFinite(left) && left > 0 ? `Resume · ${left} min left` : "Resume";
}

/** "E3 · Watched", "E5 · Now viewing", "E6" */
export function stripLabel(item: JsParam) {
  const code = item?.episode_number != null ? `E${item.episode_number}` : "";
  if (item?.current) return [code, "Now viewing"].filter(Boolean).join(" · ");
  if (item?.progress?.completed) return [code, "Watched"].filter(Boolean).join(" · ");
  return code;
}

export function airedLabel(airedAt: unknown, { long = false } = {}) {
  const iso = normalizeIsoDate(airedAt);
  if (!iso) return "";
  const date = new Date(`${iso}T12:00:00Z`);
  if (Number.isNaN(date.getTime())) return "";
  return date.toLocaleDateString("en-US", {
    year: "numeric",
    month: "short",
    ...(long ? { day: "numeric" } : {}),
    timeZone: "UTC",
  });
}

export function formatSize(bytes: unknown) {
  const n = Number(bytes);
  if (!Number.isFinite(n) || n <= 0) return "";
  const gb = n / 1024 ** 3;
  if (gb >= 1) return `${gb.toFixed(1)} GB`;
  return `${Math.max(1, Math.round(n / 1024 ** 2))} MB`;
}

/** "40 of 58 min", "Watched", or "" when not started. */
export function yourProgressLabel(
  progress: MemberProgress | null | undefined,
  runtimeMinutes?: unknown,
) {
  if (!progress) return "";
  if (progress.completed) return "Watched";
  const offset = Number(progress.offset_ms) || 0;
  if (offset <= 0) return "";
  const total =
    Math.round((Number(progress.duration_ms) || 0) / 60_000) || Number(runtimeMinutes) || 0;
  const done = Math.max(1, Math.round(offset / 60_000));
  return total ? `${done} of ${total} min` : `${done} min in`;
}

/** Show page with a season tab picked: `/title/show/123?season=2`. */
export function seasonHref(showPath: string | null | undefined, season: unknown) {
  if (!showPath) return "";
  if (season == null || !Number.isFinite(Number(season))) return showPath;
  const sep = showPath.includes("?") ? "&" : "?";
  return `${showPath}${sep}season=${Number(season)}`;
}

export function initialsOf(name: unknown) {
  const parts = String(name || "")
    .trim()
    .split(/\s+/)
    .filter(Boolean);
  const pick = parts.length > 1 ? [parts[0], parts[parts.length - 1]] : parts;
  return pick.map((p) => p[0]?.toUpperCase() || "").join("") || "?";
}
