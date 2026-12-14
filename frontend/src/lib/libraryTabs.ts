import type {JsonObject, JsParam} from "../api/types";
/** Unified Library hub tab routing (`/library?tab=…`). */

export const LIBRARY_TAB_PARAM = "tab";

export const LIBRARY_TABS = [
  { id: "shelves", label: "Shelves", testId: "library-tab-shelves" },
  { id: "watchlist", label: "Watchlist", testId: "library-tab-watchlist" },
  { id: "collections", label: "Collections", testId: "library-tab-collections" },
  { id: "browse", label: "Browse", testId: "library-tab-browse" },
];

export const DEFAULT_LIBRARY_TAB = "shelves";

const TAB_IDS = new Set(LIBRARY_TABS.map((tab) => tab.id));

export function parseLibraryTab(searchParams: JsParam) {
  const raw = String(searchParams?.get?.(LIBRARY_TAB_PARAM) || "")
    .trim()
    .toLowerCase();
  return TAB_IDS.has(raw) ? raw : DEFAULT_LIBRARY_TAB;
}

export function libraryHubPath(tab = DEFAULT_LIBRARY_TAB, extra: JsParam = {}) {
  const params = new URLSearchParams();
  const resolved = String(tab || "").trim().toLowerCase();
  if (resolved && resolved !== DEFAULT_LIBRARY_TAB && TAB_IDS.has(resolved)) {
    params.set(LIBRARY_TAB_PARAM, resolved);
  }
  for (const [key, value] of Object.entries(extra || {})) {
    if (value == null || value === "") continue;
    params.set(key, String(value));
  }
  const qs = params.toString();
  return qs ? `/library?${qs}` : "/library";
}

export function librarySavedPath() {
  return "/library/saved";
}

export function libraryShelvesDetailPath(listId: string) {
  return `/library/shelves/${encodeURIComponent(String(listId))}`;
}

export function libraryCollectionsDetailPath(listId: string) {
  return `/library/collections/${encodeURIComponent(String(listId))}`;
}

/**
 * "New look" Library tabs (design/specs/library.md). Browse opens first and
 * Saved curator responses is a tab, not a link. Old links keep working:
 * `?tab=watchlist` still lands on My list, and `/library/saved` stays a page.
 */
export const LIBRARY_TABS_NEW = [
  { id: "browse", label: "Browse", testId: "library-tab-browse" },
  { id: "watchlist", label: "My list", testId: "library-tab-watchlist" },
  { id: "shelves", label: "Shelves", testId: "library-tab-shelves" },
  { id: "collections", label: "Collections", testId: "library-tab-collections" },
  { id: "saved", label: "Saved", testId: "library-tab-saved" },
];

export const DEFAULT_LIBRARY_TAB_NEW = "browse";

const TAB_IDS_NEW = new Set(LIBRARY_TABS_NEW.map((tab) => tab.id));

export function parseLibraryTabNew(searchParams: JsParam) {
  const raw = String(searchParams?.get?.(LIBRARY_TAB_PARAM) || "")
    .trim()
    .toLowerCase();
  return TAB_IDS_NEW.has(raw) ? raw : DEFAULT_LIBRARY_TAB_NEW;
}
