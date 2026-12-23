/**
 * Watch quality menu helpers and Auto stall detector.
 *
 * Manual quality choices last for the current playback session only.
 * The Auto preference persists across sessions and defaults on for phones
 * on a cellular connection (via Network Information API when present).
 */

import type { PlaybackQualityMetadata, PlaybackQualityStep } from "../api/types";

export const AUTO_QUALITY_STORAGE_KEY = "projectionist:watch:auto-quality:v1";
export const AUTO_STALL_WINDOW_MS = 60_000;
export const AUTO_STALL_THRESHOLD = 2;

const DEFAULT_ORIGINAL_STEP: PlaybackQualityStep = {
  id: "original",
  label: "Original",
  short_label: "Original",
  height: null,
  bitrate_kbps: null,
  resolution: null,
};

type NetworkInfoLike = {
  type?: string;
  effectiveType?: string;
  saveData?: boolean;
};

type EnvLike = {
  phone?: boolean;
  connection?: NetworkInfoLike | null;
};

function readNavigatorConnection(): NetworkInfoLike | null {
  if (typeof navigator === "undefined") return null;
  const nav = navigator as Navigator & {
    connection?: NetworkInfoLike;
    mozConnection?: NetworkInfoLike;
    webkitConnection?: NetworkInfoLike;
  };
  return nav.connection || nav.mozConnection || nav.webkitConnection || null;
}

/** True when on a phone viewport over a cellular connection. */
export function isCellularPhoneConnection(env: EnvLike = {}): boolean {
  const phone =
    env.phone ??
    (typeof window !== "undefined" && typeof window.matchMedia === "function"
      ? window.matchMedia("(max-width: 760px)").matches
      : false);
  if (!phone) return false;
  const conn = env.connection !== undefined ? env.connection : readNavigatorConnection();
  if (!conn) return false;
  const connType = String(conn.type || "").toLowerCase();
  if (connType === "cellular") return true;
  if (connType && connType !== "unknown") return false;
  // Some mobile browsers omit `type` and only expose `effectiveType` / `saveData`.
  const effective = String(conn.effectiveType || "").toLowerCase();
  if (conn.saveData) return true;
  return effective === "slow-2g" || effective === "2g" || effective === "3g";
}

/** Read persisted Auto quality preference, falling back to cellular phone default. */
export function readAutoQualityPreference(env: EnvLike = {}): boolean {
  try {
    const storage =
      typeof globalThis !== "undefined" && "localStorage" in globalThis
        ? globalThis.localStorage
        : undefined;
    const raw = storage?.getItem(AUTO_QUALITY_STORAGE_KEY);
    if (raw === "true") return true;
    if (raw === "false") return false;
  } catch {
    // Storage unavailable (private mode or tests).
  }
  return isCellularPhoneConnection(env);
}

/** Persist the user's explicit Auto quality toggle. */
export function writeAutoQualityPreference(enabled: boolean): boolean {
  const value = Boolean(enabled);
  try {
    const storage =
      typeof globalThis !== "undefined" && "localStorage" in globalThis
        ? globalThis.localStorage
        : undefined;
    storage?.setItem(AUTO_QUALITY_STORAGE_KEY, value ? "true" : "false");
  } catch {
    // Ignore storage quota / security errors.
  }
  return value;
}

/** Normalize server quality metadata with safe fallbacks for older payloads. */
export function normalizeQualityMetadata(
  raw: unknown,
  fallbackDelivery: string = "remux",
): PlaybackQualityMetadata {
  if (raw && typeof raw === "object") {
    const obj = raw as Record<string, unknown>;
    const current = String(obj.current || "original").trim().toLowerCase() || "original";
    // Server sends `steps`/`source` (and, since 1.53.2, `available`/`source_summary` too).
    const sourceSummary = String(obj.source_summary || obj.source || "").trim();
    const delivery = String(obj.delivery || fallbackDelivery || "remux").trim().toLowerCase();
    const availableRaw = Array.isArray(obj.available)
      ? obj.available
      : Array.isArray(obj.steps)
        ? obj.steps
        : [];
    const available: PlaybackQualityStep[] = availableRaw
      .filter((item): item is Record<string, unknown> => Boolean(item && typeof item === "object"))
      .map((item) => {
        const id = String(item.id || "").trim().toLowerCase();
        const shortLabel = String(item.short_label || item.label || id).trim();
        const label = String(item.label || shortLabel || id).trim();
        return {
          id,
          label,
          short_label: shortLabel,
          height: typeof item.height === "number" ? item.height : null,
          bitrate_kbps: typeof item.bitrate_kbps === "number" ? item.bitrate_kbps : null,
          resolution: typeof item.resolution === "string" ? item.resolution : null,
        };
      })
      .filter((item) => Boolean(item.id));
    if (!available.some((step) => step.id === "original")) {
      available.unshift(DEFAULT_ORIGINAL_STEP);
    }
    const summary =
      String(obj.summary || "").trim() ||
      buildFallbackSummary(current, available, sourceSummary, delivery);
    return {
      current,
      source_summary: sourceSummary,
      delivery,
      summary,
      available,
    };
  }
  const delivery = String(fallbackDelivery || "remux").trim().toLowerCase();
  return {
    current: "original",
    source_summary: "",
    delivery,
    summary: buildFallbackSummary("original", [DEFAULT_ORIGINAL_STEP], "", delivery),
    available: [DEFAULT_ORIGINAL_STEP],
  };
}

