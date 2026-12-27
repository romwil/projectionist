import { backoffDelay, probeServer } from "./serverHealth";

const defaults = {
  // A sign-in page in front counts: the reload is what opens it.
  probe: async () => (await probeServer()) !== "down",
  wait: (ms: number) => new Promise<void>((resolve) => setTimeout(resolve, ms)),
  reload: () => window.location.reload(),
};

/**
 * Load a page's code, waiting out a dropped connection.
 *
 * If the download fails while the browser is offline, the page keeps waiting
 * and the offline bar stays up, instead of the app crashing. Once the server
 * answers again, reload to open the page: some browsers remember a failed
 * module and never fetch it again. A failure while online is a real one (an old
 * tab after a new version, say) and is passed on.
 */
export async function loadWhenOnline<T>(
  load: () => Promise<T>,
  { probe, wait, reload } = defaults,
): Promise<T> {
  try {
    return await load();
  } catch (error) {
    if (navigator.onLine !== false) throw error;
    await new Promise<void>((resolve) => {
      window.addEventListener("online", () => resolve(), { once: true });
    });
    // "online" can fire a moment before requests get through.
    for (let attempt = 0; !(await probe()); attempt += 1) await wait(backoffDelay(attempt));
    reload();
    return new Promise<T>(() => {});
  }
}
