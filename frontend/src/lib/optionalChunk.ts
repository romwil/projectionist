let loading = 0;
const optionalFailures = new WeakSet<object>();

/** Load a chunk the page can do without. If it can't be fetched, only the caller hears of it. */
export async function loadOptional<T>(load: () => Promise<T>): Promise<T> {
  loading += 1;
  try {
    return await load();
  } catch (error) {
    if (error && typeof error === "object") optionalFailures.add(error);
    throw error;
  } finally {
    loading -= 1;
  }
}

/** Run `reload` for a chunk that couldn't be fetched, unless the page can do without it. */
export function reloadForMissingChunk(error: unknown, reload: () => void) {
  if (loading === 0) {
    reload();
    return;
  }
  // Vite tells the page before the caller, so give loadOptional a moment to claim the error.
  setTimeout(() => {
    if (!(error && typeof error === "object" && optionalFailures.has(error))) reload();
  }, 0);
}
