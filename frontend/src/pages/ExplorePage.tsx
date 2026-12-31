import { useEffect, useMemo, useRef, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import {
  EXPLORE_RAIL_LIMIT,
  getExploreFeedNewEpisodes,
  getExploreHub,
  getFeatures,
  getLiveChannelsOnNow,
  getPickForMeFeed,
  addWatchlistPin,
  deleteLibraryItems,
  queryLibrary,
} from "../api/client";
import BulkLibraryDeleteDialog from "../components/BulkLibraryDeleteDialog";
import ManageToggle from "../components/ManageToggle";
import RemovalSummaryDialog from "../components/RemovalSummaryDialog";
import { useBulkActionProgress } from "../components/BulkActionProgress";
import { useRemovalProgressSession } from "../hooks/useRemovalProgressSession.js";
import {
  BULK_DELETE_EMPTY_SELECTION_MESSAGE,
  bulkManageControls,
  formatBulkLibraryDeleteResultMessage,
  libraryBrowseItemKey,
  partitionBulkDeleteSelection,
} from "../lib/bulkLibraryDelete.js";
import { allowWatchlistPin } from "../lib/watchlistPin.js";
import ExploreContinueRail from "../components/explore/ExploreContinueRail";
import ExploreCourseCard from "../components/explore/ExploreCourseCard";
import ExploreForYouRail from "../components/explore/ExploreForYouRail";
import ExploreHeroNew from "../components/explore/ExploreHeroNew";
import ExplorePickForMe from "../components/explore/ExplorePickForMe";
import ExplorePageMotion from "../components/explore/ExplorePageMotion";
import ExploreLiveSection, { type LiveChannelCard } from "../components/explore/ExploreLiveSection";
import ExploreNewCollectionRail from "../components/explore/ExploreNewCollectionRail";
import ExploreRailScroller from "../components/explore/ExploreRailScroller";
import ExploreRediscoverGrid from "../components/explore/ExploreRediscoverGrid";
import ExploreSeasonalBand from "../components/explore/ExploreSeasonalBand";
import MediaBrowseControls from "../components/MediaBrowseControls";
import MediaBrowseResults from "../components/MediaBrowseResults";
import PosterArt from "../components/PosterArt";
import PosterActionMenu from "../components/PosterActionMenu";
import RecommendModal from "../components/RecommendModal";
import TitleDetailLink from "../components/TitleDetailLink";
import { useAuthGate } from "../components/UserMenu";
import { EmptyState, PartError, Skeleton } from "../components/states";
import AppShell from "../layouts/AppShell";
import { decadeYearRange } from "../lib/browseLinks.js";
import {
  buildRediscoverCards,
  formatTonightEyebrow,
  loadSavedCollectionTab,
  mergeContinueItems,
  saveCollectionTab,
  resolveTonightHeroSelection,
  type NewCollectionTab,
} from "../lib/exploreNew";
import {
  EXPLORE_HUB_WARMING_MAX_ATTEMPTS,
  EXPLORE_HUB_WARMING_POLL_MS,
  evictDeletedItemsFromExploreHub,
  evictDeletedItemsFromList,
  type DeletedLibraryItemsDetail,
  exploreHubStillWarming,
  hubRailState,
  keepPendingExploreHubRails,
  notifyLibraryItemsDeleted,
  readExploreHubCache,
  subscribeLibraryItemsDeleted,
  writeExploreHubCache,
} from "../lib/exploreHubCache.js";
import {
  buildMediaBrowseParams,
  matchesMediaBrowseWatchState,
  mediaBrowseRowsToCsv,
  parseMediaBrowse,
  queryFiltersFromBrowse,
} from "../lib/mediaBrowse.js";
import { normalizeOnNow } from "../lib/onNow.js";
import { subscribeTasteDismissed } from "../lib/memberTouches";
import { titleDetailPath } from "../lib/titleLinks.js";
import LanguageLandingPage from "./LanguageLandingPage";

const EXPLORE_FACET_PARAMS = ["genre", "director", "directors", "cast", "decade", "country"];

function matchesFacetBrowse(item: any, browse: any) {
  if (browse.year && String(item?.year || "") !== String(browse.year)) return false;
  return matchesMediaBrowseWatchState(item, browse.watch_state);
}

function ExploreFacetView() {
  const [searchParams, setSearchParams] = useSearchParams();
  const { multiUserEnabled, isOwner, isYouth } = useAuthGate() as any;
  const [manageOn, setManageOn] = useState(false);
  const bulkControls = bulkManageControls({ isOwner, isYouth, manageOn });
  const { start, update, finish } = useBulkActionProgress();
  const removal = useRemovalProgressSession();
  const [facetColumns, setFacetColumns] = useState<any | null>(null);
  const [recommendItem, setRecommendItem] = useState<any | null>(null);
  const [selected, setSelected] = useState<Set<string>>(() => new Set());
  const [actionStatus, setActionStatus] = useState("");
  const [pinning, setPinning] = useState(false);
  const [deleteOpen, setDeleteOpen] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [deleteError, setDeleteError] = useState("");
  const [facetAttempt, setFacetAttempt] = useState(0);
  const facetBrowse = useMemo(() => parseMediaBrowse(searchParams), [searchParams]);
  const [facetWall, setFacetWall] = useState<any>({
    loading: false,
    items: [],
    note: null,
    error: "",
    label: "",
  });

  useEffect(() => {
    const genre = String(searchParams.get("genre") || "").trim();
    const cast = String(searchParams.get("cast") || "").trim();
    const directors = String(
      searchParams.get("directors") || searchParams.get("director") || "",
    ).trim();
    const decade = String(searchParams.get("decade") || "").trim();
    const country = String(searchParams.get("country") || "").trim();
    if (!genre && !cast && !directors && !decade && !country) {
      setFacetWall({ loading: false, items: [], note: null, error: "", label: "" });
      return undefined;
    }
    const filters = queryFiltersFromBrowse(facetBrowse);
    let label = "";
    if (genre) {
      (filters as any).genres = [...new Set([genre, ...(facetBrowse.genres || [])])];
      label = `Genre: ${genre}`;
    } else if (cast) {
      (filters as any).cast = [cast];
      label = `Cast: ${cast}`;
    } else if (directors) {
      (filters as any).directors = [directors];
      label = `Director: ${directors}`;
    } else if (decade) {
      const range = decadeYearRange(decade);
      if (range) {
        (filters as any).year_from = range.year_from;
        (filters as any).year_to = range.year_to;
      }
      label = `Decade: ${decade}`;
    } else if (country) {
      (filters as any).countries = [country];
      label = `Country: ${country}`;
    }
    let cancelled = false;
    setFacetWall({ loading: true, items: [], note: null, error: "", label });
    queryLibrary(filters)
      .then((data) => {
        if (cancelled) return;
        const items = Array.isArray(data?.items) ? data.items : [];
        setFacetWall({
          loading: false,
          items,
          note: items.length ? null : `No library titles match ${label.toLowerCase()}.`,
          error: "",
          label,
        });
      })
      .catch((err) => {
        if (cancelled) return;
        setFacetWall({
          loading: false,
          items: [],
          note: null,
          error: (err as { message?: string }).message || "Could not load filtered titles.",
          label,
        });
      });
    return () => {
      cancelled = true;
    };
  }, [facetBrowse, searchParams, facetAttempt]);

  const recommendProps = multiUserEnabled
    ? { showRecommend: true, onRecommend: setRecommendItem }
    : { showRecommend: false };

  const facetFilterOptions = useMemo(
    () => ({
      years: [...new Set(facetWall.items.map((item: any) => item.year).filter(Boolean))].sort(
        (a, b) => (b as any) - (a as any),
      ),
      genres: [
        ...new Set(facetWall.items.flatMap((item: any) => item.genres || []).filter(Boolean)),
      ].sort(),
    }),
    [facetWall.items],
  );
  const facetItems = useMemo(
    () => facetWall.items.filter((item: any) => matchesFacetBrowse(item, facetBrowse)),
    [facetWall.items, facetBrowse],
  );
  const pinnableKeys = useMemo(
    () => new Set(facetItems.filter(allowWatchlistPin).map(libraryBrowseItemKey)),
    [facetItems],
  );
  const deletePartition = useMemo(
    () => partitionBulkDeleteSelection(facetItems, selected, libraryBrowseItemKey),
    [facetItems, selected],
  );

  // A selection belongs to the titles on screen, in either view.
  const selectionKey = JSON.stringify({
    genre: searchParams.get("genre"),
    cast: searchParams.get("cast"),
    directors: searchParams.get("directors") || searchParams.get("director"),
    decade: searchParams.get("decade"),
    country: searchParams.get("country"),
    year: facetBrowse.year,
    watch_state: facetBrowse.watch_state,
  });
  useEffect(() => {
    setSelected(new Set());
    setActionStatus("");
    setDeleteOpen(false);
    setDeleteError("");
  }, [selectionKey]);

  useEffect(() => {
    const evict = (deleted: DeletedLibraryItemsDetail) => {
      setFacetWall((prev: any) => {
        const nextItems = evictDeletedItemsFromList(prev.items, deleted);
        if (nextItems === prev.items) return prev;
        return { ...prev, items: nextItems };
      });
    };
    const stopDeleted = subscribeLibraryItemsDeleted(evict);
    const stopDismissed = subscribeTasteDismissed(evict);
    return () => {
      stopDeleted();
      stopDismissed();
    };
  }, []);

  function toggleSelect(item: any) {
    if (deleteOpen || deleting) return;
    const key = libraryBrowseItemKey(item);
    if (!pinnableKeys.has(key)) return;
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(key)) next.delete(key);
      else next.add(key);
      return next;
    });
  }

  function selectAllOnPage() {
    if (deleteOpen || deleting) return;
    setSelected(new Set<string>([...pinnableKeys].map(String)));
  }

  function clearSelection() {
    if (deleteOpen || deleting) return;
    setSelected(new Set());
  }

  async function handleBulkPin() {
    if (!selected.size || pinning) return;
    const targets = facetItems.filter(
      (item: any) => selected.has(libraryBrowseItemKey(item)) && allowWatchlistPin(item),
    );
    if (!targets.length) return;
    const progressId = start({
      label: "Pinning to watchlist",
      total: targets.length,
      asynchronous: true,
    });
    setPinning(true);
    setActionStatus("");
    let ok = 0;
    let failed = 0;
    for (const item of targets) {
      try {
        await addWatchlistPin({
          tmdb_id: item.tmdb_id || undefined,
          tvdb_id: item.tvdb_id || undefined,
          media_type: item.media_type,
          title: item.title || "Untitled",
        });
        ok += 1;
      } catch {
        failed += 1;
      } finally {
        update(progressId, ok + failed);
      }
    }
    setPinning(false);
    const summary = failed
      ? `Pinned ${ok}; ${failed} failed.`
      : `Pinned ${ok} title${ok === 1 ? "" : "s"} to watchlist.`;
    setActionStatus(summary);
    finish(progressId, { label: summary, state: failed ? "error" : "success" });
    setSelected(new Set());
  }

  function openBulkDelete() {
    if (!bulkControls.showDelete || !selected.size) return;
    setDeleteError("");
    setDeleteOpen(true);
  }

  async function handleBulkDeleteConfirm({ mode }: any = {}) {
    if (!isOwner || deleting) return;
    const { ratingKeys, titles } = deletePartition;
    if (!ratingKeys.length) {
      setDeleteError(BULK_DELETE_EMPTY_SELECTION_MESSAGE);
      return;
    }
    setDeleteOpen(false);
    setDeleting(true);
    setDeleteError("");
    const targets = ratingKeys.map((rating_key: string, index: number) => ({
      rating_key,
      title: titles[index],
    }));
    try {
      const result = await removal.run({
        mode,
        targets,
        stream: (opts: any) => deleteLibraryItems(ratingKeys, { mode, ...opts }),
      });
      const deletedCount = Number(result?.deleted) || 0;
      const errors = Array.isArray(result?.errors) ? result.errors : [];
      const okKeys = new Set(
        (Array.isArray(result?.results) ? result.results : [])
          .filter((entry: any) => entry?.index_deleted)
          .map((entry: any) => String(entry.rating_key || "").trim())
          .filter(Boolean),
      );
      const drop = okKeys.size ? okKeys : mode === "full" ? okKeys : new Set(ratingKeys);
      if (drop.size) {
        notifyLibraryItemsDeleted({ ratingKeys: Array.from(drop, String) });
        setFacetWall((prev: any) => ({
          ...prev,
          items: prev.items.filter((item: any) => {
            const key = String(item?.rating_key || item?.plex_rating_key || "").trim();
            return !key || !drop.has(key);
          }),
        }));
        setSelected(new Set());
      }
      setActionStatus(formatBulkLibraryDeleteResultMessage(result, { titles: titles as any }));
      if (errors.length && !deletedCount) return;
    } catch (err: any) {
      setActionStatus((err as { message?: string }).message || "Could not delete selected titles.");
    } finally {
      setDeleting(false);
    }
  }

  function handleFacetBrowseChange(patch: any) {
    const params = new URLSearchParams(searchParams);
    for (const key of [
      "view",
      "sort",
      "sort_dir",
      "limit",
      "offset",
      "media_type",
      "watch_state",
      "year",
      "genres",
      "keywords",
    ]) {
      params.delete(key);
    }
    for (const [key, value] of buildMediaBrowseParams(facetBrowse, patch)) {
      params.set(key, value);
    }
    setSearchParams(params, { replace: true });
  }

  function exportFacetPage(columns: any) {
    const blob = new Blob([mediaBrowseRowsToCsv(facetItems, columns)], {
      type: "text/csv;charset=utf-8",
    });
    const href = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = href;
    link.download = "explore-facet.csv";
    link.click();
    URL.revokeObjectURL(href);
  }

  const empty = facetWall.error || facetWall.note;

  return (
    <AppShell className="app-root explore-page" testId="explore-page" mainLandmark>
      <div className="explore-main">
        <section className="explore-section" data-testid="explore-section-facet-filter">
          <div className="explore-section-header">
            <h1 className="explore-section-title">{facetWall.label || "Explore"}</h1>
          </div>
          {facetWall.loading ? (
            <Skeleton kind="card" count={12} testId="explore-facet-loading" label="Loading titles" />
          ) : facetItems.length ? (
            <>
              <div className="explore-section-toolbar" data-testid="explore-facet-toolbar">
                <MediaBrowseControls
                  state={facetBrowse}
                  onChange={handleFacetBrowseChange}
                  columns={facetColumns}
                  onColumnsChange={setFacetColumns}
                  columnScope="explore-facet"
                  filterOptions={facetFilterOptions}
                  exportItems
                  onExport={exportFacetPage}
                />
                <div className="explore-section-toolbar-row">
                  <div className="explore-section-toolbar-primary">
                    {selected.size ? (
                      <p
                        className="explore-section-selection-summary"
                        data-testid="explore-facet-selection-summary"
                      >
                        {selected.size} selected
                        {isOwner && deletePartition.unavailable.length
                          ? ` · ${deletePartition.unavailable.length} not deletable`
                          : ""}
                      </p>
                    ) : null}
                  </div>
                  <div className="explore-section-bulk" data-testid="explore-facet-bulk">
                    <button
                      type="button"
                      className="ghost"
                      data-testid="explore-facet-select-all"
                      disabled={!pinnableKeys.size || deleteOpen || deleting}
                      onClick={selectAllOnPage}
                    >
                      Select page
                    </button>
                    <button
                      type="button"
                      className="ghost"
                      data-testid="explore-facet-clear-selection"
                      disabled={!selected.size || deleteOpen || deleting}
                      onClick={clearSelection}
                    >
                      Clear
                    </button>
                    <button
                      type="button"
                      className="ghost"
                      data-testid="explore-facet-bulk-pin"
                      disabled={!selected.size || pinning}
                      onClick={handleBulkPin}
                    >
                      {pinning ? "Pinning…" : `Pin ${selected.size || ""} to watchlist`.trim()}
                    </button>
                    {bulkControls.showManage ? (
                      <ManageToggle
                        on={manageOn}
                        onToggle={() => setManageOn((value) => !value)}
                        testId="explore-facet-manage"
                        disabled={deleteOpen || deleting}
                      />
                    ) : null}
                    {bulkControls.showDelete ? (
                      <button
                        type="button"
                        className="btn-danger"
                        data-testid="explore-facet-bulk-delete"
                        disabled={!selected.size || !deletePartition.ratingKeys.length || deleting}
                        onClick={openBulkDelete}
                      >
                        Delete
                      </button>
                    ) : null}
                  </div>
                </div>
              </div>
              {actionStatus ? (
                <p
                  className="status status-secondary explore-section-action-status"
                  data-testid="explore-facet-action-status"
                >
                  {actionStatus}
                </p>
              ) : null}
              <div data-testid="explore-facet-wall">
                <MediaBrowseResults
                  state={facetBrowse}
                  items={facetItems}
                  columns={facetColumns || undefined}
                  selectable
                  selected={selected}
                  onToggleSelect={toggleSelect}
                  getItemKey={libraryBrowseItemKey}
                  cardProps={{ testId: "explore-facet-title-card", ...recommendProps }}
                />
              </div>
            </>
          ) : facetWall.error ? (
            <PartError
              cause={facetWall.error}
              isOwner={Boolean(isOwner)}
              onRetry={() => setFacetAttempt((n) => n + 1)}
              testId="explore-facet-error"
            />
          ) : empty ? (
            <EmptyState title="No titles here" body={empty} isOwner={Boolean(isOwner)} testId="explore-facet-empty" />
          ) : null}
        </section>
      </div>
      <RecommendModal
        item={recommendItem}
        open={Boolean(recommendItem)}
        onClose={() => setRecommendItem(null)}
      />
      <RemovalSummaryDialog
        open={Boolean(removal.summary)}
        result={removal.summary}
        cancelRequested={removal.cancelRequested}
        onCancelRemaining={removal.cancelRemaining}
        onClose={removal.dismiss}
      />
      <BulkLibraryDeleteDialog
        open={deleteOpen}
        titles={deletePartition.titles}
        unavailableCount={deletePartition.unavailable.length}
        loading={deleting}
        error={deleteError}
        onCancel={() => {
          if (deleting) return;
          setDeleteOpen(false);
          setDeleteError("");
        }}
        onConfirm={handleBulkDeleteConfirm}
      />
    </AppShell>
  );
}

