import { Link, useLocation } from "react-router-dom";
import HelpHint from "./HelpHint";
import PosterArt from "./PosterArt";
import {
  isAddableToRadarr,
  isAddableToSonarr,
  isRequestableInSeerr,
  itemNeedsAddGuidance,
  resolveAddCapability,
} from "../lib/addActions.js";
import { peekViewerAutoconfirmsAdds, peekViewerIsYouth } from "../lib/authGate.js";
import RequestRulesHint from "./RequestRulesHint";
import { useRequestRules } from "../hooks/useRequestRules";
import {
  exploreCastPath,
  exploreDirectorsPath,
  exploreGenrePath,
  personPath,
  personRef,
  tagPath,
} from "../lib/browseLinks.js";
import { canOwnerDeleteLibraryTitle } from "../lib/bulkLibraryDelete.js";
import { displayRecommendationReason } from "../lib/recommendationReason.js";
import {
  canMarkTitleWatched,
  formatTitleReleaseBadge,
  formatTvProgress,
  reviewsCtaForDetail,
  titleWatchCountLabel,
} from "../lib/titleDetailExtras.js";
import {
  countryBrowsePath,
  decadeBrowsePath,
  decadeLabel,
  languageBrowseMeta,
} from "../lib/titleDetailMeta.js";
import { buildPlotKnowledgePanel } from "../lib/plotKnowledge.js";
import {
  titleAvailability,
  titleAvailabilityClassName,
} from "../lib/titleAvailability.js";
import { canWatchOnPlex, libraryWatchTo, plexPlayRatingKey, plexWatchUrl } from "../lib/titleLinks.js";
import { chatAboutTitleHref, ROUTES } from "../lib/backNav.js";
import { useTitleDetailOverlayOptional } from "./TitleDetailOverlayProvider";
import ShowSeasonsPanel from "./ShowSeasonsPanel";
import TitleCtaBar from "./TitleCtaBar";
import TitleSubtitlesPanel from "./TitleSubtitlesPanel";
import WatchHistoryTimeline from "./WatchHistoryTimeline";
import { playKeyFor } from "../lib/preparePlay";
import { formatResumeButtonLabel, type TitleResume } from "../lib/titleDetailNew";

const META_LINK_CLASS = "title-meta-link";
const META_STATIC_CLASS = "title-meta-static";

type TitleCredit = {
  name?: string;
  job?: string;
  department?: string;
  character?: string;
  tmdb_person_id?: string | number;
  person_id?: number | null;
};

type TitleDetail = {
  /** Where this member is in it, or null. */
  resume?: TitleResume | null;
  trailer_youtube_key?: string;
  plex_watch_url?: string;
  rating_key?: string;
  plex_rating_key?: string;
  plex_machine_id?: string;
  recommendation_reason?: string;
  purge_reason?: string;
  runtime_minutes?: number;
  file_size_bytes?: number;
  file_size?: number;
  media_type?: string;
  release_date?: string;
  first_air_date?: string;
  year?: number | string;
  credits?: TitleCredit[];
  directors?: string[];
  cast?: string[];
  genres?: string[];
  poster_url?: string;
  backdrop_url?: string;
  rating?: number;
  title?: string;
  overview?: string;
  in_library?: boolean;
  view_count?: number;
  collection_name?: string;
  status?: string;
  keywords?: string[];
  original_language?: string;
  countries?: string[];
  content_rating?: string;
  tmdb_id?: string | number;
  tvdb_id?: string | number;
  library_item_id?: string | number;
};

function creditLink(credit?: TitleCredit | null) {
  const path = personPath(personRef(credit));
  if (path) return path;
  const name = String(credit?.name || "").trim();
  if (!name) return null;
  if (String(credit?.job || "") === "Director" || String(credit?.department || "") === "Directing") {
    return exploreDirectorsPath(name);
  }
  return exploreCastPath(name);
}

type CreditLinkProps = {
  credit?: TitleCredit | null;
  children?: React.ReactNode;
  testId?: string;
};

function CreditLink({ credit, children, testId }: CreditLinkProps) {
  const to = creditLink(credit);
  if (!to) {
    return <span className={META_STATIC_CLASS}>{children}</span>;
  }
  return (
    <Link to={to} className={META_LINK_CLASS} data-testid={testId}>
      {children}
    </Link>
  );
}

