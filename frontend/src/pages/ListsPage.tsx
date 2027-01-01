import { useCallback, useEffect, useMemo, useRef, useState, type FormEvent } from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";
import {
  createCuratedList,
  listCuratedLists,
  listWatchlist,
  removeWatchlistPin,
  type CuratedList,
} from "../api/client";
import PosterArt from "../components/PosterArt";
import { EmptyState, PartError, Skeleton } from "../components/states";
import { useAuthGate } from "../components/UserMenu";
import AppShell from "../layouts/AppShell";
import { libraryShelvesDetailPath } from "../lib/libraryTabs.js";
import {
  filterListsBySource,
  formatCourseProgress,
  formatListCardSubtitle,
  LIST_SOURCE_FILTERS,
  listPreviewPosters,
  type ListSourceFilter,
} from "../lib/listsFormat";
import { libraryWatchTo } from "../lib/theaterPlayer.js";
import { titleDetailPath } from "../lib/titleLinks.js";
import { toast } from "../lib/toast";
import Thumb from "../components/Thumb";

type WatchlistPinItem = {
  id?: string | number;
  media_type?: string;
  tmdb_id?: number | null;
  rating_key?: string | null;
  title?: string;
  year?: number | null;
  poster_url?: string;
  in_library?: boolean;
};

type ListsPageProps = {
  embedded?: boolean;
  /** When true (used on the "My list" tab), show only the Watchlist poster grid. */
  watchlistOnly?: boolean;
  onCountsChange?: (counts: { lists?: number; watchlist?: number }) => void;
};

function PosterStack({ list }: { list: CuratedList }) {
  const posters = listPreviewPosters(list);
  const initial = (list.name || "L").trim().charAt(0).toUpperCase() || "L";
  const slots = [0, 1, 2];
  return (
    <div className="ls-stack" aria-hidden="true">
      {slots.map((idx) => {
        const src = posters[idx];
        return (
          <div className="ls-stack-item" key={idx}>
            <Thumb src={src}><span>{idx === 0 ? initial : ""}</span></Thumb>
          </div>
        );
      })}
    </div>
  );
}

