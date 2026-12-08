import type { JsonObject, JsParam } from "../api/types";
import { normalizeIsoDate } from "./airDates";
import { runtimeMinutesFromMs } from "./titleDetailNew";
/** Pure helpers for TV show seasons / episodes on title detail. */

export function formatEpisodeCode(seasonNumber: JsParam, episodeNumber: JsParam) {
  const season = Number.isFinite(Number(seasonNumber)) ? Number(seasonNumber) : 0;
  const episode = Number.isFinite(Number(episodeNumber)) ? Number(episodeNumber) : 0;
  return `S${String(season).padStart(2, "0")}E${String(episode).padStart(2, "0")}`;
}

export function formatSeasonLabel(seasonNumber: JsParam) {
  if (seasonNumber == null || seasonNumber === "") return "Specials";
  const n = Number(seasonNumber);
  if (!Number.isFinite(n)) return "Season";
  if (n === 0) return "Specials";
  return `Season ${n}`;
}

export function formatShowBytes(bytes: Uint8Array) {
  const value = Number(bytes) || 0;
  if (value <= 0) return "";
  if (value < 1024 ** 3) return `${(value / 1024 ** 2).toFixed(0)} MB`;
  return `${(value / 1024 ** 3).toFixed(1)} GB`;
}

export function normalizeShowSeasonsPayload(payload: JsParam) {
  const seasons = Array.isArray(payload?.seasons)
    ? payload.seasons.map((season: JsParam) => {
        const episodes = Array.isArray(season?.episodes)
          ? season.episodes.map((ep: JsParam) => ({
              id: ep?.id ?? null,
              rating_key: String(ep?.rating_key || "").trim() || null,
              season_rating_key: String(ep?.season_rating_key || "").trim() || null,
              season_number:
                ep?.season_number == null || ep?.season_number === ""
                  ? null
                  : Number(ep.season_number),
              episode_number:
                ep?.episode_number == null || ep?.episode_number === ""
                  ? null
                  : Number(ep.episode_number),
              title: String(ep?.title || "").trim() || "Untitled",
              summary: String(ep?.summary || ep?.overview || "").trim(),
              still_url: String(ep?.still_url || ep?.thumb_url || "").trim() || null,
              duration_ms: Number(ep?.duration_ms) > 0 ? Number(ep.duration_ms) : null,
              runtime_minutes: runtimeMinutesFromMs(ep?.duration_ms, ep?.runtime_minutes),
              view_count: Number(ep?.view_count) || 0,
              unwatched: Boolean(ep?.unwatched ?? !(Number(ep?.view_count) > 0)),
              file_size: Number(ep?.file_size) || 0,
              aired_at: String(ep?.aired_at || "") || null,
              air_date: normalizeIsoDate(ep?.air_date ?? ep?.aired_at),
            }))
          : [];
        const derivedDates = episodes
          .map((ep: { air_date: string | null }) => ep.air_date)
          .filter((d: string | null): d is string => Boolean(d))
          .sort();
        const airDateFirst = normalizeIsoDate(season?.air_date_first) ?? (derivedDates[0] || null);
        const airDateLast =
          normalizeIsoDate(season?.air_date_last) ??
          (derivedDates[derivedDates.length - 1] || null);
        return {
          season_number:
            season?.season_number == null || season?.season_number === ""
              ? null
              : Number(season.season_number),
          season_rating_key: String(season?.season_rating_key || "").trim() || null,
          episode_count: Number(season?.episode_count) || episodes.length,
          watched_count: Number(season?.watched_count) || 0,
          file_size_bytes: Number(season?.file_size_bytes) || 0,
          air_date_first: airDateFirst,
          air_date_last: airDateLast,
          episodes,
        };
      })
    : [];
  return {
    show_id: payload?.show_id ?? null,
    show_title: String(payload?.show_title || "").trim(),
    rating_key: String(payload?.rating_key || "").trim() || null,
    tmdb_id: payload?.tmdb_id ?? null,
    tvdb_id: payload?.tvdb_id ?? null,
    total_seasons: Number(payload?.total_seasons) || seasons.length,
    total_episodes: Number(payload?.total_episodes) || 0,
    file_size_bytes: Number(payload?.file_size_bytes) || 0,
    truncated: Boolean(payload?.truncated),
    seasons,
  };
}

export function showSeasonsSummaryLine(data: JsParam) {
  if (!data) return "";
  const seasons = Number(data.total_seasons) || 0;
  const episodes = Number(data.total_episodes) || 0;
  const size = formatShowBytes(data.file_size_bytes);
  const parts = [
    `${seasons} season${seasons === 1 ? "" : "s"}`,
    `${episodes} episode${episodes === 1 ? "" : "s"}`,
  ];
  if (size) parts.push(size);
  return parts.join(" · ");
}

/**
 * Apply an optimistic watched/unwatched transition for a set of episode rating keys
 * and return updated seasons plus the exact changed keys (for undo) and new total watched count.
 */
export function applySeasonsWatchedState<
  TEp extends {
    rating_key: string | null;
    unwatched: boolean;
    view_count: number;
    progress_pct?: number;
    remaining_ms?: number;
  },
  TSeason extends {
    season_number: number | null;
    episode_count: number;
    watched_count: number;
    episodes: TEp[];
  },
>(
  seasons: TSeason[],
  ratingKeys: Iterable<string>,
  watched: boolean,
): {
  seasons: TSeason[];
  changedKeys: string[];
  watchedEpisodes: number;
} {
  const keySet = new Set<string>();
  for (const raw of ratingKeys) {
    const k = String(raw || "").trim();
    if (k) keySet.add(k);
  }
  const changedKeys: string[] = [];
  let watchedEpisodes = 0;

  const nextSeasons = seasons.map((season) => {
    let seasonWatched = 0;
    const nextEpisodes = season.episodes.map((ep) => {
      const key = String(ep.rating_key || "").trim();
      if (key && keySet.has(key)) {
        const wasWatched = !ep.unwatched;
        if (wasWatched !== watched) {
          changedKeys.push(key);
        }
        if (watched) seasonWatched += 1;
        return {
          ...ep,
          unwatched: !watched,
          view_count: watched ? Math.max(1, Number(ep.view_count || 0)) : 0,
          progress_pct: 0,
          remaining_ms: 0,
        };
      }
      if (!ep.unwatched) seasonWatched += 1;
      return ep;
    });
    watchedEpisodes += seasonWatched;
    return {
      ...season,
      watched_count: seasonWatched,
      episodes: nextEpisodes,
    };
  });

  return { seasons: nextSeasons, changedKeys, watchedEpisodes };
}