type MetaLinkProps = {
  to?: string | null;
  children?: React.ReactNode;
  testId?: string;
};

function MetaLink({ to, children, testId }: MetaLinkProps) {
  if (!to) {
    return <span className={META_STATIC_CLASS}>{children}</span>;
  }
  return (
    <Link to={to} className={META_LINK_CLASS} data-testid={testId}>
      {children}
    </Link>
  );
}

function formatFileSize(bytes?: number | null) {
  if (!bytes || bytes <= 0) return null;
  if (bytes < 1024 ** 3) return `${(bytes / 1024 ** 2).toFixed(0)} MB`;
  return `${(bytes / 1024 ** 3).toFixed(1)} GB`;
}

type MetaTileProps = {
  label?: React.ReactNode;
  value?: React.ReactNode;
  testId?: string;
};

function MetaTile({ label, value, testId }: MetaTileProps) {
  if (!value) return null;
  return (
    <div className="title-meta-tile" data-testid={testId || undefined}>
      <span className="title-meta-tile-label">{label}</span>
      <span className={META_STATIC_CLASS}>{value}</span>
    </div>
  );
}

/**
 * Shared title detail presentation for the full page and modal overlay.
 * Action handlers and modal state live in the parent surface.
 */
type TitleDetailContentProps = {
  detail?: TitleDetail | null;
  variant?: string;
  multiUserEnabled?: boolean;
  userRole?: string;
  requestPath?: string;
  addStatus?: string | null;
  addMessage?: string;
  watchStatus?: string | null;
  watchMessage?: string;
  deleting?: boolean;
  markingBadMedia?: boolean;
  badMediaMessage?: string;
  onRequestAdd?: (...args: any[]) => void;
  onToggleWatched?: (...args: any[]) => void;
  onOpenTrailer?: (...args: any[]) => void;
  onOpenReview?: (...args: any[]) => void;
  onOpenRecommend?: (...args: any[]) => void;
  onOpenDelete?: (...args: any[]) => void;
  onOpenMarkBadMedia?: (...args: any[]) => void;
  titleId?: string;
  /** The curator's answer this title was opened from. */
  rec?: string;
};

