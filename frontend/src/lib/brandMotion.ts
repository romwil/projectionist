/**
 * Brand v2 motion state store: drives `html[data-busy]` and `html[data-offline]`
 * from real client-side activity (BellMenu's running jobs/tasks and bulk progress)
 * and reachability (navigator.onLine + serverHealth), without polling any
 * non-existent endpoint.
 */

export type BrandMotionState = {
  busy: boolean;
  offline: boolean;
};

export type AttributeTarget = {
  setAttribute(name: string, value: string): void;
  removeAttribute(name: string): void;
};

type Listener = () => void;

const busySources = new Set<string>();
const offlineSources = new Set<string>();
const listeners = new Set<Listener>();

let cachedState: BrandMotionState = { busy: false, offline: false };

function emit() {
  const nextBusy = busySources.size > 0;
  const nextOffline = offlineSources.size > 0;
  if (nextBusy === cachedState.busy && nextOffline === cachedState.offline) return;
  cachedState = { busy: nextBusy, offline: nextOffline };
  listeners.forEach((fn) => fn());
}

/**
 * Pure helper: reflect busy/offline state onto `document.documentElement`.
 * Offline takes precedence (lamp dims to 40%, reels stay still), so `data-busy`
 * is cleared while `data-offline="true"` is active.
 */
export function applyBrandMotionAttributes(
  root: AttributeTarget | null | undefined,
  state: BrandMotionState,
): void {
  if (!root) return;
  if (state.offline) {
    root.setAttribute("data-offline", "true");
    root.removeAttribute("data-busy");
    return;
  }
  root.removeAttribute("data-offline");
  if (state.busy) {
    root.setAttribute("data-busy", "true");
  } else {
    root.removeAttribute("data-busy");
  }
}

export function setBrandBusySource(source: string, active: boolean): void {
  if (active) {
    busySources.add(source);
  } else {
    busySources.delete(source);
  }
  emit();
}

export function setBrandOfflineSource(source: string, offline: boolean): void {
  if (offline) {
    offlineSources.add(source);
  } else {
    offlineSources.delete(source);
  }
  emit();
}

export function getBrandMotionState(): BrandMotionState {
  return cachedState;
}

export function subscribeBrandMotion(listener: Listener): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

/** Test helper to reset module state between runs. */
export function resetBrandMotionForTests(): void {
  busySources.clear();
  offlineSources.clear();
  cachedState = { busy: false, offline: false };
}
