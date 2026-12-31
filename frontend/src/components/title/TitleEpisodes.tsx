import { useEffect, useId, useMemo, useRef, useState } from "react";
import { Link, useLocation } from "react-router-dom";
import { formatEpisodeAirDate, formatSeasonAirYears } from "../../lib/airDates";
import { formatSeasonLabel } from "../../lib/showSeasons.js";
import {
  formatRemainingDuration,
  formatRuntimeMinutes,
  type TitleResume,
} from "../../lib/titleDetailNew";
import { libraryEpisodeTo, libraryWatchTo } from "../../lib/titleLinks.js";
import { wakeOnPoint } from "../../lib/preparePlay";
import PartError from "../states/PartError";
import Skeleton from "../states/Skeleton";

export interface NormalizedEpisode {
  id: string | number | null;
  rating_key: string | null;
  season_rating_key?: string | null;
  season_number: number | null;
  episode_number: number | null;
  title: string;
  summary?: string;
  still_url?: string | null;
  duration_ms?: number | null;
  runtime_minutes: number | null;
  view_count: number;
  unwatched: boolean;
  aired_at?: string | null;
  air_date?: string | null;
  progress_pct?: number;
  remaining_ms?: number;
}

export interface NormalizedSeason {
  season_number: number | null;
  season_rating_key?: string | null;
  episode_count: number;
  watched_count: number;
  air_date_first?: string | null;
  air_date_last?: string | null;
  episodes: NormalizedEpisode[];
}

export interface TitleEpisodesProps {
  seasons: NormalizedSeason[];
  activeSeason: number | null;
  onSelectSeason: (seasonNumber: number | null) => void;
  loading: boolean;
  error: string;
  isOwner?: boolean;
  onRetry?: () => void;
  resume?: TitleResume | null;
  onToggleEpisodeWatched?: (episode: NormalizedEpisode, nextWatched: boolean) => void;
  onMarkSeasonWatched?: (season: NormalizedSeason, nextWatched: boolean) => void;
  onMarkUpToSeasonWatched?: (season: NormalizedSeason) => void;
  busyKeys?: ReadonlySet<string>;
}

