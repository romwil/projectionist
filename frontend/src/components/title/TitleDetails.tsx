import { useState } from "react";
import { Link } from "react-router-dom";
import { saveReview } from "../../api/client";
import { exploreDirectorsPath, exploreTagPath, personPath } from "../../lib/browseLinks.js";
import { formatTitleReleaseBadge, formatTvProgress } from "../../lib/titleDetailExtras.js";
import { languageBrowseMeta } from "../../lib/titleDetailMeta.js";
import {
  extractDirectors,
  formatLibraryLine,
  type TitlePlayability,
} from "../../lib/titleDetailNew";
import { formatTrackedDate } from "../../lib/watchTracker.js";

export interface TitleDetailsProps {
  detail: Record<string, any>;
  seasonsCount?: number;
  totalEpisodes?: number;
  watchedEpisodes?: number;
  onRatingSaved?: (stars: number) => void;
}

function formatWatchedSummary(detail: Record<string, any>): string {
  const summary = detail?.user_watch_summary;
  const count = Number(summary?.watch_count ?? detail?.view_count ?? 0);
  const lastAt = summary?.last_watched_at ?? detail?.last_viewed_at ?? null;
  const dateText = lastAt ? formatTrackedDate(lastAt) : "";
  if (count <= 0 && !dateText) return "";
  const countLabel = count > 0 ? `${count} ${count === 1 ? "time" : "times"}` : "";
  if (countLabel && dateText) return `${countLabel} · ${dateText}`;
  return countLabel || dateText;
}

