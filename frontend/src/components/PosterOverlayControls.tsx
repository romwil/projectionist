import { Link, useLocation } from "react-router-dom";
import {
  canWatchOnPlex,
  libraryWatchTo,
  plexPlayRatingKey,
} from "../lib/titleLinks.js";
import { watchProgressState } from "../lib/watchProgress.js";
import PosterActionMenu from "./PosterActionMenu";
import WatchProgressBadge from "./WatchProgressBadge";
import { trailerPageUrl } from "../lib/trailerLink";
import { wakeOnPoint } from "../lib/preparePlay";

/**
 * Shared interactive title-poster controls. Play deliberately requires a
 * library identity; TMDB-only/discovery cards retain their non-play actions.
 */
/** Props for PosterOverlayControls. `any` = API/handler bags until Wave 4 client generics. */
type PosterOverlayControlsProps = {
  item?: any;
  onRecommend?: (...args: any[]) => void;
  showRecommend?: boolean;
  onSeed?: (...args: any[]) => void;
  onTogglePin?: (...args: any[]) => void;
  pinned?: boolean;
  motifWhy?: any;
  testPrefix?: any;
};

export default function PosterOverlayControls({
  item,
  onRecommend,
  showRecommend = false,
  onSeed,
  onTogglePin,
  pinned = false,
  motifWhy,
  testPrefix = "explore",
}: PosterOverlayControlsProps) {
  const location = useLocation();
  const trailerHref = trailerPageUrl(item);
  const showWatch = canWatchOnPlex(item);
  const playTo = showWatch ? libraryWatchTo(plexPlayRatingKey(item), (location as any)) : null;
  const hasWatchBadge = watchProgressState(item) !== "unwatched";

  const showCornerActions = Boolean(trailerHref || (showRecommend && onRecommend));

  return (
    <>
      <WatchProgressBadge item={item} />
      {showWatch && playTo ? (
        <Link
          to={playTo}
          {...wakeOnPoint(String(plexPlayRatingKey(item) || ""))}
          className="explore-hover-icon explore-hover-icon-watch is-always-on"
          data-testid={`${testPrefix}-watch-plex`}
          aria-label="Play"
          title="Play"
          onClick={(event) => event.stopPropagation()}
        >
          <span className="material-symbols-outlined" aria-hidden="true">play_circle</span>
        </Link>
      ) : null}
      <PosterActionMenu
        item={item}
        onRecommend={onRecommend}
        onSeed={onSeed}
        onTogglePin={onTogglePin}
        pinned={pinned}
        motifWhy={motifWhy}
      />
      {showCornerActions ? (
        <div className="explore-card-hover-actions" data-testid={`${testPrefix}-card-hover-actions`}>
          {trailerHref ? (
            <a
              className="explore-hover-icon explore-hover-icon-trailer"
              data-testid={`${testPrefix}-view-trailer`}
              href={trailerHref}
              target="_blank"
              rel="noopener noreferrer"
              aria-label="Trailer on TMDB, opens in a new tab"
              title="Trailer on TMDB"
              onClick={(event) => event.stopPropagation()}
            >
              <span className="material-symbols-outlined" aria-hidden="true">movie</span>
            </a>
          ) : null}
          {showRecommend && onRecommend ? (
            <button
              type="button"
              className="explore-hover-icon explore-hover-icon-recommend"
              data-testid={`${testPrefix}-recommend`}
              aria-label="Watch together"
              title="Watch together"
              onClick={(event) => {
                event.preventDefault();
                event.stopPropagation();
                onRecommend(item);
              }}
            >
              <span className="material-symbols-outlined" aria-hidden="true">groups</span>
            </button>
          ) : null}
        </div>
      ) : null}
    </>
  );
}
