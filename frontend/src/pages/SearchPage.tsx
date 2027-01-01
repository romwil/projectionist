import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, useLocation, useNavigate, useSearchParams } from "react-router-dom";
import type { Features, LibraryItem } from "../api/types";
import {
  getFeatures,
  getLibraryAggregate,
  getPersona,
  queryLibrary,
  searchExternal,
} from "../api/client";
import AppShell from "../layouts/AppShell";
import PosterArt from "../components/PosterArt";
import { EmptyState, PartError, Skeleton } from "../components/states";
import SearchBeyondPanel, { type BeyondState } from "../components/search/SearchBeyondPanel";
import { useAuthGate } from "../components/UserMenu";
import YouthAskButton, { YouthLockMark } from "../components/YouthAskButton";
import { loadAuthSnapshot } from "../lib/authGate";
import {
  BEYOND_STATUS,
  beyondStatusForError,
  beyondStatusForResult,
  normalizeExternalResults,
} from "../lib/beyondSearch";
import { getMyCuratorContext, type MyCuratorContext } from "../api/curatorPrefs";
import { memberCuratorName } from "../lib/curatorName";
import { evictDeletedItemsFromList, subscribeLibraryItemsDeleted } from "../lib/exploreHubCache.js";
import {
  SEARCH_DEBOUNCE_MS,
  type SearchScopeId,
  availableSearchScopes,
  buildHighlightSegments,
  buildSafeFtsPlotQuery,
  extractSnippet,
  formatMediaKindLabel,
  formatResultFacts,
  isEditableEventTarget,
  isItemWatched,
  itemProgressPercent,
  loadRecentSearches,
  normalizeQuery,
  recordRecentSearch,
  removeRecentSearch,
  resolveSearchStarters,
  saveRecentSearches,
  searchItemKey,
  searchWatchHref,
  splitSearchResults,
} from "../lib/searchNew";
import { titleDetailPath, titleDetailTo } from "../lib/titleLinks";

const IDLE_BEYOND: BeyondState = { status: BEYOND_STATUS.idle, items: [], total: 0 };

function HighlightedText({ text, query }: { text: string; query: string }) {
  const segments = useMemo(() => buildHighlightSegments(text, query), [text, query]);
  return (
    <>
      {segments.map((seg, idx) =>
        seg.match ? (
          <mark key={idx} className="sr-mark">
            {seg.text}
          </mark>
        ) : (
          <span key={idx}>{seg.text}</span>
        ),
      )}
    </>
  );
}

