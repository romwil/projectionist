import type { JsParam, LibraryItem } from "../api/types";

/**
 * Session memory of Title detail payloads, so the mini detail, "Open full page",
 * Back and re-opens paint at once and then refresh in the background.
 */
const MAX_ENTRIES = 40;
const cache = new Map<string, LibraryItem>();

export function titleDetailCacheKey(mediaType?: string, itemId?: string | number, idType = "tmdb") {
  if (!mediaType || itemId === undefined || itemId === null || itemId === "") return "";
  return `${mediaType}:${idType || "tmdb"}:${String(itemId)}`;
}

export function readCachedTitleDetail(key: string): LibraryItem | null {
  if (!key) return null;
  const hit = cache.get(key);
  if (!hit) return null;
  // Refresh recency.
  cache.delete(key);
  cache.set(key, hit);
  return hit;
}

export function writeCachedTitleDetail(key: string, detail: LibraryItem | null | undefined) {
  if (!key) return;
  if (!detail) {
    cache.delete(key);
    return;
  }
  cache.delete(key);
  cache.set(key, detail);
  while (cache.size > MAX_ENTRIES) {
    const oldest = cache.keys().next().value;
    if (oldest === undefined) break;
    cache.delete(oldest);
  }
}

export function clearTitleDetailCache() {
  cache.clear();
}

export type TitleDetailPreview = {
  title: string;
  year: number | null;
  posterUrl: string;
  mediaType: "movie" | "show";
  itemId: string;
};

/** What a card already knows, so the mini detail can paint before the API answers. */
export function titleDetailPreviewFromItem(item?: LibraryItem | JsParam | null): TitleDetailPreview | null {
  if (!item || typeof item !== "object") return null;
  const title = String(item.title || "").trim();
  if (!title) return null;
  const rawYear = Number(item.year);
  return {
    title,
    year: Number.isFinite(rawYear) && rawYear > 0 ? rawYear : null,
    posterUrl: String(item.poster_url || item.poster || "").trim(),
    mediaType: item.media_type === "show" ? "show" : "movie",
    itemId: String(item.library_item_id || item.rating_key || item.plex_rating_key || item.tmdb_id || ""),
  };
}
