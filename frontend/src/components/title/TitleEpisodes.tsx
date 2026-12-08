import { useId, useMemo, useRef, useState } from "react";
import { Link, useLocation } from "react-router-dom";
import { formatEpisodeAirDate, formatSeasonAirYears } from "../../lib/airDates";
import { formatSeasonLabel } from "../../lib/showSeasons.js";
import {
  formatRemainingDuration,
  formatRuntimeMinutes,
  type TitleResume,
} from "../../lib/titleDetailNew";
import { libraryEpisodeTo, libraryWatchTo } from "../../lib/titleLinks.js";

export interface NormalizedEpisode {
  id: string | number | null;
  rating_key: string | null;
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
  resume?: TitleResume | null;
}

export default function TitleEpisodes({
  seasons,
  activeSeason,
  onSelectSeason,
  loading,
  error,
  resume,
}: TitleEpisodesProps) {
  const location = useLocation();
  const tabsId = useId();
  const tabRefs = useRef<Array<HTMLButtonElement | null>>([]);
  const [failedStills, setFailedStills] = useState<Record<string, boolean>>({});

  const selectedSeason = useMemo(() => {
    if (!seasons.length) return null;
    const match = seasons.find((s) => s.season_number === activeSeason);
    return match || seasons[0];
  }, [seasons, activeSeason]);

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
        <p className="td-muted">Loading seasons…</p>
      </section>
    );
  }

  if (error) {
    return (
      <section className="td-episodes" aria-label="Episodes" data-testid="td-episodes">
        <h2 className="td-section-heading">Episodes</h2>
        <p className="td-muted">{error}</p>
      </section>
    );
  }

  if (!seasons.length) return null;

  const panelId = `${tabsId}-panel`;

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
                className={`td-season-tab${isSelected ? " is-active" : ""}`}
                onClick={() => onSelectSeason(season.season_number)}
                onKeyDown={(e) => onTabKeyDown(e, index)}
                data-testid={`td-season-tab-${season.season_number ?? index}`}
              >
                <span className="td-season-tab-label">
                  {formatSeasonLabel(season.season_number)}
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

      <div
        id={panelId}
        role="tabpanel"
        aria-label={selectedSeason ? formatSeasonLabel(selectedSeason.season_number) : "Episodes"}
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

          return (
            <article
              key={ep.rating_key || `${ep.season_number}-${ep.episode_number}-${ep.title}`}
              className={`td-episode-row${isResumeMatch ? " is-current" : ""}`}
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
                {watched ? (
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
