import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { addWatchlistPin, deleteLibraryItems, getLibraryAggregate, queryLibrary } from "../../api/client";
import { EmptyState, InlineBusy, PartError, Skeleton } from "../states";
import { useFocusTrap } from "../../hooks/useFocusTrap";
import { useRemovalProgressSession } from "../../hooks/useRemovalProgressSession.js";
import {
  LIBRARY_SORTS,
  LIBRARY_TYPES,
  LIBRARY_WATCH,
  activeLibraryFilterCount,
  buildLibraryBrowseParams,
  clearLibraryFilters,
  decadeLabel,
  decadeOptions,
  hasLibraryFilters,
  libraryCountLabel,
  libraryEmptyLabel,
  libraryQueryFilters,
  parseLibraryBrowse,
  type LibraryBrowseState,
} from "../../lib/libraryBrowseNew";
import { browseLanguageOptions } from "../../lib/languageNames.js";
import {
  MEDIA_BROWSE_COLUMNS,
  loadMediaBrowseColumns,
  saveMediaBrowseColumns,
} from "../../lib/mediaBrowse.js";
import {
  evictDeletedItemsFromList,
  notifyLibraryItemsDeleted,
  subscribeLibraryItemsDeleted,
} from "../../lib/exploreHubCache.js";
import { loadAuthSnapshot, peekAuthSnapshot } from "../../lib/authGate.js";
import {
  clearLibraryFirstPage,
  libraryViewerKey,
  readLibraryFirstPage,
  writeLibraryFirstPage,
} from "../../lib/libraryFirstPage.js";
import {
  BULK_DELETE_EMPTY_SELECTION_MESSAGE,
  bulkManageControls,
  formatBulkLibraryDeleteResultMessage,
  libraryBrowseItemKey,
  partitionBulkDeleteSelection,
} from "../../lib/bulkLibraryDelete.js";
import { allowWatchlistPin } from "../../lib/watchlistPin.js";
import { useBulkActionProgress } from "../BulkActionProgress";
import BulkLibraryDeleteDialog from "../BulkLibraryDeleteDialog";
import ManageToggle from "../ManageToggle";
import MediaListView from "../MediaListView";
import RemovalSummaryDialog from "../RemovalSummaryDialog";
import { useAuthGate } from "../UserMenu";
import { LibrarySegmented, LibrarySelect } from "./LibraryControls";
import LibraryPosterCard from "./LibraryPosterCard";

const PHONE_QUERY = "(max-width: 700px)";

function usePhone(): boolean {
  const [phone, setPhone] = useState(() =>
    typeof window !== "undefined" && window.matchMedia ? window.matchMedia(PHONE_QUERY).matches : false,
  );
  useEffect(() => {
    if (typeof window === "undefined" || !window.matchMedia) return undefined;
    const query = window.matchMedia(PHONE_QUERY);
    const onChange = () => setPhone(query.matches);
    onChange();
    query.addEventListener("change", onChange);
    return () => query.removeEventListener("change", onChange);
  }, []);
  return phone;
}

type Facets = { genres: string[]; decades: string[]; languages: { code: string; label: string }[] };

type Results = {
  loading: boolean;
  loadingMore: boolean;
  items: any[];
  total: number;
  hasMore: boolean;
  error: string;
};

const EMPTY_RESULTS: Results = { loading: true, loadingMore: false, items: [], total: 0, hasMore: false, error: "" };

/** Only the plain recently-added view is remembered between visits. */
function isFirstPageView(state: LibraryBrowseState): boolean {
  return !hasLibraryFilters(state) && state.sort === LIBRARY_SORTS[0].id;
}

type Props = { isOwner: boolean };

/**
 * React Router v7 wraps BrowserRouter updates in startTransition, and its
 * setSearchParams(fn) still passes the last committed render's searchParams.
 * Reading window.location.search sees uncommitted pushState calls immediately
 * so rapid filter clicks never clobber an earlier selection.
 */
