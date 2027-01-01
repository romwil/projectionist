/**
 * The bell panel ("Updates", design/specs/bell-v3.md): what each inbox
 * notification looks like under "For you" and "Needs you", and one quiet
 * line for running work. Pure, so the panel only renders.
 */

export type BellTab = "for-you" | "needs-you";

export type BellNotification = {
  id: string;
  kind?: string;
  title?: string;
  body?: string | null;
  message?: string | null;
  payload?: Record<string, unknown> | null;
  poster_url?: string | null;
  created_at?: number | null;
  read_at?: number | null;
  seen_at?: number | null;
  related_id?: string | number | null;
  from_display_name?: string | null;
};

const NEEDS_YOU_KINDS = new Set(["access-request", "approval", "owner-alert", "live-studio"]);

function text(value: unknown): string {
  return typeof value === "string" ? value.trim() : "";
}

export function isNeedsYouItem(item: Pick<BellNotification, "kind">): boolean {
  return NEEDS_YOU_KINDS.has(text(item.kind));
}

export function splitBellItems(items: readonly BellNotification[]): {
  forYou: BellNotification[];
  needsYou: BellNotification[];
} {
  const forYou: BellNotification[] = [];
  const needsYou: BellNotification[] = [];
  for (const item of items) {
    if (isNeedsYouItem(item)) needsYou.push(item);
    else forYou.push(item);
  }
  return { forYou, needsYou };
}

export function workingLine(jobs: readonly Pick<BellJob, "label" | "percent" | "state">[]): string {
  const running = jobs.filter((job) => job.state === "running");
  if (!running.length) return "";
  const job = running[0];
  if (typeof job.percent === "number") return `${job.label} · ${Math.round(job.percent)}%`;
  return job.label;
}

export type BellAction =
  | "approve-access"
  | "decline-access"
  | "apply-suggestion"
  | "let-in"
  | "refuse"
  | "send-seerr"
  | "decline-held"
  | "open";

export type BellItemView = {
  id: string;
  icon: string;
  /** An initial in a round accent chip (a person or the curator) instead of an icon. */
  initial: string | null;
  posterUrl: string | null;
  title: string;
  body: string;
  unread: boolean;
  createdAt: number | null;
  actions: BellAction[];
  href: string | null;
};

const KIND_ICONS: Record<string, string> = {
  arrival: "movie",
  "new-episode": "tv",
  "access-request": "person_add",
  account: "shield_person",
  digest: "auto_awesome",
  nudge: "auto_awesome",
  recommendation: "thumb_up",
  "library-share": "share",
  "year-in-review": "calendar_month",
  "household-message": "campaign",
  "live-studio": "live_tv",
  "live-antenna": "settings_input_antenna",
  approval: "how_to_reg",
  "owner-alert": "error",
};

export type BellHouseholdMessage = {
  id: string;
  notification_id: string;
  body: string;
  from_name: string;
  created_at: number;
  expires_at: number;
  read: boolean;
  banner: boolean;
};

/** Live household messages pinned at the top of "For you", newest first. */
export function activePinnedMessages(
  messages: readonly BellHouseholdMessage[],
  nowSeconds: number = Date.now() / 1000,
): BellHouseholdMessage[] {
  return messages
    .filter((msg) => {
      if (!msg || !text(msg.body)) return false;
      if (
        typeof msg.expires_at === "number" &&
        msg.expires_at > 0 &&
        msg.expires_at <= nowSeconds
      ) {
        return false;
      }
      return true;
    })
    .sort((a, b) => (b.created_at ?? 0) - (a.created_at ?? 0));
}

/**
 * Omit regular inbox rows that are already shown as pinned household-message
 * cards at the top of "For you", so the same note isn't listed twice.
 */
export function filterOutPinnedNotifications(
  items: readonly BellNotification[],
  pinned: readonly Pick<BellHouseholdMessage, "id" | "notification_id">[],
): BellNotification[] {
  if (!pinned.length) return [...items];
  const pinnedNotifIds = new Set(pinned.map((m) => text(m.notification_id)).filter(Boolean));
  const pinnedMsgIds = new Set(pinned.map((m) => text(m.id)).filter(Boolean));
  return items.filter((item) => {
    if (pinnedNotifIds.has(String(item.id))) return false;
    if (text(item.kind) === "household-message" && item.related_id != null) {
      if (pinnedMsgIds.has(String(item.related_id))) return false;
    }
    return true;
  });
}

/**
 * Unread counts for the "For you" tab badge and the topbar bell dot, counting
 * unread pinned household messages without double-counting inbox rows.
 */
export function countBellUnread({
  items,
  pinned,
  serverUnread,
  itemsLoaded,
}: {
  items: readonly BellNotification[];
  pinned: readonly BellHouseholdMessage[];
  serverUnread: number;
  itemsLoaded: boolean;
}): { forYouUnread: number; needsYouUnread: number; bellUnread: number } {
  const visible = filterOutPinnedNotifications(items, pinned);
  const split = splitBellItems(visible);
  const unreadPinned = pinned.filter((m) => !m.read).length;
  const forYouUnread = split.forYou.filter(isUnread).length + unreadPinned;
  const needsYouUnread = split.needsYou.filter(isUnread).length;
  const localUnread = forYouUnread + needsYouUnread;
  const base = Math.max(0, Number(serverUnread) || 0);
  const bellUnread = itemsLoaded ? Math.max(base, localUnread) : Math.max(base, unreadPinned);
  return { forYouUnread, needsYouUnread, bellUnread };
}

