/** Pure helpers for the moving Explore hero (`Tonight's programme`). */

import { prefersReducedMotion, type ReducedMotionSource } from "./brandMotion";

export const PROGRAMME_MS = 8_000;
export const PROGRAMME_CALM_MS = 12_000;
export const PROGRAMME_CROSSFADE_MS = 900;
export const PROGRAMME_COPY_STAGGER_MS = 60;
export const TOUCH_RESUME_MS = 8_000;
export const TONIGHT_PROGRAMME_LIMIT = 6;

export type SaveDataSource = {
  connection?: { saveData?: boolean } | null;
};

export function programmeDurationMs(saveData: boolean): number {
  return saveData ? PROGRAMME_CALM_MS : PROGRAMME_MS;
}

export function prefersSaveData(source?: SaveDataSource | null): boolean {
  const connection =
    source?.connection ??
    (typeof navigator !== "undefined"
      ? (navigator as Navigator & { connection?: { saveData?: boolean } }).connection
      : null);
  return Boolean(connection?.saveData);
}

export function formatProgrammeEyebrow(index: number, total: number): string {
  const safeTotal = Math.max(1, total);
  const shown = Math.min(safeTotal, Math.max(1, index + 1));
  return `Tonight's programme · ${shown} of ${safeTotal}`;
}

export function wrapIndex(index: number, length: number): number {
  if (length <= 0) return 0;
  return ((index % length) + length) % length;
}

/** Next pick in order. Optionally skip picks whose image has not loaded this lap. */
export function nextProgrammeIndex(
  current: number,
  length: number,
  loaded?: ReadonlySet<number> | null,
): number {
  if (length <= 1) return 0;
  const start = wrapIndex(current, length);
  for (let step = 1; step <= length; step += 1) {
    const candidate = wrapIndex(start + step, length);
    if (!loaded || loaded.size === 0 || loaded.has(candidate)) return candidate;
  }
  return wrapIndex(start + 1, length);
}

export function prevProgrammeIndex(current: number, length: number): number {
  if (length <= 1) return 0;
  return wrapIndex(current - 1, length);
}

export function shouldAutoCycle(opts: {
  count: number;
  paused: boolean;
  reducedMotion: boolean;
  hidden: boolean;
}): boolean {
  if (opts.reducedMotion) return false;
  if (opts.count <= 1) return false;
  if (opts.paused || opts.hidden) return false;
  return true;
}

export function heroArtUrls(candidate: {
  item?: Record<string, any> | null;
  backdropUrl?: string;
  posterUrl?: string;
}): { backdrop: string; poster: string } {
  const item = candidate.item || {};
  const backdrop = String(candidate.backdropUrl || item.backdrop_url || "").trim();
  const poster = String(candidate.posterUrl || item.poster_url || "").trim();
  return { backdrop, poster };
}

export const ROOM_LIGHT_FALLBACK = "";

const HEX = /^#([0-9a-f]{6})$/i;

export function isHexColor(value: unknown): value is string {
  return typeof value === "string" && HEX.test(value.trim());
}

export function darkenHex(hex: string, amount = 0.42): string {
  const clean = hex.trim();
  if (!isHexColor(clean)) return "";
  const n = clean.slice(1);
  const mix = (channel: number) => Math.max(0, Math.min(255, Math.round(channel * (1 - amount))));
  const r = mix(parseInt(n.slice(0, 2), 16));
  const g = mix(parseInt(n.slice(2, 4), 16));
  const b = mix(parseInt(n.slice(4, 6), 16));
  return `#${[r, g, b].map((c) => c.toString(16).padStart(2, "0")).join("")}`;
}

export function roomLightFromAccent(accent: string | null | undefined): string {
  if (!isHexColor(accent)) return ROOM_LIGHT_FALLBACK;
  return darkenHex(accent, 0.18);
}

/** Sample a small canvas; cross-origin or missing canvas falls back to empty (tungsten in CSS). */
export function sampleBackdropAccent(
  image: CanvasImageSource & { naturalWidth?: number; width?: number },
): string {
  try {
    const width = Number(
      (image as HTMLImageElement).naturalWidth || (image as { width?: number }).width || 0,
    );
    const height = Number(
      (image as HTMLImageElement).naturalHeight || (image as { height?: number }).height || 0,
    );
    if (!width || !height) return ROOM_LIGHT_FALLBACK;
    const canvas = typeof document !== "undefined" ? document.createElement("canvas") : null;
    if (!canvas) return ROOM_LIGHT_FALLBACK;
    const size = 24;
    canvas.width = size;
    canvas.height = size;
    const ctx = canvas.getContext("2d", { willReadFrequently: true });
    if (!ctx) return ROOM_LIGHT_FALLBACK;
    ctx.drawImage(image, 0, 0, size, size);
    const data = ctx.getImageData(0, 0, size, size).data;
    let r = 0;
    let g = 0;
    let b = 0;
    let count = 0;
    for (let i = 0; i < data.length; i += 4) {
      r += data[i];
      g += data[i + 1];
      b += data[i + 2];
      count += 1;
    }
    if (!count) return ROOM_LIGHT_FALLBACK;
    const hex = `#${[r, g, b]
      .map((sum) =>
        Math.round(sum / count)
          .toString(16)
          .padStart(2, "0"),
      )
      .join("")}`;
    return darkenHex(hex);
  } catch {
    return ROOM_LIGHT_FALLBACK;
  }
}

export function shouldPlayHeroMotion(source?: ReducedMotionSource | null): boolean {
  return !prefersReducedMotion(source);
}
