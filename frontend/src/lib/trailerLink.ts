import type { LibraryItem } from "../api/types";

/**
 * The title's trailer page on TMDB's website, or "" when we don't know its TMDB number.
 * A plain link: no TMDB API call, and nothing from TMDB is kept. The number comes from the
 * media server or Wikidata.
 */
export function trailerPageUrl(item: Partial<LibraryItem> | null | undefined): string {
  const id = String(item?.tmdb_id ?? "").trim();
  if (!/^[1-9]\d*$/.test(id)) return "";
  const type = String(item?.media_type || "").trim().toLowerCase();
  const path = type === "movie" ? "movie" : ["show", "tv", "series"].includes(type) ? "tv" : "";
  return path ? `https://www.themoviedb.org/${path}/${id}/videos?active_nav_item=Trailers` : "";
}
