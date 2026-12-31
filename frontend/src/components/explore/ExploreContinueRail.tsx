import { Link, useLocation } from "react-router-dom";
import PosterActionMenu from "../PosterActionMenu";
import TitleDetailLink from "../TitleDetailLink";
import ExploreRailScroller from "./ExploreRailScroller";
import type { ContinueCardItem } from "../../lib/exploreNew";
import { libraryWatchTo, titleDetailPath } from "../../lib/titleLinks.js";
import { wakeOnPoint } from "../../lib/preparePlay";

export interface ExploreContinueRailProps {
  items: ContinueCardItem[];
}

export default function ExploreContinueRail({ items }: ExploreContinueRailProps) {
  const location = useLocation();
  if (!items.length) return null;

  return (
    <section
      className="ex-section"
      aria-labelledby="ex-continue-heading"
      data-testid="ex-section-continue"
    >
      <div className="ex-rail-head">
        <div className="ex-rail-head-left">
          <h2 id="ex-continue-heading" className="ex-rail-title">
            Continue watching
          </h2>
        </div>
        <Link to="/explore/section/continue-watching" className="ex-see-all">
          See all
        </Link>
      </div>

      <ExploreRailScroller ariaLabel="Continue watching" testId="ex-continue-track">
        {items.map((card) => {
          const playTo = card.playRatingKey
            ? libraryWatchTo(card.playRatingKey, location)
            : null;
          const detailPath = titleDetailPath(card.item as any);

          return (
            <article
              key={card.key}
              role="listitem"
              className="ex-continue-card"
              data-testid={`ex-continue-card-${card.isNewEpisode ? "new" : "resume"}`}
            >
              <div className="ex-continue-still">
                {card.imageUrl ? (
                  <img src={card.imageUrl} alt="" loading="lazy" decoding="async" />
                ) : (
                  <div className="ex-continue-still-fallback" aria-hidden="true">
                    <svg
                      className="poster-reels-mark"
                      viewBox="0 0 28 32"
                      width="20"
                      height="22"
                      fill="none"
                      aria-hidden="true"
                    >
                      <g stroke="currentColor" strokeWidth="1.6">
                        <circle cx="14" cy="9" r="6" />
                        <circle cx="14" cy="9" r="1.8" fill="currentColor" stroke="none" />
                        <circle cx="14" cy="23" r="6" />
                        <circle cx="14" cy="23" r="1.8" fill="currentColor" stroke="none" />
                      </g>
                    </svg>
                  </div>
                )}
                <div className="ex-continue-scrim" aria-hidden="true" />

                {card.isNewEpisode ? (
                  <span className="ex-new-ep-badge" data-testid="ex-new-episode-badge">
                    New episode
                  </span>
                ) : null}

                {playTo ? (
                  <Link
                    to={playTo}
                    {...wakeOnPoint(card.playRatingKey)}
                    className="ex-continue-play"
                    data-testid="ex-continue-play"
                    aria-label={`Resume ${card.title}${card.subtitle ? `, ${card.subtitle}` : ""}`}
                  >
                    <span className="material-symbols-outlined ex-icon-md" aria-hidden="true">
                      play_arrow
                    </span>
                  </Link>
                ) : null}

                {card.progressPct > 0 ? (
                  <span className="ex-continue-progress" aria-hidden="true">
                    <span
                      className="ex-continue-progress-fill"
                      style={{ width: `${card.progressPct}%` }}
                    />
                  </span>
                ) : null}
                <PosterActionMenu item={card.item} />
              </div>

              <div className="ex-continue-copy">
                {detailPath ? (
                  <TitleDetailLink item={card.item as any} className="ex-continue-title-link">
                    <span className="ex-continue-title" title={card.title}>{card.title}</span>
                  </TitleDetailLink>
                ) : (
                  <span className="ex-continue-title" title={card.title}>{card.title}</span>
                )}
                {card.subtitle ? <p className="ex-continue-sub">{card.subtitle}</p> : null}
              </div>
            </article>
          );
        })}
      </ExploreRailScroller>
    </section>
  );
}