function liveSearchParams(fallback: URLSearchParams): URLSearchParams {
  return typeof window !== "undefined" ? new URLSearchParams(window.location.search) : fallback;
}

/** Library → Browse (New look): one row of filters over a poster grid. */
export default function LibraryBrowseNew({ isOwner }: Props) {
  const [searchParams, setSearchParams] = useSearchParams();
  const phone = usePhone();
  const state = useMemo(() => parseLibraryBrowse(searchParams), [searchParams]);
  const stateKey = searchParams.toString();
  const [facets, setFacets] = useState<Facets>({ genres: [], decades: [], languages: [] });
  const [results, setResults] = useState<Results>(() => {
    const kept = isFirstPageView(state) ? readLibraryFirstPage(libraryViewerKey(peekAuthSnapshot() as any)) : null;
    return kept ? { ...EMPTY_RESULTS, ...kept } : EMPTY_RESULTS;
  });
  const [reloadTick, setReloadTick] = useState(0);
  const [sheetOpen, setSheetOpen] = useState(false);
  const [menuOpen, setMenuOpen] = useState(false);
  const [announce, setAnnounce] = useState("");
  const [visibleColumns, setVisibleColumns] = useState<string[]>(() => loadMediaBrowseColumns("default"));
  const { isYouth } = useAuthGate() as any;
  const [manageOn, setManageOn] = useState(false);
  const bulkControls = bulkManageControls({ isOwner, isYouth, manageOn });
  const { start, update: updateProgress, finish } = useBulkActionProgress();
  const removal = useRemovalProgressSession();
  const [selected, setSelected] = useState<Set<string>>(() => new Set());
  const [actionStatus, setActionStatus] = useState("");
  const [pinning, setPinning] = useState(false);
  const [deleteOpen, setDeleteOpen] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [deleteError, setDeleteError] = useState("");
  const sentinelRef = useRef<HTMLDivElement | null>(null);
  const menuRef = useRef<HTMLDivElement | null>(null);
  const moreButtonRef = useRef<HTMLButtonElement | null>(null);
  const gridTopRef = useRef<HTMLDivElement | null>(null);
  const hasMountedRef = useRef(false);
  const requestId = useRef(0);
  const deletions = useRef(0);

  const update = useCallback(
    (patch: Partial<LibraryBrowseState>) => {
      setSearchParams((prev) => {
        const current = liveSearchParams(prev);
        return buildLibraryBrowseParams(current, { ...parseLibraryBrowse(current), ...patch });
      });
    },
    [setSearchParams],
  );

  function toggleColumn(columnId: string) {
    setVisibleColumns((prev) => {
      const next = prev.includes(columnId)
        ? prev.filter((id) => id !== columnId)
        : [...prev, columnId];
      if (next.length === 0) return prev;
      saveMediaBrowseColumns("default", next);
      return next;
    });
  }

  // Facet options follow the Type scope, so "Movies" only offers movie genres.
  useEffect(() => {
    let cancelled = false;
    const mediaType = state.type === "movie" ? "movie" : state.type === "tv" ? "show" : undefined;
    const opts = { ...(mediaType ? { mediaType } : {}), topExamples: 0 };
    Promise.all([
      getLibraryAggregate("genre", opts).catch(() => ({ buckets: [] })),
      getLibraryAggregate("decade", opts).catch(() => ({ buckets: [] })),
      getLibraryAggregate("language", opts).catch(() => ({ buckets: [] })),
    ]).then(([genre, decade, language]: any[]) => {
      if (cancelled) return;
      setFacets({
        genres: [...new Set<string>((genre?.buckets || []).map((b: any) => String(b.genre || "")).filter(Boolean))].sort(),
        decades: decadeOptions(decade?.buckets),
        languages: browseLanguageOptions((language?.buckets || []).map((b: any) => b.value)),
      });
    });
    return () => {
      cancelled = true;
    };
  }, [state.type]);

  // First page: runs whenever the filters or sort change.
  useEffect(() => {
    if (hasMountedRef.current && gridTopRef.current) {
      const rect = gridTopRef.current.getBoundingClientRect();
      if (rect.top < 72) {
        gridTopRef.current.scrollIntoView({ block: "start" });
      }
    }
    hasMountedRef.current = true;
    const id = ++requestId.current;
    setResults((prev) => ({ ...prev, loading: true, loadingMore: false, error: "" }));
    const firstPage = isFirstPageView(state);
    const deletionsAtStart = deletions.current;
    if (firstPage) {
      // A fresh tab learns who is watching first, then shows their last list while this one loads.
      loadAuthSnapshot()
        .then((snap: any) => {
          const kept = readLibraryFirstPage(libraryViewerKey(snap));
          if (!kept || id !== requestId.current) return;
          setResults((prev) => (prev.loading && prev.items.length === 0 ? { ...prev, ...kept } : prev));
        })
        .catch(() => {});
    }
    queryLibrary(libraryQueryFilters(state))
      .then((data: any) => {
        if (id !== requestId.current) return;
        const items = Array.isArray(data?.items) ? data.items : [];
        const total = Number(data?.total_matched ?? items.length) || 0;
        setResults({ loading: false, loadingMore: false, items, total, hasMore: Boolean(data?.has_more), error: "" });
        setAnnounce(libraryCountLabel(total, state.type));
        if (firstPage) {
          loadAuthSnapshot()
            .then((snap: any) => {
              // A newer request, or a title deleted meanwhile, makes this list old.
              if (id !== requestId.current || deletions.current !== deletionsAtStart) return;
              writeLibraryFirstPage(libraryViewerKey(snap), { items, total, hasMore: Boolean(data?.has_more) });
            })
            .catch(() => {});
        }
      })
      .catch((err: any) => {
        if (id !== requestId.current) return;
        setResults({ ...EMPTY_RESULTS, loading: false, error: err?.message || "Could not load titles." });
      });
    // stateKey stands in for the parsed filters (tab changes never reach here).
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [stateKey, reloadTick]);

  useEffect(() => {
    return subscribeLibraryItemsDeleted((deleted) => {
      deletions.current += 1;
      clearLibraryFirstPage();
      setResults((prev) => {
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

  const loadMore = useCallback(() => {
    if (results.loading || results.loadingMore || !results.hasMore) return;
    const id = requestId.current;
    setResults((prev) => ({ ...prev, loadingMore: true }));
    queryLibrary(libraryQueryFilters(state, { offset: results.items.length }))
      .then((data: any) => {
        if (id !== requestId.current) return;
        const items = Array.isArray(data?.items) ? data.items : [];
        setResults((prev) => ({
          ...prev,
          loadingMore: false,
          items: [...prev.items, ...items],
          hasMore: Boolean(data?.has_more) && items.length > 0,
        }));
      })
      .catch(() => {
        if (id !== requestId.current) return;
        setResults((prev) => ({ ...prev, loadingMore: false }));
      });
  }, [results, state]);

  // Infinite scroll: the sentinel under the grid asks for the next page.
  useEffect(() => {
    const node = sentinelRef.current;
    if (!node || !results.hasMore || typeof IntersectionObserver === "undefined") return undefined;
    const observer = new IntersectionObserver(
      (entries) => {
        if (entries.some((entry) => entry.isIntersecting)) loadMore();
      },
      { rootMargin: "600px 0px" },
    );
    observer.observe(node);
    return () => observer.disconnect();
  }, [results.hasMore, results.items.length, loadMore]);

  useEffect(() => {
    if (!menuOpen) return undefined;
    function onDown(event: MouseEvent) {
      if (menuRef.current && !menuRef.current.contains(event.target as Node)) setMenuOpen(false);
    }
    function onKey(event: KeyboardEvent) {
      if (event.key === "Escape") {
        setMenuOpen(false);
        moreButtonRef.current?.focus();
      }
    }
    document.addEventListener("mousedown", onDown);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onDown);
      document.removeEventListener("keydown", onKey);
    };
  }, [menuOpen]);

  const pinnableKeys = useMemo(
    () => new Set(results.items.filter(allowWatchlistPin).map(libraryBrowseItemKey)),
    [results.items],
  );
  const deletePartition = useMemo(
    () => partitionBulkDeleteSelection(results.items, selected, libraryBrowseItemKey),
    [results.items, selected],
  );
  // Grid and table are the same titles, so switching view keeps the selection.
  const selectionKey = JSON.stringify({
    type: state.type,
    watch: state.watch,
    genre: state.genre,
    decade: state.decade,
    language: state.language,
    sort: state.sort,
  });
  useEffect(() => {
    setSelected(new Set());
    setActionStatus("");
    setDeleteOpen(false);
    setDeleteError("");
  }, [selectionKey]);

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
    const targets = results.items.filter(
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
        updateProgress(progressId, ok + failed);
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
        setResults((prev) => {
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

  const sheetRef = useFocusTrap<HTMLDivElement>({ open: sheetOpen && phone, onClose: () => setSheetOpen(false) });

  const genreOptions = facets.genres.map((genre) => ({ value: genre, label: genre }));
  const decadeChoices = facets.decades.map((decade) => ({ value: decade, label: decadeLabel(decade) }));
  const languageChoices = facets.languages.map((entry) => ({ value: entry.code, label: entry.label }));
  const sortOptions = LIBRARY_SORTS.map((entry) => ({ value: entry.id, label: entry.label }));
  const filterCount = activeLibraryFilterCount(state);
  const countLabel = libraryCountLabel(results.total, state.type);

  const sortControl = (
    <label className="lib-sort">
      <span className="sr-only">Sort by</span>
      <select
        className="lib-sort-select"
        value={state.sort}
        data-testid="library-sort"
        onChange={(event) => update({ sort: event.target.value as LibraryBrowseState["sort"] })}
      >
        {sortOptions.map((option) => (
          <option key={option.value} value={option.value}>
            {option.label}
          </option>
        ))}
      </select>
      <span className="material-symbols-outlined lib-sort-chevron" aria-hidden="true">
        expand_more
      </span>
    </label>
  );

  const exportHref = useMemo(() => {
    const filters = libraryQueryFilters(state) as Record<string, string | number | boolean>;
    delete filters.offset;
    delete filters.limit;
    const params = new URLSearchParams();
    for (const [key, value] of Object.entries(filters)) params.set(key, String(value));
    return `/api/library/export.csv?${params.toString()}`;
  }, [state]);

  const ownerMenu = isOwner ? (
    <div className="lib-more" ref={menuRef}>
      <button
        ref={moreButtonRef}
        type="button"
        className="lib-more-button"
        aria-label="More"
        aria-haspopup="menu"
        aria-expanded={menuOpen}
        data-testid="library-more"
        onClick={() => setMenuOpen((open) => !open)}
      >
        <span className="material-symbols-outlined" aria-hidden="true">
          more_horiz
        </span>
      </button>
      {menuOpen ? (
        <div className="lib-more-menu" role="menu" data-testid="library-more-menu">
          <button
            type="button"
            role="menuitem"
            className="lib-more-item"
            data-testid="library-table-view"
            onClick={() => {
              setMenuOpen(false);
              update({ table: !state.table });
            }}
          >
            {state.table ? "Grid view" : "Table view"}
          </button>
          {state.table ? (
            <div className="lib-more-columns" role="group" aria-label="Visible columns" data-testid="library-visible-columns">
              <p className="lib-more-heading">Visible columns</p>
              {MEDIA_BROWSE_COLUMNS.map((column) => (
                <label key={column.id} className="lib-more-column-row">
                  <input
                    type="checkbox"
                    checked={visibleColumns.includes(column.id)}
                    onChange={() => toggleColumn(column.id)}
                  />
                  <span>{column.label}</span>
                </label>
              ))}
            </div>
          ) : null}
          <a role="menuitem" className="lib-more-item" href={exportHref} download data-testid="library-export" onClick={() => setMenuOpen(false)}>
            Export
          </a>
        </div>
      ) : null}
    </div>
  ) : null;

  const typeControl = (
    <LibrarySegmented
      label="Type"
      value={state.type}
      options={LIBRARY_TYPES}
      onChange={(type) => update({ type, genre: "" })}
      testId="library-type"
    />
  );

  const watchControl = (
    <LibrarySegmented
      label="Watch status"
      value={state.watch}
      options={LIBRARY_WATCH}
      onChange={(watch) => update({ watch })}
      testId="library-watch"
    />
  );

  const dropdowns = (
    <>
      <LibrarySelect label="Genre" placeholder="Genre" value={state.genre} options={genreOptions} onChange={(genre) => update({ genre })} testId="library-genre" />
      <LibrarySelect label="Decade" placeholder="Decade" value={state.decade} options={decadeChoices} onChange={(decade) => update({ decade })} testId="library-decade" />
      <LibrarySelect label="Language" placeholder="Language" value={state.language} options={languageChoices} onChange={(language) => update({ language })} testId="library-language" />
    </>
  );

  return (
    <div className="lib-browse" data-testid="library-browse">
      {phone ? (
        <>
          <div className="lib-fbar">
            {typeControl}
            <button
              type="button"
              className={`lib-filters-button${filterCount ? " is-set" : ""}`}
              aria-haspopup="dialog"
              aria-expanded={sheetOpen}
              data-testid="library-filters-button"
              onClick={() => setSheetOpen(true)}
            >
              {filterCount ? `Filters · ${filterCount}` : "Filters"}
              <span className="material-symbols-outlined" aria-hidden="true">
                expand_more
              </span>
            </button>
            {ownerMenu}
          </div>
          <div className="lib-meta-line">
            <span className="lib-count" data-testid="library-count">
              {countLabel}
            </span>
            {sortControl}
          </div>
        </>
      ) : (
        <div className="lib-fbar">
          {typeControl}
          {watchControl}
          {dropdowns}
          <span className="lib-count" data-testid="library-count">
            {countLabel}
          </span>
          {sortControl}
          {ownerMenu}
        </div>
      )}

      <p className="sr-only" role="status" aria-live="polite" data-testid="library-announce">
        {announce}
      </p>

      {results.items.length ? (
        <div className="lib-bulk-row" data-testid="library-bulk">
          {selected.size ? (
            <p className="lib-bulk-summary" data-testid="library-selection-summary">
              {selected.size} selected
              {isOwner && deletePartition.unavailable.length
                ? ` · ${deletePartition.unavailable.length} not deletable`
                : ""}
            </p>
          ) : (
            <span className="lib-bulk-summary" />
          )}
          <div className="lib-bulk">
            <button
              type="button"
              className="lib-bulk-button"
              data-testid="library-select-all"
              disabled={!pinnableKeys.size || deleteOpen || deleting}
              onClick={selectAllOnPage}
            >
              Select page
            </button>
            <button
              type="button"
              className="lib-bulk-button"
              data-testid="library-clear-selection"
              disabled={!selected.size || deleteOpen || deleting}
              onClick={clearSelection}
            >
              Clear
            </button>
            <button
              type="button"
              className="lib-bulk-button"
              data-testid="library-bulk-pin"
              disabled={!selected.size || pinning}
              onClick={handleBulkPin}
            >
              {pinning ? "Pinning…" : `Pin ${selected.size || ""} to watchlist`.trim()}
            </button>
            {bulkControls.showManage ? (
              <ManageToggle
                on={manageOn}
                onToggle={() => setManageOn((value) => !value)}
                testId="library-manage"
                disabled={deleteOpen || deleting}
              />
            ) : null}
            {bulkControls.showDelete ? (
              <button
                type="button"
                className="btn-danger"
                data-testid="library-bulk-delete"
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
        <p className="lib-bulk-status" role="status" data-testid="library-action-status">
          {actionStatus}
        </p>
      ) : null}

      <div ref={gridTopRef} className="lib-results-anchor" />

      {results.error ? (
        <PartError
          cause={results.error}
          isOwner={isOwner}
          onRetry={() => setReloadTick((n) => n + 1)}
          testId="library-error"
        />
      ) : results.loading && results.items.length === 0 ? (
        <div data-testid="library-skeleton">
          <Skeleton kind="card" count={16} testId="library-skeleton-cards" label="Loading titles" />
        </div>
      ) : results.items.length === 0 ? (
        <EmptyState
          title={libraryEmptyLabel(state.type)}
          body={hasLibraryFilters(state) ? "Clear the filters to see the rest of the library." : "Titles show here once the library is indexed."}
          isOwner={isOwner}
          actionLabel={hasLibraryFilters(state) ? "Clear filters" : undefined}
          onAction={
            hasLibraryFilters(state)
              ? () =>
                  setSearchParams((prev) => {
                    const current = liveSearchParams(prev);
                    return buildLibraryBrowseParams(current, clearLibraryFilters(parseLibraryBrowse(current)));
                  })
              : undefined
          }
          testId="library-empty"
        />
      ) : state.table && isOwner ? (
        <MediaListView
          items={results.items}
          columns={visibleColumns}
          selectable
          selected={selected}
          onToggleSelect={toggleSelect}
          getItemKey={libraryBrowseItemKey}
        />
      ) : (
        <ul className="lib-grid" data-testid="library-grid" aria-busy={results.loading}>
          {results.items.map((item) => {
            const key = libraryBrowseItemKey(item);
            return (
              <LibraryPosterCard
                key={key}
                item={item}
                selectable
                selected={selected.has(key)}
                onToggleSelect={toggleSelect}
              />
            );
          })}
        </ul>
      )}

      {results.hasMore ? (
        <div className="lib-more-row">
          <div ref={sentinelRef} className="lib-sentinel" aria-hidden="true" />
          <button
            type="button"
            className="lib-load-more"
            disabled={results.loadingMore}
            data-testid="library-load-more"
            onClick={loadMore}
          >
            {results.loadingMore ? <InlineBusy label="Loading more" /> : "Load more"}
          </button>
        </div>
      ) : null}

      {phone && sheetOpen ? (
        <div
          className="lib-sheet-backdrop"
          role="presentation"
          data-testid="library-sheet-backdrop"
          onClick={(event) => {
            if (event.target === event.currentTarget) setSheetOpen(false);
          }}
        >
          <div
            ref={sheetRef}
            className="lib-sheet"
            role="dialog"
            aria-modal="true"
            aria-label="Filters"
            data-testid="library-sheet"
            tabIndex={-1}
          >
            <div className="lib-sheet-head">
              <h2>Filters</h2>
              <button type="button" className="lib-sheet-close" aria-label="Close filters" onClick={() => setSheetOpen(false)}>
                <span className="material-symbols-outlined" aria-hidden="true">
                  close
                </span>
              </button>
            </div>
            <p className="lib-sheet-label">Watch status</p>
            {watchControl}
            <div className="lib-sheet-dropdowns">{dropdowns}</div>
            <div className="lib-sheet-actions">
              <button
                type="button"
                className="lib-sheet-clear"
                disabled={!filterCount}
                onClick={() =>
                  setSearchParams((prev) => {
                    const current = liveSearchParams(prev);
                    const parsed = parseLibraryBrowse(current);
                    return buildLibraryBrowseParams(current, { ...clearLibraryFilters(parsed), type: parsed.type });
                  })
                }
              >
                Clear
              </button>
              <button type="button" className="lib-sheet-done" data-testid="library-sheet-done" onClick={() => setSheetOpen(false)}>
                Show {countLabel}
              </button>
            </div>
          </div>
        </div>
      ) : null}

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
    </div>
  );
}
