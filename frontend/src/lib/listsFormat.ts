import type { CuratedList, CuratedListItem, CuratedListShare } from "../api/client";

export type ListSourceFilter = "all" | "mine" | "shared" | "curator" | "courses";

export const LIST_SOURCE_FILTERS: ReadonlyArray<{ id: ListSourceFilter; label: string }> = [
  { id: "all", label: "All" },
  { id: "mine", label: "Mine" },
  { id: "shared", label: "Shared with me" },
  { id: "curator", label: "From curators" },
  { id: "courses", label: "Courses" },
];

/** Format a list's total runtime as "11h 12m" or "48m" (empty when 0). */
export function formatListRuntime(
  totalRuntimeMin?: number | null,
  totalRuntimeMs?: number | null,
): string {
  const mins =
    typeof totalRuntimeMin === "number" && totalRuntimeMin > 0
      ? Math.round(totalRuntimeMin)
      : typeof totalRuntimeMs === "number" && totalRuntimeMs > 0
        ? Math.round(totalRuntimeMs / 60000)
        : 0;
  if (mins <= 0) return "";
  const hours = Math.floor(mins / 60);
  const rem = mins % 60;
  if (hours === 0) return `${rem}m`;
  if (rem === 0) return `${hours}h`;
  return `${hours}h ${rem}m`;
}

export function formatTitleCount(count: number): string {
  const n = Math.max(0, Math.floor(Number(count) || 0));
  return n === 1 ? "1 title" : `${n} titles`;
}

/** Subtitle line on a list card: "9 titles · Made by you" / "Shared by Maya" / "From Sam". */
export function formatListCardSubtitle(list: CuratedList): string {
  const count = Number.isFinite(Number(list.item_count))
    ? Number(list.item_count)
    : Array.isArray(list.items)
      ? list.items.length
      : 0;
  const countLabel = formatTitleCount(count);
  const source = String(list.source || "mine");
  if (source === "curator") {
    const curator = String(list.curator_name || list.owner?.name || "").trim();
    return curator ? `${countLabel} · From ${curator}` : `${countLabel} · From curator`;
  }
  if (source === "shared") {
    const ownerName = String(list.owner?.name || "").trim();
    return ownerName ? `${countLabel} · Shared by ${ownerName}` : `${countLabel} · Shared with you`;
  }
  const sharedCount = Array.isArray(list.shared_with) ? list.shared_with.length : 0;
  if (sharedCount > 0) {
    return `${countLabel} · Shared with ${sharedCount}`;
  }
  return `${countLabel} · Made by you`;
}

/** Eyebrow for list detail: "List · 6 titles · 11h 12m". */
export function formatListDetailEyebrow(list: CuratedList): string {
  const kindLabel = list.list_kind === "course" ? "Course" : "List";
  const count = Array.isArray(list.items) ? list.items.length : Number(list.item_count || 0);
  const parts = [kindLabel, formatTitleCount(count)];
  const runtime = formatListRuntime(list.total_runtime_min, list.total_runtime_ms);
  if (runtime) parts.push(runtime);
  return parts.join(" · ");
}

/** Readable summary of who a list is shared with. */
export function formatSharedWithSummary(sharedWith?: CuratedListShare[] | null): string {
  const entries = Array.isArray(sharedWith) ? sharedWith : [];
  if (entries.length === 0) return "";
  const names = entries.map((entry) =>
    entry.can_edit ? `${entry.name} (can edit)` : entry.name,
  );
  return `Shared with ${names.join(", ")}`;
}

/** Filter lists by the segmented control value. */
export function filterListsBySource(
  lists: CuratedList[],
  filter: ListSourceFilter,
): CuratedList[] {
  if (filter === "all") return lists;
  if (filter === "courses") return lists.filter((list) => list.list_kind === "course");
  return lists.filter((list) => String(list.source || "mine") === filter);
}

/** Pure immutable reorder helper used for both drag-and-drop and keyboard arrows. */
export function moveListItem<T>(items: readonly T[], fromIndex: number, toIndex: number): T[] {
  if (
    fromIndex < 0 ||
    toIndex < 0 ||
    fromIndex >= items.length ||
    toIndex >= items.length ||
    fromIndex === toIndex
  ) {
    return [...items];
  }
  const next = [...items];
  const [moved] = next.splice(fromIndex, 1);
  next.splice(toIndex, 0, moved);
  return next;
}

/** Return the playable items (in library with a rating_key). */
export function playableListItems(items?: CuratedListItem[] | null): CuratedListItem[] {
  if (!Array.isArray(items)) return [];
  return items.filter((item) => Boolean(item.in_library && item.rating_key));
}

/** Pick a random playable item for Shuffle (deterministic when rng is injected). */
export function pickShuffleItem(
  items?: CuratedListItem[] | null,
  rng: () => number = Math.random,
): CuratedListItem | null {
  const playable = playableListItems(items);
  if (playable.length === 0) return null;
  const idx = Math.min(playable.length - 1, Math.floor(Math.max(0, rng()) * playable.length));
  return playable[idx];
}

/** Resolve up to 3 poster URLs for a list's stacked cover preview. */
export function listPreviewPosters(list: CuratedList): string[] {
  if (Array.isArray(list.preview_posters) && list.preview_posters.length > 0) {
    return list.preview_posters.filter(Boolean).slice(0, 3);
  }
  if (Array.isArray(list.items) && list.items.length > 0) {
    return list.items
      .map((item) => String(item.poster_url || "").trim())
      .filter(Boolean)
      .slice(0, 3);
  }
  return [];
}

/** "2 of 5 watched" for a course card (empty for other lists or an empty course). */
export function formatCourseProgress(list: Pick<CuratedList, "list_kind" | "item_count" | "watched_count">): string {
  if (list.list_kind !== "course") return "";
  const total = Number(list.item_count || 0);
  if (!total) return "";
  return `${Math.min(total, Number(list.watched_count || 0))} of ${total} watched`;
}

/** The course to offer on Explore: one already started with a playable next title. */
export function pickCourseInProgress(lists: CuratedList[]): CuratedList | null {
  const started = lists.filter(
    (list) =>
      list.list_kind === "course" &&
      (Number(list.watched_count || 0) > 0 || Number(list.in_progress_count || 0) > 0) &&
      Boolean(list.next_item?.rating_key) &&
      list.next_item?.in_library !== false,
  );
  started.sort((a, b) => Number(b.updated_at || 0) - Number(a.updated_at || 0));
  return started[0] || null;
}
