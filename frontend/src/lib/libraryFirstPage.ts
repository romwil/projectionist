/**
 * The Library page's last known first screen (recently added, no filters), kept per
 * member so the page paints at once and refreshes behind it. Cleared on sign-out.
 */
import type { LibraryItem } from "../api/types";

type Store = Pick<Storage, "getItem" | "setItem" | "removeItem">;
type Viewer = { user?: { id?: string | number } | null; multiUserEnabled?: boolean; isYouth?: boolean } | null | undefined;

export type LibraryFirstPage = { items: LibraryItem[]; total: number; hasMore: boolean };

export const LIBRARY_FIRST_PAGE_KEY = "projectionist.libraryFirstPage.v1";
const MAX_AGE_MS = 7 * 24 * 60 * 60 * 1000;

function localStore(): Store | null {
  try {
    return globalThis.localStorage ?? null;
  } catch {
    return null;
  }
}

/**
 * Whose list this is; empty when we can't tell, and then nothing is kept or shown.
 * Youth accounts always wait for the server: their rating limit may have changed.
 */
export function libraryViewerKey(snapshot: Viewer): string {
  if (snapshot?.isYouth) return "";
  const id = snapshot?.user?.id;
  if (id != null && id !== "") return `user:${id}`;
  return snapshot && snapshot.multiUserEnabled === false ? "household" : "";
}

export function readLibraryFirstPage(viewer: string, store: Store | null = localStore(), now = Date.now()): LibraryFirstPage | null {
  if (!viewer || !store) return null;
  try {
    const saved = JSON.parse(store.getItem(LIBRARY_FIRST_PAGE_KEY) || "null");
    if (saved?.viewer !== viewer || !Array.isArray(saved.items) || saved.items.length === 0) return null;
    if (!(now - Number(saved.savedAt) < MAX_AGE_MS)) return null;
    return { items: saved.items, total: Number(saved.total) || saved.items.length, hasMore: Boolean(saved.hasMore) };
  } catch {
    return null;
  }
}

export function writeLibraryFirstPage(viewer: string, page: LibraryFirstPage, store: Store | null = localStore(), now = Date.now()) {
  if (!viewer || !store) return;
  try {
    store.setItem(LIBRARY_FIRST_PAGE_KEY, JSON.stringify({ viewer, savedAt: now, ...page }));
  } catch {
    // Storage is full or off: the page just loads as before.
  }
}

export function clearLibraryFirstPage(store: Store | null = localStore()) {
  try {
    store?.removeItem(LIBRARY_FIRST_PAGE_KEY);
  } catch {
    // storage unavailable
  }
}