export default function ExplorePage() {
  const [searchParams] = useSearchParams();
  if (searchParams.has("language")) return <LanguageLandingPage />;
  const hasFacet = EXPLORE_FACET_PARAMS.some((k) => Boolean(searchParams.get(k)));
  if (hasFacet) return <ExploreFacetView />;
  return <ExploreHome />;
}

function ExploreHome() {
  const navigate = useNavigate();
  const { authReady, isOwner, llmConfigured, user } = useAuthGate() as any;
  const userId = user?.id ? String(user.id) : null;

  const cached = typeof sessionStorage !== "undefined" ? readExploreHubCache() : null;
  const [hubPayload, setHubPayload] = useState<any>(() => cached?.payload || null);
  const hubPayloadRef = useRef(hubPayload);
  const [hubLoading, setHubLoading] = useState<boolean>(() => !cached?.payload);
  const [hubError, setHubError] = useState("");
  const [hubAttempt, setHubAttempt] = useState(0);
  const [pickForMe, setPickForMe] = useState<Array<Record<string, any>>>([]);
  const [pickedHero, setPickedHero] = useState<{
    item: Record<string, any>;
    why: string;
  } | null>(null);
  const [newEpisodes, setNewEpisodes] = useState<Array<Record<string, any>>>([]);
  const [liveChannels, setLiveChannels] = useState<LiveChannelCard[]>([]);
  const [tabOverride, setTabOverride] = useState<{ userKey: string; tab: NewCollectionTab } | null>(
    null,
  );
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
    let pollTimer: ReturnType<typeof setTimeout> | null = null;

    const fetchHub = (attempt = 0) => {
      getExploreHub({ limit: EXPLORE_RAIL_LIMIT })
        .then((payload) => {
          if (cancelled) return;
          const next = keepPendingExploreHubRails(hubPayloadRef.current, payload);
          hubPayloadRef.current = next;
          setHubPayload(next);
          setHubError("");
          setHubLoading(false);
          writeExploreHubCache(next);
          if (exploreHubStillWarming(payload) && attempt < EXPLORE_HUB_WARMING_MAX_ATTEMPTS) {
            pollTimer = setTimeout(() => fetchHub(attempt + 1), EXPLORE_HUB_WARMING_POLL_MS);
          }
        })
        .catch((err) => {
          if (!cancelled) {
            setHubLoading(false);
            if (!hubPayloadRef.current) {
              setHubError((err as { message?: string })?.message || "Explore didn't load.");
            }
          }
        });
    };

    fetchHub(0);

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
      if (pollTimer != null) clearTimeout(pollTimer);
    };
  }, [hubAttempt]);

  // Immediately evict items deleted from the mini detail drawer or poster menus
  // so no rail or hero keeps a ghost card behind.
  useEffect(() => {
    const evict = (deleted: DeletedLibraryItemsDetail) => {
      setHubPayload((prev: any) => {
        const next = evictDeletedItemsFromExploreHub(prev, deleted);
        hubPayloadRef.current = next;
        return next;
      });
      setPickForMe((prev) => evictDeletedItemsFromList(prev, deleted));
      setNewEpisodes((prev) => evictDeletedItemsFromList(prev, deleted));
      setPickedHero((prev) => {
        if (!prev) return prev;
        return evictDeletedItemsFromList([prev.item], deleted).length ? prev : null;
      });
    };
    const stopDeleted = subscribeLibraryItemsDeleted(evict);
    const stopDismissed = subscribeTasteDismissed(evict);
    return () => {
      stopDeleted();
      stopDismissed();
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

  const heroSelection = resolveTonightHeroSelection({
    hub: hubPayload,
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
        <ExplorePageMotion />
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

        {hubError ? (
          <PartError
            cause={hubError}
            isOwner={Boolean(isOwner)}
            onRetry={() => {
              setHubError("");
              setHubLoading(true);
              setHubAttempt((n) => n + 1);
            }}
            testId="explore-hub-error"
          />
        ) : null}

        {/* 1. Tonight hero */}
        <ExploreHeroNew
          loading={hubLoading}
          mode={pickedHero ? "curated" : heroSelection.mode}
          candidates={
            pickedHero
              ? [
                  {
                    item: pickedHero.item,
                    reasonSentence: pickedHero.why,
                    seedTitle: "",
                  },
                ]
              : heroSelection.candidates
          }
          curator={curator}
          continuing={continueCards}
        />
        <ExplorePickForMe
          onPick={(item, why) => setPickedHero({ item: item as Record<string, any>, why })}
        />

        {/* 2. Continue watching (16:9 cards + newly added episodes with badge) */}
        <ExploreContinueRail items={continueCards} />

        {/* 2b. Continue your course (only when one is under way) */}
        <ExploreCourseCard />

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
        <ExploreSeasonalBand items={seasonalSpotlight.items || []} meta={seasonalSpotlight.meta} />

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
                    <PosterActionMenu item={item} />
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
