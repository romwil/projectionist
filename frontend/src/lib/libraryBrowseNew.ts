/**
 * Library → Browse under "New look" (design/specs/library.md).
 * The state lives in the URL (`?type=movie&genre=Noir&sort=title`); defaults are
 * left out so a plain /library?tab=browse stays short and shareable.
 */

export type LibraryType = "" | "movie" | "tv";
export type LibraryWatch = "" | "unwatched" | "in_progress" | "watched";

export type LibrarySortId = "added" | "title" | "year" | "rating" | "watched";

export const LIBRARY_SORTS: { id: LibrarySortId; label: string; sort: string; dir: "asc" | "desc" }[] = [
  { id: "added", label: "Recently added", sort: "added_at", dir: "desc" },
  { id: "title", label: "Title", sort: "title", dir: "asc" },
  { id: "year", label: "Year", sort: "year", dir: "desc" },
  { id: "rating", label: "Rating", sort: "vote_average", dir: "desc" },
  { id: "watched", label: "Recently watched", sort: "last_viewed_at", dir: "desc" },
];

export const LIBRARY_TYPES: { value: LibraryType; label: string }[] = [
  { value: "", label: "All" },
  { value: "movie", label: "Movies" },
  { value: "tv", label: "TV" },
];

export const LIBRARY_WATCH: { value: LibraryWatch; label: string }[] = [
  { value: "", label: "Any" },
  { value: "unwatched", label: "Unwatched" },
  { value: "in_progress", label: "In progress" },
  { value: "watched", label: "Watched" },
];

export const LIBRARY_PAGE_SIZE = 48;

export type LibraryBrowseState = {
  type: LibraryType;
  watch: LibraryWatch;
  genre: string;
  decade: string;
  language: string;
  sort: LibrarySortId;
  table: boolean;
};

const WATCH_VALUES = new Set(["unwatched", "in_progress", "watched"]);
const SORT_IDS = new Set(LIBRARY_SORTS.map((entry) => entry.id));

export function parseLibraryBrowse(params: URLSearchParams): LibraryBrowseState {
  const type = String(params.get("type") || "").toLowerCase();
  const watch = String(params.get("watch") || "").toLowerCase();
  const sort = String(params.get("sort") || "").toLowerCase();
  const decade = String(params.get("decade") || "").trim();
  return {
    type: type === "movie" || type === "tv" ? type : "",
    watch: WATCH_VALUES.has(watch) ? (watch as LibraryWatch) : "",
    genre: String(params.get("genre") || "").trim(),
    decade: /^\d{4}$/.test(decade) ? decade : "",
    language: String(params.get("language") || "").trim().toLowerCase(),
    sort: SORT_IDS.has(sort as LibrarySortId) ? (sort as LibrarySortId) : "added",
    table: params.get("view") === "table",
  };
}

/** Write the browse state over `base`, dropping defaults. Other params (tab) stay. */
export function buildLibraryBrowseParams(
  base: URLSearchParams,
  state: LibraryBrowseState,
): URLSearchParams {
  const next = new URLSearchParams(base);
  for (const key of ["type", "watch", "genre", "decade", "language", "sort", "view"]) next.delete(key);
  if (state.type) next.set("type", state.type);
  if (state.watch) next.set("watch", state.watch);
  if (state.genre) next.set("genre", state.genre);
  if (state.decade) next.set("decade", state.decade);
  if (state.language) next.set("language", state.language);
  if (state.sort !== "added") next.set("sort", state.sort);
  if (state.table) next.set("view", "table");
  return next;
}

/** Filters for `queryLibrary` (GET /api/library/query). */
export function libraryQueryFilters(
  state: LibraryBrowseState,
  { offset = 0, limit = LIBRARY_PAGE_SIZE }: { offset?: number; limit?: number } = {},
): Record<string, string | number | boolean> {
  const sort = LIBRARY_SORTS.find((entry) => entry.id === state.sort) || LIBRARY_SORTS[0];
  const filters: Record<string, string | number | boolean> = {
    sort: sort.sort,
    sort_dir: sort.dir,
    offset,
    limit,
  };
  if (state.type === "movie") filters.media_type = "movie";
  if (state.type === "tv") filters.media_type = "show";
  if (state.watch === "unwatched") filters.unwatched_only = true;
  if (state.watch === "in_progress") filters.in_progress_only = true;
  if (state.watch === "watched") filters.watched_only = true;
  if (state.genre) filters.genres = state.genre;
  if (state.decade) {
    const start = Number(state.decade);
    filters.year_from = start;
    filters.year_to = start + 9;
  }
  if (state.language) filters.original_language = state.language;
  return filters;
}

/** Filters that sit behind the phone "Filters · N" button (everything but Type). */
export function activeLibraryFilterCount(state: LibraryBrowseState): number {
  return [state.watch, state.genre, state.decade, state.language].filter(Boolean).length;
}

export function hasLibraryFilters(state: LibraryBrowseState): boolean {
  return Boolean(state.type) || activeLibraryFilterCount(state) > 0;
}

export function clearLibraryFilters(state: LibraryBrowseState): LibraryBrowseState {
  return { ...state, type: "", watch: "", genre: "", decade: "", language: "" };
}

/** "312 movies", "1 show", "48 titles". */
export function libraryCountLabel(total: number, type: LibraryType): string {
  const n = Math.max(0, Math.floor(Number(total) || 0));
  const noun = type === "movie" ? ["movie", "movies"] : type === "tv" ? ["show", "shows"] : ["title", "titles"];
  return `${n.toLocaleString("en-US")} ${n === 1 ? noun[0] : noun[1]}`;
}

/** "No movies match these filters." */
export function libraryEmptyLabel(type: LibraryType): string {
  const noun = type === "movie" ? "movies" : type === "tv" ? "shows" : "titles";
  return `No ${noun} match these filters.`;
}

/** Fraction (0–1) of an in-progress title, or null when it is not partly watched. */
export function libraryProgressFraction(item: Record<string, unknown> | null | undefined): number | null {
  if (!item) return null;
  const total = Number(item.total_episode_count) || 0;
  if (total > 0) {
    if (item.unwatched_episode_count == null) return null;
    const unwatched = Number(item.unwatched_episode_count) || 0;
    if (unwatched <= 0 || unwatched >= total) return null;
    return (total - unwatched) / total;
  }
  const offset = Number(item.view_offset_ms) || 0;
  const views = Number(item.view_count) || 0;
  const runtime = (Number(item.runtime_minutes) || 0) * 60_000;
  if (views > 0 || offset <= 0) return null;
  if (runtime <= 0) return 0.5;
  return Math.min(0.97, Math.max(0.03, offset / runtime));
}

export type DecadeBucket = { decade_start?: number | string; count?: number };

export function decadeOptions(buckets: DecadeBucket[] | null | undefined): string[] {
  const seen = new Set<string>();
  for (const bucket of buckets || []) {
    const start = Number(bucket?.decade_start);
    if (Number.isFinite(start) && start > 0) seen.add(String(Math.floor(start / 10) * 10));
  }
  return [...seen].sort((a, b) => Number(b) - Number(a));
}

export function decadeLabel(value: string): string {
  return /^\d{4}$/.test(value) ? `${value}s` : value;
}
