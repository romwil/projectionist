import { useEffect, useState } from "react";
import { Link, useLocation } from "react-router-dom";
import { newCollectionCardMeta } from "../lib/exploreNew";
import { formatMatchLayers } from "../lib/plotKnowledge.js";
import { shouldOpenTitleOverlayClick } from "../lib/titleDetailDrawer.js";
import { libraryEpisodeTo, titleDetailPath } from "../lib/titleLinks.js";
import PosterArt from "./PosterArt";
import PosterOverlayControls from "./PosterOverlayControls";
import TitleDetailLink from "./TitleDetailLink";
import TitleYearText from "./TitleYearText";
import { useTitleDetailOverlayOptional } from "./TitleDetailOverlayProvider";

/**
 * Explore / tag / plot-lab poster card with hover Watch / Trailer / Recommend.
 */
/** Props for LibraryMediaCard. `any` = API/handler bags until Wave 4 client generics. */
type LibraryMediaCardProps = {
  item?: any;
  meta?: any;
  onSeed?: (...args: any[]) => void;
  seedLabel?: string;
  onRecommend?: (...args: any[]) => void;
  showRecommend?: boolean;
  onOpenDetail?: (...args: any[]) => void;
  motifWhy?: any;
  onTogglePin?: (...args: any[]) => void;
  pinned?: boolean;
  testId?: string;
};

function supportsFineHover(): boolean {
  return (
    typeof window !== "undefined" &&
    typeof window.matchMedia === "function" &&
    window.matchMedia("(hover: hover) and (pointer: fine)").matches
  );
}

