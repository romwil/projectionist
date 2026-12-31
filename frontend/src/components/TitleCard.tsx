import { useEffect, useState } from "react";
import { Link, useLocation } from "react-router-dom";
import { getPlexMachineId } from "../api/client";
import PosterArt from "./PosterArt";
import {
  isAddableToRadarr,
  isAddableToSonarr,
  isRequestableInSeerr,
  itemIsAcquirable,
  itemNeedsAddGuidance,
  resolveAddCapability,
} from "../lib/addActions.js";
import { peekViewerAutoconfirmsAdds, peekViewerIsYouth } from "../lib/authGate.js";
import { setTitleCardDragData } from "../lib/easterEggs.js";
import { formatMatchPercent } from "../lib/matchScore.js";
import { displayRecommendationReason } from "../lib/recommendationReason.js";
import { titleAvailability, titleAvailabilityClassName } from "../lib/titleAvailability.js";
import { titleWithYear } from "../lib/titleLine.js";
import {
  canWatchOnPlex,
  libraryWatchTo,
  plexPlayRatingKey,
  plexWatchUrl,
  preferPhonePlexPlayHref,
  titleDetailPath,
} from "../lib/titleLinks.js";
import { watchProgressState } from "../lib/watchProgress.js";
import { allowWatchlistPin } from "../lib/watchlistPin.js";
import { normalizeWatchSummary, trackedCompletionCardLabel } from "../lib/watchTracker.js";
import PosterActionMenu from "./PosterActionMenu";
import TitleDetailLink from "./TitleDetailLink";
import TitleYearText from "./TitleYearText";
import WatchProgressBadge from "./WatchProgressBadge";
import Button from "./Button";
import { wakeOnPoint } from "../lib/preparePlay";
import YouthAskButton, { YouthLockMark, youthOwnerName } from "./YouthAskButton";

let cachedPlexMachineId: any;
let plexMachineIdPromise: any;

function loadPlexMachineId() {
  if (cachedPlexMachineId !== undefined) {
    return Promise.resolve(cachedPlexMachineId);
  }
  if (!plexMachineIdPromise) {
    plexMachineIdPromise = getPlexMachineId()
      .then((machineId) => {
        cachedPlexMachineId = machineId;
        return cachedPlexMachineId;
      })
      .catch(() => {
        cachedPlexMachineId = "";
        return "";
      });
  }
  return plexMachineIdPromise;
}

type ShowProgressRingProps = {
  total?: number;
  unwatched?: number;
};

function ShowProgressRing({ total, unwatched }: ShowProgressRingProps) {
  if (!total || total <= 0) return null;
  const watched = Math.max(0, total - (unwatched ?? 0));
  const pct = Math.min(1, watched / total);
  const radius = 14;
  const circumference = 2 * Math.PI * radius;
  const offset = circumference * (1 - pct);

  return (
    <svg
      className="title-card-progress-ring"
      viewBox="0 0 32 32"
      aria-hidden="true"
      data-testid="title-card-progress-ring"
    >
      <circle className="title-card-progress-track" cx="16" cy="16" r={radius} />
      <circle
        className="title-card-progress-fill"
        cx="16"
        cy="16"
        r={radius}
        strokeDasharray={circumference}
        strokeDashoffset={offset}
      />
    </svg>
  );
}

/** Props for TitleCard. `any` = API/handler bags until Wave 4 client generics. */
type TitleCardProps = {
  item?: any;
  onAdd?: (...args: any[]) => void;
  onDismiss?: (...args: any[]) => void;
  onTogglePin?: (...args: any[]) => void;
  onRecommend?: (...args: any[]) => void;
  pinRecord?: any;
  compact?: boolean;
  requestPath?: string;
  userRole?: any;
  multiUserEnabled?: boolean;
  draggableToDock?: boolean;
  /** Pick that surfaced this card (`chat:<message id>`), carried to Play for on-box attribution. */
  recId?: string;
};

