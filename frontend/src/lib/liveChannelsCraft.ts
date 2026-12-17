import { queuePadDraftFromStation } from "./liveQueuePad.js";
import type {JsonObject, JsParam} from "../api/types";

/** Shared craft filter helpers for Admin Live Channels craft + station Settings. */

/** Filter Plex / published collections for craft pickers (media scope + search). */
export function filterLiveCollections(collections: JsParam,
  { mediaScope = "both", filterQuery = "", selectedId = "" }: JsParam = {},
) {
  const rows = Array.isArray(collections) ? collections : [];
  const scopeFiltered =
    mediaScope === "both"
      ? rows
      : rows.filter((row) => {
          const mt = String(row.media_type || "").toLowerCase();
          if (!mt) return true;
          if (mediaScope === "tv") return mt === "show" || mt === "shows" || mt === "tv";
          if (mediaScope === "movies") return mt === "movie" || mt === "movies";
          return true;
        });
  const q = String(filterQuery || "").trim().toLowerCase();
  const filtered = !q
    ? scopeFiltered
    : scopeFiltered.filter((row) => {
        const hay = `${row.title || ""} ${row.label || ""} ${row.source || ""}`.toLowerCase();
        return hay.includes(q);
      });
  if (selectedId && !filtered.some((row) => row.id === selectedId)) {
    const selected = rows.find((row) => row.id === selectedId);
    if (selected) return [selected, ...filtered];
  }
  return filtered;
}

export function findLiveCollection(collections: JsParam, collectionId: JsParam) {
  if (!collectionId) return null;
  return (Array.isArray(collections) ? collections : []).find((row) => row.id === collectionId) || null;
}

export function collectionPublishButtonLabel(
  {
  selected,
  busy = false,
  publishingLabel = "Publishing…",
  idlePrefix = "Publish",
  emptyLabel = "Select a collection to publish",
}: JsParam,
) {
  if (busy) return publishingLabel;
  if (!selected?.title) return emptyLabel;
  return `${idlePrefix} “${selected.title}”`;
}

export function buildCraftFiltersPayload(craft: JsParam) {
  const genres = Array.isArray(craft?.genres)
    ? craft.genres.filter(Boolean)
    : craft?.genre
      ? [craft.genre]
      : [];
  const decadeRaw = craft?.decade;
  const decade =
    decadeRaw === "" || decadeRaw == null ? undefined : Number(decadeRaw);
  const theme = String(craft?.theme || "").trim();
  const rating = String(craft?.content_rating || "").trim();
  const payload: JsParam = {};
  if (genres.length) payload.genres = genres;
  if (Number.isFinite(decade)) payload.decade = decade;
  if (theme) payload.themes = [theme];
  if (rating) payload.content_ratings = [rating];
  return payload;
}

/** Draft form state from status/station_meta for Settings read/write. */
export function craftDraftFromStation(station: JsParam = {}) {
  const filters = station?.craft_filters || {};
  const queue = queuePadDraftFromStation(station);
  const genres = Array.isArray(filters.genres) ? filters.genres.filter(Boolean) : [];
  return {
    name: String(station?.name || "").trim(),
    number: station?.number == null || station?.number === "" ? "" : String(station.number),
    collection_id: String(station?.collection_id || ""),
    youth_safe: Boolean(station?.youth_safe),
    media_scope: station?.media_scope || "both",
    subtitles_enabled: Boolean(station?.subtitles_enabled),
    source: station?.source || "",
    motif: station?.motif || "",
    cluster_tag: station?.cluster_tag || "",
    collection_title: station?.collection_title || "",
    programming_mode: station?.programming_mode || "",
    genres,
    queue_up_to: queue.queue_up_to,
    queue_feed: queue.queue_feed,
    decade: filters.decade == null || filters.decade === "" ? "" : String(filters.decade),
    theme: Array.isArray(filters.themes) && filters.themes[0] ? String(filters.themes[0]) : "",
    content_rating:
      Array.isArray(filters.content_ratings) && filters.content_ratings[0]
        ? String(filters.content_ratings[0])
        : "",
    llm_fill: Boolean(station?.llm_fill),
    llm_fill_intent: String(station?.llm_fill_intent || "").trim(),
  };
}

const LIVE_COLLECTION_GROUPS: ReadonlyArray<[string, string]> = [
  ["mine", "Your lists"],
  ["course", "Courses"],
  ["shared", "Shared with you"],
  ["curator", "From curators"],
  ["published", "Published by the household"],
  ["plex", "Plex collections"],
];

/** Picker rows grouped for <optgroup>, in a fixed order; unknown groups go last. */
export function groupLiveCollections(rows: JsParam): { id: string; label: string; rows: JsParam[] }[] {
  const list: JsParam[] = Array.isArray(rows) ? rows : [];
  const groupOf = (row: JsParam) =>
    String(row.group || (String(row.source || "") === "plex" ? "plex" : "published"));
  const known = LIVE_COLLECTION_GROUPS.map(([id, label]) => ({
    id,
    label,
    rows: list.filter((row) => groupOf(row) === id),
  }));
  const ids = new Set(LIVE_COLLECTION_GROUPS.map(([id]) => id));
  const other = list.filter((row) => !ids.has(groupOf(row)));
  return [...known, { id: "other", label: "Other", rows: other }].filter((g) => g.rows.length > 0);
}

/** "Title · 12 titles · shows" — size and kind so same-named lists can be told apart. */
export function liveCollectionOptionLabel(row: JsParam): string {
  const title = String(row?.title || row?.label || "").trim();
  const count = Number(row?.item_count || 0);
  const parts = [title];
  if (count > 0) parts.push(`${count} ${count === 1 ? "title" : "titles"}`);
  const split = row?.media_types && typeof row.media_types === "object" ? row.media_types : null;
  const movies = Number(split?.movie || 0);
  const shows = Number(split?.show || 0);
  if (movies && shows) parts.push(`${movies} movies, ${shows} shows`);
  else if (shows || row?.media_type === "show") parts.push("shows");
  else if (movies || row?.media_type === "movie") parts.push("movies");
  if (row?.owner_name && row?.group !== "mine") parts.push(String(row.owner_name));
  return parts.join(" · ");
}


/**
 * The station-settings PATCH fields that change identity or source, only when
 * they differ from the saved station (so a plain rename never reshuffles).
 */
export function stationIdentityPatch(draft: JsParam, station: JsParam = {}): Record<string, unknown> {
  const out: Record<string, unknown> = {};
  const number = Number.parseInt(String(draft?.number ?? "").trim(), 10);
  if (Number.isFinite(number) && number > 0 && number !== Number(station?.number)) out.number = number;
  const mode = String(draft?.programming_mode || "");
  if ((mode === "sequential" || mode === "shuffle") && mode !== String(station?.programming_mode || "")) {
    out.programming_mode = mode;
  }
  const cid = String(draft?.collection_id || "");
  if (cid && cid !== String(station?.collection_id || "")) {
    out.collection_id = cid;
    out.collection_title = String(draft?.collection_title || "");
  }
  if (Boolean(draft?.youth_safe) !== Boolean(station?.youth_safe)) out.youth_safe = Boolean(draft?.youth_safe);
  return out;
}
