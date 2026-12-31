import { useCallback, useEffect, useState } from "react";
import { Link, useLocation } from "react-router-dom";
import { getShowSeasons, getShowWatchSummary, removeTvScope } from "../api/client";
import { canOwnerDeleteLibraryTitle } from "../lib/bulkLibraryDelete.js";
import {
  formatEpisodeCode,
  formatSeasonLabel,
  formatShowBytes,
  normalizeShowSeasonsPayload,
  showSeasonsSummaryLine,
} from "../lib/showSeasons.js";
import { libraryEpisodeTo, libraryWatchTo, plexWatchUrl } from "../lib/titleLinks.js";
import {
  completionConfidenceLabel,
  episodeHistorySummary,
  formatTrackedDate,
  normalizeWatchSummary,
  watchedTimesLabel,
} from "../lib/watchTracker.js";
import RemovalSummaryDialog from "./RemovalSummaryDialog";
import ScopedTvRemoveDialog from "./ScopedTvRemoveDialog";
import { EmptyState, PartError, Skeleton } from "./states";
import { wakeOnPoint } from "../lib/preparePlay";

/**
 * Seasons / episodes browser for in-library TV shows on title detail.
 */
/** Props for ShowSeasonsPanel. `any` = API/handler bags until Wave 4 client generics. */
type ShowSeasonsPanelProps = {
  detail?: any;
  userRole?: any;
  multiUserEnabled?: boolean;
  compact?: boolean;
  rec?: string;
  onShowDelete?: (...args: any[]) => void;
};

