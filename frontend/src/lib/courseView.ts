import type { CuratedList, CuratedListItem } from "../api/client";

export type CourseModule = {
  key: string;
  title: string;
  subtitle: string;
  items: CuratedListItem[];
  /** Index of the module's first item in the whole course (for numbering). */
  startIndex: number;
  watched: number;
};

export type SyllabusSessionLike = {
  id: string;
  item_ids?: string[];
  completed_at?: number | null;
};

export function isWatched(item: CuratedListItem): boolean {
  return item.watch_state === "watched";
}

export function isInProgress(item: CuratedListItem): boolean {
  return item.watch_state === "in_progress" && Number(item.view_offset_ms || 0) > 0;
}

/** Consecutive items with the same module title form one module. */
export function groupCourseModules(items: CuratedListItem[]): CourseModule[] {
  const modules: CourseModule[] = [];
  items.forEach((item, index) => {
    const title = String(item.group_title || "").trim();
    const last = modules[modules.length - 1];
    if (last && last.title === title) {
      last.items.push(item);
      if (isWatched(item)) last.watched += 1;
      return;
    }
    modules.push({
      key: `${index}-${title || "ungrouped"}`,
      title,
      subtitle: String(item.group_subtitle || "").trim(),
      items: [item],
      startIndex: index,
      watched: isWatched(item) ? 1 : 0,
    });
  });
  return modules;
}

export function courseHasModules(items: CuratedListItem[]): boolean {
  return items.some((item) => String(item.group_title || "").trim());
}

/** A course with neither modules nor notes needs organizing. */
export function courseNeedsOrganizing(items: CuratedListItem[]): boolean {
  if (!items.length) return false;
  return !courseHasModules(items) && !items.some((item) => String(item.note || "").trim());
}

export function courseProgress(list: Pick<CuratedList, "watched_count">, items: CuratedListItem[]) {
  const total = items.length;
  const counted = items.filter(isWatched).length;
  const watched = Math.min(total, Number.isFinite(list.watched_count) ? Number(list.watched_count) : counted);
  return { watched, total, pct: total ? Math.round((watched / total) * 100) : 0 };
}

/** The next title to watch: the server's pick, else in progress, else the first unwatched. */
export function nextCourseItem(
  list: Pick<CuratedList, "next_item_id">,
  items: CuratedListItem[],
): CuratedListItem | null {
  const playable = (item: CuratedListItem) => Boolean(item.rating_key) && item.in_library !== false;
  if (list.next_item_id) {
    const picked = items.find((item) => item.id === list.next_item_id);
    if (picked && playable(picked)) return picked;
  }
  return (
    items.find((item) => playable(item) && isInProgress(item)) ||
    items.find((item) => playable(item) && !isWatched(item)) ||
    null
  );
}

export function sessionForModule(
  module: CourseModule,
  sessions: SyllabusSessionLike[],
): SyllabusSessionLike | null {
  const first = module.items[0]?.id;
  if (!first) return null;
  return sessions.find((session) => (session.item_ids || []).includes(first)) || null;
}

export function discussCoursePrompt(list: Pick<CuratedList, "name">, item: CuratedListItem): string {
  const lines = [`I'm taking the course "${list.name}" and want to talk about ${item.title}${item.year ? ` (${item.year})` : ""}.`];
  const module = String(item.group_title || "").trim();
  if (module) lines.push(`It's in the module "${module}".`);
  const note = String(item.note || "").trim();
  if (note) lines.push(`The course note says: ${note}`);
  lines.push("If what we discuss changes how you'd describe it, offer to update the note in my copy.");
  return lines.join(" ");
}

export function organizeCoursePrompt(list: Pick<CuratedList, "name" | "id">): string {
  return `Please organize my course "${list.name}" (list id ${list.id}) into modules with a short note on each title, using update_list_item.`;
}

export function chatPrefillHref(prompt: string): string {
  return `/chat?prefill=${encodeURIComponent(prompt)}`;
}
