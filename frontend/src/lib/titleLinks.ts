import { returnStateFromLocation } from "./backNav.js";
import { personRef } from "./browseLinks.js";
import { isPhonePlayViewport } from "./chatLayout.js";
import { libraryWatchPath, libraryWatchTo, watchRec } from "./theaterPlayer.js";
import type {JsonObject, LibraryItem, JsParam} from "../api/types";

export { libraryWatchPath, libraryWatchTo };

/** Episode detail route — show seasons list titles land here before Play. */
export function libraryEpisodePath(ratingKey: string) {
  const key = String(ratingKey || "").trim();
  if (!key) return "";
  return `/title/episode/${encodeURIComponent(key)}`;
}

export function libraryEpisodeTo(ratingKey: string, fromLocation: JsParam = null) {
  const pathname = libraryEpisodePath(ratingKey);
  if (!pathname) return null;
  const rec = watchRec(fromLocation);
  return {
    pathname,
    ...(rec ? { search: `?rec=${encodeURIComponent(rec)}` } : {}),
    state: returnStateFromLocation(fromLocation),
  };
}

/** Add the curator's pick (``chat:<message id>``) to a title address, so Play there still counts for it. */
export function withRec<T extends string | null>(path: T, rec = ""): T {
  if (!path || !rec || !path.startsWith("/title/")) return path;
  return `${path}${path.includes("?") ? "&" : "?"}rec=${encodeURIComponent(rec)}` as T;
}

function normalizeTitleMediaType(raw: unknown): "movie" | "show" {
  const lower = String(raw || "").trim().toLowerCase();
  return lower === "show" || lower === "tv" || lower === "series" ? "show" : "movie";
}

function cleanPositiveIntId(raw: unknown): string {
  if (raw == null) return "";
  const cleaned = String(raw).trim().replace(/^tmdb:/i, "");
  return /^\d+$/.test(cleaned) && Number(cleaned) > 0 ? cleaned : "";
}

/** Build the in-app title detail route for a card/item, or null if not linkable. */
export function titleDetailPath(item: LibraryItem | null | undefined) {
  if (!item) return null;
  const mediaType = normalizeTitleMediaType(item.media_type);
  const tmdbId = cleanPositiveIntId(item.tmdb_id);
  if (tmdbId) {
    return `/title/${mediaType}/${tmdbId}`;
  }
  const ratingKey = String(item.rating_key || item.plex_rating_key || "").trim();
  if (ratingKey) {
    return `/title/${mediaType}/${encodeURIComponent(ratingKey)}?id_type=rating_key`;
  }
  const tvdbId = cleanPositiveIntId(item.tvdb_id);
  if (mediaType === "show" && tvdbId) {
    return `/title/${mediaType}/${tvdbId}?id_type=tvdb`;
  }
  return null;
}

const warnedUnlinkedPicks = new Set<string>();

/** Log an unlinked curator pick once in development so missing IDs are surfaced. */
export function warnUnlinkedPickOnce(
  item: LibraryItem | null | undefined,
  source = "picks",
): void {
  const isDev = Boolean((import.meta as { env?: { DEV?: boolean } }).env?.DEV);
  if (!isDev || !item) return;
  const dedupeKey = `${source}::${String(item.media_type || "")}::${String(item.title || "")}::${String(item.year ?? "")}`;
  if (warnedUnlinkedPicks.has(dedupeKey)) return;
  warnedUnlinkedPicks.add(dedupeKey);
  console.warn(`[${source}] Curator pick has no routable id:`, {
    title: item.title,
    year: item.year,
    media_type: item.media_type,
  });
}

/**
 * Resolve any curator pick card (library title, TMDB-only title, episode, or person)
 * to a working in-app route, or null when no routable identifier is present.
 */
export function pickTitlePath(item: LibraryItem | null | undefined): string | null {
  if (!item) return null;
  const rawType = String(item.media_type || "").trim().toLowerCase();
  const cardKind = String(item.card_kind || "").trim().toLowerCase();

  if (rawType === "person" || cardKind === "person") {
    const rawPersonId = personRef(item as { person_id?: unknown; tmdb_person_id?: unknown }) ?? item.tmdb_id ?? item.id;
    const personId =
      rawPersonId != null ? String(rawPersonId).trim().replace(/^tmdb:/i, "") : "";
    return personId ? `/person/${encodeURIComponent(personId)}` : null;
  }

  if (rawType === "episode") {
    const epKey = String(item.rating_key || item.plex_rating_key || "").trim();
    return epKey ? libraryEpisodePath(epKey) : null;
  }

  const titlePath = titleDetailPath(item);
  if (titlePath) return titlePath;

  if (!rawType && item.tmdb_person_id != null) {
    const personId = String(item.tmdb_person_id).trim().replace(/^tmdb:/i, "");
    if (personId) return `/person/${encodeURIComponent(personId)}`;
  }

  return null;
}

