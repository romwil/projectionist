import { useEffect, useMemo, useRef, useState } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";
import {
  getExploreTag,
  nearbyHeadingForKind,
  parseExploreTagSearchParams,
  serializeExploreTagSearchParams,
  tagKindEyebrow,
  type ExploreTagCounts,
  type ExploreTagFilterState,
  type ExploreTagItem,
  type ExploreTagKind,
  type ExploreTagMediaType,
  type ExploreTagNearby,
  type ExploreTagSort,
} from "../api/exploreTags";
import PosterArt from "../components/PosterArt";
import { EmptyState, PartError, Skeleton } from "../components/states";
import TitleDetailLink from "../components/TitleDetailLink";
import { useAuthGate } from "../components/UserMenu";
import AppShell from "../layouts/AppShell";
import {
  evictDeletedItemsFromList,
  subscribeLibraryItemsDeleted,
  type DeletedLibraryItemsDetail,
} from "../lib/exploreHubCache.js";
import { subscribeTasteDismissed } from "../lib/memberTouches";
import { titleDetailPath } from "../lib/titleLinks.js";

const PAGE_LIMIT = 28;
const VALID_KINDS = new Set<ExploreTagKind>(["mood", "genre", "decade", "studio", "person"]);

function formatRuntimeMinutes(minutes: unknown): string {
  const mins = Number(minutes || 0);
  if (!Number.isFinite(mins) || mins <= 0) return "";
  const whole = Math.round(mins);
  if (whole < 60) return `${whole}m`;
  const h = Math.floor(whole / 60);
  const m = whole % 60;
  return m > 0 ? `${h}h ${m}m` : `${h}h`;
}

const SORT_OPTIONS: Array<{ value: ExploreTagSort; label: string }> = [
  { value: "popular", label: "Sort: Popular" },
  { value: "rating", label: "Sort: Highest rated" },
  { value: "year", label: "Sort: Newest" },
  { value: "runtime", label: "Sort: Shortest" },
  { value: "added", label: "Sort: Recently added" },
  { value: "title", label: "Sort: Title A–Z" },
];

const EMPTY_COUNTS: ExploreTagCounts = {
  all: 0,
  movie: 0,
  show: 0,
  under_100: 0,
  unseen: 0,
};

function humanizeSlug(slug: string): string {
  const raw = decodeURIComponent(String(slug || "")).trim();
  if (!raw) return "Explore";
  return raw
    .replace(/[-_]+/g, " ")
    .replace(/\b\w/g, (ch) => ch.toUpperCase());
}

function formatCardMeta(item: ExploreTagItem): string {
  const parts: string[] = [];
  if (item.year) parts.push(String(item.year));
  const runtimeLabel = formatRuntimeMinutes(item.runtime_min ?? item.duration_min);
  if (runtimeLabel) {
    parts.push(runtimeLabel);
  } else if (item.kind === "show" || item.media_type === "show" || item.media_type === "tv") {
    parts.push("Series");
  }
  return parts.join(" · ");
}

