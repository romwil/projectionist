import { useCallback, useEffect, useMemo, useRef, useState, type TouchEvent } from "react";
import { Link, useParams } from "react-router-dom";
import {
  addCuratedListItem,
  createCuratedList,
  getAuthMe,
  getYearInReview,
  type YearInReviewCards,
  type YearInReviewResponse,
  type YearInReviewTitleEntry,
} from "../api/client";
import BrandLamp from "../components/BrandLamp";
import KitIcon from "../components/kit/KitIcon";
import Poster from "../components/Poster";
import { useAuthGate } from "../components/UserMenu";
import { titleDetailPath } from "../lib/titleLinks";
import { toast } from "../lib/toast";
import {
  YIR_CARD_TITLES,
  buildCardShareData,
  clampCardIndex,
  detectSwipeDirection,
  getAvailableYirCardIds,
  resolveYearInReviewYear,
  yirPath,
  type YearInReviewCardId,
} from "../lib/yearInReview.js";
import { exportYearInReviewCardPng } from "../lib/yearInReviewShare";

function TitleLinkWrapper({
  item,
  className,
  children,
}: {
  item: {
    rating_key?: string | null;
    tmdb_id?: number | null;
    tvdb_id?: number | null;
    media_type?: string;
    title?: string;
  };
  className?: string;
  children: React.ReactNode;
}) {
  const path = titleDetailPath(item);
  if (!path) {
    return <div className={className}>{children}</div>;
  }
  return (
    <Link to={path} className={`yir-poster-link${className ? ` ${className}` : ""}`}>
      {children}
    </Link>
  );
}

function formatTitleSubmeta(item: YearInReviewTitleEntry): string {
  const parts: string[] = [];
  if (item.year) parts.push(String(item.year));
  if (item.stars) parts.push(`${item.stars}★`);
  else if (item.minutes && item.minutes > 0) parts.push(`${item.minutes} min`);
  else if (item.completions && item.completions > 1) parts.push(`${item.completions} plays`);
  return parts.join(" · ");
}

function formatGenreDelta(
  prevRank: number | null,
  currentRank: number,
  prevCount: number,
): string {
  if (prevRank === null) return "New this year";
  const diff = prevRank - currentRank;
  if (diff > 0) return `Up ${diff} from #${prevRank}`;
  if (diff < 0) return `Down ${Math.abs(diff)} from #${prevRank}`;
  if (prevCount > 0) return `Held #${currentRank}`;
  return "Steady";
}