/**
 * React Router `to` for full-page title detail, carrying return context so
 * BackLink can label/href the origin when bookmarks / modified clicks navigate.
 *
 * @param {Record<string, unknown> | null | undefined} item
 * @param {{ pathname?: string, search?: string, state?: { from?: string } } | null} fromLocation
 */
export function titleDetailTo(item: LibraryItem | null | undefined, fromLocation: JsParam = null) {
  const path = titleDetailPath(item);
  if (!path) return null;
  const qIndex = path.indexOf("?");
  const pathname = qIndex >= 0 ? path.slice(0, qIndex) : path;
  const search = qIndex >= 0 ? path.slice(qIndex) : "";
  return {
    pathname,
    search,
    state: returnStateFromLocation(fromLocation),
  };
}

/**
 * Plex client deep link — overflow / error fallback only.
 * In-app Play is {@link libraryWatchPath}; phone primary is no longer plex://.
 */
export function plexClientPlayUrl(ratingKey: string, machineId = "") {
  const key = String(ratingKey || "").trim();
  const server = String(machineId || "").trim();
  if (!key || !server) return "";
  const metadataKey = encodeURIComponent(`/library/metadata/${key}`);
  return `plex://preplay/?metadataKey=${metadataKey}&server=${encodeURIComponent(server)}`;
}

/**
 * Plex web deep link for a library title.
 * Requires rating_key; machineId makes the link open the correct server.
 * Overflow “Open in Plex” only. Primary Play is {@link libraryWatchPath}.
 * On a 390-wide phone, overflow still prefers the Plex client scheme unless
 * `toClient` is false.
 */
export function plexWatchUrl(ratingKey?: string | number | null, machineId = "", options: JsParam = {}) {
  const key = String(ratingKey || "").trim();
  if (!key) return "";
  const server = String(machineId || "").trim();
  if (!server) return "";
  const toClient = options.toClient ?? isPhonePlayViewport(options.viewportWidth);
  if (toClient) return plexClientPlayUrl(key, server);
  const metadataKey = encodeURIComponent(`/library/metadata/${key}`);
  return `https://app.plex.tv/desktop/#!/server/${encodeURIComponent(server)}/details?key=${metadataKey}`;
}

/** Rewrite a desktop Plex href to the client scheme on phone viewports. */
export function preferPhonePlexPlayHref(href: string, { viewportWidth, machineId }: JsParam = {}) {
  const url = String(href || "").trim();
  if (!url || !isPhonePlayViewport(viewportWidth)) return url;
  if (url.startsWith("plex://")) return url;
  const keyMatch = url.match(/metadata%2F([^&]+)|\/metadata\/([^/?&]+)/i);
  const key = decodeURIComponent(keyMatch?.[1] || keyMatch?.[2] || "");
  const serverMatch = url.match(/\/server\/([^/]+)\//);
  const server = decodeURIComponent(serverMatch?.[1] || "") || String(machineId || "").trim();
  return plexClientPlayUrl(key, server) || url;
}

/** True when a card should offer a Watch on Plex action. */
export function canWatchOnPlex(item: LibraryItem | null | undefined) {
  const playKey = String(item?.play_rating_key || item?.rating_key || "").trim();
  return Boolean(item?.in_library && playKey);
}

/** Prefer play_rating_key (episode resume) when present, else library rating_key. */
export function plexPlayRatingKey(item: LibraryItem | null | undefined) {
  return String(item?.play_rating_key || item?.rating_key || item?.plex_rating_key || "").trim();
}

/**
 * Plex web deep link for Live TV (household watch surface for Live Channels).
 * machineId prefers the correct server; without it, open the generic Live TV hub.
 */
export function plexLiveTvUrl(machineId = "") {
  const server = String(machineId || "").trim();
  if (server) {
    return `https://app.plex.tv/desktop/#!/server/${encodeURIComponent(server)}/live-tv`;
  }
  return "https://app.plex.tv/desktop/#!/live-tv";
}
