import { Link } from "react-router-dom";
import BackLink from "../BackLink";
import Poster from "../Poster";
import { ROUTES } from "../../lib/backNav.js";
import { exploreCastPath, exploreDirectorsPath, personPath } from "../../lib/browseLinks.js";
import {
  extractCastMembers,
  extractDirectors,
  formatRemainingDuration,
  formatRuntimeMinutes,
  formatTmdbScore,
  normalizeTvStatus,
  type TitlePlayability,
  type TitleReason,
  type TitleResume,
} from "../../lib/titleDetailNew";
import TitleActions, { type TitleActionsProps } from "./TitleActions";
import CuratorWhyCard from "./CuratorWhyCard";

export interface TitleHeroProps {
  detail: Record<string, any>;
  seasonsCount?: number;
  actionsProps: Omit<TitleActionsProps, "detail">;
  curator?: Record<string, any> | null;
  reason?: TitleReason | null;
}

function PersonInlineLink({
  name,
  tmdbPersonId,
  kind,
}: {
  name: string;
  tmdbPersonId: string | number | null;
  kind: "director" | "cast";
}) {
  const to =
    personPath(tmdbPersonId) ||
    (kind === "director" ? exploreDirectorsPath(name) : exploreCastPath(name));
  if (!to) return <span>{name}</span>;
  return (
    <Link to={to} className="td-hero-credit-link">
      {name}
    </Link>
  );
}

