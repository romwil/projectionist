/** Fetch a lazy chunk once the page is idle, so its first use does not wait on it. Returns a cancel. */
export function prefetchWhenIdle(load: () => Promise<unknown>): () => void {
  if (typeof window === "undefined") return () => {};
  const run = () => {
    // Some browsers remember a failed module and never fetch it again: leave it for its first use.
    if (navigator.onLine === false) return;
    load().catch(() => {});
  };
  // Safari has no requestIdleCallback.
  if (typeof window.requestIdleCallback === "function") {
    const handle = window.requestIdleCallback(run, { timeout: 4000 });
    return () => window.cancelIdleCallback(handle);
  }
  const handle = window.setTimeout(run, 2000);
  return () => window.clearTimeout(handle);
}
