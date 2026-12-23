import type {
  NotificationChannelRow,
  NotificationPrefChannel,
  NotificationPrefKind,
  NotificationPrefsMatrix,
  TestPushResponse,
} from "../api/types";

export type NotificationMatrixRowSpec = {
  kind: NotificationPrefKind;
  title: string;
  description: string;
};

export type NotificationChannelSpec = {
  id: NotificationPrefChannel;
  label: string;
  shortLabel: string;
};

/** Exact row order and copy from design/boards/settings-admin/settings-notifications.html. */
export const NOTIFICATION_MATRIX_ROWS: readonly NotificationMatrixRowSpec[] = [
  {
    kind: "curator_note",
    title: "Notes from your curator",
    description: "A short why, when there's something for you",
  },
  {
    kind: "weekly_letter",
    title: "Weekly letter",
    description: "Sunday morning, from your curator",
  },
  {
    kind: "arrival",
    title: "Arrivals you asked for",
    description: "When a queued title is ready to play",
  },
  {
    kind: "new_in_collection",
    title: "New in the collection",
    description: "A weekly round-up of new titles",
  },
  {
    kind: "household_message",
    title: "Household messages",
    description: "From the owner",
  },
  {
    kind: "security",
    title: "Sign-in and security",
    description: "New device, passkey added. Always on",
  },
] as const;

export const NOTIFICATION_CHANNELS: readonly NotificationChannelSpec[] = [
  { id: "app", label: "In the app", shortLabel: "App" },
  { id: "email", label: "Email", shortLabel: "Email" },
  { id: "push", label: "Push", shortLabel: "Push" },
] as const;

export const DEFAULT_LOCKED_NOTIFICATION_PREFS: Partial<
  Record<NotificationPrefKind, NotificationPrefChannel[]>
> = {
  security: ["app", "email"],
};

export const DEFAULT_NOTIFICATION_PREFS: NotificationPrefsMatrix = {
  curator_note: { app: true, email: false, push: true },
  weekly_letter: { app: false, email: true, push: false },
  arrival: { app: true, email: true, push: true },
  new_in_collection: { app: true, email: false, push: false },
  household_message: { app: true, email: true, push: true },
  security: { app: true, email: true, push: false },
};

export function isLockedNotificationPref(
  kind: NotificationPrefKind,
  channel: NotificationPrefChannel,
  locked: Partial<Record<NotificationPrefKind, NotificationPrefChannel[]>> = DEFAULT_LOCKED_NOTIFICATION_PREFS,
): boolean {
  const lockedChannels = locked[kind] ?? DEFAULT_LOCKED_NOTIFICATION_PREFS[kind] ?? [];
  return lockedChannels.includes(channel);
}

export function normalizeNotificationPrefs(
  raw?: Partial<Record<NotificationPrefKind, Partial<NotificationChannelRow>>> | null,
  locked: Partial<Record<NotificationPrefKind, NotificationPrefChannel[]>> = DEFAULT_LOCKED_NOTIFICATION_PREFS,
): NotificationPrefsMatrix {
  const out = {} as NotificationPrefsMatrix;
  for (const row of NOTIFICATION_MATRIX_ROWS) {
    const defaults = DEFAULT_NOTIFICATION_PREFS[row.kind];
    const incoming = raw?.[row.kind];
    out[row.kind] = {
      app: isLockedNotificationPref(row.kind, "app", locked)
        ? true
        : typeof incoming?.app === "boolean"
          ? incoming.app
          : defaults.app,
      email: isLockedNotificationPref(row.kind, "email", locked)
        ? true
        : typeof incoming?.email === "boolean"
          ? incoming.email
          : defaults.email,
      push: isLockedNotificationPref(row.kind, "push", locked)
        ? true
        : typeof incoming?.push === "boolean"
          ? incoming.push
          : defaults.push,
    };
  }
  return out;
}

export function toggleNotificationPref(
  matrix: NotificationPrefsMatrix,
  kind: NotificationPrefKind,
  channel: NotificationPrefChannel,
  locked: Partial<Record<NotificationPrefKind, NotificationPrefChannel[]>> = DEFAULT_LOCKED_NOTIFICATION_PREFS,
): NotificationPrefsMatrix | null {
  if (isLockedNotificationPref(kind, channel, locked)) {
    return null;
  }
  return {
    ...matrix,
    [kind]: {
      ...matrix[kind],
      [channel]: !matrix[kind][channel],
    },
  };
}

export function describeTestPushResult(
  result: TestPushResponse | null | undefined,
): { tone: "success" | "info" | "error"; text: string } {
  if (!result) {
    return { tone: "error", text: "Could not send a test push." };
  }
  if (result.ok || result.status === "sent") {
    return {
      tone: "success",
      text: result.detail || "Test push sent.",
    };
  }
  if (result.status === "not_configured" || result.status === "unavailable") {
    return {
      tone: "info",
      text: result.detail || "Push notifications aren't set up on this server yet.",
    };
  }
  return {
    tone: "error",
    text: result.detail || "Could not send a test push.",
  };
}