export default function SearchPage() {
  const [searchParams, setSearchParams] = useSearchParams();
  const location = useLocation();
  const navigate = useNavigate();
  const auth = useAuthGate();
  const [userId, setUserId] = useState<string | number | null>(null);
  const [autoconfirmAdds, setAutoconfirmAdds] = useState(false);
  const [youthOwnerName, setYouthOwnerName] = useState("the owner");

  const urlQuery = normalizeQuery(searchParams.get("q") || "");
  const [inputValue, setInputValue] = useState(urlQuery);
  const [settledQuery, setSettledQuery] = useState(urlQuery);
  const [scope, setScope] = useState<SearchScopeId>("all");

  const [features, setFeatures] = useState<Features | null>(null);
  const [persona, setPersona] = useState<Record<string, unknown> | null>(null);
  const [myCurator, setMyCurator] = useState<MyCuratorContext | null>(null);
  const [genres, setGenres] = useState<string[]>([]);

  const [recentSearches, setRecentSearches] = useState<string[]>(() =>
    loadRecentSearches(typeof window !== "undefined" ? window.localStorage : null, null),
  );

  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [searchAttempt, setSearchAttempt] = useState(0);
  const [primaryItems, setPrimaryItems] = useState<LibraryItem[]>([]);
  const [plotItems, setPlotItems] = useState<LibraryItem[]>([]);
  const [beyond, setBeyond] = useState<BeyondState>(IDLE_BEYOND);

  const inputRef = useRef<HTMLInputElement | null>(null);
  const resultsRef = useRef<HTMLDivElement | null>(null);
  const requestIdRef = useRef(0);
  const beyondRequestIdRef = useRef(0);

  // Load current user metadata for per-member recent searches & autoconfirm_adds.
  useEffect(() => {
    let active = true;
    loadAuthSnapshot()
      .then(
        (snap: {
          user?: {
            id?: string | number;
            autoconfirm_adds?: boolean;
            youth_owner_name?: string;
          } | null;
        }) => {
          if (!active) return;
          const nextId = snap?.user?.id ?? null;
          setUserId(nextId);
          setAutoconfirmAdds(Boolean(snap?.user?.autoconfirm_adds));
          const owner = String(snap?.user?.youth_owner_name || "").trim();
          if (owner) setYouthOwnerName(owner);
          if (typeof window !== "undefined") {
            setRecentSearches(loadRecentSearches(window.localStorage, nextId));
          }
        },
      )
      .catch(() => {});
    return () => {
      active = false;
    };
  }, []);

  // Follow Back/Forward and links. Our own writes are skipped: they hold the trimmed
  // query from a moment ago, and the box may already have a trailing space or more.
  const writtenQueryRef = useRef(urlQuery);
  useEffect(() => {
    if (urlQuery === writtenQueryRef.current) return;
    writtenQueryRef.current = urlQuery;
    setInputValue(urlQuery);
    setSettledQuery(urlQuery);
  }, [urlQuery]);

  useEffect(() => {
    return subscribeLibraryItemsDeleted((deleted) => {
      setPrimaryItems((prev) => evictDeletedItemsFromList(prev, deleted));
      setPlotItems((prev) => evictDeletedItemsFromList(prev, deleted));
    });
  }, []);

  // Load features, persona (for Ask <Curator>), and top genres once.
  useEffect(() => {
    let active = true;
    getFeatures()
      .then((f) => {
        if (active) setFeatures(f);
      })
      .catch(() => {});
    getPersona()
      .then((p) => {
        if (active && p && typeof p === "object") setPersona(p as Record<string, unknown>);
      })
      .catch(() => {});
    getMyCuratorContext()
      .then((ctx) => {
        if (active) setMyCurator(ctx);
      })
      .catch(() => {});
    getLibraryAggregate("genre", { topExamples: 0 })
      .then((payload) => {
        if (!active) return;
        const rows = Array.isArray(payload?.buckets)
          ? payload.buckets
          : Array.isArray(payload?.groups)
            ? payload.groups
            : [];
        const names = rows
          .map((row: Record<string, unknown>) =>
            String(row?.value ?? row?.key ?? row?.label ?? "").trim(),
          )
          .filter(Boolean)
          .slice(0, 12);
        setGenres(names);
      })
      .catch(() => {});
    return () => {
      active = false;
    };
  }, []);

  // Debounce typing -> settledQuery + URL sync (pushing history so Back works).
  useEffect(() => {
    const clean = normalizeQuery(inputValue);
    if (clean === settledQuery) return undefined;
    const timer = window.setTimeout(() => {
      setSettledQuery(clean);
      const currentUrlQ = normalizeQuery(searchParams.get("q") || "");
      if (clean !== currentUrlQ) {
        const next = new URLSearchParams(searchParams);
        if (clean) next.set("q", clean);
        else next.delete("q");
        writtenQueryRef.current = clean;
        setSearchParams(next);
      }
    }, SEARCH_DEBOUNCE_MS);
    return () => window.clearTimeout(timer);
  }, [inputValue, settledQuery, searchParams, setSearchParams]);

  // Execute library search whenever settledQuery changes. Never triggers Search beyond automatically.
  useEffect(() => {
    const q = settledQuery;
    requestIdRef.current += 1;
    const reqId = requestIdRef.current;

    // Reset beyond whenever the query changes so it stays strictly on-demand.
    beyondRequestIdRef.current += 1;
    setBeyond(IDLE_BEYOND);
    setScope("all");

    if (!q) {
      setLoading(false);
      setError("");
      setPrimaryItems([]);
      setPlotItems([]);
      return;
    }

    setLoading(true);
    setError("");

    const ftsQuery = buildSafeFtsPlotQuery(q);
    const primaryPromise = queryLibrary({ query: q, limit: 28, sort: "relevance", search: true });
    const plotPromise = ftsQuery
      ? queryLibrary({ fts_query: ftsQuery, limit: 12, search: true }).catch(() => null)
      : Promise.resolve(null);

    Promise.all([primaryPromise, plotPromise])
      .then(([primaryRes, plotRes]) => {
        if (requestIdRef.current !== reqId) return;
        const pItems = Array.isArray(primaryRes?.items) ? (primaryRes.items as LibraryItem[]) : [];
        const fItems = Array.isArray(plotRes?.items) ? (plotRes.items as LibraryItem[]) : [];
        setPrimaryItems(pItems);
        setPlotItems(fItems);
        setLoading(false);

        setRecentSearches((prev) => {
          const updated = recordRecentSearch(prev, q);
          saveRecentSearches(
            typeof window !== "undefined" ? window.localStorage : null,
            userId,
            updated,
          );
          return updated;
        });
      })
      .catch((err) => {
        if (requestIdRef.current !== reqId) return;
        setPrimaryItems([]);
        setPlotItems([]);
        setLoading(false);
        setError((err as { message?: string })?.message || "Could not search your library.");
      });
  }, [settledQuery, userId, searchAttempt]);

  // Global `/` shortcut focuses search field when not typing in an editable control.
  useEffect(() => {
    function handleGlobalKey(e: KeyboardEvent) {
      if (e.key !== "/" || e.metaKey || e.ctrlKey || e.altKey) return;
      if (isEditableEventTarget(e.target)) return;
      e.preventDefault();
      inputRef.current?.focus();
      inputRef.current?.select();
    }
    window.addEventListener("keydown", handleGlobalKey);
    return () => window.removeEventListener("keydown", handleGlobalKey);
  }, []);

  const split = useMemo(
    () => splitSearchResults(settledQuery, primaryItems, plotItems),
    [settledQuery, primaryItems, plotItems],
  );

  const hasLibraryResults = split.titleMatches.length > 0 || split.plotMatches.length > 0;
  const beyondLoaded = beyond.status === BEYOND_STATUS.loaded;

  const scopes = useMemo(
    () =>
      availableSearchScopes({
        titleCount: split.titleMatches.length,
        plotCount: split.plotMatches.length,
        beyondCount: beyond.items.length,
        beyondLoaded,
      }),
    [split.titleMatches.length, split.plotMatches.length, beyond.items.length, beyondLoaded],
  );

  // If the active scope disappears (e.g. query changed), fall back to "all".
  useEffect(() => {
    if (scope !== "all" && !scopes.some((s) => s.id === scope)) {
      setScope("all");
    }
  }, [scope, scopes]);

  const handleSearchBeyond = useCallback(async () => {
    const q = settledQuery;
    if (!q || beyond.status === BEYOND_STATUS.loading) return;
    beyondRequestIdRef.current += 1;
    const reqId = beyondRequestIdRef.current;
    setBeyond((prev) => ({ ...prev, status: BEYOND_STATUS.loading }));
    try {
      const payload = await searchExternal({ q, mediaType: "all", limit: 20 });
      if (beyondRequestIdRef.current !== reqId) return;
      const { items, total } = normalizeExternalResults(payload);
      setBeyond({ status: beyondStatusForResult(payload), items, total });
    } catch (err) {
      if (beyondRequestIdRef.current !== reqId) return;
      setBeyond({ status: beyondStatusForError(err), items: [], total: 0 });
    }
  }, [settledQuery, beyond.status]);

  function commitImmediateQuery(nextQuery: string) {
    const clean = normalizeQuery(nextQuery);
    setInputValue(clean);
    setSettledQuery(clean);
    const next = new URLSearchParams(searchParams);
    if (clean) next.set("q", clean);
    else next.delete("q");
    writtenQueryRef.current = clean;
    setSearchParams(next);
  }

  function handleClearInput() {
    commitImmediateQuery("");
    inputRef.current?.focus();
  }

  function handleRemoveRecent(entry: string) {
    setRecentSearches((prev) => {
      const next = removeRecentSearch(prev, entry);
      saveRecentSearches(typeof window !== "undefined" ? window.localStorage : null, userId, next);
      return next;
    });
  }

  function handleClearRecents() {
    setRecentSearches([]);
    saveRecentSearches(typeof window !== "undefined" ? window.localStorage : null, userId, []);
  }

  function handleInputKeyDown(e: React.KeyboardEvent<HTMLInputElement>) {
    if (e.key === "Escape") {
      if (inputValue) {
        e.preventDefault();
        handleClearInput();
      }
      return;
    }
    if (e.key === "Enter") {
      const clean = normalizeQuery(inputValue);
      if (!clean) return;
      if (clean !== settledQuery) {
        commitImmediateQuery(clean);
        return;
      }
      if (split.topMatch) {
        const dest = titleDetailTo(split.topMatch, location);
        if (dest && titleDetailPath(split.topMatch)) {
          e.preventDefault();
          navigate(dest);
          return;
        }
      }
      const firstLink = resultsRef.current?.querySelector<HTMLElement>(
        "a[href], button:not(:disabled)",
      );
      if (firstLink) {
        e.preventDefault();
        firstLink.focus();
      }
    }
  }

  function handleScopeKeyDown(e: React.KeyboardEvent<HTMLDivElement>) {
    if (!scopes.length) return;
    const idx = scopes.findIndex((s) => s.id === scope);
    let nextIdx = idx;
    if (e.key === "ArrowRight") nextIdx = (idx + 1) % scopes.length;
    else if (e.key === "ArrowLeft") nextIdx = (idx - 1 + scopes.length) % scopes.length;
    else if (e.key === "Home") nextIdx = 0;
    else if (e.key === "End") nextIdx = scopes.length - 1;
    else return;
    e.preventDefault();
    const target = scopes[nextIdx];
    if (target) {
      setScope(target.id);
      const tabEl = e.currentTarget.querySelector<HTMLButtonElement>(`[data-scope="${target.id}"]`);
      tabEl?.focus();
    }
  }

  const curatorName = memberCuratorName(myCurator, persona);
  const starters = useMemo(() => resolveSearchStarters(persona), [persona]);

  const multiUserEnabled = Boolean(features?.multi_user_enabled ?? auth.multiUserEnabled);
  const userRole = String(auth.role || "owner");
  const isYouth = Boolean(auth.isYouth);

  const totalLibraryCount = split.titleMatches.length + split.plotMatches.length;
  const liveAnnouncement = !settledQuery
    ? ""
    : loading
      ? "Searching your library"
      : error
        ? error
        : totalLibraryCount === 0
          ? `No library results for ${settledQuery}`
          : `${totalLibraryCount} ${totalLibraryCount === 1 ? "result" : "results"} for ${settledQuery}`;

  // Titles grid: in "all" scope hide grid if the only title match is already shown as Top match.
  const gridTitles =
    scope === "titles"
      ? split.titleMatches
      : split.titleMatches.length > 1
        ? split.titleMatches.slice(0, 7)
        : [];
  const showTopMatch = Boolean(split.topMatch && scope === "all");
  const showTitlesSection = (scope === "all" || scope === "titles") && gridTitles.length > 0;
  const showPlotSection = (scope === "all" || scope === "plot") && split.plotMatches.length > 0;
  const showBeyondSection =
    Boolean(settledQuery) &&
    !loading &&
    !error &&
    (scope === "all" || scope === "beyond" || !hasLibraryResults);

  return (
    <AppShell className="app-root sr-page" testId="search-page" variant="topbar" mainLandmark>
      <div className="sr-container">
        <h1 className="sr-only">Search</h1>

        <div className="sr-field-wrap" role="search">
          <span className="material-symbols-outlined sr-field__icon" aria-hidden="true">
            search
          </span>
          <input
            ref={inputRef}
            type="search"
            className="sr-field__input"
            aria-label="Search titles, people, or a plot"
            placeholder="Titles, people, or a plot…"
            value={inputValue}
            onChange={(e) => setInputValue(e.target.value)}
            onKeyDown={handleInputKeyDown}
            autoComplete="off"
            spellCheck={false}
          />
          {inputValue ? (
            <button
              type="button"
              className="sr-field__clear"
              aria-label="Clear search"
              onClick={handleClearInput}
            >
              <span className="material-symbols-outlined" aria-hidden="true">
                close
              </span>
            </button>
          ) : (
            <kbd className="sr-field__kbd" aria-hidden="true">
              /
            </kbd>
          )}
        </div>

        <p className="sr-only" role="status" aria-live="polite" aria-atomic="true">
          {liveAnnouncement}
        </p>

        {!settledQuery ? (
          <div className="sr-idle" data-testid="search-idle">
            {recentSearches.length > 0 ? (
              <section className="sr-idle-group" aria-labelledby="sr-recent-heading">
                <div className="sr-idle-head">
                  <h2 id="sr-recent-heading" className="sr-idle-label">
                    Recent
                  </h2>
                  <button type="button" className="sr-text-btn" onClick={handleClearRecents}>
                    Clear
                  </button>
                </div>
                <div className="sr-chip-row">
                  {recentSearches.map((entry) => (
                    <span key={entry} className="sr-recent-chip">
                      <button
                        type="button"
                        className="sr-recent-chip__go"
                        onClick={() => commitImmediateQuery(entry)}
                      >
                        <span
                          className="material-symbols-outlined sr-chip__icon"
                          aria-hidden="true"
                        >
                          schedule
                        </span>
                        <span>{entry}</span>
                      </button>
                      <button
                        type="button"
                        className="sr-recent-chip__remove"
                        aria-label={`Remove ${entry} from recent searches`}
                        onClick={() => handleRemoveRecent(entry)}
                      >
                        <span className="material-symbols-outlined" aria-hidden="true">
                          close
                        </span>
                      </button>
                    </span>
                  ))}
                </div>
              </section>
            ) : null}

            <section className="sr-idle-group" aria-labelledby="sr-ask-heading">
              <div className="sr-idle-head">
                <h2 id="sr-ask-heading" className="sr-idle-label">
                  Ask {curatorName}
                </h2>
              </div>
              <div className="sr-starter-row">
                {starters.map((starter) => (
                  <Link
                    key={starter}
                    to={`/chat?ask=${encodeURIComponent(starter)}`}
                    className="sr-starter-chip"
                  >
                    <span
                      className="material-symbols-outlined sr-starter-chip__icon"
                      aria-hidden="true"
                    >
                      auto_awesome
                    </span>
                    <span>{starter}</span>
                  </Link>
                ))}
              </div>
            </section>

            {genres.length > 0 ? (
              <section className="sr-idle-group" aria-labelledby="sr-genres-heading">
                <div className="sr-idle-head">
                  <h2 id="sr-genres-heading" className="sr-idle-label">
                    Browse by genre
                  </h2>
                </div>
                <div className="sr-chip-row">
                  {genres.map((genre) => (
                    <Link
                      key={genre}
                      to={`/library?genre=${encodeURIComponent(genre)}`}
                      className="sr-genre-chip"
                    >
                      {genre}
                    </Link>
                  ))}
                </div>
              </section>
            ) : null}
          </div>
        ) : (
          <div className="sr-results" ref={resultsRef} data-testid="search-results">
            {loading ? (
              <div className="sr-loading" aria-busy="true" aria-label="Loading search results">
                <Skeleton kind="row" testId="search-loading-top" label="Loading search results" />
                <Skeleton
                  kind="card"
                  count={7}
                  testId="search-loading-grid"
                  label="Loading search results"
                />
              </div>
            ) : error ? (
              <PartError
                cause={error}
                isOwner={userRole === "owner"}
                onRetry={() => setSearchAttempt((n) => n + 1)}
                testId="search-error"
              />
            ) : (
              <>
                {scopes.length > 0 ? (
                  <div
                    className="sr-scopes"
                    role="tablist"
                    aria-label="Result sections"
                    onKeyDown={handleScopeKeyDown}
                  >
                    {scopes.map((tab) => {
                      const active = scope === tab.id;
                      return (
                        <button
                          key={tab.id}
                          type="button"
                          role="tab"
                          data-scope={tab.id}
                          aria-selected={active}
                          tabIndex={active ? 0 : -1}
                          className={`sr-scope-chip ${active ? "is-active" : ""}`}
                          onClick={() => setScope(tab.id)}
                        >
                          <span>{tab.label}</span>
                          <span className="sr-scope-chip__count">{tab.count}</span>
                        </button>
                      );
                    })}
                  </div>
                ) : null}

                {showTopMatch && split.topMatch?.locked ? (
                  <section
                    className="sr-top-match ya-locked"
                    aria-label="Top match"
                    data-testid="search-top-match-locked"
                  >
                    <div className="sr-top-match__poster">
                      <PosterArt
                        posterUrl={split.topMatch.poster_url}
                        title={split.topMatch.title}
                        year={split.topMatch.year}
                        itemId={split.topMatch.rating_key || split.topMatch.id}
                      />
                    </div>
                    <div className="sr-top-match__body">
                      <div className="sr-top-match__kicker">Top match · in your library</div>
                      <h2 className="sr-top-match__title">{split.topMatch.title}</h2>
                      <div className="sr-top-match__facts">
                        {[split.topMatch.year, split.topMatch.content_rating]
                          .filter(Boolean)
                          .join(" · ")}
                      </div>
                      <p className="ya-lock-line">
                        <YouthLockMark />
                        {split.topMatch.above_limit_label || "above your limit"}
                      </p>
                      <YouthAskButton
                        ratingKey={split.topMatch.rating_key}
                        ownerName={youthOwnerName}
                      />
                    </div>
                  </section>
                ) : showTopMatch && split.topMatch ? (
                  <section
                    className="sr-top-match"
                    aria-label="Top match"
                    data-testid="search-top-match"
                  >
                    <Link
                      to={titleDetailTo(split.topMatch, location) || "/library"}
                      className="sr-top-match__poster"
                    >
                      <PosterArt
                        posterUrl={split.topMatch.poster_url}
                        title={split.topMatch.title}
                        year={split.topMatch.year}
                        itemId={split.topMatch.rating_key || split.topMatch.id}
                      />
                    </Link>
                    <div className="sr-top-match__body">
                      <div className="sr-top-match__kicker">Top match · in your library</div>
                      <h2
                        className="sr-top-match__title"
                        title={String(split.topMatch.title || "")}
                      >
                        <Link
                          to={titleDetailTo(split.topMatch, location) || "/library"}
                          className="sr-top-match__title-link"
                        >
                          {split.topMatch.title}
                        </Link>
                      </h2>
                      <div className="sr-top-match__facts">{formatResultFacts(split.topMatch)}</div>
                      {split.topMatch.summary ? (
                        <p className="sr-top-match__snippet">
                          <HighlightedText
                            text={extractSnippet(String(split.topMatch.summary), settledQuery, 200)}
                            query={settledQuery}
                          />
                        </p>
                      ) : null}
                      <div className="sr-top-match__actions">
                        {searchWatchHref(split.topMatch) ? (
                          <Link
                            to={searchWatchHref(split.topMatch)!}
                            className="sr-btn sr-btn--primary"
                          >
                            <span className="material-symbols-outlined" aria-hidden="true">
                              play_arrow
                            </span>
                            <span>Play</span>
                          </Link>
                        ) : null}
                      </div>
                    </div>
                  </section>
                ) : null}

                {showTitlesSection ? (
                  <section className="sr-section" aria-labelledby="sr-titles-heading">
                    <div className="sr-section-head">
                      <h2 id="sr-titles-heading" className="sr-section-title">
                        Titles in your library
                      </h2>
                      {scope === "all" && split.titleMatches.length > 7 ? (
                        <button
                          type="button"
                          className="sr-text-btn"
                          onClick={() => setScope("titles")}
                        >
                          See all
                        </button>
                      ) : null}
                    </div>
                    <div className="sr-poster-grid">
                      {gridTitles.map((item, idx) => {
                        const key = searchItemKey(item) || `title-${idx}`;
                        const watched = isItemWatched(item);
                        const progress = itemProgressPercent(item);
                        const sub = [item.year, formatMediaKindLabel(item)]
                          .filter(Boolean)
                          .join(" · ");
                        const locked = Boolean(item.locked);
                        const ownerName = youthOwnerName;
                        if (locked) {
                          return (
                            <article
                              key={key}
                              className="sr-card ya-locked"
                              data-testid="search-locked-card"
                            >
                              <div className="sr-card__link">
                                <div className="sr-card__poster-wrap">
                                  <PosterArt
                                    posterUrl={item.poster_url}
                                    title={item.title}
                                    year={item.year}
                                    itemId={item.rating_key || item.id}
                                  />
                                </div>
                                <div className="sr-card__meta">
                                  <div className="sr-card__title" title={item.title || ""}>
                                    {item.title}
                                  </div>
                                  <div className="sr-card__sub">
                                    {[item.year, item.content_rating].filter(Boolean).join(" · ")}
                                  </div>
                                  <p className="ya-lock-line">
                                    <YouthLockMark />
                                    {item.above_limit_label || "above your limit"}
                                  </p>
                                  <YouthAskButton
                                    ratingKey={item.rating_key}
                                    ownerName={ownerName}
                                  />
                                </div>
                              </div>
                            </article>
                          );
                        }
                        return (
                          <article key={key} className="sr-card">
                            <Link
                              to={titleDetailTo(item, location) || "/library"}
                              className="sr-card__link"
                            >
                              <div className="sr-card__poster-wrap">
                                <PosterArt
                                  posterUrl={item.poster_url}
                                  title={item.title}
                                  year={item.year}
                                  itemId={item.rating_key || item.id}
                                />
                                {watched ? (
                                  <span className="sr-card__watched" aria-label="Watched">
                                    <span className="material-symbols-outlined" aria-hidden="true">
                                      check
                                    </span>
                                  </span>
                                ) : null}
                                {progress > 0 ? (
                                  <span
                                    className="sr-card__progress"
                                    aria-label={`${progress}% watched`}
                                  >
                                    <span
                                      className="sr-card__progress-fill"
                                      style={{ width: `${progress}%` }}
                                    />
                                  </span>
                                ) : null}
                              </div>
                              <div className="sr-card__meta">
                                <div className="sr-card__title" title={item.title || ""}>
                                  {item.title}
                                </div>
                                {sub ? <div className="sr-card__sub">{sub}</div> : null}
                              </div>
                            </Link>
                          </article>
                        );
                      })}
                    </div>
                  </section>
                ) : null}

                {showPlotSection ? (
                  <section className="sr-section" aria-labelledby="sr-plot-heading">
                    <div className="sr-section-head">
                      <h2 id="sr-plot-heading" className="sr-section-title">
                        Matches by plot
                      </h2>
                    </div>
                    <div className="sr-plot-list">
                      {split.plotMatches.map((item, idx) => {
                        const key = searchItemKey(item) || `plot-${idx}`;
                        const snippet = item.summary
                          ? extractSnippet(String(item.summary), settledQuery, 180)
                          : "";
                        if (item.locked) {
                          return (
                            <div
                              key={key}
                              className="sr-plot-row ya-locked"
                              data-testid="search-locked-plot"
                            >
                              <div className="sr-plot-row__poster">
                                <PosterArt
                                  posterUrl={item.poster_url}
                                  title={item.title}
                                  year={item.year}
                                  itemId={item.rating_key || item.id}
                                />
                              </div>
                              <div className="sr-plot-row__body">
                                <div className="sr-plot-row__title">
                                  <span>{item.title}</span>
                                  {item.year ? (
                                    <span className="sr-plot-row__year">({item.year})</span>
                                  ) : null}
                                </div>
                                <p className="ya-lock-line">
                                  <YouthLockMark />
                                  {item.content_rating ? `${item.content_rating} · ` : ""}
                                  {item.above_limit_label || "above your limit"}
                                </p>
                                <YouthAskButton
                                  ratingKey={item.rating_key}
                                  ownerName={youthOwnerName}
                                />
                              </div>
                            </div>
                          );
                        }
                        return (
                          <Link
                            key={key}
                            to={titleDetailTo(item, location) || "/library"}
                            className="sr-plot-row"
                          >
                            <div className="sr-plot-row__poster">
                              <PosterArt
                                posterUrl={item.poster_url}
                                title={item.title}
                                year={item.year}
                                itemId={item.rating_key || item.id}
                              />
                            </div>
                            <div className="sr-plot-row__body">
                              <div className="sr-plot-row__title">
                                <span>{item.title}</span>
                                {item.year ? (
                                  <span className="sr-plot-row__year">({item.year})</span>
                                ) : null}
                              </div>
                              {snippet ? (
                                <p className="sr-plot-row__snippet">
                                  <HighlightedText text={snippet} query={settledQuery} />
                                </p>
                              ) : null}
                            </div>
                          </Link>
                        );
                      })}
                    </div>
                  </section>
                ) : null}

                {!hasLibraryResults ? (
                  <EmptyState
                    title="Nothing in your library"
                    body={`Nothing in your library matches “${settledQuery}”.`}
                    isOwner={userRole === "owner"}
                    testId="search-empty"
                  />
                ) : null}

                {showBeyondSection ? (
                  <SearchBeyondPanel
                    query={settledQuery}
                    hasLibraryResults={hasLibraryResults}
                    beyond={beyond}
                    features={features}
                    userRole={userRole}
                    isYouth={isYouth}
                    multiUserEnabled={multiUserEnabled}
                    autoconfirmAdds={autoconfirmAdds}
                    onSearchBeyond={handleSearchBeyond}
                  />
                ) : null}

                {!hasLibraryResults ? (
                  <div className="sr-empty__curator">
                    <Link
                      to={`/chat?prefill=${encodeURIComponent(settledQuery)}`}
                      className="sr-btn sr-btn--outline"
                    >
                      <span className="material-symbols-outlined" aria-hidden="true">
                        auto_awesome
                      </span>
                      <span>Ask {curatorName}</span>
                    </Link>
                  </div>
                ) : null}
              </>
            )}
          </div>
        )}
      </div>
    </AppShell>
  );
}
