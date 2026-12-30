/**
 * What the flickering lamp in the Projectionist icon knows: is something the member
 * asked for still on its way? A request counts when it starts just after a tap,
 * a key or a page load. Background polling never counts.
 */
const GESTURE_MS = 1200;

let lastGesture = now();
let pending = 0;
const listeners = new Set<() => void>();

function now() {
  return typeof performance === "undefined" ? Date.now() : performance.now();
}

function emit() {
  for (const listener of listeners) listener();
}

export function noteGesture() {
  lastGesture = now();
}

/** Start counting a request; call the returned function when it ends, however it ends. */
export function beginWork(at = now()): () => void {
  if (at - lastGesture > GESTURE_MS) return () => {};
  pending += 1;
  emit();
  let ended = false;
  return () => {
    if (ended) return;
    ended = true;
    pending -= 1;
    emit();
  };
}

export function isWorking() {
  return pending > 0;
}

export function subscribeWorking(listener: () => void) {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}
