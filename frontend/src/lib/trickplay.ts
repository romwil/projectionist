/**
 * Scrubber thumbnail (trickplay) helpers for Watch Player and Admin UI.
 *
 * Supports both Plex BIF frame caches (`mode: "frames"`) and generated
 * 10×10 JPEG sprite sheets (`mode: "sprite"`) through one uniform shape.
 */

export type TrickplayIndex = {
  available: boolean;
  kind?: "bif" | "sprite";
  mode?: "frames" | "sprite";
  interval_ms?: number;
  count?: number;
  width?: number;
  height?: number;
  cols?: number;
  rows?: number;
  sheet_count?: number;
  frames_per_sheet?: number;
  frame_url_template?: string;
  sheet_url_template?: string;
};

export type TrickplayFrameCue = {
  mode: "frames";
  index: number;
  url: string;
  width: number;
  height: number;
};

export type TrickplaySpriteCue = {
  mode: "sprite";
  index: number;
  sheetIndex: number;
  url: string;
  width: number;
  height: number;
  cols: number;
  rows: number;
  col: number;
  row: number;
  bgPosX: number;
  bgPosY: number;
};

export type TrickplayCue = TrickplayFrameCue | TrickplaySpriteCue;

export type TrickplayPreview = {
  cue: TrickplayCue;
  ready: boolean;
};

export function frameIndexForTimeMs(
  timeMs: number,
  index: TrickplayIndex | null | undefined,
): number | null {
  if (!index || !index.available) return null;
  const count = Number(index.count || 0);
  const interval = Number(index.interval_ms || 0);
  if (!Number.isFinite(count) || count <= 0) return null;
  if (!Number.isFinite(interval) || interval <= 0) return null;
  const safeMs = Number.isFinite(timeMs) && timeMs > 0 ? timeMs : 0;
  const raw = Math.floor(safeMs / interval);
  return Math.max(0, Math.min(count - 1, raw));
}

export function resolveTrickplayCue(
  timeMs: number,
  index: TrickplayIndex | null | undefined,
): TrickplayCue | null {
  const frameIndex = frameIndexForTimeMs(timeMs, index);
  if (frameIndex == null || !index) return null;
  const width = Math.max(1, Number(index.width || 240));
  const height = Math.max(1, Number(index.height || 135));
  const mode = index.mode || (index.kind === "sprite" ? "sprite" : "frames");

  if (mode === "sprite") {
    const template = String(index.sheet_url_template || "");
    if (!template) return null;
    const cols = Math.max(1, Number(index.cols || 10));
    const rows = Math.max(1, Number(index.rows || 10));
    const perSheet = Math.max(1, Number(index.frames_per_sheet || cols * rows));
    const sheetIndex = Math.floor(frameIndex / perSheet);
    const sheetCount = Number(index.sheet_count || 0);
    if (sheetCount > 0 && sheetIndex >= sheetCount) return null;
    const offsetInSheet = frameIndex % perSheet;
    const row = Math.floor(offsetInSheet / cols);
    const col = offsetInSheet % cols;
    const bgPosX = cols > 1 ? (col / (cols - 1)) * 100 : 0;
    const bgPosY = rows > 1 ? (row / (rows - 1)) * 100 : 0;
    return {
      mode: "sprite",
      index: frameIndex,
      sheetIndex,
      url: template.replace("{s}", String(sheetIndex)),
      width,
      height,
      cols,
      rows,
      col,
      row,
      bgPosX,
      bgPosY,
    };
  }

  const template = String(index.frame_url_template || "");
  if (!template) return null;
  return {
    mode: "frames",
    index: frameIndex,
    url: template.replace("{n}", String(frameIndex)),
    width,
    height,
  };
}

/**
 * URLs to warm around a playhead or hover timestamp so scrubbing stays instant.
 * Sprite mode preloads the active sheet plus its neighbors; frame mode preloads
 * the frame and a small neighbor window.
 */
export function preloadUrlsForTimeMs(
  timeMs: number,
  index: TrickplayIndex | null | undefined,
): string[] {
  const cue = resolveTrickplayCue(timeMs, index);
  if (!cue || !index) return [];
  const urls: string[] = [cue.url];

  if (cue.mode === "sprite") {
    const template = String(index.sheet_url_template || "");
    const sheetCount = Math.max(1, Number(index.sheet_count || 1));
    for (const delta of [1, -1]) {
      const neighbor = cue.sheetIndex + delta;
      if (neighbor >= 0 && neighbor < sheetCount) {
        const nextUrl = template.replace("{s}", String(neighbor));
        if (!urls.includes(nextUrl)) urls.push(nextUrl);
      }
    }
    return urls;
  }

  const template = String(index.frame_url_template || "");
  const count = Math.max(0, Number(index.count || 0));
  for (const delta of [1, -1, 2]) {
    const neighbor = cue.index + delta;
    if (neighbor >= 0 && neighbor < count) {
      const nextUrl = template.replace("{n}", String(neighbor));
      if (!urls.includes(nextUrl)) urls.push(nextUrl);
    }
  }
  return urls;
}

/**
 * Keep the hover preview tooltip inside the horizontal bounds of the scrubber.
 */
export function clampTooltipLeftPct(
  pct: number,
  trackWidthPx: number,
  tooltipWidthPx: number,
): number {
  const safePct = Number.isFinite(pct) ? Math.max(0, Math.min(100, pct)) : 0;
  if (!Number.isFinite(trackWidthPx) || trackWidthPx <= 0) return safePct;
  if (!Number.isFinite(tooltipWidthPx) || tooltipWidthPx <= 0) return safePct;
  const halfPct = (tooltipWidthPx / 2 / trackWidthPx) * 100;
  if (halfPct >= 50) return 50;
  return Math.max(halfPct, Math.min(100 - halfPct, safePct));
}

export function formatTrickplayBytes(bytes: number | null | undefined): string {
  const value = Number(bytes || 0);
  if (!Number.isFinite(value) || value <= 0) return "0 B";
  if (value < 1024) return `${Math.round(value)} B`;
  const kb = value / 1024;
  if (kb < 1024) return `${kb < 10 ? kb.toFixed(1) : Math.round(kb)} KB`;
  const mb = kb / 1024;
  if (mb < 1024) return `${mb < 10 ? mb.toFixed(1) : Math.round(mb)} MB`;
  const gb = mb / 1024;
  return `${gb.toFixed(2)} GB`;
}
