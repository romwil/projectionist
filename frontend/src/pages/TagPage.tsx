import { useEffect, useMemo, useState } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";
import { addWatchlistPin, deleteLibraryItems, getLibraryAggregate, queryLibrary } from "../api/client";
import BackLink from "../components/BackLink";
import BrowseResultsRegion from "../components/BrowseResultsRegion";
import BulkLibraryDeleteDialog from "../components/BulkLibraryDeleteDialog";
import ManageToggle from "../components/ManageToggle";
import MediaBrowseControls from "../components/MediaBrowseControls";
import MediaBrowsePagination from "../components/MediaBrowsePagination";
import MediaBrowseResults from "../components/MediaBrowseResults";
import RecommendModal from "../components/RecommendModal";
import RemovalSummaryDialog from "../components/RemovalSummaryDialog";
import { useBulkActionProgress } from "../components/BulkActionProgress";
import { useAuthGate } from "../components/UserMenu";
import { useRemovalProgressSession } from "../hooks/useRemovalProgressSession.js";
import AppShell from "../layouts/AppShell";
import { ROUTES } from "../lib/browseLinks.js";
import {
  BULK_DELETE_EMPTY_SELECTION_MESSAGE,
  bulkManageControls,
  formatBulkLibraryDeleteResultMessage,
  libraryBrowseItemKey,
  partitionBulkDeleteSelection,
} from "../lib/bulkLibraryDelete.js";
import {
  evictDeletedItemsFromList,
  notifyLibraryItemsDeleted,
  subscribeLibraryItemsDeleted,
} from "../lib/exploreHubCache.js";
import { allowWatchlistPin } from "../lib/watchlistPin.js";
import { browseLanguageOptions } from "../lib/languageNames.js";
import { TAG_SORT_OPTIONS, normalizeTagSort, parseAndTags } from "../lib/tagSearch.js";
import {
  MEDIA_BROWSE_PAGE_SIZES,
  buildMediaBrowseParams,
  isAllPageSize,
  parseMediaBrowse,
  queryFiltersFromBrowse,
  resolvePageSizeLimit,
} from "../lib/mediaBrowse.js";