export default function TitleEpisodes({
  seasons,
  activeSeason,
  onSelectSeason,
  loading,
  error,
  isOwner = false,
  onRetry,
  resume,
  onToggleEpisodeWatched,
  onMarkSeasonWatched,
  onMarkUpToSeasonWatched,
  busyKeys,
}: TitleEpisodesProps) {
  const location = useLocation();
  const tabsId = useId();
  const tabRefs = useRef<Array<HTMLButtonElement | null>>([]);
  const [failedStills, setFailedStills] = useState<Record<string, boolean>>({});
  const [seasonMenuOpen, setSeasonMenuOpen] = useState(false);
  const seasonMenuRef = useRef<HTMLDivElement | null>(null);

  const selectedSeason = useMemo(() => {
    if (!seasons.length) return null;
    const match = seasons.find((s) => s.season_number === activeSeason);
    return match || seasons[0];
  }, [seasons, activeSeason]);

  useEffect(() => {
    setSeasonMenuOpen(false);
  }, [selectedSeason?.season_number]);

  useEffect(() => {
    if (!seasonMenuOpen) return undefined;
    const close = (event: MouseEvent | KeyboardEvent) => {
      if (event instanceof KeyboardEvent && event.key !== "Escape") return;
      if (event instanceof MouseEvent && seasonMenuRef.current?.contains(event.target as Node)) {
        return;
      }
      setSeasonMenuOpen(false);
    };
    document.addEventListener("mousedown", close);
    document.addEventListener("keydown", close);
    return () => {
      document.removeEventListener("mousedown", close);
      document.removeEventListener("keydown", close);
    };
  }, [seasonMenuOpen]);

  function onTabKeyDown(event: React.KeyboardEvent<HTMLButtonElement>, index: number) {
    if (!seasons.length) return;
    let next = index;
    if (event.key === "ArrowRight") next = (index + 1) % seasons.length;
    else if (event.key === "ArrowLeft") next = (index - 1 + seasons.length) % seasons.length;
    else if (event.key === "Home") next = 0;
    else if (event.key === "End") next = seasons.length - 1;
    else return;

    event.preventDefault();
    const target = seasons[next];
    if (target) {
      onSelectSeason(target.season_number);
      tabRefs.current[next]?.focus();
    }
  }

  if (loading) {
    return (
      <section className="td-episodes" aria-label="Episodes" data-testid="td-episodes">
        <h2 className="td-section-heading">Episodes</h2>
        <Skeleton kind="row" count={4} testId="td-episodes-loading" label="Loading seasons" />
      </section>
    );
  }

  if (error) {
    return (
      <section className="td-episodes" aria-label="Episodes" data-testid="td-episodes">
        <h2 className="td-section-heading">Episodes</h2>
        <PartError cause={error} isOwner={isOwner} onRetry={onRetry} testId="td-episodes-failed" />
      </section>
    );
  }

  if (!seasons.length) return null;

  const panelId = `${tabsId}-panel`;
  const selectedLabel = selectedSeason
    ? formatSeasonLabel(selectedSeason.season_number)
    : "Episodes";
  const selectedTotal = selectedSeason?.episodes.length || selectedSeason?.episode_count || 0;
  const selectedWatched = selectedSeason
    ? selectedSeason.episodes.filter((ep) => !ep.unwatched).length
    : 0;
  const selectedPct = selectedTotal > 0 ? Math.round((selectedWatched / selectedTotal) * 100) : 0;
  const allSeasonWatched = selectedTotal > 0 && selectedWatched >= selectedTotal;
  const noneSeasonWatched = selectedWatched === 0;
  const firstEpisode = selectedSeason?.episodes[0] || null;
  const playFromFirstTo = firstEpisode?.rating_key
    ? libraryWatchTo(firstEpisode.rating_key, location)
    : null;
  const canMarkUpToHere =
    Boolean(onMarkUpToSeasonWatched) &&
    selectedSeason != null &&
    selectedSeason.season_number != null &&
    selectedSeason.season_number > 1;
  const showSeasonMenu = Boolean(onMarkSeasonWatched || playFromFirstTo);

  return (
    <section className="td-episodes" aria-label="Episodes" data-testid="td-episodes">
      <div className="td-episodes-head">
        <h2 className="td-section-heading">Episodes</h2>
        <div
          className="td-season-tabs"
          role="tablist"
          aria-label="Seasons"
          data-testid="td-season-tablist"
        >
          {seasons.map((season, index) => {
            const isSelected = selectedSeason?.season_number === season.season_number;
            const tabId = `${tabsId}-tab-${season.season_number ?? index}`;
            const epTotal = season.episodes.length || season.episode_count || 0;
            const epWatched = season.episodes.length
              ? season.episodes.filter((ep) => !ep.unwatched).length
              : season.watched_count;
            const seasonComplete = epTotal > 0 && epWatched >= epTotal;
            const seasonNew = Math.max(0, Number(epTotal) - Number(epWatched || 0));
            const yearRange = formatSeasonAirYears(season.air_date_first, season.air_date_last);
            return (
              <button
                key={String(season.season_number ?? index)}
                ref={(el) => {
                  tabRefs.current[index] = el;
                }}
                id={tabId}
                type="button"
                role="tab"
                aria-selected={isSelected}
                aria-controls={panelId}
                tabIndex={isSelected ? 0 : -1}
                title={yearRange || undefined}
                className={`td-season-tab${isSelected ? " is-active" : ""}${seasonComplete ? " is-complete" : ""}`}
                onClick={() => onSelectSeason(season.season_number)}
                onKeyDown={(e) => onTabKeyDown(e, index)}
                data-testid={`td-season-tab-${season.season_number ?? index}`}
              >
                <span className="td-season-tab-label">
                  {seasonComplete ? (
                    <span
                      className="material-symbols-outlined td-season-tab-check"
                      aria-hidden="true"
                    >
                      check_circle
                    </span>
                  ) : null}
                  <span>{formatSeasonLabel(season.season_number)}</span>
                  {seasonNew > 0 ? (
                    <span
                      className="td-season-tab-new"
                      data-testid={`td-season-new-${season.season_number ?? index}`}
                    >
                      {seasonNew} new
                    </span>
                  ) : null}
                </span>
                {yearRange ? (
                  <span className="td-season-tab-year" data-testid="td-season-tab-year">
                    {yearRange}
                  </span>
                ) : null}
              </button>
            );
          })}
        </div>
      </div>

      {selectedSeason ? (
        <div className="td-season-head" data-testid="td-season-header">
          <strong className="td-season-head-title">{selectedLabel}</strong>
          <span className="td-season-head-meta" data-testid="td-season-progress-text">
            {selectedTotal} {selectedTotal === 1 ? "episode" : "episodes"} · {selectedWatched} of{" "}
            {selectedTotal} watched
          </span>
          {selectedTotal > 0 ? (
            <span className="td-season-bar" aria-hidden="true">
              <span className="td-season-bar-fill" style={{ width: `${selectedPct}%` }} />
            </span>
          ) : null}
          {showSeasonMenu ? (
            <div className="td-season-menu-wrap" ref={seasonMenuRef}>
              <button
                type="button"
                className="td-season-menu-btn"
                aria-label={`${selectedLabel} options`}
                aria-haspopup="menu"
                aria-expanded={seasonMenuOpen}
                onClick={() => setSeasonMenuOpen((open) => !open)}
                data-testid="td-season-menu-trigger"
              >
                <span className="material-symbols-outlined td-btn-icon" aria-hidden="true">
                  more_horiz
                </span>
              </button>
              {seasonMenuOpen ? (
                <div className="td-season-menu" role="menu" data-testid="td-season-menu">
                  {onMarkSeasonWatched ? (
                    <>
                      <button
                        type="button"
                        role="menuitem"
                        className="td-season-menu-item"
                        disabled={allSeasonWatched}
                        onClick={() => {
                          setSeasonMenuOpen(false);
                          onMarkSeasonWatched(selectedSeason, true);
                        }}
                        data-testid="td-season-mark-watched"
                      >
                        <span className="material-symbols-outlined" aria-hidden="true">
                          done_all
                        </span>
                        <span>Mark {selectedLabel.toLowerCase()} watched</span>
                      </button>
                      <button
                        type="button"
                        role="menuitem"
                        className="td-season-menu-item"
                        disabled={noneSeasonWatched}
                        onClick={() => {
                          setSeasonMenuOpen(false);
                          onMarkSeasonWatched(selectedSeason, false);
                        }}
                        data-testid="td-season-mark-unwatched"
                      >
                        <span className="material-symbols-outlined" aria-hidden="true">
                          remove_done
                        </span>
                        <span>Mark {selectedLabel.toLowerCase()} unwatched</span>
                      </button>
                    </>
                  ) : null}
                  {canMarkUpToHere ? (
                    <button
                      type="button"
                      role="menuitem"
                      className="td-season-menu-item"
                      onClick={() => {
                        setSeasonMenuOpen(false);
                        onMarkUpToSeasonWatched?.(selectedSeason);
                      }}
                      data-testid="td-season-mark-up-to-here"
                    >
                      <span className="material-symbols-outlined" aria-hidden="true">
                        playlist_add_check
                      </span>
                      <span>Mark watched up to here</span>
                    </button>
                  ) : null}
                  {playFromFirstTo ? (
                    <>
                      {onMarkSeasonWatched ? <hr className="td-season-menu-sep" /> : null}
                      <Link
                        role="menuitem"
                        to={playFromFirstTo}
                        className="td-season-menu-item"
                        onClick={() => setSeasonMenuOpen(false)}
                        data-testid="td-season-play-first"
                      >
                        <span className="material-symbols-outlined" aria-hidden="true">
                          play_arrow
                        </span>
                        <span>Play from E{firstEpisode?.episode_number ?? 1}</span>
                      </Link>
                    </>
                  ) : null}
                </div>
              ) : null}
            </div>
          ) : null}
        </div>
      ) : null}

      <div
        id={panelId}
        role="tabpanel"
        aria-label={selectedLabel}
        className="td-episode-list"
        data-testid="td-episode-list"
      >
        {(selectedSeason?.episodes || []).map((ep) => {
          const isResumeMatch =
            Boolean(resume?.plex_rating_key && ep.rating_key) &&
            String(resume?.plex_rating_key) === String(ep.rating_key);
          const progressPct = isResumeMatch
            ? Number(resume?.progress_pct || 0)
            : Number(ep.progress_pct || 0);
          const remainingMs = isResumeMatch
            ? Number(resume?.remaining_ms || 0)
            : Number(ep.remaining_ms || 0);
          const leftLabel =
            progressPct > 0 && remainingMs > 0 ? formatRemainingDuration(remainingMs) : "";
          const runtimeLabel = formatRuntimeMinutes(ep.runtime_minutes, ep.duration_ms);
          const watched = !ep.unwatched && progressPct <= 0;
          const stillUrl = ep.still_url && !failedStills[ep.still_url] ? ep.still_url : null;
          const epCode =
            ep.season_number != null && ep.episode_number != null
              ? `S${ep.season_number} · E${ep.episode_number}`
              : ep.episode_number != null
                ? `E${ep.episode_number}`
                : "";
          const airDate = formatEpisodeAirDate(ep.air_date ?? ep.aired_at);
          const epDetailTo = ep.rating_key ? libraryEpisodeTo(ep.rating_key, location) : null;
          const playTo = ep.rating_key ? libraryWatchTo(ep.rating_key, location) : null;
          const isBusy = Boolean(ep.rating_key && busyKeys?.has(ep.rating_key));

          return (
            <article
              key={ep.rating_key || `${ep.season_number}-${ep.episode_number}-${ep.title}`}
              className={`td-episode-row${isResumeMatch ? " is-current" : ""}${watched ? " is-watched" : ""}`}
              data-testid={`td-episode-${ep.season_number}-${ep.episode_number}`}
            >
              <div className="td-episode-still">
                {stillUrl ? (
                  <img
                    src={stillUrl}
                    alt=""
                    loading="lazy"
                    decoding="async"
                    onError={() =>
                      setFailedStills((prev) =>
                        prev[stillUrl] ? prev : { ...prev, [stillUrl]: true },
                      )
                    }
                  />
                ) : (
                  <span className="td-episode-still-fallback" aria-hidden="true">
                    {epCode || "EP"}
                  </span>
                )}
                {progressPct > 0 ? (
                  <span className="td-episode-progress" aria-hidden="true">
                    <span
                      className="td-episode-progress-fill"
                      style={{ width: `${Math.min(100, Math.max(2, progressPct))}%` }}
                    />
                  </span>
                ) : null}
              </div>

              <div className="td-episode-copy">
                {epCode || airDate ? (
                  <p className="td-episode-code">
                    {epCode ? <span>{epCode}</span> : null}
                    {epCode && airDate ? <span aria-hidden="true"> · </span> : null}
                    {airDate ? (
                      <span
                        className={
                          airDate.isFuture ? "td-episode-air-future" : "td-episode-air-date"
                        }
                        data-testid="td-episode-air-date"
                      >
                        {airDate.text}
                      </span>
                    ) : null}
                  </p>
                ) : null}
                <h3 className="td-episode-title">
                  {epDetailTo ? (
                    <Link to={epDetailTo} className="td-episode-link">
                      {ep.title}
                    </Link>
                  ) : (
                    ep.title
                  )}
                </h3>
                {ep.summary ? <p className="td-episode-summary">{ep.summary}</p> : null}
              </div>

              <div className="td-episode-right">
                {onToggleEpisodeWatched && ep.rating_key ? (
                  <>
                    {leftLabel || runtimeLabel ? (
                      <span className="td-episode-meta">{leftLabel || runtimeLabel}</span>
                    ) : null}
                    <button
                      type="button"
                      className={`td-episode-watched-btn${watched ? " is-watched" : ""}`}
                      aria-pressed={watched}
                      aria-label={
                        watched
                          ? `Mark ${epCode ? `${epCode} ` : ""}${ep.title} unwatched`
                          : `Mark ${epCode ? `${epCode} ` : ""}${ep.title} watched`
                      }
                      title={watched ? "Watched — click to mark unwatched" : "Mark watched"}
                      disabled={isBusy}
                      onClick={() => onToggleEpisodeWatched(ep, !watched)}
                      data-testid={`td-episode-watched-toggle-${ep.season_number}-${ep.episode_number}`}
                    >
                      <span className="material-symbols-outlined td-icon-sm" aria-hidden="true">
                        check
                      </span>
                    </button>
                  </>
                ) : watched ? (
                  <span className="td-episode-watched">
                    <span>{runtimeLabel ? `Watched · ${runtimeLabel}` : "Watched"}</span>
                    <span className="material-symbols-outlined td-icon-sm" aria-hidden="true">
                      check_circle
                    </span>
                  </span>
                ) : (
                  <span className="td-episode-meta">{leftLabel || runtimeLabel}</span>
                )}
                {playTo ? (
                  <Link
                    to={playTo}
                    {...wakeOnPoint(String(ep.rating_key || ""))}
                    className="td-episode-play"
                    aria-label={`Play ${epCode ? `${epCode} ` : ""}${ep.title}`}
                  >
                    <span className="material-symbols-outlined td-btn-icon" aria-hidden="true">
                      play_arrow
                    </span>
                  </Link>
                ) : null}
              </div>
            </article>
          );
        })}
      </div>
    </section>
  );
}
