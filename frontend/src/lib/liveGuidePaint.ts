import type {JsonObject, JsParam} from "../api/types";
/**
 * `/live` first paint. A cached guide shows immediately. A hung guide request
 * becomes an error instead of leaving "Filling in the guide…" up.
 */

export const LIVE_GUIDE_CACHE_KEY = "projectionist.liveGuide.v1";
export const LIVE_GUIDE_WAIT_MS = 8000;
export const LIVE_GUIDE_STALL_MESSAGE = "The guide did not finish loading.";

function hasOnlyWeatherProjectionistChannel(channels: unknown[]): boolean {
  const proj = channels.filter(
    (c): c is { id?: unknown; kind?: unknown; source?: unknown } =>
      Boolean(c && typeof c === "object") &&
      (c as { source?: unknown }).source !== "ota" &&
      !String((c as { id?: unknown }).id || "").startsWith("ota:"),
  );
  return proj.length === 1 && (proj[0]?.id === "weather" || proj[0]?.kind === "weather");
}

export function readLiveGuideCache(storage: Pick<Storage, 'getItem' | 'setItem' | 'removeItem'> | null | undefined = globalThis.sessionStorage) {
  if (!storage) return null;
  try {
    const parsed = JSON.parse(storage.getItem(LIVE_GUIDE_CACHE_KEY) || "null");
    const guide = parsed?.guide;
    if (!guide?.ready || guide?.projectionistWarming || !Array.isArray(guide.channels) || guide.channels.length === 0) {
      return null;
    }
    if (hasOnlyWeatherProjectionistChannel(guide.channels)) {
      return null;
    }
    return { ...guide, warming: false, stale: true };
  } catch {
    return null;
  }
}

export function writeLiveGuideCache(guide: JsParam, storage: Pick<Storage, 'getItem' | 'setItem' | 'removeItem'> | null | undefined = globalThis.sessionStorage) {
  if (!storage || !guide?.ready || guide?.projectionistWarming || !guide.channels?.length) return;
  if (hasOnlyWeatherProjectionistChannel(guide.channels)) return;
  try {
    storage.setItem(
      LIVE_GUIDE_CACHE_KEY,
      JSON.stringify({
        savedAt: Date.now(),
        guide: { ...guide, warming: false, stale: false },
      }),
    );
  } catch {
    // sessionStorage unavailable / quota
  }
}

export function clearLiveGuideCache(storage: Pick<Storage, 'getItem' | 'setItem' | 'removeItem'> | null | undefined = globalThis.sessionStorage) {
  if (!storage) return;
  try {
    storage.removeItem(LIVE_GUIDE_CACHE_KEY);
  } catch {
    // sessionStorage unavailable
  }
}

export function shouldShowGuideSkeleton({ guide, error, loading, gaveUp }: JsParam = {}) {
  if (gaveUp || error) return false;
  if (guide?.ready && guide.channels?.length) return false;
  return Boolean(loading || guide?.warming);
}

export function guideStallError({ guide, gaveUp, error }: JsParam = {}) {
  if (guide?.ready && guide.channels?.length) return "";
  if (error) return error;
  if (gaveUp) return LIVE_GUIDE_STALL_MESSAGE;
  return "";
}