export function isUnread(item: Pick<BellNotification, "read_at" | "seen_at">): boolean {
  return !item.read_at && !item.seen_at;
}

/** One notification as a row under "For you". */
export function bellItemView(
  item: BellNotification,
  { isOwner = false }: { isOwner?: boolean } = {},
): BellItemView {
  const kind = text(item.kind);
  const payload = (item.payload || {}) as Record<string, unknown>;
  const from = text(item.from_display_name);
  const person = kind === "recommendation" || kind === "library-share";
  const actions: BellAction[] = [];
  if (kind === "access-request" && isOwner && item.related_id != null && !item.read_at) {
    actions.push("approve-access", "decline-access");
  }
  // Live Studio tune-up: one tap applies the Curator's changes (owner only, until it's handled).
  if (kind === "live-studio" && isOwner && text(payload.suggestion_id) && !item.read_at) {
    actions.push("apply-suggestion");
  }
  if (kind === "approval" && isOwner && item.related_id != null && !item.read_at) {
    if (text(payload.approval_kind) === "held_request") {
      actions.push("send-seerr", "decline-held");
    } else {
      actions.push("let-in", "refuse");
    }
  }
  const path = text(payload.path) || null;
  return {
    id: String(item.id),
    icon: KIND_ICONS[kind] || "notifications",
    initial: person && from ? from.charAt(0).toUpperCase() : null,
    posterUrl: text(item.poster_url) || null,
    title: text(item.title) || "Update",
    body: text(item.body) || text(item.message),
    unread: isUnread(item),
    createdAt: item.created_at ?? null,
    actions,
    href: path && path.startsWith("/") ? path : null,
  };
}

export type BellJob = {
  id: string;
  label: string;
  detail: string;
  percent: number | null;
  state: "running" | "failed" | "done";
  finishedAt: number | null;
  /** A scheduled task's name, for Retry now / View log. */
  taskName: string | null;
  /** A failed Plex watched-state sync that can be retried from Needs you. */
  retryWatched?: { ratingKey: string; watched: boolean } | null;
};

export type ActivityGroups = { running: BellJob[]; needsYou: BellJob[]; done: BellJob[] };

const DAY_SECONDS = 24 * 60 * 60;

/** Running first, then failures (Needs you), then the last day's finished work. */
export function groupActivity(
  jobs: BellJob[],
  nowSeconds: number = Date.now() / 1000,
): ActivityGroups {
  const recent = (job: BellJob) =>
    job.finishedAt == null || nowSeconds - job.finishedAt <= DAY_SECONDS;
  const byNewest = (a: BellJob, b: BellJob) => (b.finishedAt ?? 0) - (a.finishedAt ?? 0);
  return {
    running: jobs.filter((job) => job.state === "running"),
    needsYou: jobs.filter((job) => job.state === "failed" && recent(job)).sort(byNewest),
    done: jobs
      .filter((job) => job.state === "done" && recent(job))
      .sort(byNewest)
      .slice(0, 5),
  };
}

type ScheduledTask = {
  name?: string;
  description?: string;
  running?: boolean;
  progress?: { current?: number; total?: number; percent?: number; message?: string } | null;
  last_status?: string;
  last_finished_at?: number | null;
  last_run_summary_line?: string;
  quarantine?: { last_error?: string } | null;
};

function percentOf(progress: ScheduledTask["progress"]): number | null {
  if (!progress) return null;
  if (typeof progress.percent === "number") return Math.max(0, Math.min(100, progress.percent));
  if (progress.total && progress.current != null)
    return Math.round((progress.current / progress.total) * 100);
  return null;
}

/** A scheduled task (owner only) as a job row, or null when it has nothing to show. */
export function taskToJob(task: ScheduledTask): BellJob | null {
  const name = text(task.name);
  if (!name) return null;
  const label = text(task.description) || name.replace(/[_-]+/g, " ");
  const finishedAt = typeof task.last_finished_at === "number" ? task.last_finished_at : null;
  if (task.running) {
    const counts =
      task.progress?.total != null
        ? `${task.progress.current ?? 0} of ${task.progress.total}`
        : text(task.progress?.message);
    return {
      id: `task:${name}`,
      label,
      detail: counts,
      percent: percentOf(task.progress),
      state: "running",
      finishedAt: null,
      taskName: name,
    };
  }
  const status = text(task.last_status).toLowerCase();
  if (status === "failed" || status === "error") {
    const error =
      text(task.quarantine?.last_error) || text(task.last_run_summary_line) || "It didn't finish.";
    return {
      id: `task:${name}`,
      label,
      detail: error,
      percent: null,
      state: "failed",
      finishedAt,
      taskName: name,
    };
  }
  if (status === "ok" || status === "success" || status === "completed") {
    return {
      id: `task:${name}`,
      label,
      detail: text(task.last_run_summary_line),
      percent: null,
      state: "done",
      finishedAt,
      taskName: name,
    };
  }
  return null;
}

/** The progress ring's share, 0–1, from what this person started; null hides the ring. */
export function ringShare(jobs: Pick<BellJob, "state" | "percent">[]): number | null {
  const running = jobs.filter((job) => job.state === "running");
  if (!running.length) return null;
  const known = running.map((job) => job.percent).filter((p): p is number => typeof p === "number");
  if (!known.length) return 0.25;
  return Math.max(0.05, Math.min(1, known.reduce((a, b) => a + b, 0) / known.length / 100));
}