export default function LibraryMediaCard({
  item,
  meta,
  onSeed,
  seedLabel = "Surprise from this",
  onRecommend,
  showRecommend = false,
  onOpenDetail,
  motifWhy = null,
  onTogglePin,
  pinned = false,
  testId = "explore-title-card",
}: LibraryMediaCardProps) {
  const location = useLocation();
  const overlay = useTitleDetailOverlayOptional();
  const [hovered, setHovered] = useState(false);
  const [whyOpen, setWhyOpen] = useState(false);
  // Browse/feed endpoints are library-only but some compact payloads omit
  // in_library. A Plex rating key is the required proof for playable posters.
  const libraryItem = {
    ...item,
    in_library: item?.in_library ?? Boolean(item?.rating_key || item?.plex_rating_key),
  };

  const arrivalMeta = newCollectionCardMeta(libraryItem);
  const episodeTo = arrivalMeta.isSingleEpisode
    ? libraryEpisodeTo(arrivalMeta.episodeRatingKey, location)
    : null;
  const effectiveMeta =
    meta ||
    (libraryItem?.episode_label &&
    (libraryItem?.recent_arrival_kind === "episode" || libraryItem?.recent_arrival_kind === "episodes")
      ? arrivalMeta.subtitle
      : "");
  const path = titleDetailPath(libraryItem);

  useEffect(() => {
    setWhyOpen(false);
  }, [item?.id, item?.rating_key, motifWhy?.summary]);

  const media = (
    <PosterArt
      posterUrl={item.poster_url}
      title={libraryItem.title}
      year={item.year}
      itemId={item.id || item.rating_key || item.plex_rating_key}
    />
  );

  const titleBlock = (
    <>
      <h3>
        <TitleYearText item={item} />
      </h3>
      {effectiveMeta ? <p className="explore-card-meta explore-card-context">{effectiveMeta}</p> : null}
    </>
  );

  function handleOpenDetail(event: any) {
    if (onOpenDetail) {
      event.preventDefault();
      onOpenDetail(item, event);
      return;
    }
    if (!overlay || !shouldOpenTitleOverlayClick(event)) return;
    if (overlay.openTitleDetail(libraryItem, { triggerEl: event.currentTarget })) {
      event.preventDefault();
    }
  }

  const posterNode = episodeTo && !onOpenDetail ? (
    <Link
      to={episodeTo}
      className="explore-poster-link"
      tabIndex={-1}
      aria-hidden="true"
    >
      {media}
    </Link>
  ) : path ? (
    onOpenDetail ? (
      <button
        type="button"
        className="explore-poster-link explore-poster-button"
        tabIndex={-1}
        aria-hidden="true"
        onClick={handleOpenDetail}
      >
        {media}
      </button>
    ) : (
      <TitleDetailLink
        item={libraryItem}
        className="explore-poster-link"
        tabIndex={-1}
        aria-hidden="true"
      >
        {media}
      </TitleDetailLink>
    )
  ) : (
    media
  );

  const titleNode = episodeTo && !onOpenDetail ? (
    <Link to={episodeTo} className="explore-cinema-card-link">
      {titleBlock}
    </Link>
  ) : path ? (
    onOpenDetail ? (
      <button
        type="button"
        className="explore-cinema-card-link explore-cinema-card-button"
        onClick={handleOpenDetail}
      >
        {titleBlock}
      </button>
    ) : (
      <TitleDetailLink item={libraryItem} className="explore-cinema-card-link">
        {titleBlock}
      </TitleDetailLink>
    )
  ) : (
    <div className="explore-cinema-card-link">{titleBlock}</div>
  );

  return (
    <article
      className={`explore-cinema-card${hovered ? " is-hovered" : ""}`}
      data-testid={testId}
      onMouseEnter={() => {
        if (supportsFineHover()) setHovered(true);
      }}
      onMouseLeave={() => setHovered(false)}
    >
      <div className="explore-poster">
        {posterNode}
        <PosterOverlayControls
          item={libraryItem}
          onRecommend={onRecommend}
          showRecommend={showRecommend}
          onSeed={onSeed}
          onTogglePin={onTogglePin}
          pinned={pinned}
          motifWhy={motifWhy}
          testPrefix="explore"
        />
      </div>
      {titleNode}

      {onSeed && item.id != null ? (
        <button
          type="button"
          className="ghost explore-seed-btn"
          data-testid="explore-seed-btn"
          onClick={() => onSeed(item)}
        >
          {seedLabel}
        </button>
      ) : null}

      {motifWhy ? (
        <div className="explore-motif-why" data-testid="explore-motif-why">
          <button
            type="button"
            className="ghost explore-motif-why-btn"
            data-testid="explore-motif-why-btn"
            aria-expanded={whyOpen}
            onClick={() => setWhyOpen((open) => !open)}
          >
            {whyOpen ? "Hide why" : "Why?"}
          </button>
          {whyOpen ? (
            <div className="explore-motif-why-detail" data-testid="explore-motif-why-detail">
              <p>{motifWhy.summary}</p>
              {motifWhy.matchLayers?.length ? (
                <ul className="explore-motif-why-layers" data-testid="explore-motif-why-layers">
                  {motifWhy.matchLayers.map((entry: any) => (
                    <li key={`${entry.motif}-${entry.layers.join("-")}`}>
                      <strong>{entry.motif}</strong>
                      <span className="explore-motif-why-layer-labels">
                        {formatMatchLayers(entry.layers)}
                      </span>
                    </li>
                  ))}
                </ul>
              ) : motifWhy.matched?.length ? (
                <p className="explore-motif-why-matched">
                  Motifs: {motifWhy.matched.join(" · ")}
                </p>
              ) : null}
              {motifWhy.excerpts?.length ? (
                <ul className="explore-motif-why-excerpts">
                  {motifWhy.excerpts.map((entry: any) => (
                    <li key={`${entry.motif}-${entry.excerpt}`}>
                      <strong>{entry.motif}</strong>
                      <span>{entry.excerpt}</span>
                    </li>
                  ))}
                </ul>
              ) : null}
            </div>
          ) : null}
        </div>
      ) : null}

    </article>
  );
}