export default function TitleDetails({
  detail,
  seasonsCount,
  totalEpisodes,
  watchedEpisodes,
  onRatingSaved,
}: TitleDetailsProps) {
  const isShow = detail?.media_type === "show";
  const initialStars = Number(detail?.user_stars) > 0 ? Number(detail.user_stars) : 0;
  const [stars, setStars] = useState<number>(initialStars);
  const [hoverStars, setHoverStars] = useState<number>(0);
  const [savingStars, setSavingStars] = useState(false);
  const [ratingError, setRatingError] = useState("");

  const releaseLabel = formatTitleReleaseBadge({
    releaseDate: detail?.release_date,
    firstAirDate: detail?.first_air_date,
    year: detail?.year,
    mediaType: detail?.media_type,
  });

  const directors = extractDirectors(detail);
  const genres = Array.isArray(detail?.genres)
    ? detail.genres.map((g: unknown) => String(g || "").trim()).filter(Boolean)
    : [];

  const langMeta = detail?.original_language ? languageBrowseMeta(detail.original_language) : null;
  const countries = Array.isArray(detail?.countries)
    ? detail.countries.map((c: unknown) => String(c || "").trim()).filter(Boolean)
    : [];
  const languageText = [langMeta?.label || detail?.original_language, ...countries]
    .filter(Boolean)
    .join(" · ");

  const collectionName = String(detail?.collection_name || "").trim();
  const networkName = String(detail?.network || "").trim();

  const playability: TitlePlayability | null =
    detail?.playability && typeof detail.playability === "object"
      ? (detail.playability as TitlePlayability)
      : null;
  const libraryLine = detail?.in_library
    ? formatLibraryLine(playability, detail?.file_size_bytes ?? detail?.file_size)
    : "";

  const watchedLine = !isShow && detail?.in_library ? formatWatchedSummary(detail) : "";

  const tvProg = isShow ? formatTvProgress(detail) : null;
  const tvProgressText =
    isShow && Number(totalEpisodes || 0) > 0 && watchedEpisodes != null
      ? `${watchedEpisodes} of ${totalEpisodes} episodes`
      : tvProg?.label || "";

  async function handleRate(nextStars: number) {
    if (savingStars) return;
    setSavingStars(true);
    setRatingError("");
    const prev = stars;
    setStars(nextStars);
    try {
      await saveReview({
        stars: nextStars,
        title: detail?.title || "Untitled",
        media_type: isShow ? "show" : "movie",
        rating_key: detail?.rating_key || detail?.plex_rating_key || null,
        tmdb_id: detail?.tmdb_id || null,
        tvdb_id: detail?.tvdb_id || null,
        review_text: "",
        prompted_by: "title_detail",
        replace_plex_rating: false,
      });
      onRatingSaved?.(nextStars);
    } catch (err: any) {
      setStars(prev);
      setRatingError(err?.message || "Could not save rating");
    } finally {
      setSavingStars(false);
    }
  }

  const displayStars = hoverStars || stars;

  return (
    <section className="td-details" aria-label="Details" data-testid="td-details">
      <h2 className="td-section-heading">Details</h2>
      <dl className="td-details-list">
        {releaseLabel ? (
          <div className="td-detail-row">
            <dt>{isShow ? "Aired" : "Released"}</dt>
            <dd>{releaseLabel}</dd>
          </div>
        ) : null}

        {directors.length > 0 ? (
          <div className="td-detail-row">
            <dt>{isShow ? "Creator" : "Director"}</dt>
            <dd>
              {directors.map((person, idx) => {
                const to =
                  personPath(person.tmdbPersonId) ||
                  exploreTagPath("person", person.name) ||
                  exploreDirectorsPath(person.name);
                return (
                  <span key={person.name}>
                    {idx > 0 ? ", " : ""}
                    {to ? (
                      <Link to={to} className="td-detail-link">
                        {person.name}
                      </Link>
                    ) : (
                      person.name
                    )}
                  </span>
                );
              })}
            </dd>
          </div>
        ) : null}

        {isShow && networkName ? (
          <div className="td-detail-row">
            <dt>Network</dt>
            <dd>
              {exploreTagPath("studio", networkName) ? (
                <Link
                  to={exploreTagPath("studio", networkName) as string}
                  className="td-detail-link"
                >
                  {networkName}
                </Link>
              ) : (
                networkName
              )}
            </dd>
          </div>
        ) : null}

        {genres.length > 0 ? (
          <div className="td-detail-row">
            <dt>Genre</dt>
            <dd>
              {genres.map((genre: string, idx: number) => {
                const tagHref = exploreTagPath("genre", genre);
                return (
                  <span key={genre}>
                    {idx > 0 ? ", " : ""}
                    {tagHref ? (
                      <Link to={tagHref} className="td-detail-link" data-testid="title-genre-link">
                        {genre}
                      </Link>
                    ) : (
                      genre
                    )}
                  </span>
                );
              })}
            </dd>
          </div>
        ) : null}

        {languageText ? (
          <div className="td-detail-row">
            <dt>Language</dt>
            <dd>{languageText}</dd>
          </div>
        ) : null}

        {collectionName ? (
          <div className="td-detail-row">
            <dt>Collection</dt>
            <dd>
              <Link
                to={`/search?q=${encodeURIComponent(collectionName)}`}
                className="td-detail-link"
              >
                {collectionName}
              </Link>
            </dd>
          </div>
        ) : null}

        {isShow && Number(seasonsCount || 0) > 0 ? (
          <div className="td-detail-row">
            <dt>Seasons</dt>
            <dd>{seasonsCount}</dd>
          </div>
        ) : null}

        {tvProgressText ? (
          <div className="td-detail-row">
            <dt>Your progress</dt>
            <dd>{tvProgressText}</dd>
          </div>
        ) : null}

        {libraryLine ? (
          <div className="td-detail-row" data-testid="td-detail-library">
            <dt>In your library</dt>
            <dd>{libraryLine}</dd>
          </div>
        ) : null}

        {watchedLine ? (
          <div className="td-detail-row" data-testid="td-detail-watched">
            <dt>Watched</dt>
            <dd>{watchedLine}</dd>
          </div>
        ) : null}

        {detail?.in_library ? (
          <div className="td-detail-row td-detail-row-rating">
            <dt id="td-rating-label">Your rating</dt>
            <dd>
              <div
                className="td-rating-squares"
                role="group"
                aria-labelledby="td-rating-label"
                onMouseLeave={() => setHoverStars(0)}
                data-testid="td-rating-picker"
              >
                {[1, 2, 3, 4, 5].map((n) => {
                  const filled = n <= displayStars;
                  return (
                    <button
                      key={n}
                      type="button"
                      className={`td-rating-sq${filled ? " is-filled" : ""}`}
                      aria-label={`Rate ${n} out of 5`}
                      aria-pressed={n <= stars}
                      disabled={savingStars}
                      onMouseEnter={() => setHoverStars(n)}
                      onFocus={() => setHoverStars(n)}
                      onBlur={() => setHoverStars(0)}
                      onClick={() => handleRate(n)}
                      data-testid={`td-rate-${n}`}
                    >
                      <span className="material-symbols-outlined td-rating-star" aria-hidden="true">
                        star
                      </span>
                    </button>
                  );
                })}
                {stars > 0 ? (
                  <span className="td-rating-value" aria-live="polite">
                    {stars}/5
                  </span>
                ) : null}
              </div>
              {ratingError ? <p className="td-rating-error">{ratingError}</p> : null}
            </dd>
          </div>
        ) : null}
      </dl>
    </section>
  );
}