export default function ExploreTagPage() {
  const { kind: rawKind = "", slug: rawSlug = "" } = useParams<{ kind: string; slug: string }>();
  const [searchParams, setSearchParams] = useSearchParams();
  const { authReady, isOwner } = useAuthGate() as { authReady?: boolean; isOwner?: boolean };

  const normalizedKind = String(rawKind || "").trim().toLowerCase();
  const isKindValid = VALID_KINDS.has(normalizedKind as ExploreTagKind);
  const resolvedKind: ExploreTagKind = isKindValid ? (normalizedKind as ExploreTagKind) : "mood";
  const slug = String(rawSlug || "").trim();

  const filters = useMemo(
    () => parseExploreTagSearchParams(searchParams),
    [searchParams],
  );

  const [title, setTitle] = useState<string>(() => humanizeSlug(slug));
  const [description, setDescription] = useState<string>("");
  const [counts, setCounts] = useState<ExploreTagCounts>(EMPTY_COUNTS);
  const [items, setItems] = useState<ExploreTagItem[]>([]);
  const [total, setTotal] = useState<number>(0);
  const [hasMore, setHasMore] = useState<boolean>(false);
  const [nearby, setNearby] = useState<ExploreTagNearby[]>([]);
  const [loading, setLoading] = useState<boolean>(true);
  const [loadingMore, setLoadingMore] = useState<boolean>(false);
  const [errorKind, setErrorKind] = useState<"none" | "not_found" | "network">("none");
  const [errorMessage, setErrorMessage] = useState<string>("");
  const [reloadNonce, setReloadNonce] = useState<number>(0);

  const requestIdRef = useRef<number>(0);

  useEffect(() => {
    if (!authReady) return;

    if (!isKindValid || !slug) {
      setLoading(false);
      setErrorKind("not_found");
      setErrorMessage("We couldn't find that tag in your library.");
      setItems([]);
      setNearby([]);
      setCounts(EMPTY_COUNTS);
      return;
    }

    const controller = new AbortController();
    const reqId = ++requestIdRef.current;
    setLoading(true);
    setErrorKind("none");
    setErrorMessage("");

    getExploreTag(
      resolvedKind,
      slug,
      {
        type: filters.type,
        max_runtime: filters.maxRuntime,
        unseen: filters.unseen,
        sort: filters.sort,
        limit: PAGE_LIMIT,
        offset: 0,
      },
      controller.signal,
    )
      .then((res) => {
        if (controller.signal.aborted || reqId !== requestIdRef.current) return;
        setTitle(res.title || humanizeSlug(slug));
        setDescription(res.description || "");
        setCounts(res.counts || EMPTY_COUNTS);
        setItems(Array.isArray(res.items) ? res.items : []);
        setTotal(Number(res.total || 0));
        setHasMore(Boolean(res.has_more));
        setNearby(Array.isArray(res.nearby) ? res.nearby : []);
        setLoading(false);
        if (res.title) {
          document.title = `${res.title} · Projectionist`;
        }
      })
      .catch((err: any) => {
        if (controller.signal.aborted || reqId !== requestIdRef.current) return;
        const status = Number(err?.status || 0);
        setLoading(false);
        setItems([]);
        setHasMore(false);
        if (status === 404 || status === 400) {
          setErrorKind("not_found");
          setErrorMessage(
            err?.message || "We couldn't find that tag in your library.",
          );
        } else {
          setErrorKind("network");
          setErrorMessage(
            err?.message || "Could not load this tag right now.",
          );
        }
      });

    return () => {
      controller.abort();
    };
  }, [
    authReady,
    isKindValid,
    resolvedKind,
    slug,
    filters.type,
    filters.maxRuntime,
    filters.unseen,
    filters.sort,
    reloadNonce,
  ]);

  useEffect(() => {
    const evict = (deleted: DeletedLibraryItemsDetail) => {
      setItems((prev) => {
        const next = evictDeletedItemsFromList(prev as any[], deleted) as ExploreTagItem[];
        if (next === prev) return prev;
        const removed = prev.length - next.length;
        setTotal((prevTotal) => Math.max(next.length, prevTotal - removed));
        return next;
      });
    };
    const stopDeleted = subscribeLibraryItemsDeleted(evict);
    const stopDismissed = subscribeTasteDismissed(evict);
    return () => {
      stopDeleted();
      stopDismissed();
    };
  }, []);

  function updateFilters(next: ExploreTagFilterState) {
    setSearchParams(serializeExploreTagSearchParams(next));
  }

  function handleResetFilters() {
    updateFilters({
      type: "all",
      maxRuntime: null,
      unseen: false,
      sort: filters.sort,
    });
  }

  function handleToggleType(target: ExploreTagMediaType) {
    const nextType: ExploreTagMediaType = filters.type === target ? "all" : target;
    updateFilters({ ...filters, type: nextType });
  }

  function handleToggleUnder100() {
    updateFilters({
      ...filters,
      maxRuntime: filters.maxRuntime === 100 ? null : 100,
    });
  }

  function handleToggleUnseen() {
    updateFilters({
      ...filters,
      unseen: !filters.unseen,
    });
  }

  function handleSortChange(nextSort: ExploreTagSort) {
    updateFilters({
      ...filters,
      sort: nextSort,
    });
  }

  async function handleLoadMore() {
    if (loadingMore || !hasMore || !isKindValid || !slug) return;
    setLoadingMore(true);
    try {
      const res = await getExploreTag(resolvedKind, slug, {
        type: filters.type,
        max_runtime: filters.maxRuntime,
        unseen: filters.unseen,
        sort: filters.sort,
        limit: PAGE_LIMIT,
        offset: items.length,
      });
      const nextItems = Array.isArray(res.items) ? res.items : [];
      setItems((prev) => {
        const seen = new Set(prev.map((it) => String(it.rating_key || it.id || it.title)));
        const merged = [...prev];
        for (const it of nextItems) {
          const key = String(it.rating_key || it.id || it.title);
          if (!seen.has(key)) {
            seen.add(key);
            merged.push(it);
          }
        }
        return merged;
      });
      setTotal(Number(res.total || 0));
      setHasMore(Boolean(res.has_more));
    } catch {
      // Keep current items visible if pagination fails.
    } finally {
      setLoadingMore(false);
    }
  }

  const hasActiveFilters =
    filters.type !== "all" || filters.maxRuntime !== null || filters.unseen;
  const isAllActive = !hasActiveFilters;

  return (
    <AppShell
      className="et-page"
      testId="explore-tag-page"
      variant="topbar"
      showTitles={false}
      mainLandmark
    >
      <div className="et-root" data-testid="et-root">
        <header className="et-head">
          <p className="et-eyebrow" data-testid="et-eyebrow">
            {tagKindEyebrow(resolvedKind)}
          </p>
          <h1 className="et-title" data-testid="et-title">
            {title}
          </h1>
          {description ? (
            <p className="et-sub" data-testid="et-description">
              {description}
            </p>
          ) : null}
        </header>

        {errorKind === "none" ? (
          <div
            className="et-filters"
            role="region"
            aria-label="Filter titles"
            data-testid="et-filters"
          >
            <button
              type="button"
              className={`et-chip${isAllActive ? " is-active" : ""}`}
              aria-pressed={isAllActive}
              data-testid="et-chip-all"
              onClick={handleResetFilters}
            >
              <span>All</span>
              {!loading ? (
                <span className="et-chip-count" data-testid="et-count-all">
                  {counts.all}
                </span>
              ) : null}
            </button>

            <button
              type="button"
              className={`et-chip${filters.type === "movie" ? " is-active" : ""}`}
              aria-pressed={filters.type === "movie"}
              data-testid="et-chip-movie"
              onClick={() => handleToggleType("movie")}
            >
              <span>Movies</span>
              {!loading && counts.movie > 0 ? (
                <span className="et-chip-count">{counts.movie}</span>
              ) : null}
            </button>

            <button
              type="button"
              className={`et-chip${filters.type === "show" ? " is-active" : ""}`}
              aria-pressed={filters.type === "show"}
              data-testid="et-chip-show"
              onClick={() => handleToggleType("show")}
            >
              <span>Shows</span>
              {!loading && counts.show > 0 ? (
                <span className="et-chip-count">{counts.show}</span>
              ) : null}
            </button>

            <button
              type="button"
              className={`et-chip${filters.maxRuntime === 100 ? " is-active" : ""}`}
              aria-pressed={filters.maxRuntime === 100}
              data-testid="et-chip-under100"
              onClick={handleToggleUnder100}
            >
              <span>Under 100 min</span>
            </button>

            <button
              type="button"
              className={`et-chip${filters.unseen ? " is-active" : ""}`}
              aria-pressed={filters.unseen}
              data-testid="et-chip-unseen"
              onClick={handleToggleUnseen}
            >
              <span>Not seen yet</span>
            </button>

            <div className="et-sort-wrap">
              <span
                className="material-symbols-outlined et-sort-icon"
                aria-hidden="true"
              >
                sort
              </span>
              <label className="sr-only" htmlFor="et-sort-select">
                Sort titles
              </label>
              <select
                id="et-sort-select"
                className="et-sort-select"
                data-testid="et-sort-select"
                value={filters.sort}
                onChange={(event) =>
                  handleSortChange(event.target.value as ExploreTagSort)
                }
              >
                {SORT_OPTIONS.map((opt) => (
                  <option key={opt.value} value={opt.value}>
                    {opt.label}
                  </option>
                ))}
              </select>
            </div>
          </div>
        ) : null}

        <div className="sr-only" aria-live="polite" data-testid="et-live-status">
          {loading
            ? `Loading ${title}…`
            : errorKind !== "none"
              ? errorMessage
              : `Showing ${items.length} of ${total} ${total === 1 ? "title" : "titles"} in ${title}.`}
        </div>

        {loading ? (
          <div data-testid="et-skeleton" aria-busy="true">
            <Skeleton kind="card" count={14} testId="et-skeleton-cards" label={`Loading ${title}`} />
          </div>
        ) : errorKind !== "none" ? (
          <section data-testid="et-error">
            <PartError
              cause={errorMessage}
              isOwner={Boolean(isOwner)}
              onRetry={errorKind === "network" ? () => setReloadNonce((n) => n + 1) : undefined}
              testId="et-error-kit"
            />
            {errorKind !== "network" ? (
              <Link to="/explore" className="et-empty-action">
                Back to Explore
              </Link>
            ) : null}
          </section>
        ) : items.length === 0 ? (
          <section data-testid="et-empty">
            <EmptyState
              title={hasActiveFilters ? "Nothing matches" : "No titles here"}
              body={
                hasActiveFilters
                  ? `Nothing in ${title} matches these filters right now.`
                  : `No titles in your library match ${title} yet.`
              }
              isOwner={Boolean(isOwner)}
              testId="et-empty-kit"
            />
            {hasActiveFilters ? (
              <button
                type="button"
                className="et-empty-action"
                data-testid="et-clear-filters"
                onClick={handleResetFilters}
              >
                Clear filters
              </button>
            ) : (
              <Link to="/explore" className="et-empty-action">
                Back to Explore
              </Link>
            )}
          </section>
        ) : (
          <>
            <ul className="et-grid" data-testid="et-grid">
              {items.map((raw, idx) => {
                const item: ExploreTagItem = {
                  ...raw,
                  in_library: raw.in_library ?? true,
                };
                const path = titleDetailPath(item as any);
                const meta = formatCardMeta(item);
                const inner = (
                  <>
                    <div className="et-poster-frame">
                      <PosterArt
                        posterUrl={item.poster_url}
                        title={item.title}
                        year={item.year}
                        itemId={item.rating_key || item.id || item.tmdb_id}
                      />
                    </div>
                    <p className="et-card-title">{item.title || "Untitled"}</p>
                    {meta ? <p className="et-card-meta">{meta}</p> : null}
                  </>
                );
                return (
                  <li
                    key={`${item.rating_key || item.id || item.tmdb_id || item.title}-${idx}`}
                    className="et-card"
                    data-testid="et-card"
                  >
                    {path ? (
                      <TitleDetailLink item={item as any} className="et-card-link">
                        {inner}
                      </TitleDetailLink>
                    ) : (
                      <div className="et-card-link">{inner}</div>
                    )}
                  </li>
                );
              })}
            </ul>

            {hasMore ? (
              <div className="et-more-row">
                <button
                  type="button"
                  className="et-more-btn"
                  data-testid="et-load-more"
                  disabled={loadingMore}
                  onClick={handleLoadMore}
                >
                  {loadingMore
                    ? "Loading more…"
                    : `Load more (${items.length} of ${total})`}
                </button>
              </div>
            ) : null}
          </>
        )}

        {!loading && nearby.length > 0 ? (
          <section
            className="et-nearby"
            aria-labelledby="et-nearby-heading"
            data-testid="et-nearby"
          >
            <div className="et-nearby-head">
              <h2 id="et-nearby-heading" className="et-nearby-title">
                {nearbyHeadingForKind(resolvedKind)}
              </h2>
            </div>
            <div className="et-nearby-chips">
              {nearby.map((chip) => (
                <Link
                  key={`${chip.kind}:${chip.slug}`}
                  to={`/explore/tag/${encodeURIComponent(chip.kind)}/${encodeURIComponent(chip.slug)}`}
                  className="et-chip"
                  data-testid="et-nearby-chip"
                >
                  {chip.title}
                </Link>
              ))}
            </div>
          </section>
        ) : null}
      </div>
    </AppShell>
  );
}