export default function ListsPage({
  embedded = false,
  watchlistOnly = false,
  onCountsChange,
}: ListsPageProps) {
  const navigate = useNavigate();
  const location = useLocation();
  const { isOwner } = useAuthGate();
  const [filter, setFilter] = useState<ListSourceFilter>("all");
  const [lists, setLists] = useState<CuratedList[]>([]);
  const [watchlist, setWatchlist] = useState<WatchlistPinItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  // New list dialog state
  const [newOpen, setNewOpen] = useState(false);
  const [newName, setNewName] = useState("");
  const [newDesc, setNewDesc] = useState("");
  const [newKind, setNewKind] = useState<"playlist" | "course">("playlist");
  const [creating, setCreating] = useState(false);
  const [createError, setCreateError] = useState("");
  const nameInputRef = useRef<HTMLInputElement | null>(null);
  const newBtnRef = useRef<HTMLButtonElement | null>(null);
  const onCountsChangeRef = useRef(onCountsChange);
  useEffect(() => {
    onCountsChangeRef.current = onCountsChange;
  }, [onCountsChange]);

  const loadData = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const [listsRes, wlRes] = await Promise.all([
        watchlistOnly ? Promise.resolve(null) : listCuratedLists(),
        listWatchlist({ enrich: true }),
      ]);
      const loadedLists: CuratedList[] = Array.isArray(listsRes?.items)
        ? listsRes.items
        : Array.isArray(listsRes)
          ? listsRes
          : [];
      const loadedWatchlist: WatchlistPinItem[] = Array.isArray(wlRes?.items)
        ? wlRes.items
        : Array.isArray(wlRes)
          ? wlRes
          : [];
      if (!watchlistOnly) setLists(loadedLists);
      setWatchlist(loadedWatchlist);
      onCountsChangeRef.current?.({
        lists: watchlistOnly ? undefined : loadedLists.length,
        watchlist: loadedWatchlist.length,
      });
    } catch (err) {
      setError((err as { message?: string })?.message || "Could not load your lists.");
    } finally {
      setLoading(false);
    }
  }, [watchlistOnly]);

  useEffect(() => {
    void loadData();
  }, [loadData]);

  useEffect(() => {
    if (!newOpen) return;
    const timer = window.setTimeout(() => nameInputRef.current?.focus(), 0);
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        event.preventDefault();
        setNewOpen(false);
        newBtnRef.current?.focus();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => {
      window.clearTimeout(timer);
      window.removeEventListener("keydown", onKey);
    };
  }, [newOpen]);

  const filteredLists = useMemo(() => filterListsBySource(lists, filter), [lists, filter]);

  async function handleCreateList(event: FormEvent) {
    event.preventDefault();
    const trimmed = newName.trim();
    if (!trimmed) {
      setCreateError("Give your list a name.");
      nameInputRef.current?.focus();
      return;
    }
    setCreating(true);
    setCreateError("");
    try {
      const created = (await createCuratedList({
        name: trimmed,
        description: newDesc.trim(),
        list_kind: newKind,
      })) as CuratedList;
      setLists((prev) => [created, ...prev]);
      onCountsChangeRef.current?.({ lists: lists.length + 1 });
      setNewOpen(false);
      setNewName("");
      setNewDesc("");
      setNewKind("playlist");
      toast({ text: `Created “${created.name}”`, tone: "success" });
      if (created?.id) {
        navigate(libraryShelvesDetailPath(created.id));
      }
    } catch (err) {
      setCreateError((err as { message?: string })?.message || "Could not create list.");
    } finally {
      setCreating(false);
    }
  }

  async function handleRemoveWatchlist(pin: WatchlistPinItem) {
    if (pin.id == null) return;
    const prev = watchlist;
    const next = prev.filter((item) => item.id !== pin.id);
    setWatchlist(next);
    onCountsChangeRef.current?.({ watchlist: next.length });
    try {
      await removeWatchlistPin(pin.id);
      toast({ text: `Removed “${pin.title || "Title"}” from watchlist`, tone: "info" });
    } catch (err) {
      setWatchlist(prev);
      onCountsChangeRef.current?.({ watchlist: prev.length });
      toast({
        text: (err as { message?: string })?.message || "Could not remove from watchlist.",
        tone: "error",
      });
    }
  }

  const content = (
    <div className="ls-home" data-testid="lists-home-new">
      {error ? (
        <PartError cause={error} isOwner={Boolean(isOwner)} onRetry={() => void loadData()} testId="lists-error" />
      ) : null}

      {!watchlistOnly ? (
        <section aria-label="Lists" data-testid="lists-section">
          <div className="ls-bar">
            <div className="ls-seg" role="group" aria-label="Filter lists by source" data-testid="lists-source-filter">
              {LIST_SOURCE_FILTERS.map((opt) => {
                const active = filter === opt.id;
                return (
                  <button
                    key={opt.id}
                    type="button"
                    className={`ls-seg-btn${active ? " is-on" : ""}`}
                    aria-pressed={active}
                    data-testid={`lists-filter-${opt.id}`}
                    onClick={() => setFilter(opt.id)}
                  >
                    {opt.label}
                  </button>
                );
              })}
            </div>

            <button
              ref={newBtnRef}
              type="button"
              className="ls-btn ls-btn-primary"
              data-testid="lists-new-button"
              onClick={() => {
                setCreateError("");
                setNewOpen(true);
              }}
            >
              <span className="material-symbols-outlined" aria-hidden="true">
                add
              </span>
              New list
            </button>
          </div>

          <div style={{ marginTop: "var(--space-5)" }}>
            {loading ? (
              <Skeleton kind="row" count={4} testId="lists-loading" label="Loading lists" />
            ) : filteredLists.length === 0 ? (
              <div data-testid="lists-empty">
                <EmptyState
                  title="No lists here"
                  body={
                    filter === "all"
                      ? "No lists yet. Group titles for a weekend marathon, a theme night, or a course."
                      : filter === "shared"
                        ? "Nobody in your household has shared a list with you yet."
                        : filter === "curator"
                          ? "No curator lists saved yet."
                          : filter === "courses"
                            ? "No courses yet. Ask the Curator to build one around a director, a genre or a question."
                            : "You haven't created any lists yet."
                  }
                  isOwner={Boolean(isOwner)}
                  actionLabel={filter === "all" || filter === "mine" ? "Create your first list" : undefined}
                  onAction={
                    filter === "all" || filter === "mine"
                      ? () => {
                          setCreateError("");
                          setNewOpen(true);
                        }
                      : undefined
                  }
                  testId="lists-empty-kit"
                />
              </div>
            ) : (
              <div className="ls-grid" data-testid="lists-card-grid">
                {filteredLists.map((list) => {
                  const courseProgress = formatCourseProgress(list);
                  const next = list.list_kind === "course" ? list.next_item : null;
                  const continueTo =
                    next?.rating_key && next.in_library !== false
                      ? libraryWatchTo(String(next.rating_key), location)
                      : null;
                  return (
                    <div key={list.id} className="ls-card-wrap">
                      <Link
                        to={libraryShelvesDetailPath(list.id)}
                        className="ls-card"
                        data-testid={`list-card-${list.id}`}
                      >
                        <PosterStack list={list} />
                        <h3 className="ls-card-title">{list.name}</h3>
                        <p className="ls-card-meta">{formatListCardSubtitle(list)}</p>
                        {courseProgress ? (
                          <p className="ls-card-meta ls-card-progress" data-testid="list-card-course-progress">
                            {courseProgress}
                          </p>
                        ) : null}
                      </Link>
                      {continueTo ? (
                        <Link
                          to={continueTo}
                          className="ls-btn ls-btn-sm ls-card-continue"
                          data-testid="list-card-course-continue"
                          aria-label={`Continue ${list.name}: ${next?.title || ""}`}
                        >
                          <span className="material-symbols-outlined" aria-hidden="true">
                            play_arrow
                          </span>
                          {Number(list.watched_count || 0) > 0 || Number(list.in_progress_count || 0) > 0
                            ? "Continue"
                            : "Start"}
                        </Link>
                      ) : null}
                    </div>
                  );
                })}
              </div>
            )}
          </div>
        </section>
      ) : null}

      <section aria-labelledby="ls-watchlist-heading" data-testid="watchlist-section">
        <div className="ls-section-head">
          <h2 id="ls-watchlist-heading" className="ls-section-title">
            Watchlist
            <span className="ls-section-count">{watchlist.length}</span>
          </h2>
          {watchlistOnly ? (
            <Link to="/library?tab=shelves" className="ls-btn ls-btn-sm">
              View lists
            </Link>
          ) : null}
        </div>

        {loading ? (
          <Skeleton kind="card" count={6} testId="watchlist-loading" label="Loading watchlist" />
        ) : watchlist.length === 0 ? (
          <EmptyState
            title="Watchlist is empty"
            body="Nothing pinned to your watchlist yet. Pin titles from Library or Explore to keep them handy."
            isOwner={Boolean(isOwner)}
            testId="watchlist-empty"
          />
        ) : (
          <div className="ls-wl-grid" data-testid="watchlist-poster-grid">
            {watchlist.map((pin) => {
              const title = String(pin.title || "Untitled");
              const href = titleDetailPath(pin as any) || "/library";
              const poster = String(pin.poster_url || "").trim();
              const subParts = [pin.year ? String(pin.year) : "", pin.media_type === "show" ? "Series" : "Film"].filter(
                Boolean,
              );
              return (
                <article
                  key={String(pin.id ?? `${pin.media_type}-${pin.tmdb_id}-${title}`)}
                  className="ls-wl-card"
                  data-testid="watchlist-poster-card"
                >
                  <Link to={href} className="ls-wl-link">
                    <div className="ls-wl-poster">
                      <PosterArt
                        posterUrl={poster}
                        title={title}
                        year={pin.year}
                        itemId={pin.id ?? pin.tmdb_id ?? pin.rating_key}
                      />
                    </div>
                    <div className="ls-wl-name" title={title}>
                      {title}
                    </div>
                    {subParts.length > 0 ? <div className="ls-wl-sub">{subParts.join(" · ")}</div> : null}
                  </Link>
                  {pin.id != null ? (
                    <button
                      type="button"
                      className="ls-wl-remove"
                      aria-label={`Remove ${title} from watchlist`}
                      title="Remove from watchlist"
                      onClick={() => void handleRemoveWatchlist(pin)}
                    >
                      <span className="material-symbols-outlined" aria-hidden="true">
                        close
                      </span>
                    </button>
                  ) : null}
                </article>
              );
            })}
          </div>
        )}
      </section>

      {newOpen ? (
        <div
          className="recommend-modal-backdrop confirm-modal-backdrop"
          data-testid="new-list-modal-backdrop"
          onClick={() => {
            setNewOpen(false);
            newBtnRef.current?.focus();
          }}
        >
          <div
            className="recommend-modal confirm-modal"
            role="dialog"
            aria-modal="true"
            aria-labelledby="new-list-modal-title"
            data-testid="new-list-modal"
            onClick={(event) => event.stopPropagation()}
          >
            <div className="recommend-modal-header">
              <h2 id="new-list-modal-title" className="confirm-modal-title">
                New list
              </h2>
            </div>

            <form className="ls-modal-form" onSubmit={handleCreateList}>
              <div className="ls-field">
                <label htmlFor="ls-new-name">Name</label>
                <input
                  ref={nameInputRef}
                  id="ls-new-name"
                  className="ls-input"
                  type="text"
                  maxLength={120}
                  placeholder="Rainy Sunday marathon"
                  value={newName}
                  onChange={(e) => setNewName(e.target.value)}
                  required
                />
              </div>

              <div className="ls-field">
                <label htmlFor="ls-new-desc">Description (optional)</label>
                <textarea
                  id="ls-new-desc"
                  className="ls-textarea"
                  maxLength={600}
                  placeholder="A short note about why these titles belong together"
                  value={newDesc}
                  onChange={(e) => setNewDesc(e.target.value)}
                />
              </div>

              {isOwner ? (
                <div className="ls-field">
                  <label htmlFor="ls-new-kind">Kind</label>
                  <select
                    id="ls-new-kind"
                    className="ls-select"
                    value={newKind}
                    onChange={(e) => setNewKind(e.target.value === "course" ? "course" : "playlist")}
                  >
                    <option value="playlist">List</option>
                    <option value="course">Course (ordered steps with notes)</option>
                  </select>
                </div>
              ) : null}

              {createError ? (
                <p className="ls-modal-error" role="alert">
                  {createError}
                </p>
              ) : null}

              <div className="ls-modal-actions">
                <button
                  type="button"
                  className="ls-btn"
                  onClick={() => {
                    setNewOpen(false);
                    newBtnRef.current?.focus();
                  }}
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  className="ls-btn ls-btn-primary"
                  disabled={creating}
                  data-testid="new-list-submit"
                >
                  {creating ? "Creating…" : "Create list"}
                </button>
              </div>
            </form>
          </div>
        </div>
      ) : null}
    </div>
  );

  if (embedded) return content;

  return (
    <AppShell className="app-root" testId="lists-page" variant="topbar" eyebrow="Your collection" title="Lists & Watchlist" mainLandmark>
      <div className="ls-standalone">{content}</div>
    </AppShell>
  );
}
