import { useEffect } from "react";
import { preparePlayback } from "../api/client";

/** The server skips a repeat within this time too; asking again sooner is noise. */
export const PREPARE_EVERY_MS = 5 * 60 * 1000;
/** Someone passing through a page is not about to play it. */
export const PREPARE_AFTER_MS = 600;

type PlayableDetail = {
  media_type?: string;
  in_library?: boolean;
  rating_key?: string | number | null;
  resume?: { plex_rating_key?: string | number | null } | null;
};

/** What the Play button on this page would play: the film, or the show's next episode. */
export function playKeyFor(detail: PlayableDetail | null | undefined): string {
  if (!detail?.in_library) return "";
  const key = detail.media_type === "movie" ? detail.rating_key : detail.resume?.plex_rating_key;
  return String(key ?? "").trim();
}

/** Asks once per title per few minutes. A failure is silent: it is only a head start. */
export function createPreparer(send: (key: string) => Promise<unknown>, now: () => number = Date.now) {
  const asked = new Map<string, number>();
  return (ratingKey: string): boolean => {
    const key = String(ratingKey || "").trim();
    if (!key) return false;
    const last = asked.get(key);
    if (last !== undefined && now() - last < PREPARE_EVERY_MS) return false;
    asked.set(key, now());
    void Promise.resolve()
      .then(() => send(key))
      .catch(() => {});
    return true;
  };
}

const prepare = createPreparer(preparePlayback);

/** Tell the server this title may be played next, so its disk is awake by the time it is. */
export function usePreparePlay(ratingKey: string) {
  useEffect(() => {
    if (!ratingKey) return undefined;
    const timer = window.setTimeout(() => prepare(ratingKey), PREPARE_AFTER_MS);
    return () => window.clearTimeout(timer);
  }, [ratingKey]);
}