function buildFallbackSummary(
  current: string,
  available: PlaybackQualityStep[],
  sourceSummary: string,
  delivery: string,
): string {
  const parts: string[] = [];
  const step = available.find((item) => item.id === current);
  if (current === "original") {
    parts.push("Original");
    if (sourceSummary) parts.push(sourceSummary);
  } else if (step) {
    parts.push(step.label);
  } else {
    parts.push(current);
  }
  if (delivery) parts.push(delivery);
  return parts.join(" · ");
}

/** Return the next lower quality step below `meta.current`, or null at the floor. */
export function nextLowerQualityStep(
  meta: PlaybackQualityMetadata | null | undefined,
): PlaybackQualityStep | null {
  if (!meta?.available?.length) return null;
  const idx = meta.available.findIndex((step) => step.id === meta.current);
  if (idx < 0 || idx + 1 >= meta.available.length) return null;
  return meta.available[idx + 1] || null;
}

/** Minimum gap between two Auto step-downs, so a new rung gets a chance to settle. */
export const AUTO_STEP_COOLDOWN_MS = 30_000;

/** True when Auto may step down again (never stepped, or the cooldown has passed). */
export function autoStepAllowed(lastStepAtMs: number, nowMs: number = Date.now()): boolean {
  return !lastStepAtMs || nowMs - lastStepAtMs >= AUTO_STEP_COOLDOWN_MS;
}

/** Short label for the Auto step-down toast, e.g. "Lowered to 720p to keep playing". */
export function formatQualityStepDownToast(step: Pick<PlaybackQualityStep, "short_label" | "label" | "id">): string {
  const name = String(step.short_label || step.label || step.id || "").trim();
  return `Lowered to ${name} to keep playing`;
}

export type AutoStallTracker = {
  /** Record a playback stall at `nowMs`. Returns true if the step-down threshold was met. */
  recordStall: (nowMs?: number) => boolean;
  /** Clear recorded stalls (e.g. after a step-down, quality change, or new session). */
  reset: () => void;
  /** Current number of stalls inside the rolling window at `nowMs`. */
  count: (nowMs?: number) => number;
};

/**
 * Rolling-window stall counter for Auto quality step-down.
 * Triggers when `threshold` stalls occur within `windowMs` (default: 2 stalls in 60 s).
 */
export function createAutoStallTracker({
  windowMs = AUTO_STALL_WINDOW_MS,
  threshold = AUTO_STALL_THRESHOLD,
}: {
  windowMs?: number;
  threshold?: number;
} = {}): AutoStallTracker {
  let timestamps: number[] = [];

  function prune(now: number) {
    const cutoff = now - windowMs;
    timestamps = timestamps.filter((t) => t >= cutoff && t <= now + 1000);
  }

  return {
    recordStall(nowMs = Date.now()) {
      prune(nowMs);
      timestamps.push(nowMs);
      if (timestamps.length >= threshold) {
        timestamps = [];
        return true;
      }
      return false;
    },
    reset() {
      timestamps = [];
    },
    count(nowMs = Date.now()) {
      prune(nowMs);
      return timestamps.length;
    },
  };
}

/** "34.1 Mbps · 1080p" for the Original row (either part may be missing). */
export function originalQualityMeta(
  original: { bitrate_kbps?: number | null } | null | undefined,
  sourceSummary?: string | null,
): string {
  const kbps = Number(original?.bitrate_kbps) || 0;
  const parts: string[] = [];
  if (kbps > 0) {
    const mbps = kbps / 1000;
    parts.push(`${mbps >= 10 ? mbps.toFixed(1) : mbps.toFixed(mbps < 1 ? 2 : 1)} Mbps`);
  }
  if (sourceSummary) parts.push(String(sourceSummary));
  return parts.join(" · ");
}
