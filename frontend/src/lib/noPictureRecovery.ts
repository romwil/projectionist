/**
 * What the player does when a ready Native Play session shows no picture.
 *
 * Safari's media pipeline can stop taking video without raising an error: the
 * first segment downloads, then nothing. The server sees a healthy stream, so
 * only the player can notice. It rebuilds itself once, then asks the session for
 * its next way of playing, then tells the member what to do.
 */

export type NoPictureStep = "rebuild" | "next_method" | "give_up";

const STEPS: NoPictureStep[] = ["rebuild", "next_method", "give_up"];

/** Steps are per session; a picture or a new session starts them over. */
export function createNoPictureRecovery() {
  let sessionId = "";
  let taken = 0;
  return {
    /** The next step for this session, or null once all of them were used. */
    next(id: string): NoPictureStep | null {
      if (id !== sessionId) {
        sessionId = id;
        taken = 0;
      }
      const step = STEPS[taken] ?? null;
      if (step) taken += 1;
      return step;
    },
    reset() {
      sessionId = "";
      taken = 0;
    },
  };
}

/** Safari on iPhone and iPad (including "desktop site" iPads), where closing the app clears a jam. */
export function isAppleTouchBrowser(nav: { userAgent?: string; maxTouchPoints?: number } = {}): boolean {
  const ua = String(nav.userAgent || "");
  return /iPad|iPhone|iPod/.test(ua) || (/Macintosh/.test(ua) && Number(nav.maxTouchPoints) > 1);
}

export function noPictureMessage(nav: { userAgent?: string; maxTouchPoints?: number } = {}): string {
  return isAppleTouchBrowser(nav)
    ? "The video isn’t starting on this device. Close your browser from the app switcher, open it again, then press Play."
    : "The video isn’t starting in this browser. Quit the browser, open it again, then press Play.";
}

/** What the browser's player looked like, for the player log. No titles or addresses. */
export function describeMediaElement(video: any, bytesLoaded = 0): Record<string, string | number | boolean> {
  const buffered = video?.buffered;
  let bufferedMs = 0;
  try {
    bufferedMs = buffered?.length ? Math.round(buffered.end(buffered.length - 1) * 1000) : 0;
  } catch {
    // A detached source has no ranges to read.
  }
  return {
    ready_state: Number(video?.readyState) || 0,
    network_state: Number(video?.networkState) || 0,
    width: Number(video?.videoWidth) || 0,
    paused: Boolean(video?.paused),
    buffered_ms: bufferedMs,
    bytes: Math.max(0, Math.round(Number(bytesLoaded) || 0)),
    media_error: Number(video?.error?.code) || 0,
    managed_source: typeof (globalThis as any).ManagedMediaSource === "function",
  };
}