export default function TitleDetailContent({
  detail,
  variant = "full",
  multiUserEnabled = false,
  userRole = "owner",
  requestPath = "arr",
  addStatus = null,
  addMessage = "",
  watchStatus = null,
  watchMessage = "",
  deleting = false,
  markingBadMedia = false,
  badMediaMessage = "",
  onRequestAdd,
  onToggleWatched,
  onOpenTrailer,
  onOpenReview,
  onOpenRecommend,
  onOpenDelete,
  onOpenMarkBadMedia,
  titleId,
  rec = "",
}: TitleDetailContentProps) {
  const location = useLocation();
  const overlay = useTitleDetailOverlayOptional();
  const requestRules = useRequestRules(Boolean(detail && userRole !== "owner"));
  if (!detail) return null;

  const compact = variant === "compact";
  const trailerKey = String(detail.trailer_youtube_key || "").trim();
  const resume = detail.resume && typeof detail.resume === "object" ? detail.resume : null;
  // A show goes on with its own episode, not its first one.
  const playKey = playKeyFor(detail, resume) || plexPlayRatingKey(detail);
  const playTo = canWatchOnPlex(detail) ? libraryWatchTo(playKey, location as never, { rec }) : null;
  const startOverTo =
    playTo && Number(resume?.offset_ms || 0) > 0
      ? libraryWatchTo(playKey, location as never, { startOver: true, rec })
      : null;
  const plexHref =
    String(detail.plex_watch_url || "").trim() ||
    (canWatchOnPlex(detail) ? plexWatchUrl(detail.rating_key, detail.plex_machine_id || "") : "");
  const whyReason = displayRecommendationReason(detail.recommendation_reason);
  const showWhy = Boolean(whyReason);
  const purgeNote = String(detail.purge_reason || "").trim();
  const runtimeLabel = detail.runtime_minutes ? `${detail.runtime_minutes} mins` : null;
  const sizeLabel = formatFileSize(detail.file_size_bytes || detail.file_size);
  const tvProgress = detail.media_type === "show" ? formatTvProgress(detail) : null;
  const reviewsCta = reviewsCtaForDetail(detail);
  const releaseDateLabel = formatTitleReleaseBadge({
    releaseDate: detail.release_date,
    firstAirDate: detail.first_air_date,
    year: detail.year,
    mediaType: detail.media_type,
  });

  const credits = (() => {
    const raw = Array.isArray(detail.credits) ? detail.credits : [];
    if (raw.length) return raw;
    const fallback: TitleCredit[] = [];
    for (const name of detail.directors || []) {
      if (!name) continue;
      fallback.push({ name, job: "Director", department: "Directing" });
    }
    for (const name of detail.cast || []) {
      if (!name) continue;
      fallback.push({ name, job: "Actor", department: "Acting" });
    }
    return fallback;
  })();

  const directorCredits = credits.filter(
    (c: TitleCredit) => String(c.job || "") === "Director" || String(c.department || "") === "Directing",
  );
  const castCredits = credits.filter(
    (c: TitleCredit) => String(c.job || "") !== "Director" && String(c.department || "") !== "Directing",
  );
  const directorCredit = directorCredits[0] || null;
  const genreChips = Array.isArray(detail.genres) ? detail.genres.slice(0, compact ? 3 : 2) : [];
  const addCapability = resolveAddCapability({
    role: userRole,
    requestPath,
    multiUserEnabled,
    isYouth: peekViewerIsYouth(),
    autoconfirmAdds: peekViewerAutoconfirmsAdds(),
  } as Parameters<typeof resolveAddCapability>[0]);
  const canRequestSeerr = addCapability.canRequest && isRequestableInSeerr(detail);
  const canAddRadarr = addCapability.canAdd && isAddableToRadarr(detail);
  const canAddSonarr = addCapability.canAdd && isAddableToSonarr(detail);
  const canAddOrRequest = canRequestSeerr || canAddRadarr || canAddSonarr;
  const showAskOwner = addCapability.showGuidedCopy && itemNeedsAddGuidance(detail);
  const canDeleteLibrary = canOwnerDeleteLibraryTitle(detail, {
    role: userRole,
    multiUserEnabled,
  } as Parameters<typeof canOwnerDeleteLibraryTitle>[1]);
  const canToggleWatched = canMarkTitleWatched(detail, {
    role: userRole,
    multiUserEnabled,
  } as Parameters<typeof canMarkTitleWatched>[1]);
  const addCtaLabel = canRequestSeerr
    ? "Request in Seerr"
    : canAddSonarr
      ? "Add to Sonarr"
      : "Add to Radarr";
  const decadeValue = decadeLabel(detail.year);
  const decadePath = decadeBrowsePath(detail.year);
  const languageMeta = languageBrowseMeta(detail.original_language);
  const countryValues = Array.isArray(detail.countries) ? detail.countries.slice(0, compact ? 2 : 4) : [];
  const contentRating = String(detail.content_rating || "").trim();
  const castLimit = compact ? 4 : 6;
  const tagLimit = compact ? 5 : 8;
  const chipLimit = compact ? 4 : 8;
  const plotKnowledge = buildPlotKnowledgePanel(detail);
  const availability = titleAvailability(detail, { requestPath });

  const headlineId = titleId || "title-detail-headline";

  return (
    <div
      className={`title-detail-content${compact ? " title-detail-content--compact" : ""}`}
      data-testid={compact ? "title-detail-drawer-content" : "title-detail-content"}
    >
      {compact ? (
        <div className="title-detail-drawer-poster" aria-hidden="true">
          <PosterArt
            posterUrl={detail.poster_url}
            title={detail.title}
            year={detail.year}
            itemId={detail.library_item_id || detail.rating_key || detail.plex_rating_key}
          />
        </div>
      ) : null}

      <section
        className="title-detail-hero"
        style={
          detail.backdrop_url
            ? ({ "--title-backdrop": `url(${detail.backdrop_url})` } as React.CSSProperties)
            : undefined
        }
        data-testid="title-detail-hero"
      >
        <div className="title-detail-hero-scrim" aria-hidden="true" />
        <div className="title-detail-hero-inner">
          <div className="title-detail-chips">
            {releaseDateLabel ? (
              <span className="title-chip" data-testid="title-release-chip">
                {releaseDateLabel}
              </span>
            ) : null}
            {runtimeLabel ? (
              <span className="title-chip title-chip-accent">
                <span className="material-symbols-outlined" aria-hidden="true">
                  schedule
                </span>
                {runtimeLabel}
              </span>
            ) : null}
            {tvProgress ? (
              <span className="title-chip title-chip-accent" data-testid="title-tv-progress-chip">
                {tvProgress.label}
              </span>
            ) : null}
            <span
              className={`title-chip title-availability ${titleAvailabilityClassName(availability.status)}${
                availability.status === "in_library" ? " title-chip-success" : ""
              }`}
              data-testid="title-availability-line"
              data-availability={availability.status}
            >
              {availability.label}
            </span>
            {detail.rating ? (
              <span className="title-chip title-chip-accent" data-testid="title-tmdb-rating-chip">
                TMDB ★ {Number(detail.rating).toFixed(1)}
              </span>
            ) : null}
          </div>
          <div className="title-detail-headline-row">
            <h1
              className="title-detail-headline"
              id={headlineId}
              title={String(detail.title || "")}
            >
              {detail.title}
            </h1>
            {contentRating ? (
              <span className="title-content-rating-chip" data-testid="title-content-rating-chip">
                {contentRating}
              </span>
            ) : null}
          </div>
          <TitleCtaBar
            compact={compact}
            playTo={playTo}
            resumeLabel={playTo && resume ? formatResumeButtonLabel(resume, String(detail.media_type || "movie")) : ""}
            startOverTo={startOverTo}
            ratingKey={playTo ? playKey : ""}
            onPlayClick={() => overlay?.closeTitleDetail?.()}
            onChatClick={() => overlay?.closeTitleDetail?.()}
            addPrimary={
              !playTo && canAddOrRequest
                ? {
                    label:
                      addStatus === "loading"
                        ? "Adding…"
                        : addStatus === "success"
                          ? "Added"
                          : addCtaLabel,
                    disabled: addStatus === "loading" || addStatus === "success",
                    onClick: onRequestAdd,
                    tooltip: addCtaLabel,
                  }
                : null
            }
            askOwner={
              !playTo && showAskOwner
                ? { label: addCapability.guidedCopy, tooltip: "Ask the owner to request or add this title" }
                : null
            }
            trailerKey={trailerKey}
            onOpenTrailer={onOpenTrailer}
            reviewsCta={reviewsCta}
            onOpenReview={onOpenReview}
            canToggleWatched={canToggleWatched}
            detail={detail}
            watchStatus={watchStatus}
            onToggleWatched={onToggleWatched}
            chatHref={detail.title ? chatAboutTitleHref(detail) : ""}
            multiUserEnabled={multiUserEnabled}
            onOpenRecommend={onOpenRecommend}
            secondaryAdd={
              playTo && canAddOrRequest
                ? {
                    label:
                      addStatus === "loading"
                        ? "Adding…"
                        : addStatus === "success"
                          ? "Added"
                          : addCtaLabel,
                    disabled: addStatus === "loading" || addStatus === "success",
                    onClick: onRequestAdd,
                    tooltip: addCtaLabel,
                  }
                : null
            }
            plexHref={plexHref}
            canDeleteLibrary={canDeleteLibrary}
            markingBadMedia={markingBadMedia}
            deleting={deleting}
            onOpenMarkBadMedia={onOpenMarkBadMedia}
            onOpenDelete={onOpenDelete}
          />
          {canRequestSeerr || requestRules.heldTitles.includes(String(detail.title || "")) ? (
            <RequestRulesHint
              remainingCopy={requestRules.remainingCopy}
              ownerName={requestRules.ownerName}
              heldTitles={requestRules.heldTitles.filter(
                (title) =>
                  title.trim().toLowerCase() === String(detail.title || "").trim().toLowerCase(),
              )}
            />
          ) : null}
          {addMessage ? (
            <p
              className={`title-detail-add-feedback ${addStatus === "error" ? "is-error" : ""}`}
              data-testid="title-detail-add-feedback"
            >
              {addMessage}
            </p>
          ) : null}
          {watchMessage ? (
            <p
              className={`title-detail-add-feedback ${watchStatus === "error" ? "is-error" : ""}`}
              data-testid="title-watched-feedback"
            >
              {watchMessage}
            </p>
          ) : null}
          {badMediaMessage ? (
            <p className="title-detail-add-feedback" data-testid="title-bad-media-feedback">
              {badMediaMessage}
            </p>
          ) : null}
        </div>
      </section>

      <section className="title-detail-grid">
        <div className="title-detail-main">
          {detail.overview ? (
            <div className="title-detail-section">
              <h2 className="title-detail-section-label">Synopsis</h2>
              <p className="title-detail-synopsis">{detail.overview}</p>
            </div>
          ) : null}

          {detail.in_library && detail.rating_key && detail.media_type === "movie" ? (
            <WatchHistoryTimeline
              ratingKey={detail.rating_key}
              plexPlayedEventCount={detail.view_count}
            />
          ) : null}

          <ShowSeasonsPanel
            detail={detail}
            userRole={userRole}
            multiUserEnabled={multiUserEnabled}
            compact={compact}
            rec={rec}
            onShowDelete={canDeleteLibrary ? onOpenDelete : undefined}
          />

          {detail.in_library && detail.rating_key && detail.media_type === "movie" ? (
            <TitleSubtitlesPanel
              ratingKey={detail.rating_key}
              canDownload={userRole !== "guest"}
            />
          ) : null}

          {plotKnowledge ? (
            <div
              className="title-detail-section title-plot-knowledge"
              data-testid="title-plot-knowledge"
            >
              <h2 className="title-detail-section-label">
                Plot knowledge
                <HelpHint
                  anchor="title-detail--plot-knowledge"
                  title="What Plot knowledge means"
                  testId="title-plot-knowledge-help"
                />
              </h2>
              {plotKnowledge.empty ? (
                <p className="status status-secondary">
                  No plot signals yet — idle enrichment may still be catching up.
                </p>
              ) : (
                <>
                  <ul
                    className="title-plot-layers"
                    data-testid="title-plot-layers"
                    aria-label="Plot layers present"
                  >
                    {plotKnowledge.layers.map((layer) => (
                      <li
                        key={layer.id}
                        className={`title-plot-layer${layer.present ? " is-present" : ""}`}
                        data-testid={`title-plot-layer-${layer.id}`}
                      >
                        {layer.label}
                      </li>
                    ))}
                    {plotKnowledge.neighborCount > 0 ? (
                      <li
                        className="title-plot-layer is-present"
                        data-testid="title-plot-neighbor-count"
                      >
                        {plotKnowledge.neighborCount} neighbors
                      </li>
                    ) : (
                      <li className="title-plot-layer" data-testid="title-plot-neighbor-count">
                        No neighbors yet
                      </li>
                    )}
                  </ul>
                  {plotKnowledge.motifs.length ? (
                    <div className="title-plot-chip-group">
                      <h3 className="title-plot-chip-heading">Motifs</h3>
                      <div className="title-tag-list" data-testid="title-plot-motifs">
                        {plotKnowledge.motifs.slice(0, chipLimit).map((motif: string) => (
                          <Link
                            key={motif}
                            to={`${ROUTES.plotLab}`}
                            className="title-tag title-meta-link title-tag-link"
                            state={{ seedMotif: motif }}
                          >
                            {motif}
                          </Link>
                        ))}
                      </div>
                    </div>
                  ) : null}
                  {plotKnowledge.themes.length ? (
                    <div className="title-plot-chip-group">
                      <h3 className="title-plot-chip-heading">Themes</h3>
                      <div className="title-tag-list" data-testid="title-plot-themes">
                        {plotKnowledge.themes.slice(0, chipLimit).map((theme: string) => (
                          <span key={theme} className="title-tag">
                            {theme}
                          </span>
                        ))}
                      </div>
                    </div>
                  ) : null}
                  {plotKnowledge.keywords.length ? (
                    <div className="title-plot-chip-group">
                      <h3 className="title-plot-chip-heading">Keywords</h3>
                      <div className="title-tag-list" data-testid="title-plot-keywords">
                        {plotKnowledge.keywords.slice(0, chipLimit).map((tag: string) => {
                          const to = tagPath(tag);
                          return to ? (
                            <Link
                              key={tag}
                              to={to}
                              className="title-tag title-meta-link title-tag-link"
                            >
                              {tag}
                            </Link>
                          ) : (
                            <span key={tag} className="title-tag">
                              {tag}
                            </span>
                          );
                        })}
                      </div>
                    </div>
                  ) : null}
                </>
              )}
            </div>
          ) : null}

          {showWhy ? (
            <div className="title-why-card" data-testid="title-why-card">
              <h2 className="title-why-heading">Why this?</h2>
              <p className="title-why-body">{whyReason}</p>
              <p className="title-why-badge">
                <span className="material-symbols-outlined" aria-hidden="true">
                  auto_awesome
                </span>
                Curator note
              </p>
            </div>
          ) : null}

          {purgeNote ? (
            <aside className="title-purge-callout" data-testid="title-purge-callout">
              <span className="material-symbols-outlined" aria-hidden="true">
                warning
              </span>
              <div>
                <h3>Purge notes</h3>
                <p>{purgeNote}</p>
              </div>
            </aside>
          ) : null}
        </div>

        <aside className="title-detail-side">
          <div className="title-meta-grid">
            <MetaTile label="Released" value={releaseDateLabel} />
            {decadeValue ? (
              <div className="title-meta-tile">
                <span className="title-meta-tile-label">Decade</span>
                <MetaLink to={decadePath} testId="title-decade-link">
                  {decadeValue}
                </MetaLink>
              </div>
            ) : null}
            {!compact ? <MetaTile label="Collection" value={detail.collection_name || null} /> : null}
            {tvProgress ? <MetaTile label="Progress" value={tvProgress.label} /> : null}
            {reviewsCta?.kind === "rated" ? (
              <MetaTile
                label="Your rating"
                value={reviewsCta.label.replace(/^Your rating:\s*/, "")}
              />
            ) : null}
            <MetaTile
              label="Rating"
              value={contentRating || null}
              testId="title-content-rating-meta"
            />
            {languageMeta ? (
              <div className="title-meta-tile">
                <span className="title-meta-tile-label">Language</span>
                <MetaLink to={languageMeta.path} testId="title-language-link">
                  {languageMeta.label}
                </MetaLink>
              </div>
            ) : null}
            {countryValues.length ? (
              <div className="title-meta-tile">
                <span className="title-meta-tile-label">Countries</span>
                <span className="title-meta-facet-list">
                  {countryValues.map((country: string, index: number) => (
                    <span key={country}>
                      {index > 0 ? " · " : null}
                      <MetaLink to={countryBrowsePath(country)} testId="title-country-link">
                        {country}
                      </MetaLink>
                    </span>
                  ))}
                </span>
              </div>
            ) : null}
            {!compact ? <MetaTile label="Status" value={detail.status || null} /> : null}
            {directorCredit ? (
              <div className="title-meta-tile">
                <span className="title-meta-tile-label">Director</span>
                <CreditLink credit={directorCredit} testId="title-director-link">
                  {directorCredit.name}
                </CreditLink>
              </div>
            ) : null}
            {genreChips.length ? (
              <div className="title-meta-tile">
                <span className="title-meta-tile-label">Genre</span>
                <span className="title-meta-facet-list">
                  {genreChips.map((genre: string, index: number) => (
                    <span key={genre}>
                      {index > 0 ? " · " : null}
                      <MetaLink to={exploreGenrePath(genre)} testId="title-genre-link">
                        {genre}
                      </MetaLink>
                    </span>
                  ))}
                </span>
              </div>
            ) : null}
            <MetaTile label="Size" value={sizeLabel} />
            <MetaTile
              label={titleWatchCountLabel(detail)}
              value={(detail as any).view_count > 0 ? String(detail.view_count) : null}
            />
          </div>

          {!compact && detail.keywords?.length ? (
            <div className="title-detail-section">
              <h2 className="title-detail-section-label">Tags</h2>
              <div className="title-tag-list">
                {detail.keywords.slice(0, tagLimit).map((tag: string) => {
                  const to = tagPath(tag);
                  return to ? (
                    <Link
                      key={tag}
                      to={to}
                      className="title-tag title-meta-link title-tag-link"
                      data-testid="title-tag-link"
                    >
                      {tag}
                    </Link>
                  ) : (
                    <span key={tag} className="title-tag">
                      {tag}
                    </span>
                  );
                })}
              </div>
            </div>
          ) : null}

          {castCredits.length ? (
            <div className="title-detail-section">
              <h2 className="title-detail-section-label">Cast</h2>
              <ul className="title-cast-list">
                {castCredits.slice(0, castLimit).map((credit: TitleCredit) => (
                  <li key={`${personRef(credit) || credit.name}-${credit.character || ""}`}>
                    <CreditLink credit={credit} testId="title-cast-link">
                      {credit.name}
                    </CreditLink>
                    {credit.character ? (
                      <span className="title-cast-role">{credit.character}</span>
                    ) : null}
                  </li>
                ))}
              </ul>
            </div>
          ) : null}
        </aside>
      </section>

    </div>
  );
}