export default function YearInReviewPage() {
  const { year: yearParam } = useParams();
  const resolvedYear = resolveYearInReviewYear(yearParam);
  const { authReady, role } = useAuthGate();
  const [userName, setUserName] = useState<string>("");
  const [effectiveRole, setEffectiveRole] = useState<string>("");
  const [payload, setPayload] = useState<YearInReviewResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [cardIndex, setCardIndex] = useState(0);
  const [savingCard, setSavingCard] = useState(false);
  const [addingList, setAddingList] = useState(false);
  const [createdListId, setCreatedListId] = useState<string | null>(null);

  const touchStartRef = useRef<{ x: number; y: number } | null>(null);

  useEffect(() => {
    if (!authReady) return undefined;
    let cancelled = false;
    getAuthMe()
      .then((me) => {
        if (cancelled) return;
        const u = me?.user;
        const name = String(u?.preferred_name || u?.display_name || "").trim();
        setUserName(name);
        setEffectiveRole(String(u?.role || role || "").toLowerCase());
      })
      .catch(() => {
        if (cancelled) return;
        setEffectiveRole(String(role || "").toLowerCase());
      });
    return () => {
      cancelled = true;
    };
  }, [authReady, role]);

  useEffect(() => {
    if (!authReady) return undefined;
    const activeRole = effectiveRole || String(role || "").toLowerCase();
    if (activeRole === "guest") {
      setLoading(false);
      setPayload(null);
      setError("Year in Review is for household members — ask the owner for an invite.");
      return undefined;
    }
    if (resolvedYear === null) {
      setLoading(false);
      setPayload(null);
      setError("That year doesn’t look right.");
      return undefined;
    }
    let cancelled = false;
    setLoading(true);
    setError(null);
    getYearInReview(resolvedYear)
      .then((data) => {
        if (cancelled) return;
        setPayload(data || null);
        setCardIndex(0);
        setLoading(false);
      })
      .catch((err) => {
        if (cancelled) return;
        if (err?.status === 404) {
          setPayload({
            year: resolvedYear,
            status: "empty",
            available: true,
            cards: null,
          });
          setError(null);
        } else if (err?.status === 403) {
          setPayload(null);
          setError("Year in Review is for household members — ask the owner for an invite.");
        } else {
          setPayload(null);
          setError(err?.message || "Year in Review isn’t available right now.");
        }
        setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [authReady, effectiveRole, role, resolvedYear]);

  const cards: YearInReviewCards | null = payload?.cards ?? null;
  const visibleCardIds = useMemo(() => getAvailableYirCardIds(cards), [cards]);
  const totalCards = visibleCardIds.length;
  const safeCardIndex = totalCards > 0 ? clampCardIndex(cardIndex, totalCards) : 0;
  const activeCardId: YearInReviewCardId = visibleCardIds[safeCardIndex] || "overview";
  const displayYear = payload?.year ?? resolvedYear ?? new Date().getUTCFullYear();
  const memberLabel = String(payload?.member_name || userName || "You").trim();
  const hasDeck = Boolean(
    !loading &&
      !error &&
      cards &&
      totalCards > 0 &&
      (payload?.status === "ready" || payload?.status === "tease"),
  );

  const goPrev = useCallback(() => {
    setCardIndex((prev) => clampCardIndex(prev - 1, totalCards));
  }, [totalCards]);

  const goNext = useCallback(() => {
    setCardIndex((prev) => clampCardIndex(prev + 1, totalCards));
  }, [totalCards]);

  const goToCard = useCallback(
    (idx: number) => {
      setCardIndex(clampCardIndex(idx, totalCards));
    },
    [totalCards],
  );

  useEffect(() => {
    if (!hasDeck) return undefined;
    function onKeyDown(event: KeyboardEvent) {
      if (event.metaKey || event.ctrlKey || event.altKey) return;
      const target = event.target as HTMLElement | null;
      const tag = target?.tagName?.toLowerCase();
      if (tag === "input" || tag === "textarea" || tag === "select" || target?.isContentEditable) {
        return;
      }
      if (event.key === "ArrowRight") {
        event.preventDefault();
        goNext();
      } else if (event.key === "ArrowLeft") {
        event.preventDefault();
        goPrev();
      } else if (event.key === "Home") {
        event.preventDefault();
        goToCard(0);
      } else if (event.key === "End") {
        event.preventDefault();
        goToCard(totalCards - 1);
      }
    }
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [hasDeck, goNext, goPrev, goToCard, totalCards]);

  const handleTouchStart = useCallback((event: TouchEvent<HTMLElement>) => {
    const touch = event.changedTouches[0];
    if (!touch) return;
    touchStartRef.current = { x: touch.clientX, y: touch.clientY };
  }, []);

  const handleTouchEnd = useCallback(
    (event: TouchEvent<HTMLElement>) => {
      if (!hasDeck || !touchStartRef.current) return;
      const touch = event.changedTouches[0];
      if (!touch) return;
      const dx = touch.clientX - touchStartRef.current.x;
      const dy = touch.clientY - touchStartRef.current.y;
      touchStartRef.current = null;
      const dir = detectSwipeDirection(dx, dy);
      if (dir === "next") goNext();
      else if (dir === "prev") goPrev();
    },
    [hasDeck, goNext, goPrev],
  );

  const handleAddAllToList = useCallback(
    async (recs: Array<any>) => {
      if (addingList || createdListId || !recs.length) return;
      const topThree = recs.slice(0, 3);
      setAddingList(true);
      try {
        const listTitle = `Next year (${displayYear + 1})`;
        const created = await createCuratedList({
          title: listTitle,
          description: `Saved from ${displayYear} Year in Review.`,
          visibility: "private",
        });
        const listId = String(created?.id || created?.list?.id || "").trim();
        if (!listId) {
          throw new Error("Could not create list.");
        }
        for (const rec of topThree) {
          await addCuratedListItem(listId, {
            title: rec.title,
            media_type: rec.media_type || "movie",
            year: rec.year ?? undefined,
            rating_key: rec.rating_key || undefined,
            tmdb_id: rec.tmdb_id ?? undefined,
            note: rec.reason || undefined,
          });
        }
        setCreatedListId(listId);
        toast({
          text: `Added ${topThree.length} titles to ${listTitle}.`,
          tone: "success",
          testId: "yir-list-toast",
        });
      } catch {
        toast({
          text: "Couldn’t add those titles to a list right now.",
          tone: "error",
          testId: "yir-list-toast",
        });
      } finally {
        setAddingList(false);
      }
    },
    [addingList, createdListId, displayYear],
  );

  const handleSaveCard = useCallback(async () => {
    if (!cards || savingCard) return;
    setSavingCard(true);
    try {
      const shareData = buildCardShareData(activeCardId, cards, displayYear, memberLabel);
      const res = await exportYearInReviewCardPng(shareData);
      if (res.ok) {
        toast({
          text: `Saved card ${safeCardIndex + 1} of ${totalCards} as PNG.`,
          tone: "success",
          testId: "yir-share-toast",
        });
      } else {
        toast({
          text: "Couldn’t create the image on this device.",
          tone: "error",
          testId: "yir-share-toast",
        });
      }
    } catch {
      toast({
        text: "Couldn’t create the image on this device.",
        tone: "error",
        testId: "yir-share-toast",
      });
    } finally {
      setSavingCard(false);
    }
  }, [activeCardId, cards, displayYear, memberLabel, safeCardIndex, savingCard, totalCards]);

  const renderTopBar = () => (
    <header className="yir-top">
      <Link to="/explore" className="yir-top-brand" aria-label="Projectionist home">
        <span className="yir-top-mark" aria-hidden="true">
          <BrandLamp pulse="idle" />
        </span>
        <span>Projectionist</span>
      </Link>
      <div className="yir-top-end">
        <span className="yir-meta-crumb" data-testid="yir-meta-crumb">
          {hasDeck
            ? `${displayYear} · ${memberLabel} · ${safeCardIndex + 1} of ${totalCards}`
            : `${displayYear} · ${memberLabel}`}
        </span>
        {hasDeck ? (
          <button
            type="button"
            className="yir-top-btn"
            onClick={handleSaveCard}
            disabled={savingCard}
            data-testid="yir-save-card"
          >
            <span className="material-symbols-outlined" aria-hidden="true">
              download
            </span>
            <span>{savingCard ? "Saving…" : "Save card"}</span>
          </button>
        ) : null}
        <Link
          to="/explore"
          className="yir-top-btn yir-top-btn--icon"
          aria-label="Close Year in Review"
          data-testid="yir-close"
        >
          <span className="material-symbols-outlined" aria-hidden="true">
            close
          </span>
        </Link>
      </div>
    </header>
  );

  const renderCard = (data: YearInReviewCards) => {
    if (activeCardId === "overview") {
      const ov = data.overview;
      const posters = Array.isArray(ov.top_posters) ? ov.top_posters.slice(0, 3) : [];
      return (
        <section
          className="yir-card-stage"
          aria-label={`Card 1 of 6: ${YIR_CARD_TITLES.overview}`}
          data-testid="yir-card-overview"
        >
          <p className="yir-eyebrow">Your year at the pictures</p>
          <h1 className="yir-big" data-testid="yir-headline">
            {ov.hours_label} hours,
            <br />
            <em>{ov.headline_accent}</em>
          </h1>

          <div
            className={`yir-stats${ov.live_nights > 0 ? "" : " yir-stats--3"}`}
            data-testid="yir-overview-stats"
          >
            <div className="yir-stat">
              <div className="yir-stat-v">{ov.hours_label}</div>
              <div className="yir-stat-l">Hours</div>
            </div>
            <div className="yir-stat">
              <div className="yir-stat-v">{ov.titles_finished}</div>
              <div className="yir-stat-l">Titles finished</div>
            </div>
            <div className="yir-stat">
              <div className="yir-stat-v">{ov.favorite_year_label}</div>
              <div className="yir-stat-l">Favourite year</div>
            </div>
            {ov.live_nights > 0 ? (
              <div className="yir-stat">
                <div className="yir-stat-v">{ov.live_nights}</div>
                <div className="yir-stat-l">Live nights</div>
              </div>
            ) : null}
          </div>

          <div className="yir-letter">
            <p className="yir-quote" data-testid="yir-curator-quote">
              <span className="yir-quote-text">“{ov.curator_quote}”</span>
              {ov.curator_name ? (
                <span className="yir-quote-attr">— {ov.curator_name}</span>
              ) : null}
            </p>
            {posters.length > 0 ? (
              <div className="yir-overview-posters" data-testid="yir-overview-posters">
                {posters.map((item, idx) => (
                  <TitleLinkWrapper
                    key={`${item.rating_key || item.tmdb_id || item.title}-${idx}`}
                    item={item}
                    className="yir-overview-poster-slot"
                  >
                    <Poster
                      src={item.poster_url}
                      title={item.title}
                      year={item.year}
                      itemId={item.rating_key || item.tmdb_id || item.title}
                    />
                  </TitleLinkWrapper>
                ))}
              </div>
            ) : null}
          </div>
        </section>
      );
    }

    if (activeCardId === "top_titles") {
      const tt = data.top_titles;
      const items = Array.isArray(tt.items) ? tt.items.slice(0, 5) : [];
      return (
        <section
          className="yir-card-stage"
          aria-label={`Card ${safeCardIndex + 1} of ${totalCards}: ${YIR_CARD_TITLES.top_titles}`}
          data-testid="yir-card-top-titles"
        >
          <p className="yir-eyebrow">The ones you kept coming back to</p>
          <h1 className="yir-big yir-big--compact" data-testid="yir-headline">
            {tt.headline},
            <br />
            <em>{tt.headline_accent}</em>
          </h1>
          {tt.subtitle ? <p className="yir-subtitle">{tt.subtitle}</p> : null}

          <div className="yir-stats yir-stats--3">
            <div className="yir-stat">
              <div className="yir-stat-v">{tt.total_movies}</div>
              <div className="yir-stat-l">Movies finished</div>
            </div>
            <div className="yir-stat">
              <div className="yir-stat-v">{tt.total_episodes}</div>
              <div className="yir-stat-l">Episodes watched</div>
            </div>
            <div className="yir-stat">
              <div className="yir-stat-v">{tt.rewatch_count}</div>
              <div className="yir-stat-l">Revisits</div>
            </div>
          </div>

          {items.length > 0 ? (
            <div className="yir-top5-grid" data-testid="yir-top-titles-grid">
              {items.map((item, idx) => (
                <TitleLinkWrapper
                  key={`${item.rating_key || item.tmdb_id || item.title}-${idx}`}
                  item={item}
                  className="yir-title-tile"
                >
                  <span className="yir-top5-rank" aria-hidden="true">
                    {idx + 1}
                  </span>
                  <Poster
                    src={item.poster_url}
                    title={item.title}
                    year={item.year}
                    itemId={item.rating_key || item.tmdb_id || item.title}
                  />
                  <span className="yir-title-name">{item.title}</span>
                  {formatTitleSubmeta(item) ? (
                    <span className="yir-title-meta">{formatTitleSubmeta(item)}</span>
                  ) : null}
                </TitleLinkWrapper>
              ))}
            </div>
          ) : null}
        </section>
      );
    }

    if (activeCardId === "genre_shift") {
      const gs = data.genre_shift;
      const genres = Array.isArray(gs.genres) ? gs.genres.slice(0, 5) : [];
      return (
        <section
          className="yir-card-stage"
          aria-label={`Card ${safeCardIndex + 1} of ${totalCards}: ${YIR_CARD_TITLES.genre_shift}`}
          data-testid="yir-card-genre-shift"
        >
          <p className="yir-eyebrow">What you were into</p>
          <h1 className="yir-big yir-big--compact" data-testid="yir-headline">
            {gs.top_genre || "Every corner"},
            <br />
            <em>{gs.genre_change}</em>
          </h1>

          <div className="yir-genre-layout">
            <ul className="yir-genre-list" data-testid="yir-genre-bars">
              {genres.length > 0 ? (
                genres.map((g, idx) => {
                  const prevRank = (g as any).prev_rank ?? (g as any).previous_rank ?? null;
                  const prevCount = (g as any).prev_count ?? (g as any).previous_count ?? 0;
                  const isRising = prevRank === null || prevRank > idx + 1;
                  return (
                    <li key={g.name} className="yir-genre-row">
                      <div className="yir-genre-row-head">
                        <span className="yir-genre-name">
                          {idx + 1}. {g.name}
                        </span>
                        <span className="yir-genre-meta">
                          {g.count} {g.count === 1 ? "title" : "titles"} · {g.share_pct}% ·{" "}
                          {formatGenreDelta(prevRank, idx + 1, prevCount)}
                        </span>
                      </div>
                      <div className="yir-genre-track" aria-hidden="true">
                        <div
                          className={`yir-genre-fill${idx === 0 || isRising ? " yir-genre-fill--top yir-genre-fill--up" : ""}`}
                          style={{ width: `${Math.max(6, Math.min(100, g.share_pct))}%` }}
                        />
                      </div>
                    </li>
                  );
                })
              ) : (
                <li className="yir-genre-row">
                  <span className="yir-genre-meta">
                    Watch a few more tagged titles to see how your genres shift year to year.
                  </span>
                </li>
              )}
            </ul>

            <div className="yir-stats" style={{ gridTemplateColumns: "1fr", marginTop: 0 }}>
              <div className="yir-stat">
                <div className="yir-stat-v">{gs.top_genre_count}</div>
                <div className="yir-stat-l">
                  {gs.top_genre ? `${gs.top_genre} finishes` : "Top genre finishes"}
                </div>
              </div>
              <div className="yir-stat">
                <div className="yir-stat-v">{gs.previous_top_genre || "—"}</div>
                <div className="yir-stat-l">Last year’s #1 genre</div>
              </div>
            </div>
          </div>
        </section>
      );
    }

    if (activeCardId === "live_nights") {
      const ln = data.live_nights;
      return (
        <section
          className="yir-card-stage"
          aria-label={`Card 4 of 6: ${YIR_CARD_TITLES.live_nights}`}
          data-testid="yir-card-live-nights"
        >
          <p className="yir-eyebrow">Live nights</p>
          <h1 className="yir-big yir-big--compact" data-testid="yir-headline">
            {ln.live_nights} {ln.live_nights === 1 ? "night" : "nights"},
            <br />
            <em>{ln.headline_accent}</em>
          </h1>

          <div className={`yir-stats ${ln.live_hours > 0 ? "yir-stats--3" : "yir-stats--2"}`}>
            <div className="yir-stat">
              <div className="yir-stat-v">{ln.live_nights}</div>
              <div className="yir-stat-l">Live nights</div>
            </div>
            {ln.live_hours > 0 ? (
              <div className="yir-stat">
                <div className="yir-stat-v">{ln.live_hours}</div>
                <div className="yir-stat-l">Hours on Live</div>
              </div>
            ) : null}
            <div className="yir-stat">
              <div className="yir-stat-v">{ln.top_channel || "—"}</div>
              <div className="yir-stat-l">Top channel</div>
            </div>
          </div>

          <div className="yir-note-panel">
            <p className="yir-quote">
              <span className="yir-quote-text">{ln.note}</span>
            </p>
            <Link to="/live" className="yir-top-btn">
              <span className="material-symbols-outlined" aria-hidden="true">
                live_tv
              </span>
              <span>Open Live</span>
            </Link>
          </div>
        </section>
      );
    }

    if (activeCardId === "household_together") {
      const hh = data.household_together;
      return (
        <section
          className="yir-card-stage"
          aria-label={`Card 5 of 6: ${YIR_CARD_TITLES.household_together}`}
          data-testid="yir-card-household"
        >
          <p className="yir-eyebrow">The household together</p>
          <h1 className="yir-big yir-big--compact" data-testid="yir-headline">
            {hh.household_hours} hours,
            <br />
            <em>under one roof.</em>
          </h1>

          <div className="yir-stats">
            <div className="yir-stat">
              <div className="yir-stat-v">{hh.household_hours}</div>
              <div className="yir-stat-l">Household hours</div>
            </div>
            <div className="yir-stat">
              <div className="yir-stat-v">{hh.household_titles_count}</div>
              <div className="yir-stat-l">Titles finished</div>
            </div>
            <div className="yir-stat">
              <div className="yir-stat-v">{hh.together_nights}</div>
              <div className="yir-stat-l">Together nights</div>
            </div>
            <div className="yir-stat">
              <div className="yir-stat-v">{hh.active_members_count}</div>
              <div className="yir-stat-l">Active members</div>
            </div>
          </div>

          <div className="yir-note-panel">
            <p className="yir-quote">
              <span className="yir-quote-text">{hh.note}</span>
            </p>
            <span className="yir-privacy-badge" data-testid="yir-privacy-badge">
              <span className="material-symbols-outlined" aria-hidden="true">
                lock
              </span>
              <span>No other member’s titles shown</span>
            </span>
          </div>
        </section>
      );
    }

    const ny = data.next_year;
    const recs = Array.isArray(ny.recommendations) ? ny.recommendations.slice(0, 3) : [];
    return (
      <section
        className="yir-card-stage"
        aria-label={`Card ${safeCardIndex + 1} of ${totalCards}: ${YIR_CARD_TITLES.next_year}`}
        data-testid="yir-card-next-year"
      >
        <p className="yir-eyebrow">Next year, try…</p>
        <h1 className="yir-big yir-big--compact" data-testid="yir-headline">
          Waiting
          <br />
          <em>{ny.headline_accent}</em>
        </h1>
        {ny.subtitle ? <p className="yir-subtitle">{ny.subtitle}</p> : null}

        {recs.length > 0 ? (
          <>
            <div className="yir-recs-grid yir-recs-grid--three" data-testid="yir-next-year-recs">
              {recs.map((rec, idx) => (
                <TitleLinkWrapper
                  key={`${rec.rating_key || rec.tmdb_id || rec.title}-${idx}`}
                  item={rec}
                  className="yir-rec-card"
                >
                  <Poster
                    src={rec.poster_url}
                    title={rec.title}
                    year={rec.year}
                    itemId={rec.rating_key || rec.tmdb_id || rec.title}
                  />
                  <span className="yir-title-name">{rec.title}</span>
                  <span className="yir-title-meta">
                    {[rec.year, rec.runtime_minutes ? `${rec.runtime_minutes} min` : null]
                      .filter(Boolean)
                      .join(" · ")}
                  </span>
                  {rec.reason ? (
                    <span className="yir-rec-reason yir-rec-reason--quote">{rec.reason}</span>
                  ) : null}
                  {Array.isArray(rec.genres) && rec.genres.length > 0 ? (
                    <div className="yir-rec-tags">
                      {rec.genres.slice(0, 2).map((genre) => (
                        <span key={genre} className="yir-rec-tag">
                          {genre}
                        </span>
                      ))}
                    </div>
                  ) : null}
                </TitleLinkWrapper>
              ))}
            </div>
            <div className="yir-next-year-actions">
              {createdListId ? (
                <Link
                  to={`/lists/${createdListId}`}
                  className="yir-top-btn yir-top-btn--primary"
                  data-testid="yir-open-created-list"
                >
                  <span className="material-symbols-outlined" aria-hidden="true">
                    playlist_add_check
                  </span>
                  <span>View list</span>
                </Link>
              ) : (
                <button
                  type="button"
                  className="yir-top-btn yir-top-btn--primary"
                  onClick={() => void handleAddAllToList(recs)}
                  disabled={addingList}
                  data-testid="yir-add-all-to-list"
                >
                  <KitIcon name="playlist_add" size={18} />
                  <span>
                    {addingList
                      ? "Adding…"
                      : recs.length === 3
                        ? "Add all three to a list"
                        : `Add ${recs.length === 1 ? "this" : `all ${recs.length}`} to a list`}
                  </span>
                </button>
              )}
            </div>
          </>
        ) : (
          <div className="yir-note-panel">
            <p className="yir-quote">
              <span className="yir-quote-text">
                You’ve made a serious dent in the shelf — head to Explore whenever you want a fresh
                pick.
              </span>
            </p>
            <Link to="/explore" className="yir-top-btn yir-top-btn--primary">
              <span>Browse Explore</span>
              <span className="material-symbols-outlined" aria-hidden="true">
                arrow_forward
              </span>
            </Link>
          </div>
        )}
      </section>
    );
  };

  return (
    <main
      id="main-content"
      className="yir-showcase"
      data-testid="year-in-review-page"
      onTouchStart={handleTouchStart}
      onTouchEnd={handleTouchEnd}
    >
      <div className="yir-showcase-inner">
        {renderTopBar()}

        {loading ? (
          <section
            className="yir-card-stage"
            aria-busy="true"
            aria-label="Loading your year…"
            data-testid="yir-loading"
          >
            <h1 className="sr-only">Loading your year…</h1>
            <div className="yir-skel-bar yir-skel-eyebrow" />
            <div className="yir-skel-bar yir-skel-title" />
            <div className="yir-skel-bar yir-skel-title--short" />
            <div className="yir-stats">
              <div className="yir-skel-bar yir-skel-stat" />
              <div className="yir-skel-bar yir-skel-stat" />
              <div className="yir-skel-bar yir-skel-stat" />
              <div className="yir-skel-bar yir-skel-stat" />
            </div>
          </section>
        ) : error ? (
          <section className="yir-card-stage" data-testid="yir-error">
            <div className="yir-state-card">
              <p className="yir-eyebrow">Year in review</p>
              <h1 className="yir-big yir-big--compact">Not available right now.</h1>
              <p className="yir-subtitle">{error}</p>
              <div className="yir-state-actions">
                <Link to="/explore" className="yir-top-btn yir-top-btn--primary">
                  <span>Back to Explore</span>
                </Link>
              </div>
            </div>
          </section>
        ) : payload?.status === "not_open_yet" ? (
          <section className="yir-card-stage" data-testid="yir-not-open">
            <div className="yir-state-card">
              <p className="yir-eyebrow">Opens December 1</p>
              <h1 className="yir-big yir-big--compact">
                {displayYear} is still
                <br />
                <em>rolling.</em>
              </h1>
              <p className="yir-subtitle">
                Your {displayYear} Year in Review opens on December 1, {displayYear}. Until then,
                you can revisit {displayYear - 1} or keep watching.
              </p>
              <div className="yir-state-actions">
                <Link
                  to={yirPath(displayYear - 1)}
                  className="yir-top-btn yir-top-btn--primary"
                  data-testid="yir-view-previous-year"
                >
                  <span>View {displayYear - 1}</span>
                </Link>
                <Link to="/explore" className="yir-top-btn">
                  <span>Back to Explore</span>
                </Link>
              </div>
            </div>
          </section>
        ) : !cards || totalCards === 0 ? (
          <section className="yir-card-stage" data-testid="yir-empty">
            <div className="yir-state-card">
              <p className="yir-eyebrow">Year in review · {displayYear}</p>
              <h1 className="yir-big yir-big--compact">
                Quiet year so far —
                <br />
                <em>watch a few titles and check back.</em>
              </h1>
              <p className="yir-subtitle">
                Once you finish a few movies or episodes on this account in {displayYear}, your six
                Year in Review cards will fill right in.
              </p>
              <div className="yir-state-actions">
                <Link to="/explore" className="yir-top-btn yir-top-btn--primary">
                  <span>Explore the library</span>
                </Link>
                <Link to={yirPath(displayYear - 1)} className="yir-top-btn">
                  <span>Check {displayYear - 1}</span>
                </Link>
              </div>
            </div>
          </section>
        ) : (
          renderCard(cards)
        )}

        {hasDeck ? (
          <footer className="yir-bottom">
            <div
              className="yir-dots"
              role="tablist"
              aria-label="Year in Review cards"
              data-testid="yir-progress-dashes"
            >
              {visibleCardIds.map((id, idx) => {
                const selected = idx === safeCardIndex;
                return (
                  <button
                    key={id}
                    type="button"
                    role="tab"
                    aria-selected={selected}
                    aria-label={`Card ${idx + 1} of ${totalCards}: ${YIR_CARD_TITLES[id]}`}
                    className="yir-dot-btn"
                    data-testid={`yir-dash-${idx + 1}`}
                    onClick={() => goToCard(idx)}
                  >
                    <span className="yir-dot-dash" aria-hidden="true" />
                  </button>
                );
              })}
            </div>

            <nav className="yir-nav-actions" aria-label="Card navigation">
              <button
                type="button"
                className="yir-nav-btn"
                onClick={goPrev}
                disabled={safeCardIndex === 0}
                data-testid="yir-prev"
              >
                <span className="material-symbols-outlined" aria-hidden="true">
                  chevron_left
                </span>
                <span>Previous</span>
              </button>
              {safeCardIndex < totalCards - 1 ? (
                <button
                  type="button"
                  className="yir-nav-btn yir-nav-btn--next"
                  onClick={goNext}
                  data-testid="yir-next"
                >
                  <span>Next</span>
                  <span className="material-symbols-outlined" aria-hidden="true">
                    chevron_right
                  </span>
                </button>
              ) : (
                <Link
                  to="/explore"
                  className="yir-nav-btn yir-nav-btn--next"
                  data-testid="yir-done"
                >
                  <span>Back to Explore</span>
                  <span className="material-symbols-outlined" aria-hidden="true">
                    arrow_forward
                  </span>
                </Link>
              )}
            </nav>
          </footer>
        ) : null}
      </div>
    </main>
  );
}
