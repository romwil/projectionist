import { useEffect, useSyncExternalStore } from "react";
import { clearAuthSnapshot, loadAuthSnapshot } from "../lib/authGate.js";

/**
 * Whether this owner should still add a code. It comes with `/api/features`
 * (`owner_code_reminder`, the same answer as `remind` on `/api/auth/owner-code`),
 * and changes at once when they set one up. Anything that nags about it reads this.
 */

let remind = false;
const listeners = new Set<() => void>();

function put(next: boolean) {
  if (next === remind) return;
  remind = next;
  for (const listener of listeners) listener();
}

/** Set by the pages that change it. The next page load reads it afresh. */
export function setOwnerCodeReminder(next: boolean): void {
  clearAuthSnapshot();
  put(next);
}

export function useOwnerCodeReminder(isOwner: boolean): boolean {
  const value = useSyncExternalStore(
    (listener) => {
      listeners.add(listener);
      return () => listeners.delete(listener);
    },
    () => remind,
    () => remind,
  );
  useEffect(() => {
    if (!isOwner) return undefined;
    let live = true;
    void loadAuthSnapshot().then((snap: any) => {
      if (live) put(Boolean(snap?.isOwner && snap?.features?.owner_code_reminder));
    });
    return () => {
      live = false;
    };
  }, [isOwner]);
  return isOwner && value;
}
