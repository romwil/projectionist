import { Link } from "react-router-dom";
import PosterArt from "../PosterArt";
import PosterActionMenu from "../PosterActionMenu";
import TitleDetailLink from "../TitleDetailLink";
import type { RediscoverCardItem } from "../../lib/exploreNew";
import { titleDetailPath } from "../../lib/titleLinks.js";

export interface ExploreRediscoverGridProps {
  cards: RediscoverCardItem[];
}

export default function ExploreRediscoverGrid({ cards }: ExploreRediscoverGridProps) {
  if (!cards.length) return null;

  return (
    <section
      className="ex-section"
      aria-labelledby="ex-rediscover-heading"
      data-testid="ex-section-rediscover"
    >
      <div className="ex-rail-head">
        <div className="ex-rail-head-left">
          <h2 id="ex-rediscover-heading" className="ex-rail-title">
            Rediscover
          </h2>
        </div>
      </div>

      <div className="ex-rediscover-grid">
        {cards.map((card) => {
          const item: Record<string, any> = { ...card.item, in_library: card.item.in_library ?? true };
          const path = titleDetailPath(item as any);
          const titleLine = item.year ? `${item.title || "Untitled"} (${item.year})` : item.title || "Untitled";

          return (
            <article
              key={card.id}
              className="ex-rediscover-card"
              data-testid={`ex-rediscover-${card.id}`}
            >
              <div className="ex-rediscover-poster">
                {path ? (
                  <TitleDetailLink item={item as any} className="ex-rediscover-poster-link">
                    <PosterArt
                      posterUrl={item.poster_url}
                      title={item.title}
                      year={item.year}
                      itemId={item.id || item.rating_key || item.tmdb_id}
                    />
                  </TitleDetailLink>
                ) : (
                  <PosterArt
                    posterUrl={item.poster_url}
                    title={item.title}
                    year={item.year}
                    itemId={item.id || item.rating_key || item.tmdb_id}
                  />
                )}
                <PosterActionMenu item={item} />
              </div>

              <div className="ex-rediscover-body">
                <div className="ex-rediscover-top">
                  <span className="ex-rediscover-kicker">{card.kicker}</span>
                  <Link to={card.seeAllTo} className="ex-rediscover-all">
                    See all
                  </Link>
                </div>
                <h3 className="ex-rediscover-title">
                  {path ? (
                    <TitleDetailLink item={item as any} className="ex-rediscover-title-link">
                      {titleLine}
                    </TitleDetailLink>
                  ) : (
                    titleLine
                  )}
                </h3>
                <p className="ex-rediscover-sentence">{card.sentence}</p>
              </div>
            </article>
          );
        })}
      </div>
    </section>
  );
}
