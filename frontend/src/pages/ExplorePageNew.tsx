import { useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import {
  EXPLORE_RAIL_LIMIT,
  getExploreFeedNewEpisodes,
  getExploreHub,
  getFeatures,
  getLiveChannelsOnNow,
  getPickForMeFeed,
} from "../api/client";
import ExploreContinueRail from "../components/explore/ExploreContinueRail";
import ExploreForYouRail from "../components/explore/ExploreForYouRail";
import ExploreHeroNew from "../components/explore/ExploreHeroNew";
import ExploreLiveSection, { type LiveChannelCard } from "../components/explore/ExploreLiveSection";
import ExploreNewCollectionRail from "../components/explore/ExploreNewCollectionRail";
import ExploreRailScroller from "../components/explore/ExploreRailScroller";
import ExploreRediscoverGrid from "../components/explore/ExploreRediscoverGrid";
import ExploreSeasonalBand from "../components/explore/ExploreSeasonalBand";
import PosterArt from "../components/PosterArt";
import TitleDetailLink from "../components/TitleDetailLink";
import { useAuthGate } from "../components/UserMenu";
import AppShell from "../layouts/AppShell";
import {
  buildRediscoverCards,
  formatTonightEyebrow,
  loadSavedCollectionTab,
  mergeContinueItems,
  saveCollectionTab,
  selectTonightHeroCandidates,
  type NewCollectionTab,
} from "../lib/exploreNew";
import { hubRailState, readExploreHubCache, writeExploreHubCache } from "../lib/exploreHubCache.js";
import { normalizeOnNow } from "../lib/onNow.js";
import { titleDetailPath } from "../lib/titleLinks.js";

export default function ExplorePageNew() {
  const navigate = useNavigate();
  const { authReady, isOwner, llmConfigured, user } = useAuthGate() as any;
  const userId = user?.id ? String(user.id) : null;

  const cached = typeof sessionStorage !== "undefined" ? readExploreHubCache() : null;
  const [hubPayload, setHubPayload] = useState<any>(() => cached?.payload || null);
  const [hubLoading, setHubLoading] = useState<boolean>(() => !cached?.payload);
  const [pickForMe, setPickForMe] = useState<Array<Record<string, any>>>([]);
  const [newEpisodes, setNewEpisodes] = useState<Array<Record<string, any>>>([]);
  const [liveChannels, setLiveChannels] = useState<LiveChannelCard[]>([]);
  const [tabOverride, setTabOverride] = useState<{ userKey: string; tab: NewCollectionTab } | null>(null);
  const userKey = userId || "anon";
  const newTab: NewCollectionTab =
    tabOverride && tabOverride.userKey === userKey
      ? tabOverride.tab
      : loadSavedCollectionTab(userId);

  // `/` shortcut focuses Search (opens Search tab per spec)
  useEffect(() => {
    function onKeyDown(event: KeyboardEvent) {
      if (event.key !== "/" || event.metaKey || event.ctrlKey || event.altKey) return;
      const target = event.target as HTMLElement | null;
      if (
        target &&
        (target.tagName === "INPUT" ||
          target.tagName === "TEXTAREA" ||
          target.tagName === "SELECT" ||
          target.isContentEditable)
      ) {
        return;
      }
      event.preventDefault();
      navigate("/search");
    }
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [navigate]);

  // Load Explore hub + Pick for me fallback
  useEffect(() => {
    let cancelled = false;
    getExploreHub({ limit: EXPLORE_RAIL_LIMIT })
      .then((payload) => {
        if (cancelled) return;
        setHubPayload(payload);
        setHubLoading(false);
        writeExploreHubCache(payload);
      })
      .catch(() => {
        if (!cancelled) setHubLoading(false);
      });

    getPickForMeFeed({ limit: 8 })
      .then((payload: any) => {
        if (cancelled) return;
        const items = Array.isArray(payload?.items) ? payload.items : [];
        setPickForMe(items);
      })
      .catch(() => {
        if (!cancelled) setPickForMe([]);
      });

    getExploreFeedNewEpisodes({ limit: EXPLORE_RAIL_LIMIT })
      .then((payload: any) => {
        if (cancelled) return;
        const items = Array.isArray(payload?.items) ? payload.items : [];
        setNewEpisodes(items);
      })
      .catch(() => {
        if (!cancelled) setNewEpisodes([]);
      });

    return () => {
      cancelled = true;
    };
  }, []);

  // Load Live channels only when Live is ready
  useEffect(() => {
    let cancelled = false;
    getFeatures()
      .then(async (feat: any) => {
        if (cancelled) return;
        const ready = Boolean(
          feat?.features?.live_channels_enabled && feat?.features?.live_channels_ready !== false,
        );
        if (!ready) {
          setLiveChannels([]);
          return;
        }
        const snap = await getLiveChannelsOnNow();
        if (cancelled) return;
        const norm = normalizeOnNow(snap);
        if (!norm || !norm.ready || !Array.isArray(norm.channels)) {
          setLiveChannels([]);
          return;
        }
        setLiveChannels(
          norm.channels.map((ch: any) => ({
            id: String(ch.id || ""),
            name: String(ch.name || "Channel"),
            nowTitle: String(ch.nowTitle || ""),
            percent: ch.percent ?? null,
            progressHint: String(ch.progressHint || ""),
            thumbUrl: String(ch.thumbUrl || ch.posterUrl || "").trim(),
          })),
        );
      })
      .catch(() => {
        if (!cancelled) setLiveChannels([]);
      });
    return () => {
      cancelled = true;
    };
  }, []);

  const railOpts = { loading: hubLoading, error: "" };
  const continueWatching = hubRailState(hubPayload, "continue_watching", railOpts);
  const recentlyAdded = hubRailState(hubPayload, "recently_added", railOpts);
  const recentReleases = hubRailState(hubPayload, "recent_releases", railOpts);
  const forYou = hubRailState(hubPayload, "for_you", railOpts);
  const seasonalSpotlight = hubRailState(hubPayload, "seasonal_spotlight", railOpts);
  const revisitThese = hubRailState(hubPayload, "revisit_these", railOpts);
  const onThisDay = hubRailState(hubPayload, "on_this_day", railOpts);
  const afterglow = hubRailState(hubPayload, "afterglow", railOpts);
  const unfinished = hubRailState(hubPayload, "unfinished", railOpts);

  const curator = hubPayload?.curator || null;

  const heroSelection = selectTonightHeroCandidates({
    forYou: forYou.items || [],
    pickForMe,
    recentlyAdded: recentlyAdded.items || [],
    llmConfigured: Boolean(llmConfigured),
  });

  const continueCards = mergeContinueItems(continueWatching.items || [], newEpisodes);

  const rediscoverCards = buildRediscoverCards({
    revisit: revisitThese.items || [],
    onThisDay: onThisDay.items || [],
    afterglow: afterglow.items || [],
  });

  function handleSelectCollectionTab(tab: NewCollectionTab) {
    setTabOverride({ userKey, tab });
    saveCollectionTab(userId, tab);
  }

  const eyebrow = formatTonightEyebrow();
  const showOwnerLlmNotice = Boolean(authReady && isOwner && !llmConfigured);
  const unfinishedItems: Array<Record<string, any>> = unfinished.items || [];

  return (
    <AppShell
      className="ex-page"
      testId="explore-page"
      variant="topbar"
      showTitles={false}
      mainLandmark
    >
      <div className="ex-root" data-testid="ex-new-root">
        {/* Page header */}
        <header className="ex-header" data-testid="ex-header">
          <div className="ex-header-left">
            <p className="ex-eyebrow" data-testid="ex-eyebrow">
              {eyebrow}
            </p>
            <h1 className="ex-page-title">Explore</h1>
          </div>
          <nav className="ex-browse-links" aria-label="Browse shortcuts">
            <span className="ex-browse-prefix">Browse:</span>
            <Link to="/explore/tag/mood/rainy-day-comfort" className="ex-browse-link">
              Moods
            </Link>
            <span className="ex-browse-sep" aria-hidden="true">
              ·
            </span>
            <Link to="/explore/tags" className="ex-browse-link">
              Tags
            </Link>
            <span className="ex-browse-sep" aria-hidden="true">
              ·
            </span>
            <Link to="/explore/related" className="ex-browse-link">
              Related titles
            </Link>
          </nav>
        </header>

        {/* Owner-only one-line notice when no LLM is connected (members never see it) */}
        {showOwnerLlmNotice ? (
          <p className="ex-owner-llm-notice" data-testid="ex-owner-llm-notice">
            <Link to="/admin/connections" className="ex-owner-llm-link">
              Connect a language model in Admin for curated picks →
            </Link>
          </p>
        ) : null}

        {/* 1. Tonight hero */}
        <ExploreHeroNew
          loading={hubLoading}
          mode={heroSelection.mode}
          candidates={heroSelection.candidates}
          curator={curator}
        />

        {/* 2. Continue watching (16:9 cards + newly added episodes with badge) */}
        <ExploreContinueRail items={continueCards} />

        {/* 3. New in the collection (right after Continue watching per Will 2026-12-02) */}
        <ExploreNewCollectionRail
          recentlyAdded={recentlyAdded.items || []}
          recentReleases={recentReleases.items || []}
          activeTab={newTab}
          onSelectTab={handleSelectCollectionTab}
        />

        {/* 4. For you · picked by <Curator> */}
        <ExploreForYouRail
          items={forYou.items || []}
          curator={curator}
          llmConfigured={Boolean(llmConfigured)}
        />

        {/* 5. On Live now (only when Live is ready & channels exist) */}
        <ExploreLiveSection channels={liveChannels} />

        {/* 6. Seasonal shelf band (only while a holiday theme is active) */}
        <ExploreSeasonalBand
          items={seasonalSpotlight.items || []}
          meta={seasonalSpotlight.meta}
        />

        {/* 7. Rediscover (Revisit / On This Day / Afterglow) */}
        <ExploreRediscoverGrid cards={rediscoverCards} />

        {/* 8. Unfinished · started, then set aside */}
        {unfinishedItems.length > 0 ? (
          <section
            className="ex-section"
            aria-labelledby="ex-unfinished-heading"
            data-testid="ex-section-unfinished"
          >
            <div className="ex-rail-head">
              <div className="ex-rail-head-left">
                <h2 id="ex-unfinished-heading" className="ex-rail-title">
                  Unfinished
                </h2>
                <span className="ex-rail-sub">· started, then set aside</span>
              </div>
              <Link to="/explore/section/unfinished" className="ex-see-all">
                See all
              </Link>
            </div>

            <ExploreRailScroller ariaLabel="Unfinished" testId="ex-unfinished-track">
              {unfinishedItems.map((raw, idx) => {
                const item: Record<string, any> = { ...raw, in_library: raw.in_library ?? true };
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
                    {item.year ? <p className="ex-card-year">{item.year}</p> : null}
                  </>
                );
                return (
                  <article
                    key={`${item.rating_key || item.tmdb_id || item.title}-${idx}`}
                    role="listitem"
                    className="ex-poster-card ex-poster-card-140"
                  >
                    {path ? (
                      <TitleDetailLink item={item as any} className="ex-poster-link">
                        {inner}
                      </TitleDetailLink>
                    ) : (
                      <div className="ex-poster-link">{inner}</div>
                    )}
                  </article>
                );
              })}
            </ExploreRailScroller>
          </section>
        ) : null}
      </div>
    </AppShell>
  );
}
