import { useEffect } from "react";
import { preparePlayback } from "../api/client";
import type { LibraryItem } from "../api/types";
import { plexPlayRatingKey } from "./titleLinks";

/** The server skips a repeat within this time too; asking again sooner is noise. */
export const PREPARE_EVERY_MS = 5 * 60 * 1000;
/** Someone passing through a page is not about to play it. */
export const PREPARE_AFTER_MS = 600;

type Resume = { plex_rating_key?: string | number | null } | null | undefined;

/** What the Play button would play, by the button's own rule: where to resume, else the title. */
export function playKeyFor(detail: LibraryItem | null | undefined, resume?: Resume): string {
  if (!detail?.in_library) return "";
  return String(resume?.plex_rating_key || plexPlayRatingKey(detail) || "").trim();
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

/** For a Play button on a card: pointing at it (or tabbing to it) wakes the title's disk. */
export function wakeOnPoint(ratingKey: string) {
  const wake = () => {
    prepare(ratingKey);
  };
  return { onPointerEnter: wake, onFocus: wake };
}

/** Tell the server this title may be played next, so its disk is awake by the time it is. */
export function usePreparePlay(ratingKey: string) {
  useEffect(() => {
    if (!ratingKey) return undefined;
    const timer = window.setTimeout(() => prepare(ratingKey), PREPARE_AFTER_MS);
    return () => window.clearTimeout(timer);
  }, [ratingKey]);
}
