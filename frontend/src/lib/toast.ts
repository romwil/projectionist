/**
 * One toast system for every short confirmation (design/specs/system.md §2):
 * bottom-left, newest on top, at most three, 5 s with a timer line; errors stay
 * until closed. Replaces UndoToast's own box and the menus' "flash" messages.
 */
import type { ReactNode } from "react";

export type ToastTone = "info" | "success" | "error";

export type ToastInput = {
  text: ReactNode;
  tone?: ToastTone;
  /** A Material Symbols name; defaults by tone. */
  icon?: string;
  actionLabel?: string;
  onAction?: () => void;
  /** Called when the person closes it or it times out (not when it is replaced). */
  onClose?: () => void;
  /** Replaces a toast with the same id instead of stacking a new one. */
  id?: string;
  /** Stays until closed or dismissed in code (the caller owns the timing). */
  sticky?: boolean;
  durationMs?: number;
  testId?: string;
  actionTestId?: string;
  closeTestId?: string;
};

export type ToastItem = ToastInput & { id: string; tone: ToastTone; icon: string };

export const TOAST_MAX = 3;
export const TOAST_MS = 5000;

const ICONS: Record<ToastTone, string> = {
  info: "info",
  success: "check_circle",
  error: "error",
};

let items: ToastItem[] = [];
let seq = 0;
const listeners = new Set<() => void>();

function emit() {
  for (const listener of listeners) listener();
}

/** The toasts on screen, newest first. */
export function getToasts(): ToastItem[] {
  return items;
}

export function subscribeToasts(listener: () => void): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

/** How long a toast stays, or null when it stays until closed. */
export function toastDuration(item: Pick<ToastItem, "tone" | "sticky" | "durationMs">): number | null {
  if (item.sticky || item.tone === "error") return null;
  return item.durationMs ?? TOAST_MS;
}

/** Show a toast; returns its id. */
export function toast(input: ToastInput): string {
  const tone = input.tone ?? "info";
  const id = input.id ?? `toast-${++seq}`;
  const item: ToastItem = { ...input, id, tone, icon: input.icon ?? ICONS[tone] };
  items = [item, ...items.filter((existing) => existing.id !== id)].slice(0, TOAST_MAX);
  emit();
  return id;
}

/** Remove a toast. `closed` runs its onClose (the person closed it or it timed out). */
export function dismissToast(id: string, { closed = false }: { closed?: boolean } = {}): void {
  const item = items.find((existing) => existing.id === id);
  if (!item) return;
  items = items.filter((existing) => existing.id !== id);
  emit();
  if (closed) item.onClose?.();
}

/** Test helper. */
export function resetToasts(): void {
  items = [];
  seq = 0;
  emit();
}
