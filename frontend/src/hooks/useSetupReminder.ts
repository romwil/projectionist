import { useCallback, useEffect, useSyncExternalStore } from "react";
import { saveFirstRunSetup } from "../api/client";
import { clearAuthSnapshot, loadAuthSnapshot, peekAuthSnapshot } from "../lib/authGate.js";

/**
 * Shared owner setup-reminder flag backed by `/api/features` (`setup_reminder`)
 * and updated immediately when the owner dismisses the reminder or finishes
 * `/setup`. Keeps zero extra network requests on already-configured installs.
 */

let reminderOverride: boolean | null = null;
let serverReminder = false;
let syncedFromSnapshot = false;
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

function currentValue(): boolean {
  if (reminderOverride !== null) return reminderOverride;
  const peeked = peekAuthSnapshot() as { features?: { setup_reminder?: boolean }; isOwner?: boolean } | null;
  if (peeked?.features) {
    return Boolean(peeked.isOwner && peeked.features.setup_reminder);
  }
  return serverReminder;
}

export function setSetupReminderFlag(next: boolean): void {
  reminderOverride = next;
  serverReminder = next;
  emit();
}

export function resetSetupReminderStore(): void {
  reminderOverride = null;
  serverReminder = false;
  syncedFromSnapshot = false;
  emit();
}

export async function dismissSetupReminder(): Promise<void> {
  reminderOverride = false;
  serverReminder = false;
  emit();
  clearAuthSnapshot();
  await saveFirstRunSetup({ dismiss_reminder: true }).catch(() => {});
}

export function useSetupReminder({
  enabled = true,
  isOwner = false,
}: {
  enabled?: boolean;
  isOwner?: boolean;
} = {}) {
  const active = useSyncExternalStore(subscribe, currentValue, currentValue);

  useEffect(() => {
    if (!enabled || !isOwner) return undefined;
    let cancelled = false;
    void loadAuthSnapshot().then((snap: any) => {
      if (cancelled) return;
      const flag = Boolean(snap?.isOwner && snap?.features?.setup_reminder);
      if (reminderOverride === null && (!syncedFromSnapshot || serverReminder !== flag)) {
        syncedFromSnapshot = true;
        serverReminder = flag;
        emit();
      }
    });
    return () => {
      cancelled = true;
    };
  }, [enabled, isOwner]);

  const dismiss = useCallback(() => dismissSetupReminder(), []);

  return {
    reminder: enabled && isOwner ? active : false,
    dismiss,
  };
}