export default function TagPage() {
  const { tagName } = useParams();
  const [searchParams, setSearchParams] = useSearchParams();
  const decoded = decodeURIComponent(String(tagName || ""));
  const andTags = useMemo(() => parseAndTags(searchParams), [searchParams]);
  const keywords = useMemo(
    () => [decoded, ...andTags].map((t) => t.trim()).filter(Boolean),
    [decoded, andTags],
  );
  const sort = normalizeTagSort(searchParams.get("sort"));
  const browse = useMemo(() => parseMediaBrowse(searchParams, { sort }), [searchParams, sort]);
  const [columns, setColumns] = useState<any | null>(null);
  const [filterOptions, setFilterOptions] = useState<any>({ years: [] as any[], genres: [] as any[], languages: [] as any[] });
  const { multiUserEnabled, isOwner, isYouth } = useAuthGate();
  const [manageOn, setManageOn] = useState(false);
  const bulkControls = bulkManageControls({ isOwner, isYouth, manageOn });
  const { start, update, finish } = useBulkActionProgress();
  const removal = useRemovalProgressSession();
  const [selected, setSelected] = useState<Set<string>>(() => new Set());
  const [actionStatus, setActionStatus] = useState("");
  const [pinning, setPinning] = useState(false);
  const [deleteOpen, setDeleteOpen] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [deleteError, setDeleteError] = useState("");
  const [recommendItem, setRecommendItem] = useState<any | null>(null);
  const [state, setState] = useState<any>({
    loading: true,
    items: [] as any[],
    total: 0,
    hasMore: false,
    error: "",
  });

  useEffect(() => {
    let cancelled = false;
    const mediaType =
      browse.media_type === "movie" || browse.media_type === "show" ? browse.media_type : "";
    const aggregateOptions = mediaType ? { mediaType } : {};
    Promise.all([
      getLibraryAggregate("year", aggregateOptions).catch(() => ({ buckets: [] })),
      getLibraryAggregate("genre", aggregateOptions).catch(() => ({ buckets: [] })),
      getLibraryAggregate("language", aggregateOptions).catch(() => ({ buckets: [] })),
    ]).then(([yearAgg, genreAgg, languageAgg]) => {
      if (cancelled) return;
      setFilterOptions({
        years: [
          ...new Set((yearAgg?.buckets || []).map((bucket: any) => bucket.year).filter(Boolean)),
        ].sort((a, b) => (b as any) - (a as any)),
        genres: [
          ...new Set((genreAgg?.buckets || []).map((bucket: any) => bucket.genre).filter(Boolean)),
        ].sort(),
        languages: browseLanguageOptions(
          (languageAgg?.buckets || []).map((bucket: any) => bucket.value),
        ),
      });
    });
    return () => {
      cancelled = true;
    };
  }, [browse.media_type]);

  useEffect(() => {
    let cancelled = false;
    setState((prev: any) => ({ ...prev, loading: true, error: "" }));
    queryLibrary({
      ...queryFiltersFromBrowse(browse),
      keywords,
      limit: resolvePageSizeLimit(browse.limit),
      sort: browse.sort,
    })
      .then((data) => {
        if (cancelled) return;
        const items = Array.isArray(data?.items) ? data.items : [];
        setState({
          loading: false,
          items,
          total: Number(data?.total_matched ?? items.length) || 0,
          hasMore: Boolean(data?.has_more),
          error: "",
        });
      })
      .catch((err) => {
        if (cancelled) return;
        setState({
          loading: false,
          items: [],
          total: 0,
          hasMore: false,
          error: (err as { message?: string }).message || "Could not load titles for this tag.",
        });
      });
    return () => {
      cancelled = true;
    };
  }, [keywords, browse]);

  const pinnableKeys = useMemo(
    () => new Set(state.items.filter(allowWatchlistPin).map(libraryBrowseItemKey)),
    [state.items],
  );
  const deletePartition = useMemo(
    () => partitionBulkDeleteSelection(state.items, selected, libraryBrowseItemKey),
    [state.items, selected],
  );
  const selectionKey = JSON.stringify({ keywords, browse });
  useEffect(() => {
    setSelected(new Set());
    setActionStatus("");
    setDeleteOpen(false);
    setDeleteError("");
  }, [selectionKey]);

  useEffect(() => {
    return subscribeLibraryItemsDeleted((deleted) => {
      setState((prev: any) => {
        const nextItems = evictDeletedItemsFromList(prev.items, deleted);
        if (nextItems === prev.items) return prev;
        const removed = prev.items.length - nextItems.length;
        return {
          ...prev,
          items: nextItems,
          total: Math.max(nextItems.length, (Number(prev.total) || 0) - removed),
        };
      });
    });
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
    const targets = state.items.filter(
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
        setState((prev: any) => {
          const nextItems = prev.items.filter((item: any) => {
            const key = String(item?.rating_key || item?.plex_rating_key || "").trim();
            return !key || !drop.has(key);
          });
          const removed = prev.items.length - nextItems.length;
          return {
            ...prev,
            items: nextItems,
            total: Math.max(nextItems.length, (Number(prev.total) || 0) - removed),
          };
        });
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

  function handleSortChange(nextSort: any) {
    const params = new URLSearchParams(searchParams);
    const normalized = normalizeTagSort(nextSort);
    if (normalized === "title") params.delete("sort");
    else params.set("sort", normalized);
    setSearchParams(params, { replace: true });
  }

  function handleBrowseChange(patch: any) {
    const params = buildMediaBrowseParams({ ...browse, keywords }, patch);
    params.set("keywords", keywords.join(","));
    setSearchParams(params, { replace: true });
  }

  const isAll = isAllPageSize(browse.limit);
  const pageSize = isAll ? state.items.length || 1 : Number(browse.limit) || 48;
  const page = isAll ? 1 : Math.floor((Number(browse.offset) || 0) / pageSize) + 1;
  const pageCount = isAll ? 1 : Math.max(1, Math.ceil((state.total || 0) / pageSize));
  const paginationSummary = isAll
    ? `${state.total} title${state.total === 1 ? "" : "s"}`
    : `Page ${page} of ${pageCount}${state.total ? ` · ${state.total} titles` : ""}`;

  return (
    <AppShell
      className="app-root tag-page"
      testId="tag-page"
      variant="browse"
      leading={<BackLink fallbackTo={ROUTES.tags} testId="tag-back" />}
      actions={
        <Link to={ROUTES.tags} className="app-topbar-link" data-testid="tag-back-explore">
          Tag search
        </Link>
      }
    >
      <section className="tag-hero" data-testid="tag-hero">
        <p className="person-eyebrow">Tag{keywords.length > 1 ? "s (AND)" : ""}</p>
        <h1 data-testid="tag-name">{keywords.join(" + ") || "Untitled tag"}</h1>
        <p className="explore-section-subtitle">
          Library titles tagged with{" "}
          {keywords.length > 1 ? "all of these keywords" : "this keyword"}
        </p>
        <div className="explore-section-toolbar" data-testid="tag-browse-toolbar">
          <MediaBrowseControls
            state={{ ...browse, keywords }}
            onChange={handleBrowseChange}
            columns={columns}
            onColumnsChange={setColumns}
            columnScope="tag"
            filterOptions={filterOptions}
            pageSizes={MEDIA_BROWSE_PAGE_SIZES}
          />
          <p className="explore-section-pagination-summary" data-testid="tag-browse-summary">
            {paginationSummary}
          </p>
          {state.items.length ? (
            <div className="explore-section-toolbar-row">
              <div className="explore-section-toolbar-primary">
                {selected.size ? (
                  <p
                    className="explore-section-selection-summary"
                    data-testid="tag-selection-summary"
                  >
                    {selected.size} selected
                    {isOwner && deletePartition.unavailable.length
                      ? ` · ${deletePartition.unavailable.length} not deletable`
                      : ""}
                  </p>
                ) : null}
              </div>
              <div className="explore-section-bulk" data-testid="tag-bulk">
                <button
                  type="button"
                  className="ghost"
                  data-testid="tag-select-all"
                  disabled={!pinnableKeys.size || deleteOpen || deleting}
                  onClick={selectAllOnPage}
                >
                  Select page
                </button>
                <button
                  type="button"
                  className="ghost"
                  data-testid="tag-clear-selection"
                  disabled={!selected.size || deleteOpen || deleting}
                  onClick={clearSelection}
                >
                  Clear
                </button>
                <button
                  type="button"
                  className="ghost"
                  data-testid="tag-bulk-pin"
                  disabled={!selected.size || pinning}
                  onClick={handleBulkPin}
                >
                  {pinning ? "Pinning…" : `Pin ${selected.size || ""} to watchlist`.trim()}
                </button>
                {bulkControls.showManage ? (
                  <ManageToggle
                    on={manageOn}
                    onToggle={() => setManageOn((value) => !value)}
                    testId="tag-manage"
                    disabled={deleteOpen || deleting}
                  />
                ) : null}
                {bulkControls.showDelete ? (
                  <button
                    type="button"
                    className="btn-danger"
                    data-testid="tag-bulk-delete"
                    disabled={!selected.size || !deletePartition.ratingKeys.length || deleting}
                    onClick={openBulkDelete}
                  >
                    Delete
                  </button>
                ) : null}
              </div>
            </div>
          ) : null}
          {actionStatus ? (
            <p
              className="status status-secondary explore-section-action-status"
              data-testid="tag-action-status"
            >
              {actionStatus}
            </p>
          ) : null}
        </div>
      </section>

      <BrowseResultsRegion
        className="tag-results"
        testId="tag-results"
        loading={state.loading}
        error={state.error}
        hasItems={state.items.length > 0}
        empty={
          <p className="explore-empty status status-secondary" data-testid="tag-empty">
            No library titles match {keywords.length > 1 ? "these tags" : "this tag"} yet.
          </p>
        }
      >
        <MediaBrowseResults
          state={browse}
          items={state.items}
          columns={columns || undefined}
          selectable
          selected={selected}
          onToggleSelect={toggleSelect}
          getItemKey={libraryBrowseItemKey}
          cardProps={{
            testId: "tag-title-card",
            showRecommend: multiUserEnabled,
            onRecommend: multiUserEnabled ? setRecommendItem : undefined,
          }}
        />
        {!state.loading && !state.error && state.total ? (
          <MediaBrowsePagination
            summary={paginationSummary}
            pageSize={isAll ? "all" : pageSize}
            pageSizes={MEDIA_BROWSE_PAGE_SIZES}
            onPageSizeChange={(limit) => handleBrowseChange({ limit, offset: 0 })}
            hasPrevious={!isAll && Number(browse.offset) > 0}
            hasNext={!isAll && state.hasMore}
            onPrevious={() =>
              handleBrowseChange({ offset: Math.max(0, (Number(browse.offset) || 0) - pageSize) })
            }
            onNext={() => handleBrowseChange({ offset: (Number(browse.offset) || 0) + pageSize })}
            testIdPrefix="tag-browse"
          />
        ) : null}
      </BrowseResultsRegion>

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
