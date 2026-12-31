/** Member touches the server already has: pick chips, taste payloads, thinking phrases. */

import {
  evictDeletedItemsFromExploreHub,
  readExploreHubCache,
  writeExploreHubCache,
} from "./exploreHubCache.js";

export type PickRuntime = "under-90" | "under-2h" | "any";
export type PickMood = "light" | "gripping" | "cosy" | "strange" | "";

export const PICK_RUNTIMES: { id: PickRuntime; label: string; maxRuntime: number | null }[] = [
  { id: "under-90", label: "Under 90 m", maxRuntime: 90 },
  { id: "under-2h", label: "Under 2 h", maxRuntime: 120 },
  { id: "any", label: "Any length", maxRuntime: null },
];

export const PICK_MOODS: { id: Exclude<PickMood, "">; label: string; serverMood: string }[] = [
  { id: "light", label: "Light", serverMood: "laugh" },
  { id: "gripping", label: "Gripping", serverMood: "thrill" },
  { id: "cosy", label: "Cosy", serverMood: "cozy" },
  { id: "strange", label: "Strange", serverMood: "escape" },
];

export function pickQuery(runtime: PickRuntime, mood: PickMood) {
  const params = new URLSearchParams();
  const length = PICK_RUNTIMES.find((row) => row.id === runtime);
  if (length?.maxRuntime) params.set("max_runtime", String(length.maxRuntime));
  const chosen = PICK_MOODS.find((row) => row.id === mood);
  if (chosen) params.set("mood", chosen.serverMood);
  return params.toString();
}

export function tastePayload(
  item: Record<string, unknown> | null | undefined,
  signal: "positive" | "dismiss",
) {
  const title = String(item?.title || "").trim();
  const media = String(item?.media_type || "movie") === "show" ? "show" : "movie";
  return {
    signal_type: signal,
    text: title,
    tmdb_id: item?.tmdb_id ?? null,
    tvdb_id: item?.tvdb_id ?? null,
    media_type: media,
  };
}

export function thinkingPhrases(payload: unknown): string[] {
  const rows = Array.isArray((payload as { typing_phrases?: unknown } | null)?.typing_phrases)
    ? (payload as { typing_phrases: unknown[] }).typing_phrases
    : [];
  const phrases = rows.map((row) => String(row || "").trim()).filter(Boolean);
  return phrases.length ? phrases : ["Thinking…"];
}

export function thinkingPhraseAt(phrases: string[], index: number) {
  if (!phrases.length) return "Thinking…";
  const at = Math.abs(Math.floor(index)) % phrases.length;
  return phrases[at] || "Thinking…";
}

export const TASTE_DISMISSED_EVENT = "projectionist:taste-dismissed";

export type TasteDismissedDetail = {
  ratingKeys: string[];
  tmdbIds: string[];
};

export function tasteDismissedDetail(
  item: Record<string, unknown> | null | undefined,
): TasteDismissedDetail {
  const ratingKeys = [item?.rating_key, item?.plex_rating_key, item?.play_rating_key]
    .map((value) => String(value ?? "").trim())
    .filter(Boolean);
  const tmdb = String(item?.tmdb_id ?? "").trim();
  return { ratingKeys: [...new Set(ratingKeys)], tmdbIds: tmdb ? [tmdb] : [] };
}

let rememberedTaste: TasteDismissedDetail = { ratingKeys: [], tmdbIds: [] };

export function rememberedTasteDismissed(): TasteDismissedDetail {
  return rememberedTaste;
}

function rememberTasteDismissed(detail: TasteDismissedDetail) {
  rememberedTaste = {
    ratingKeys: [...new Set([...rememberedTaste.ratingKeys, ...detail.ratingKeys])],
    tmdbIds: [...new Set([...rememberedTaste.tmdbIds, ...detail.tmdbIds])],
  };
}

export function notifyTasteDismissed(item: Record<string, unknown> | null | undefined) {
  const detail = tasteDismissedDetail(item);
  if (!detail.ratingKeys.length && !detail.tmdbIds.length) return;
  rememberTasteDismissed(detail);
  const cached = readExploreHubCache();
  if (cached?.payload) {
    const nextPayload = evictDeletedItemsFromExploreHub(cached.payload, detail);
    if (nextPayload !== cached.payload) writeExploreHubCache(nextPayload);
  }
  if (typeof globalThis.dispatchEvent === "function" && typeof globalThis.CustomEvent === "function") {
    globalThis.dispatchEvent(new CustomEvent(TASTE_DISMISSED_EVENT, { detail }));
  }
}

export function subscribeTasteDismissed(
  handler: (detail: TasteDismissedDetail) => void,
): () => void {
  if (typeof globalThis.addEventListener !== "function") return () => {};
  const onEvent = (event: Event) => {
    const detail = (event as CustomEvent<TasteDismissedDetail>).detail;
    if (detail) handler(detail);
  };
  globalThis.addEventListener(TASTE_DISMISSED_EVENT, onEvent);
  return () => globalThis.removeEventListener(TASTE_DISMISSED_EVENT, onEvent);
}
