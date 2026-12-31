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

export type ReducedMotionSource = {
  matchMedia?: (query: string) => { matches: boolean };
  documentElement?: {
    getAttribute?(name: string): string | null;
    dataset?: { reduceMotion?: string };
  } | null;
};

const reducedMotionListeners = new Set<Listener>();
let reducedMotionQuery: {
  matches: boolean;
  addEventListener?: Function;
  removeEventListener?: Function;
  addListener?: Function;
  removeListener?: Function;
} | null = null;
let reducedMotionQueryBound = false;

function reducedMotionRoot(source?: ReducedMotionSource | null) {
  if (source?.documentElement) return source.documentElement;
  if (typeof document === "undefined") return null;
  return document.documentElement;
}

function reducedMotionMedia(source?: ReducedMotionSource | null) {
  if (source?.matchMedia) return source.matchMedia("(prefers-reduced-motion: reduce)");
  if (typeof window === "undefined" || typeof window.matchMedia !== "function")
    return { matches: false };
  return window.matchMedia("(prefers-reduced-motion: reduce)");
}

/** True when the system or the app asks for still motion. */
export function prefersReducedMotion(source?: ReducedMotionSource | null): boolean {
  const root = reducedMotionRoot(source);
  const appFlag =
    root?.dataset?.reduceMotion === "true" || root?.getAttribute?.("data-reduce-motion") === "true";
  if (appFlag) return true;
  return Boolean(reducedMotionMedia(source).matches);
}

function emitReducedMotion() {
  reducedMotionListeners.forEach((fn) => fn());
}

function bindReducedMotionQuery() {
  if (
    reducedMotionQueryBound ||
    typeof window === "undefined" ||
    typeof window.matchMedia !== "function"
  ) {
    return;
  }
  reducedMotionQueryBound = true;
  reducedMotionQuery = window.matchMedia("(prefers-reduced-motion: reduce)");
  const onChange = () => emitReducedMotion();
  if (typeof reducedMotionQuery.addEventListener === "function") {
    reducedMotionQuery.addEventListener("change", onChange);
  } else if (typeof reducedMotionQuery.addListener === "function") {
    reducedMotionQuery.addListener(onChange);
  }
}

export function subscribeReducedMotion(listener: Listener): () => void {
  bindReducedMotionQuery();
  reducedMotionListeners.add(listener);
  return () => {
    reducedMotionListeners.delete(listener);
  };
}

export function getReducedMotionSnapshot(): boolean {
  return prefersReducedMotion();
}

/** Reflect the shared Reduce Motion switch onto `html[data-reduce-motion]`. */
export function applyReducedMotionAttribute(
  root: AttributeTarget | null | undefined,
  reduced: boolean,
): void {
  if (!root) return;
  if (reduced) root.setAttribute("data-reduce-motion", "true");
  else root.removeAttribute("data-reduce-motion");
}

/** App-level Reduce Motion, for a later settings switch. System preference still wins when this is off. */
export function setAppReducedMotion(active: boolean): void {
  if (typeof document === "undefined") return;
  if (active) document.documentElement.dataset.reduceMotion = "true";
  else delete document.documentElement.dataset.reduceMotion;
  emitReducedMotion();
}

/** Test helper to reset module state between runs. */
export function resetBrandMotionForTests(): void {
  busySources.clear();
  offlineSources.clear();
  cachedState = { busy: false, offline: false };
  reducedMotionListeners.clear();
}