export default function TitleCard({
  item,
  onAdd,
  onDismiss,
  onTogglePin,
  onRecommend,
  pinRecord = null,
  compact = false,
  requestPath = "arr",
  userRole,
  multiUserEnabled = true,
  draggableToDock = false,
  recId = "",
}: TitleCardProps) {
  const [hovered, setHovered] = useState(false);
  const [whyOpen, setWhyOpen] = useState(false);
  const location = useLocation();
  const [addStatus, setAddStatus] = useState<any | null>(null); // idle | loading | success | error
  const [plexHref, setPlexHref] = useState(() => String(item?.plex_watch_url || "").trim());
  const availability = titleAvailability(item, { requestPath });
  const badge =
    availability.status === "in_library"
      ? availability.shortLabel
      : item.in_radarr || item.in_sonarr
        ? "In queue"
        : availability.shortLabel;
  const matchLabel = formatMatchPercent(item);
  const userStars = item.user_stars;
  const capability = resolveAddCapability({
    role: userRole,
    requestPath,
    multiUserEnabled,
    isYouth: peekViewerIsYouth(),
    autoconfirmAdds: peekViewerAutoconfirmsAdds(),
  });
  const canRequestSeerr =
    capability.canRequest && isRequestableInSeerr(item) && addStatus !== "success";
  const canAddRadarr = capability.canAdd && isAddableToRadarr(item) && addStatus !== "success";
  const canAddSonarr = capability.canAdd && isAddableToSonarr(item) && addStatus !== "success";
  const sonarrBlockedReason =
    capability.canAdd &&
    itemIsAcquirable(item) &&
    item.media_type === "show" &&
    !item.tvdb_id &&
    addStatus !== "success"
      ? String(item.add_blocked_reason || "").trim() || "Can't add — no TVDB id yet"
      : "";
  const showAskOwner =
    capability.showGuidedCopy && itemNeedsAddGuidance(item) && addStatus !== "success";
  const showWatchPlex = canWatchOnPlex(item);
  const playTo = showWatchPlex
    ? libraryWatchTo(plexPlayRatingKey(item), location as any, { rec: recId })
    : null;
  const backdropUrl = item.backdrop_url || item.art || "";
  const showRing =
    item.media_type === "show" &&
    (item.total_episode_count > 0 || item.unwatched_episode_count != null);
  const hasWatchBadge = watchProgressState(item) !== "unwatched";
  const isPinned = Boolean(pinRecord);
  const showPin = Boolean(onTogglePin) && allowWatchlistPin(item);
  const facetMatches = item.facet_matches || [];
  const whyReason = displayRecommendationReason(item.recommendation_reason);
  const hasWhyDetail = Boolean(whyReason || facetMatches.length);
  const detailPath = titleDetailPath(item);
  const titleLabel = titleWithYear(item, { fallback: "Unknown title" });
  const trackedLabel =
    item.media_type === "movie" ? trackedCompletionCardLabel(normalizeWatchSummary(item)) : "";

  useEffect(() => {
    const provided = String(item?.plex_watch_url || "").trim();
    if (provided) {
      setPlexHref(preferPhonePlexPlayHref(provided));
      return;
    }
    if (!showWatchPlex) {
      setPlexHref("");
      return;
    }
    let cancelled = false;
    loadPlexMachineId().then((machineId: any) => {
      if (cancelled) return;
      setPlexHref(plexWatchUrl(item.rating_key, machineId));
    });
    return () => {
      cancelled = true;
    };
  }, [item?.plex_watch_url, item?.rating_key, showWatchPlex]);

  function handleDragStart(event: any) {
    if (!draggableToDock) return;
    setTitleCardDragData(event, item);
  }

  function handleAdd(target: any) {
    return async (event: any) => {
      event.stopPropagation();
      if (addStatus === "loading") return;
      setAddStatus("loading");
      try {
        await onAdd?.(item, target);
        setAddStatus("success");
      } catch {
        setAddStatus("error");
      }
    };
  }

  function addButtonLabel(idleLabel: any) {
    if (addStatus === "loading") return "Adding…";
    if (addStatus === "success") return "Added";
    if (addStatus === "error") return "Retry";
    return idleLabel;
  }

  function handleDismiss(event: any) {
    event.stopPropagation();
    onDismiss?.(item);
  }

  function handleTogglePin(event: any) {
    event.stopPropagation();
    onTogglePin?.(item, pinRecord);
  }

  function handleRecommend(event: any) {
    event.stopPropagation();
    onRecommend?.(item);
  }

  const watchPlexAction = (
    <>
      {playTo ? (
        <Link
          to={playTo}
          {...wakeOnPoint(String(plexPlayRatingKey(item) || ""))}
          className="btn-link title-card-plex-link"
          aria-label="Play"
          title="Play in Projectionist"
          onClick={(event) => event.stopPropagation()}
        >
          Play
        </Link>
      ) : null}
      {!playTo && showWatchPlex && plexHref ? (
        <a
          href={plexHref}
          className="btn-link title-card-plex-link"
          data-testid="watch-on-plex-button"
          target="_blank"
          rel="noopener noreferrer"
          title="Open in Plex"
          onClick={(event) => event.stopPropagation()}
        >
          Open in Plex
        </a>
      ) : null}
    </>
  );

  const addActions = (
    <>
      {watchPlexAction}
      {onRecommend ? (
        <Button
          variant="secondary"
          size="sm"
          data-testid="recommend-title-button"
          title="Watch together"
          aria-label="Watch together"
          onClick={handleRecommend}
        >
          Watch together
        </Button>
      ) : null}
      {canRequestSeerr ? (
        <Button
          variant="secondary"
          size="sm"
          data-testid="request-seerr-button"
          disabled={addStatus === "loading"}
          onClick={handleAdd("seerr")}
        >
          {addButtonLabel("Request in Seerr")}
        </Button>
      ) : null}
      {canAddRadarr ? (
        <Button
          variant="secondary"
          size="sm"
          data-testid="add-radarr-button"
          disabled={addStatus === "loading"}
          onClick={handleAdd("radarr")}
        >
          {addButtonLabel("Add to Radarr")}
        </Button>
      ) : null}
      {canAddSonarr ? (
        <Button
          variant="secondary"
          size="sm"
          data-testid="add-sonarr-button"
          disabled={addStatus === "loading"}
          onClick={handleAdd("sonarr")}
        >
          {addButtonLabel("Add to Sonarr")}
        </Button>
      ) : null}
      {sonarrBlockedReason ? (
        <span
          className="title-card-add-guidance"
          data-testid="sonarr-blocked-guidance"
          title={sonarrBlockedReason}
        >
          {sonarrBlockedReason}
        </span>
      ) : null}
      {showAskOwner ? (
        <span
          className="title-card-add-guidance"
          data-testid="ask-owner-guidance"
          title="Ask the owner to request or add this title"
        >
          {capability.guidedCopy}
        </span>
      ) : null}
      {addStatus === "success" ? (
        <span className="title-card-add-status" data-testid="title-card-add-success">
          Added
        </span>
      ) : null}
      {addStatus === "error" ? (
        <span className="title-card-add-status is-error" data-testid="title-card-add-error">
          Failed
        </span>
      ) : null}
    </>
  );

  const posterMedia = (
    <PosterArt
      posterUrl={item.poster_url}
      title={item.title}
      year={item.year}
      itemId={item.id || item.rating_key || item.plex_rating_key}
    />
  );

  const showCompactOverlay = Boolean(
    watchPlexAction ||
    onRecommend ||
    canRequestSeerr ||
    canAddRadarr ||
    canAddSonarr ||
    showAskOwner,
  );

  if (item?.locked) {
    return (
      <article
        className={`title-card ya-locked ${compact ? "compact" : ""}`}
        data-testid="title-card-locked"
      >
        <PosterArt
          posterUrl={item.poster_url}
          title={item.title}
          year={item.year}
          itemId={item.id || item.rating_key || item.plex_rating_key}
        />
        <div className="title-card-body">
          <div className="title-card-title">{titleLabel}</div>
          <p className="ya-lock-line">
            <YouthLockMark />
            {[item.content_rating, item.above_limit_label || "above your limit"]
              .filter(Boolean)
              .join(" · ")}
          </p>
          <YouthAskButton ratingKey={item.rating_key} ownerName={youthOwnerName()} />
        </div>
      </article>
    );
  }

  return (
    <article
      className={`title-card ${compact ? "compact" : ""} ${hovered && backdropUrl ? "has-hover-backdrop" : ""}`}
      data-testid="title-card"
      draggable={draggableToDock}
      onDragStart={handleDragStart}
      onMouseEnter={() => {
        if (
          typeof window !== "undefined" &&
          typeof window.matchMedia === "function" &&
          window.matchMedia("(hover: hover) and (pointer: fine)").matches
        ) {
          setHovered(true);
        }
      }}
      onMouseLeave={() => setHovered(false)}
    >
      {hovered && backdropUrl ? (
        <div
          className="title-card-hover-backdrop"
          style={{ backgroundImage: `url(${backdropUrl})` }}
          aria-hidden="true"
        />
      ) : null}
      <div className={`poster-wrap${hasWatchBadge ? " has-watch-badge" : ""}`}>
        {detailPath ? (
          <TitleDetailLink
            item={item}
            className="title-card-poster-link"
            data-testid="title-card-detail-link"
            aria-label={`Open details for ${titleLabel}`}
          >
            {posterMedia}
          </TitleDetailLink>
        ) : (
          posterMedia
        )}
        <WatchProgressBadge item={item} />
        <PosterActionMenu
          item={item}
          onRecommend={onRecommend}
          onTogglePin={onTogglePin ? (target) => onTogglePin(target, pinRecord) : undefined}
          pinned={isPinned}
        />
        <span
          className={`badge title-availability ${titleAvailabilityClassName(availability.status)}`}
          data-testid="title-availability-badge"
          data-availability={availability.status}
        >
          {badge}
        </span>
        {matchLabel ? (
          <span className="title-card-match-badge" data-testid="title-card-match-badge">
            {matchLabel}
          </span>
        ) : null}
        {userStars ? (
          <span
            className="user-review-badge"
            data-testid="user-review-badge"
            title={`You rated ${userStars}/5`}
          >
            {Number(userStars) % 1 === 0 ? "★".repeat(userStars) : `${userStars}★`}
          </span>
        ) : null}
        {showRing ? (
          <ShowProgressRing
            total={item.total_episode_count}
            unwatched={item.unwatched_episode_count}
          />
        ) : null}
        {showPin ? (
          <button
            type="button"
            className={`title-card-pin ${isPinned ? "pinned" : ""}`}
            data-testid="title-card-pin"
            onClick={handleTogglePin}
            aria-label={isPinned ? "Remove from watchlist" : "Pin to watchlist"}
            title={isPinned ? "Remove from watchlist" : "Pin to watchlist"}
          >
            {isPinned ? "★" : "☆"}
          </button>
        ) : null}
        {compact && showCompactOverlay ? (
          <div className="title-card-overlay-actions">{addActions}</div>
        ) : null}
      </div>
      <div className="card-body">
        <h3>
          {detailPath ? (
            <TitleDetailLink
              item={item}
              className="title-card-title-link"
              data-testid="title-card-title-link"
            >
              <TitleYearText item={item} fallback="Unknown title" />
            </TitleDetailLink>
          ) : (
            <TitleYearText item={item} fallback="Unknown title" />
          )}
        </h3>
        {item.rating ? <p className="rating">★ {item.rating.toFixed(1)}</p> : null}
        {userStars ? (
          <p className="user-review-stars" data-testid="user-review-stars">
            Your rating: {Number(userStars) % 1 === 0 ? "★".repeat(userStars) : `${userStars}★`}
          </p>
        ) : null}
        {trackedLabel ? (
          <p className="title-card-tracked-count" data-testid="title-card-tracked-count">
            {trackedLabel}
          </p>
        ) : null}
        {item.genres?.length ? (
          <p className="genres">{item.genres.slice(0, 3).join(" · ")}</p>
        ) : null}
        {item.runtime_minutes ? (
          <p className={`runtime ${item.runtime_minutes < 100 ? "runtime-emphasis" : ""}`}>
            {item.runtime_minutes} min
          </p>
        ) : null}
        {!compact && item.overview && !hasWhyDetail ? (
          <p className="overview">{item.overview.slice(0, 160)}…</p>
        ) : null}
        {hasWhyDetail ? (
          <div className="title-card-why">
            <button
              type="button"
              className="ghost title-card-why-toggle"
              data-testid="title-card-why-toggle"
              aria-expanded={whyOpen}
              onClick={(event) => {
                event.stopPropagation();
                setWhyOpen((open) => !open);
              }}
            >
              {whyOpen ? "Hide why" : "Why this?"}
            </button>
            {whyOpen ? (
              <div className="title-card-why-detail" data-testid="title-card-why-detail">
                {whyReason ? <p>{whyReason}</p> : null}
                {!whyReason && item.overview ? (
                  <p className="overview">{item.overview.slice(0, 220)}…</p>
                ) : null}
                {facetMatches.length ? (
                  <ul>
                    {facetMatches.map((match: any) => (
                      <li key={match}>{match}</li>
                    ))}
                  </ul>
                ) : null}
              </div>
            ) : null}
          </div>
        ) : null}
        <div className="card-actions">
          {!compact ? addActions : null}
          {!compact ? (
            <Button variant="secondary" size="sm" onClick={handleDismiss}>
              Not interested
            </Button>
          ) : null}
        </div>
      </div>
    </article>
  );
}
