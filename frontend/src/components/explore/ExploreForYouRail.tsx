import { Link } from "react-router-dom";
import PosterArt from "../PosterArt";
import PosterActionMenu from "../PosterActionMenu";
import TitleDetailLink from "../TitleDetailLink";
import ExploreRailScroller from "./ExploreRailScroller";
import { extractItemReason } from "../../lib/exploreNew";
import {
  normalizeCurator,
  splitReasonHighlight,
  type CuratorIdentity,
} from "../../lib/titleDetailNew";
import { titleDetailPath } from "../../lib/titleLinks.js";

export interface ExploreForYouRailProps {
  items: Array<Record<string, any>>;
  curator?: Partial<CuratorIdentity> | null;
  llmConfigured: boolean;
}

export default function ExploreForYouRail({
  items,
  curator,
  llmConfigured,
}: ExploreForYouRailProps) {
  if (!items.length) return null;
  const identity = normalizeCurator(curator);

  return (
    <section
      className="ex-section"
      aria-labelledby="ex-foryou-heading"
      data-testid="ex-section-for-you"
    >
      <div className="ex-rail-head">
        <div className="ex-rail-head-left">
          <h2 id="ex-foryou-heading" className="ex-rail-title">
            For you
          </h2>
          {llmConfigured ? (
            <span className="ex-rail-sub">· picked by {identity.name}</span>
          ) : null}
        </div>
        <Link to="/explore/section/for-you" className="ex-see-all">
          See all
        </Link>
      </div>

      <ExploreRailScroller ariaLabel="For you" testId="ex-for-you-track">
        {items.map((raw, idx) => {
          const item: Record<string, any> = { ...raw, in_library: raw.in_library ?? true };
          const path = titleDetailPath(item as any);
          const { sentence, seedTitle } = llmConfigured
            ? extractItemReason(item)
            : { sentence: "", seedTitle: "" };
          const segs = sentence ? splitReasonHighlight(sentence, seedTitle) : [];

          const inner = (
            <>
              <div className="ex-poster-150">
                <PosterArt
                  posterUrl={item.poster_url}
                  title={item.title}
                  year={item.year}
                  itemId={item.id || item.rating_key || item.tmdb_id}
                />
              </div>
              <p className="ex-foryou-title">{item.title || "Untitled"}</p>
              {segs.length > 0 ? (
                <p className="ex-foryou-reason">
                  {segs.map((seg, i) =>
                    seg.isSeed ? (
                      <strong key={i} className="ex-seed-highlight">
                        {seg.text}
                      </strong>
                    ) : (
                      <span key={i}>{seg.text}</span>
                    ),
                  )}
                </p>
              ) : null}
            </>
          );

          return (
            <article
              key={`${item.rating_key || item.tmdb_id || item.title}-${idx}`}
              role="listitem"
              className="ex-poster-card ex-poster-card-150"
            >
              {path ? (
                <TitleDetailLink item={item as any} className="ex-poster-link">
                  {inner}
                </TitleDetailLink>
              ) : (
                <div className="ex-poster-link">{inner}</div>
              )}
              <PosterActionMenu item={item} />
            </article>
          );
        })}
      </ExploreRailScroller>
    </section>
  );
}
