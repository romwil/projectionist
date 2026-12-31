import { useCallback, useEffect, useRef, useState } from "react";
import { Link, useLocation } from "react-router-dom";
import { getExploreFeedRecentlyAdded, getExploreFeedRecentReleases } from "../../api/client";
import PosterArt from "../PosterArt";
import PosterActionMenu from "../PosterActionMenu";
import TitleDetailLink from "../TitleDetailLink";
import ExploreRailScroller from "./ExploreRailScroller";
import {
  collectionTabFeedRequest,
  feedPageHasMore,
  filterNewCollectionItems,
  mergeRailItems,
  newCollectionCardMeta,
  type NewCollectionTab,
} from "../../lib/exploreNew";
import { evictDeletedItemsFromList } from "../../lib/exploreHubCache.js";
import { rememberedTasteDismissed, subscribeTasteDismissed } from "../../lib/memberTouches";
import { libraryEpisodeTo, titleDetailPath } from "../../lib/titleLinks.js";

export interface ExploreNewCollectionRailProps {
  recentlyAdded: Array<Record<string, any>>;
  recentReleases: Array<Record<string, any>>;
  activeTab: NewCollectionTab;
  onSelectTab: (tab: NewCollectionTab) => void;
}

export default function ExploreNewCollectionRail({
  recentlyAdded,
  recentReleases,
  activeTab,
  onSelectTab,
}: ExploreNewCollectionRailProps) {
  // Each tab loads its own feed page by page: the hub's 12 mixed titles hold
  // only a few shows, so TV (or Movies) alone looked nearly empty.
  const location = useLocation();
  type TabPages = { items: Array<Record<string, any>>; hasMore: boolean; loading: boolean };
  const [pages, setPages] = useState<Partial<Record<NewCollectionTab, TabPages>>>({});
  // Every update goes through loadMore, which keeps this ref and the state in step.
  const pagesRef = useRef(pages);

  const loadMore = useCallback(async (tab: NewCollectionTab) => {
    const current = pagesRef.current[tab];
    if (current?.loading || current?.hasMore === false) return;
    const offset = current?.items.length || 0;
    const loadingState = { items: current?.items || [], hasMore: true, loading: true };
    pagesRef.current = { ...pagesRef.current, [tab]: loadingState };
    setPages(pagesRef.current);
    const req = collectionTabFeedRequest(tab, offset);
    let next: TabPages;
    try {
      const loader = req.feed === "recent-releases" ? getExploreFeedRecentReleases : getExploreFeedRecentlyAdded;
      const payload: any = await loader(req);
      const got = Array.isArray(payload?.items) ? payload.items : [];
      next = {
        items: mergeRailItems(loadingState.items, got),
        hasMore: got.length > 0 && feedPageHasMore(payload, offset),
        loading: false,
      };
    } catch {
      next = { items: loadingState.items, hasMore: false, loading: false };
    }
    pagesRef.current = { ...pagesRef.current, [tab]: next };
    setPages(pagesRef.current);
  }, []);

  // Movies and TV fetch their own first page on selection, even when the hub
  // had none of that kind (an empty track never asks for more).
  useEffect(() => {
    if ((activeTab === "movie" || activeTab === "show") && !pagesRef.current[activeTab]) {
      void loadMore(activeTab);
    }
  }, [activeTab, loadMore]);

  useEffect(() => {
    return subscribeTasteDismissed((dismissed) => {
      const next: typeof pagesRef.current = {};
      let changed = false;
      for (const [tab, page] of Object.entries(pagesRef.current) as Array<
        [NewCollectionTab, (typeof pagesRef.current)[NewCollectionTab]]
      >) {
        if (!page) continue;
        const items = evictDeletedItemsFromList(page.items, dismissed);
        if (items !== page.items) changed = true;
        next[tab] = { ...page, items };
      }
      if (!changed) return;
      pagesRef.current = next;
      setPages(next);
    });
  }, []);

  if (!recentlyAdded.length && !recentReleases.length) return null;

  const hasRecentReleases = recentReleases.length > 0;
  const effectiveTab: NewCollectionTab =
    activeTab === "recent_releases" && !hasRecentReleases ? "all" : activeTab;

  const tabs: Array<{ id: NewCollectionTab; label: string }> = [
    { id: "all", label: "All" },
    { id: "movie", label: "Movies" },
    { id: "show", label: "TV" },
  ];
  if (hasRecentReleases) {
    tabs.push({ id: "recent_releases", label: "Recent releases" });
  }

  const fromHub = filterNewCollectionItems(recentlyAdded, recentReleases, effectiveTab);
  const visibleItems = evictDeletedItemsFromList(
    mergeRailItems(fromHub, pages[effectiveTab]?.items || []),
    rememberedTasteDismissed(),
  );
  const seeAllTo =
    effectiveTab === "recent_releases"
      ? "/explore/section/recent-releases"
      : `/explore/section/recently-added${
          effectiveTab === "movie" || effectiveTab === "show" ? `?media_type=${effectiveTab}` : ""
        }`;

  return (
    <section
      className="ex-section"
      aria-labelledby="ex-new-heading"
      data-testid="ex-section-new"
    >
      <div className="ex-rail-head">
        <div className="ex-rail-head-left">
          <h2 id="ex-new-heading" className="ex-rail-title">
            New in the collection
          </h2>
          <div
            className="ex-toggle-bar"
            role="tablist"
            aria-label="Filter new titles"
            data-testid="ex-new-tabs"
          >
            {tabs.map((t) => {
              const selected = effectiveTab === t.id;
              return (
                <button
                  key={t.id}
                  type="button"
                  role="tab"
                  aria-selected={selected}
                  className={`ex-toggle-pill${selected ? " is-active" : ""}`}
                  onClick={() => onSelectTab(t.id)}
                  data-testid={`ex-new-tab-${t.id}`}
                >
                  {t.label}
                </button>
              );
            })}
          </div>
        </div>
        <Link to={seeAllTo} className="ex-see-all">
          See all
        </Link>
      </div>

      {visibleItems.length > 0 ? (
        <ExploreRailScroller
          ariaLabel="New in the collection"
          testId="ex-new-track"
          onNearEnd={() => void loadMore(effectiveTab)}
        >
          {visibleItems.map((raw, idx) => {
            const item: Record<string, any> = { ...raw, in_library: raw.in_library ?? true };
            const cardMeta = newCollectionCardMeta(item);
            const episodeTo = cardMeta.isSingleEpisode
              ? libraryEpisodeTo(cardMeta.episodeRatingKey, location)
              : null;
            const path = titleDetailPath(item as any);
            const inner = (
              <>
                <div className="ex-poster-140">
                  <PosterArt
                    posterUrl={item.poster_url}
                    title={item.title}
                    year={item.year}
                    itemId={item.id || item.rating_key || item.tmdb_id}
                  />
                </div>
                <p className="ex-card-title">{item.title || "Untitled"}</p>
                {cardMeta.subtitle ? (
                  <p className="ex-card-year" title={cardMeta.subtitle} data-testid="ex-new-card-sub">
                    {cardMeta.subtitle}
                  </p>
                ) : null}
              </>
            );
            return (
              <article
                key={`${item.rating_key || item.tmdb_id || item.title}-${idx}`}
                role="listitem"
                className="ex-poster-card ex-poster-card-140"
              >
                {episodeTo ? (
                  <Link to={episodeTo} className="ex-poster-link" data-testid="ex-new-episode-link">
                    {inner}
                  </Link>
                ) : path ? (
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
      ) : null}
    </section>
  );
}