export default function ShowSeasonsPanel({
  detail,
  userRole = "owner",
  multiUserEnabled = true,
  compact = false,
  rec = "",
  onShowDelete,
}: ShowSeasonsPanelProps) {
  const page = useLocation();
  // The window opens in place, so the pick is not in the page's address.
  const location = rec ? { ...page, state: { ...page.state, rec } } : page;
  const [data, setData] = useState<any | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [pending, setPending] = useState<any | null>(null);
  const [removing, setRemoving] = useState(false);
  const [removeError, setRemoveError] = useState("");
  const [removalSummary, setRemovalSummary] = useState<any | null>(null);
  const [watchSummary, setWatchSummary] = useState<any | null>(null);

  const showId = detail?.library_item_id ?? null;
  const tmdbId = detail?.tmdb_id ?? null;
  const tvdbId = detail?.tvdb_id ?? null;
  const inLibrary = Boolean(detail?.in_library);
  const canDelete = canOwnerDeleteLibraryTitle(detail, {
    role: userRole,
    multiUserEnabled,
  });

  const load = useCallback(async () => {
    if (!inLibrary || detail?.media_type !== "show") {
      setData(null);
      setLoading(false);
      return;
    }
    setLoading(true);
    setError("");
    try {
      const payload = await getShowSeasons({
        showId,
        tmdbId: showId == null ? tmdbId : null,
        tvdbId: showId == null && tmdbId == null ? tvdbId : null,
      });
      setData(normalizeShowSeasonsPayload(payload));
    } catch (err: any) {
      setError(err?.message || "Could not load seasons.");
      setData(null);
    } finally {
      setLoading(false);
    }
  }, [inLibrary, detail?.media_type, showId, tmdbId, tvdbId]);

  useEffect(() => {
    load();
  }, [load]);

  useEffect(() => {
    const ratingKey = String(detail?.rating_key || "").trim();
    if (!inLibrary || detail?.media_type !== "show" || !ratingKey) {
      return undefined;
    }
    let cancelled = false;
    getShowWatchSummary(ratingKey)
      .then((payload) => {
        if (!cancelled) setWatchSummary(normalizeWatchSummary(payload));
      })
      .catch(() => {
        if (!cancelled) setWatchSummary(null);
      });
    return () => {
      cancelled = true;
    };
  }, [detail?.media_type, detail?.rating_key, inLibrary]);

  if (!inLibrary || detail?.media_type !== "show") return null;

  async function handleConfirmRemove() {
    if (!pending) return;
    setRemoving(true);
    setRemoveError("");
    try {
      const body =
        pending.scope === "season"
          ? {
              scope: "season",
              show_id: data?.show_id ?? showId,
              tmdb_id: tmdbId,
              season_number: pending.season_number,
            }
          : {
              scope: "episode",
              show_id: data?.show_id ?? showId,
              tmdb_id: tmdbId,
              episode_rating_key: pending.episode_rating_key,
            };
      const result = await removeTvScope(body);
      setPending(null);
      setRemovalSummary(result);
      await load();
    } catch (err: any) {
      setRemoveError(err?.message || "Could not remove from disk.");
    } finally {
      setRemoving(false);
    }
  }

  const summary = data ? showSeasonsSummaryLine(data) : "";
  const episodesByRatingKey = new Map(
    (data?.seasons || []).flatMap((season: any) =>
      (season.episodes || []).map((episode: any) => [String(episode.rating_key || ""), episode]),
    ),
  );
  const episodeActivityLabel = (activity: any) => {
    const episode = episodesByRatingKey.get(String(activity?.rating_key || ""));
    if (!episode) return "";
    return `${formatEpisodeCode((episode as any).season_number, (episode as any).episode_number)} · ${(episode as any).title} · `;
  };

  return (
    <section
      className={`title-detail-section show-seasons-panel${compact ? " is-compact" : ""}`}
      data-testid="show-seasons-panel"
    >
      <div className="show-seasons-head">
        <h2 className="title-detail-section-label">Seasons &amp; episodes</h2>
        {canDelete && typeof onShowDelete === "function" ? (
          <button
            type="button"
            className="ghost show-seasons-show-delete"
            data-testid="show-seasons-remove-show"
            onClick={onShowDelete}
          >
            Remove show
          </button>
        ) : null}
      </div>

      {watchSummary?.hasCoverage ? (
        <div className="show-watch-summary" data-testid="show-watch-summary">
          <h3>Your episode history</h3>
          <p>
            {episodeHistorySummary(watchSummary) || "No episodes watched yet"}
          </p>
          {watchSummary.timeline.length ? (
            <ul aria-label="Recent episode completion activity">
              {watchSummary.timeline.slice(0, 5).map((activity: any, index: any) => (
                <li key={`${activity.rating_key}-${activity.completed_at_ms}-${index}`}>
                  {episodeActivityLabel(activity)}
                  {formatTrackedDate(activity.completed_at_ms)} ·{" "}
                  {completionConfidenceLabel(activity.confidence)}
                </li>
              ))}
            </ul>
          ) : null}
        </div>
      ) : null}

      {loading ? (
        <Skeleton kind="row" count={4} testId="show-seasons-loading" label="Loading seasons" />
      ) : error ? (
        <PartError
          cause={error}
          isOwner={userRole === "owner"}
          onRetry={() => void load()}
          testId="show-seasons-failed"
        />
      ) : !data || data.total_episodes === 0 ? (
        <EmptyState
          title="Episode list not synced yet"
          body="Run a library sync to pull seasons from Plex."
          isOwner={userRole === "owner"}
          testId="show-seasons-empty"
        />
      ) : (
        <>
          <p className="show-seasons-summary" data-testid="show-seasons-summary">
            {summary}
            {data.truncated ? " · list truncated" : ""}
          </p>
          <div className="show-seasons-list">
            {data.seasons.map((season: any) => {
              const seasonKey =
                season.season_number == null ? "specials" : String(season.season_number);
              const sizeLabel = formatShowBytes(season.file_size_bytes);
              return (
                <details
                  key={seasonKey}
                  className="show-season-details"
                  data-testid={`show-season-${seasonKey}`}
                  open={data.seasons.length === 1}
                >
                  <summary className="show-season-summary-row">
                    <span className="show-season-title">
                      {formatSeasonLabel(season.season_number)}
                    </span>
                    <span className="show-season-meta">
                      {season.episode_count} ep
                      {season.watched_count
                        ? ` · ${season.watched_count} watched`
                        : ""}
                      {sizeLabel ? ` · ${sizeLabel}` : ""}
                    </span>
                    {canDelete && season.season_number != null ? (
                      <button
                        type="button"
                        className="ghost show-season-remove"
                        data-testid={`show-season-remove-${seasonKey}`}
                        onClick={(event) => {
                          event.preventDefault();
                          event.stopPropagation();
                          setRemoveError("");
                          setPending({
                            scope: "season",
                            season_number: season.season_number,
                            label: `${data.show_title} · ${formatSeasonLabel(season.season_number)}`,
                          });
                        }}
                      >
                        Remove
                      </button>
                    ) : null}
                  </summary>
                  <ul className="show-episode-list">
                    {season.episodes.map((ep: any) => {
                      const epSize = formatShowBytes(ep.file_size);
                      const epKey = String(ep.rating_key || "").trim();
                      const playTo = epKey ? libraryWatchTo(epKey, (location as any)) : null;
                      const detailTo = epKey ? libraryEpisodeTo(epKey, (location as any)) : null;
                      const plexHref = epKey
                        ? plexWatchUrl(epKey, detail?.plex_machine_id || "")
                        : "";
                      const tracked =
                        watchSummary?.episode_completions?.[String(ep.rating_key || "")] || null;
                      const code = formatEpisodeCode(ep.season_number, ep.episode_number);
                      return (
                        <li
                          key={ep.rating_key || `${ep.season_number}-${ep.episode_number}`}
                          className="show-episode-row"
                          data-testid="show-episode-row"
                        >
                          <div className="show-episode-main">
                            <span className="show-episode-code">{code}</span>
                            {detailTo ? (
                              <Link
                                to={detailTo}
                                className="show-episode-title show-episode-title-link"
                                data-testid={`show-episode-title-${epKey}`}
                              >
                                {ep.title}
                              </Link>
                            ) : (
                              <span className="show-episode-title">{ep.title}</span>
                            )}
                          </div>
                          <div className="show-episode-meta">
                            {ep.runtime_minutes ? (
                              <span>{ep.runtime_minutes}m</span>
                            ) : null}
                            {epSize ? <span>{epSize}</span> : null}
                            <span data-testid="episode-watched-label">
                              {ep.unwatched
                                ? "Unwatched"
                                : watchedTimesLabel(tracked?.tracked_completions) || "Watched"}
                            </span>
                            <div className="show-episode-actions">
                              {playTo ? (
                                <Link
                                  to={playTo}
                                  {...wakeOnPoint(String(epKey || ""))}
                                  className="title-cta title-cta-primary show-episode-play"
                                  data-testid={`show-episode-play-${epKey}`}
                                  aria-label={`Play ${code} ${ep.title}`}
                                  title="Play in Projectionist"
                                >
                                  Play
                                </Link>
                              ) : null}
                              {!playTo && plexHref ? (
                                <a
                                  className="ghost show-episode-plex"
                                  href={plexHref}
                                  target="_blank"
                                  rel="noopener noreferrer"
                                  data-testid={`show-episode-plex-${epKey}`}
                                  title="Open in Plex"
                                >
                                  Open in Plex
                                </a>
                              ) : null}
                              {canDelete && epKey ? (
                                <button
                                  type="button"
                                  className="ghost show-episode-remove"
                                  data-testid={`show-episode-remove-${epKey}`}
                                  onClick={() => {
                                    setRemoveError("");
                                    setPending({
                                      scope: "episode",
                                      episode_rating_key: epKey,
                                      label: `${data.show_title} · ${code} · ${ep.title}`,
                                    });
                                  }}
                                >
                                  Remove
                                </button>
                              ) : null}
                            </div>
                          </div>
                        </li>
                      );
                    })}
                  </ul>
                </details>
              );
            })}
          </div>
        </>
      )}

      <ScopedTvRemoveDialog
        open={Boolean(pending)}
        scope={pending?.scope || "episode"}
        label={pending?.label || ""}
        loading={removing}
        error={removeError}
        onCancel={() => {
          if (removing) return;
          setPending(null);
          setRemoveError("");
        }}
        onConfirm={handleConfirmRemove}
      />

      <RemovalSummaryDialog
        open={Boolean(removalSummary)}
        result={removalSummary}
        onClose={() => setRemovalSummary(null)}
      />
    </section>
  );
}