export default function TitleHero({
  detail,
  seasonsCount,
  actionsProps,
  curator,
  reason,
}: TitleHeroProps) {
  const isShow = detail?.media_type === "show";
  const backdropUrl = String(detail?.backdrop_url || "").trim();
  const year = detail?.year ? String(detail.year) : "";
  const genres = Array.isArray(detail?.genres)
    ? detail.genres
        .map((g: unknown) => String(g || "").trim())
        .filter(Boolean)
        .slice(0, 3)
    : [];
  const runtime = !isShow ? formatRuntimeMinutes(detail?.runtime_minutes) : "";
  const contentRating = String(detail?.content_rating || "").trim();
  const tmdbScore = formatTmdbScore(detail?.rating);
  const tvStatus = isShow ? normalizeTvStatus(detail?.status) : "";
  const playability: TitlePlayability | null =
    detail?.playability && typeof detail.playability === "object"
      ? (detail.playability as TitlePlayability)
      : null;
  const resume: TitleResume | null =
    detail?.resume && typeof detail.resume === "object" ? (detail.resume as TitleResume) : null;

  const seasonCountNum = Number(seasonsCount || 0);
  const seasonsLabel =
    isShow && seasonCountNum > 0
      ? `${seasonCountNum} ${seasonCountNum === 1 ? "season" : "seasons"}`
      : "";
  const onSeasonLabel =
    isShow && resume?.season_number != null ? `You're on season ${resume.season_number}` : "";

  const directors = extractDirectors(detail).slice(0, 2);
  const topCast = extractCastMembers(detail, 2);

  return (
    <header
      className={`td-hero${backdropUrl ? " has-backdrop" : " no-backdrop"}`}
      data-testid="td-hero"
    >
      {/* Backdrop layer */}
      <div className="td-hero-media" aria-hidden="true">
        {backdropUrl ? (
          <img
            className="td-hero-backdrop"
            src={backdropUrl}
            alt=""
            decoding="async"
            loading="eager"
          />
        ) : (
          <div className="td-hero-fallback" />
        )}
        <div className="td-hero-veil" />
      </div>

      {/* Floating back link */}
      <div className="td-hero-topbar">
        <BackLink fallbackTo={ROUTES.explore} className="td-back-link" testId="title-detail-back" />
      </div>

      {/* Foreground hero content */}
      <div className="td-hero-inner">
        <div className="td-hero-poster">
          <Poster
            src={detail?.poster_url}
            title={detail?.title}
            year={detail?.year}
            itemId={detail?.library_item_id || detail?.tmdb_id || detail?.rating_key}
          />
        </div>

        <div className="td-hero-copy">
          {/* Facts line: year · genres · runtime/seasons · rating badge · 4K/HDR (only if playability provides them) · TMDB X.Y */}
          <div className="td-facts" data-testid="td-facts">
            {year ? <span className="td-fact td-fact-mono">{year}</span> : null}
            {genres.length > 0 ? <span className="td-fact">{genres.join(", ")}</span> : null}
            {runtime ? <span className="td-fact">{runtime}</span> : null}
            {seasonsLabel ? <span className="td-fact">{seasonsLabel}</span> : null}
            {tvStatus ? <span className="td-fact">{tvStatus}</span> : null}
            {contentRating ? <span className="td-badge">{contentRating}</span> : null}
            {playability?.is_4k ? (
              <span className="td-badge td-badge-quality" data-testid="td-badge-4k">
                4K
              </span>
            ) : null}
            {playability?.is_hdr ? (
              <span className="td-badge td-badge-quality" data-testid="td-badge-hdr">
                {playability.hdr || "HDR"}
              </span>
            ) : null}
            {tmdbScore ? (
              <span className="td-fact td-fact-score td-fact-mono">{tmdbScore}</span>
            ) : null}
            {onSeasonLabel ? (
              <span className="td-fact td-fact-progress" data-testid="td-on-season">
                {onSeasonLabel}
              </span>
            ) : null}
          </div>

          {/* Display title — NEVER includes year; clamped at 2 lines with full title in tooltip */}
          <h1
            className="td-title"
            data-testid="td-title"
            title={String(detail?.title || "Untitled")}
          >
            {String(detail?.title || "Untitled")}
          </h1>

          {/* Credit line */}
          {directors.length > 0 || (!isShow && topCast.length > 0) ? (
            <p className="td-credits" data-testid="td-credits">
              {directors.length > 0 ? (
                <>
                  <span>{isShow ? "Created by " : "Directed by "}</span>
                  {directors.map((person, idx) => (
                    <span key={person.name}>
                      {idx > 0 ? ", " : ""}
                      <PersonInlineLink
                        name={person.name}
                        tmdbPersonId={person.tmdbPersonId}
                        kind="director"
                      />
                    </span>
                  ))}
                </>
              ) : null}
              {!isShow && directors.length > 0 && topCast.length > 0 ? (
                <span className="td-credit-sep" aria-hidden="true">
                  {" "}
                  ·{" "}
                </span>
              ) : null}
              {!isShow && topCast.length > 0 ? (
                <>
                  <span>with </span>
                  {topCast.map((person, idx) => (
                    <span key={person.name}>
                      {idx > 0 ? ", " : ""}
                      <PersonInlineLink
                        name={person.name}
                        tmdbPersonId={person.tmdbPersonId}
                        kind="cast"
                      />
                    </span>
                  ))}
                </>
              ) : null}
            </p>
          ) : null}

          <CuratorWhyCard
            curator={curator}
            reason={reason}
            title={detail?.title}
            eyebrow="your curator"
            className="td-hero-why"
          />

          {isShow && resume?.episode_title ? (
            <div className="td-up-next" data-testid="td-up-next">
              {detail?.still_url || detail?.episode_still_url ? (
                <img
                  className="td-up-next-still"
                  src={String(detail.still_url || detail.episode_still_url)}
                  alt=""
                />
              ) : (
                <div className="td-up-next-still" aria-hidden="true" />
              )}
              <div className="td-up-next-copy">
                <p className="td-up-next-kicker">Up next</p>
                <p className="td-up-next-title">
                  {resume.season_number != null && resume.episode_number != null
                    ? `S${resume.season_number} E${resume.episode_number} · ${resume.episode_title}`
                    : resume.episode_title}
                </p>
                {formatRemainingDuration(resume.remaining_ms) ? (
                  <p className="td-up-next-left">{formatRemainingDuration(resume.remaining_ms)}</p>
                ) : null}
              </div>
            </div>
          ) : null}

          <TitleActions detail={detail} {...actionsProps} />
        </div>
      </div>
    </header>
  );
}
