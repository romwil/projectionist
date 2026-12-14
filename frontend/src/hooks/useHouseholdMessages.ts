import { useCallback, useEffect, useSyncExternalStore } from "react";
import {
  dismissHouseholdMessage,
  listHouseholdMessages,
  markNotificationsSeen,
  type HouseholdMessage,
} from "../api/client";

/**
 * Household messages live for this member (design/specs/system.md §3), shared by
 * the banner and the bell's pinned card so one fetch serves both.
 */

const REFRESH_MS = 5 * 60 * 1000;

let items: HouseholdMessage[] = [];
let loadedAt = 0;
let inFlight: Promise<void> | null = null;
const listeners = new Set<() => void>();

function emit() {
  for (const listener of listeners) listener();
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

function snapshot() {
  return items;
}

export function refreshHouseholdMessages({ force = false } = {}): Promise<void> {
  if (inFlight) return inFlight;
  if (!force && Date.now() - loadedAt < REFRESH_MS) return Promise.resolve();
  inFlight = listHouseholdMessages()
    .then((res) => {
      items = Array.isArray(res?.items) ? res.items : [];
      loadedAt = Date.now();
      emit();
    })
    .catch(() => {})
    .finally(() => {
      inFlight = null;
    });
  return inFlight;
}

/** Close the banner for this member right away; the server call follows. */
export async function closeHouseholdBanner(messageId: string): Promise<void> {
  items = items.map((item) => (item.id === messageId ? { ...item, banner: false } : item));
  emit();
  await dismissHouseholdMessage(messageId).catch(() => {});
}

/**
 * Dismiss a pinned household message from the bell panel: removes it from both
 * the bell and the banner immediately, closes the banner server-side while the
 * note is still live, and marks its inbox notification seen so it stays gone
 * across reloads.
 */
export async function dismissHouseholdMessageFromBell(messageId: string): Promise<void> {
  const target = items.find((item) => item.id === messageId);
  items = items.filter((item) => item.id !== messageId);
  emit();
  await dismissHouseholdMessage(messageId).catch(() => {});
  if (target?.notification_id) {
    await markNotificationsSeen({ ids: [target.notification_id] }).catch(() => {});
  }
}

/** Reflect "Mark all as read" on pinned messages already in the shared store. */
export function markHouseholdMessagesRead(notificationIds: readonly string[]): void {
  const idSet = new Set(notificationIds.filter(Boolean));
  if (!idSet.size) return;
  let changed = false;
  items = items.map((item) => {
    if (!item.read && idSet.has(item.notification_id)) {
      changed = true;
      return { ...item, read: true };
    }
    return item;
  });
  if (changed) emit();
}

/** Test helper. */
export function resetHouseholdMessages(next: HouseholdMessage[] = []) {
  items = next;
  loadedAt = 0;
  inFlight = null;
  emit();
}

export function useHouseholdMessages({ enabled = true } = {}) {
  const current = useSyncExternalStore(subscribe, snapshot, snapshot);
  useEffect(() => {
    if (!enabled) return undefined;
    void refreshHouseholdMessages();
    const onFocus = () => void refreshHouseholdMessages();
    const timer = window.setInterval(() => {
      if (document.visibilityState === "visible") void refreshHouseholdMessages({ force: true });
    }, REFRESH_MS);
    window.addEventListener("focus", onFocus);
    return () => {
      window.clearInterval(timer);
      window.removeEventListener("focus", onFocus);
    };
  }, [enabled]);
  const close = useCallback((id: string) => closeHouseholdBanner(id), []);
  const dismiss = useCallback((id: string) => dismissHouseholdMessageFromBell(id), []);
  return { items: enabled ? current : [], close, dismiss };
}
