import { useEffect, useState } from "react";
import { Link, useLocation, useNavigate, useParams, useSearchParams } from "react-router-dom";
import {
  addWatchlistPin,
  getShowSeasons,
  removeWatchlistPin,
  savePreference,
  setLibraryItemsWatchedBulk,
  setLibraryItemWatched,
} from "../api/client";
import BackLink from "../components/BackLink";
import { PartError, Skeleton } from "../components/states";
import BulkLibraryDeleteDialog from "../components/BulkLibraryDeleteDialog";
import Button from "../components/Button";
import { useCuratorPageContext } from "../components/CuratorPanelProvider";
import MarkBadMediaDialog from "../components/MarkBadMediaDialog";
import RecommendModal from "../components/RecommendModal";
import RemovalSummaryDialog from "../components/RemovalSummaryDialog";
import TitleDetails from "../components/title/TitleDetails";
import TitleEpisodes, {
  type NormalizedEpisode,
  type NormalizedSeason,
} from "../components/title/TitleEpisodes";
import TitleHero from "../components/title/TitleHero";
import TitleRailsNew from "../components/title/TitleRailsNew";
import AppShell from "../layouts/AppShell";
import { usePageName } from "../hooks/useRouteAnnounce";
import { usePickOpened } from "../hooks/usePickOpened";
import { watchRec } from "../lib/theaterPlayer.js";
import { useTitleDetail } from "../hooks/useTitleDetail.js";
import { useTitleDetailInteractions } from "../hooks/useTitleDetailInteractions.js";
import { resolveBackTarget, ROUTES } from "../lib/backNav.js";
import { exploreCastPath, personPath, tagPath } from "../lib/browseLinks.js";
import { canOwnerDeleteLibraryTitle, LIBRARY_DELETE_NOTICE_KEY } from "../lib/bulkLibraryDelete.js";
import { rememberContinueWatchingProgress } from "../lib/exploreHubCache";
import { titlePageName } from "../lib/routeTitles";
import {
  applySeasonsWatchedState,
  formatSeasonLabel,
  normalizeShowSeasonsPayload,
} from "../lib/showSeasons.js";
import {
  extractAboutChips,
  extractCastMembers,
  resolveShowPrimaryResume,
  selectInitialSeasonNumber,
  type TitleReason,
  type TitleResume,
} from "../lib/titleDetailNew";
import { toast } from "../lib/toast";
import { playKeyFor, usePreparePlay } from "../lib/preparePlay";
import { focusTrailerFrame, trailerEmbedUrl } from "../lib/trailerEmbed";

function buildNormalizedSeasons(rawPayload: any): {
  seasons: NormalizedSeason[];
  totalSeasons: number;
  totalEpisodes: number;
  watchedEpisodes: number;
} {
  const norm = normalizeShowSeasonsPayload(rawPayload);
  const rawSeasons = Array.isArray(rawPayload?.seasons) ? rawPayload.seasons : [];
  let watchedEpisodes = 0;

  const seasons: NormalizedSeason[] = norm.seasons.map((season: any, sIdx: number) => {
    const rawSeason = rawSeasons[sIdx];
    const rawEps = Array.isArray(rawSeason?.episodes) ? rawSeason.episodes : [];
    const episodes = (season.episodes || []).map((ep: any, eIdx: number) => {
      const rawEp = rawEps[eIdx] || {};
      if (!ep.unwatched) watchedEpisodes += 1;
      return {
        ...ep,
        summary: String(rawEp.summary || rawEp.overview || ep.summary || "").trim(),
        still_url: String(rawEp.still_url || rawEp.thumb_url || ep.still_url || "").trim() || null,
        duration_ms:
          ep.duration_ms ?? (Number(rawEp.duration_ms) > 0 ? Number(rawEp.duration_ms) : null),
        progress_pct: Number(rawEp.progress_pct || 0) || 0,
        remaining_ms: Number(rawEp.remaining_ms || 0) || 0,
      };
    });
    return {
      season_number: season.season_number,
      season_rating_key: season.season_rating_key || null,
      episode_count: season.episode_count,
      watched_count: season.watched_count,
      episodes,
    };
  });

  return {
    seasons,
    totalSeasons: norm.total_seasons || seasons.length,
    totalEpisodes: norm.total_episodes || seasons.reduce((acc, s) => acc + s.episodes.length, 0),
    watchedEpisodes,
  };
}

export default function TitleDetailPage() {
  const { mediaType, itemId } = useParams();
  const [searchParams] = useSearchParams();
  const navigate = useNavigate();
  const location = useLocation();
  const idType = searchParams.get("id_type") || "tmdb";

  const [trailerOpen, setTrailerOpen] = useState(false);
  const [recommendOpen, setRecommendOpen] = useState(false);
  const [storyExpanded, setStoryExpanded] = useState(false);
  const [tasteBusy, setTasteBusy] = useState(false);

  const [detailAttempt, setDetailAttempt] = useState(0);
  const { detail, setDetail, error, loading }: any = useTitleDetail({
    mediaType,
    itemId,
    idType,
    enabled: true,
    reloadKey: detailAttempt,
  });

  const [onList, setOnList] = useState(false);
  const [pinId, setPinId] = useState<string | null>(null);
  const [listBusy, setListBusy] = useState(false);

  const [seasons, setSeasons] = useState<NormalizedSeason[]>([]);
  const [seasonsCount, setSeasonsCount] = useState(0);
  const [totalEpisodes, setTotalEpisodes] = useState(0);
  const [watchedEpisodes, setWatchedEpisodes] = useState(0);
  const [activeSeason, setActiveSeason] = useState<number | null>(null);
  const [seasonsLoading, setSeasonsLoading] = useState(false);
  const [seasonsError, setSeasonsError] = useState("");
  const [seasonsAttempt, setSeasonsAttempt] = useState(0);
  const [watchedBusyKeys, setWatchedBusyKeys] = useState<Set<string>>(() => new Set());

  usePickOpened(watchRec(location), detail?.rating_key);
  usePageName(loading ? "" : titlePageName(detail));
  // A show's Play button settles on its episode only once the seasons are here.
  usePreparePlay(
    detail?.media_type === "show"
      ? seasonsLoading
        ? ""
        : playKeyFor(detail, resolveShowPrimaryResume(detail.resume ?? null, seasons))
      : playKeyFor(detail, detail?.resume),
  );

  useCuratorPageContext(
    detail && detail.title
      ? {
          type: "title",
          id: String(detail.rating_key || detail.plex_rating_key || detail.tmdb_id || itemId || ""),
          title: String(detail.title),
          year: detail.year ?? null,
        }
      : null,
  );

  // Sync watchlist state when title detail loads/changes
  useEffect(() => {
    setOnList(Boolean(detail?.on_list));
    setPinId(detail?.watchlist_pin_id ? String(detail.watchlist_pin_id) : null);
    setStoryExpanded(false);
  }, [detail?.on_list, detail?.watchlist_pin_id, detail?.tmdb_id, detail?.rating_key]);

  const askedSeasonParam = searchParams.get("season");

  // Load TV show seasons when viewing an in-library show
  useEffect(() => {
    const isShow = detail?.media_type === "show" && Boolean(detail?.in_library);
    if (!isShow) {
      setSeasons([]);
      setSeasonsCount(0);
      setTotalEpisodes(0);
      setWatchedEpisodes(0);
      setActiveSeason(null);
      setSeasonsLoading(false);
      setSeasonsError("");
      return undefined;
    }
    let cancelled = false;
    setSeasonsLoading(true);
    setSeasonsError("");
    const showId = detail?.library_item_id ?? null;
    getShowSeasons({
      showId,
      tmdbId: showId == null ? (detail?.tmdb_id ?? null) : null,
      tvdbId: showId == null && detail?.tmdb_id == null ? (detail?.tvdb_id ?? null) : null,
    })
      .then((payload) => {
        if (cancelled) return;
        const parsed = buildNormalizedSeasons(payload);
        setSeasons(parsed.seasons);
        setSeasonsCount(parsed.totalSeasons);
        setTotalEpisodes(parsed.totalEpisodes);
        setWatchedEpisodes(parsed.watchedEpisodes);
        // `?season=N` (the Episode page's breadcrumb) opens that season's tab.
        const asked = parsed.seasons.find(
          (s: NormalizedSeason) =>
            askedSeasonParam != null && s.season_number === Number(askedSeasonParam),
        );
        const resolvedResume = resolveShowPrimaryResume(detail?.resume ?? null, parsed.seasons);
        setActiveSeason(
          asked ? asked.season_number : selectInitialSeasonNumber(parsed.seasons, resolvedResume),
        );
      })
      .catch((err: any) => {
        if (cancelled) return;
        setSeasonsError(err?.message || "Could not load seasons.");
        setSeasons([]);
      })
      .finally(() => {
        if (!cancelled) setSeasonsLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [
    detail?.in_library,
    detail?.media_type,
    detail?.library_item_id,
    detail?.tmdb_id,
    detail?.tvdb_id,
    detail?.resume,
    askedSeasonParam,
    seasonsAttempt,
  ]);

  const interactions = useTitleDetailInteractions({
    detail,
    setDetail,
    onDeleted: ({ notice }: any) => {
      const backTo = resolveBackTarget(location.state, ROUTES.library);
      const prevState =
        location.state && typeof location.state === "object" ? { ...location.state } : {};
      navigate(backTo, {
        replace: true,
        state: {
          ...prevState,
          [LIBRARY_DELETE_NOTICE_KEY]: notice,
        },
      });
    },
    onDeleteSuccess: () => {},
  });

  useEffect(() => {
    if (!trailerOpen) return undefined;
    function onKey(event: KeyboardEvent) {
      if (event.key === "Escape") setTrailerOpen(false);
    }
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [trailerOpen]);

  async function handleToggleList() {
    if (!detail || listBusy) return;
    setListBusy(true);
    try {
      if (onList && pinId) {
        await removeWatchlistPin(pinId);
        setOnList(false);
        setPinId(null);
      } else {
        const res: any = await addWatchlistPin({
          media_type: detail.media_type === "show" ? "show" : "movie",
          title: detail.title || "Untitled",
          tmdb_id: detail.tmdb_id ?? null,
          tvdb_id: detail.tvdb_id ?? null,
          plex_rating_key: detail.rating_key || detail.plex_rating_key || null,
        });
        setOnList(true);
        setPinId(res?.id ? String(res.id) : res?.pin?.id ? String(res.pin.id) : pinId);
      }
    } catch {
      // Keep prior state on failure
    } finally {
      setListBusy(false);
    }
  }

  if (error) {
    return (
      <AppShell
        className="td-page"
        testId="title-detail-page"
        variant="topbar"
        showTitles={false}
        mainLandmark
      >
        <div className="td-shell-state">
          <BackLink fallbackTo={ROUTES.explore} testId="title-detail-back" />
          <PartError
            cause={error}
            isOwner={interactions.userRole === "owner"}
            onRetry={() => setDetailAttempt((n) => n + 1)}
            testId="title-detail-error"
          />
        </div>
      </AppShell>
    );
  }

  if (loading || !detail) {
    return (
      <AppShell
        className="td-page"
        testId="title-detail-page"
        variant="topbar"
        showTitles={false}
        mainLandmark
      >
        <div className="td-shell-state" data-testid="td-loading">
          <Skeleton kind="hero" testId="td-loading-hero" label="Loading this title" />
          <Skeleton kind="line" count={3} testId="td-loading-lines" label="Loading this title" />
        </div>
      </AppShell>
    );
  }

  const isShow = detail.media_type === "show";
  const trailerKey = String(detail.trailer_youtube_key || "").trim();
  const canDeleteLibrary = canOwnerDeleteLibraryTitle(detail, {
    role: interactions.userRole,
    multiUserEnabled: interactions.multiUserEnabled,
  });

  const reason: TitleReason | null =
    detail.reason && typeof detail.reason === "object" && detail.reason.sentence
      ? (detail.reason as TitleReason)
      : null;
  const resume: TitleResume | null =
    detail.resume && typeof detail.resume === "object" ? (detail.resume as TitleResume) : null;
  const effectiveResume: TitleResume | null = isShow
    ? resolveShowPrimaryResume(resume, seasons)
    : resume;
  const heroDetail = effectiveResume !== resume ? { ...detail, resume: effectiveResume } : detail;

  const overview = String(detail.overview || "").trim();
  const { concepts, keywords } = extractAboutChips(detail);
  const cast = extractCastMembers(detail, 7);

  const storyBlock = overview ? (
    <section className="td-story" aria-label="What it's about" data-testid="td-story">
      <h2 className="td-section-heading">What it&apos;s about</h2>
      <p className={`td-story-text${storyExpanded ? " is-expanded" : ""}`}>{overview}</p>
      {overview.length > 220 ? (
        <button
          type="button"
          className="td-story-more"
          aria-expanded={storyExpanded}
          onClick={() => setStoryExpanded((v) => !v)}
          data-testid="td-story-more"
        >
          <span>{storyExpanded ? "Less" : "More"}</span>
          <span className="material-symbols-outlined td-icon-sm" aria-hidden="true">
            expand_more
          </span>
        </button>
      ) : null}
    </section>
  ) : null;

  const addBusyKeys = (keys: string[]) => {
    setWatchedBusyKeys((prev) => {
      const next = new Set(prev);
      for (const k of keys) next.add(k);
      return next;
    });
  };

  const removeBusyKeys = (keys: string[]) => {
    setWatchedBusyKeys((prev) => {
      const next = new Set(prev);
      for (const k of keys) next.delete(k);
      return next;
    });
  };

  const handleTaste = async (signalType: "positive" | "dismiss") => {
    if (!detail || tasteBusy) return;
    setTasteBusy(true);
    try {
      await savePreference({
        signal_type: signalType,
        text: String(detail.title || ""),
        tmdb_id: detail.tmdb_id ?? null,
        tvdb_id: detail.tvdb_id ?? null,
        media_type: detail.media_type === "show" ? "show" : "movie",
      });
      if (signalType === "dismiss") {
        toast({ tone: "info", text: "We’ll leave this one off Explore." });
        navigate(ROUTES.explore);
      } else {
        toast({ tone: "info", text: "We’ll look for more like this." });
      }
    } catch (err) {
      toast({ tone: "error", text: err instanceof Error ? err.message : "Could not save that." });
    } finally {
      setTasteBusy(false);
    }
  };

  const syncResumeAfterWatched = (affectedKeys: string[], nextWatched: boolean) => {
    if (!affectedKeys.length) return;
    const affectedSet = new Set(affectedKeys);
    const showKey = String(detail?.rating_key || detail?.plex_rating_key || "").trim();
    for (const key of affectedKeys) {
      rememberContinueWatchingProgress({
        ratingKey: key,
        showRatingKey: showKey,
        offsetMs: 0,
        finished: nextWatched,
      });
    }
    setDetail((prev: any) => {
      if (!prev?.resume?.plex_rating_key) return prev;
      if (!affectedSet.has(String(prev.resume.plex_rating_key))) return prev;
      return { ...prev, resume: null };
    });
  };

  const revertKeys = async (keys: string[], restoreWatched: boolean, label: string) => {
    if (!keys.length) return;
    let snapshotSeasons: NormalizedSeason[] = [];
    let snapshotWatched = 0;
    setSeasons((current) => {
      snapshotSeasons = current;
      const applied = applySeasonsWatchedState(current, keys, restoreWatched);
      snapshotWatched = current.reduce(
        (acc, s) => acc + s.episodes.filter((e) => !e.unwatched).length,
        0,
      );
      setWatchedEpisodes(applied.watchedEpisodes);
      return applied.seasons;
    });
    syncResumeAfterWatched(keys, restoreWatched);
    addBusyKeys(keys);
    try {
      if (keys.length === 1) {
        await setLibraryItemWatched(keys[0], restoreWatched);
      } else {
        await setLibraryItemsWatchedBulk({ rating_keys: keys, watched: restoreWatched });
      }
      toast({
        tone: "info",
        text: `Undid ${label}`,
        durationMs: 3000,
      });
    } catch {
      setSeasons(snapshotSeasons);
      setWatchedEpisodes(snapshotWatched);
      toast({ tone: "error", text: "Could not undo watched change." });
    } finally {
      removeBusyKeys(keys);
    }
  };

  const handleToggleEpisodeWatched = async (ep: NormalizedEpisode, nextWatched: boolean) => {
    const key = String(ep.rating_key || "").trim();
    if (!key) return;
    const prevSeasons = seasons;
    const prevWatchedEpisodes = watchedEpisodes;
    const applied = applySeasonsWatchedState(seasons, [key], nextWatched);
    setSeasons(applied.seasons);
    setWatchedEpisodes(applied.watchedEpisodes);
    syncResumeAfterWatched([key], nextWatched);
    addBusyKeys([key]);
    const epTag =
      ep.season_number != null && ep.episode_number != null
        ? `S${ep.season_number} E${ep.episode_number}`
        : ep.title;
    const actionText = `${epTag} marked ${nextWatched ? "watched" : "unwatched"}`;
    try {
      await setLibraryItemWatched(key, nextWatched);
      toast({
        tone: "success",
        text: actionText,
        actionLabel: "Undo",
        onAction: () => {
          void revertKeys([key], !nextWatched, actionText.toLowerCase());
        },
        testId: "td-watched-toast",
        actionTestId: "td-watched-toast-undo",
      });
    } catch (err: any) {
      setSeasons(prevSeasons);
      setWatchedEpisodes(prevWatchedEpisodes);
      toast({
        tone: "error",
        text: err?.message || "Could not update watched state.",
      });
    } finally {
      removeBusyKeys([key]);
    }
  };

  const handleMarkSeasonWatched = async (season: NormalizedSeason, nextWatched: boolean) => {
    const epKeys = season.episodes.map((ep) => String(ep.rating_key || "").trim()).filter(Boolean);
    if (!epKeys.length) return;
    const prevSeasons = seasons;
    const prevWatchedEpisodes = watchedEpisodes;
    const applied = applySeasonsWatchedState(seasons, epKeys, nextWatched);
    if (!applied.changedKeys.length) return;
    setSeasons(applied.seasons);
    setWatchedEpisodes(applied.watchedEpisodes);
    syncResumeAfterWatched(applied.changedKeys, nextWatched);
    addBusyKeys(epKeys);
    const seasonLabel = formatSeasonLabel(season.season_number);
    const actionText = `${seasonLabel} marked ${nextWatched ? "watched" : "unwatched"}`;
    try {
      await setLibraryItemsWatchedBulk({
        season_rating_key: season.season_rating_key || undefined,
        show_id: detail?.library_item_id ?? undefined,
        show_rating_key:
          detail?.library_item_id == null
            ? String(detail?.rating_key || detail?.plex_rating_key || "").trim() || undefined
            : undefined,
        season_number: season.season_number ?? undefined,
        watched: nextWatched,
      });
      const undoKeys = applied.changedKeys;
      toast({
        tone: "success",
        text: actionText,
        actionLabel: "Undo",
        onAction: () => {
          void revertKeys(undoKeys, !nextWatched, actionText.toLowerCase());
        },
        testId: "td-watched-toast",
        actionTestId: "td-watched-toast-undo",
      });
    } catch (err: any) {
      setSeasons(prevSeasons);
      setWatchedEpisodes(prevWatchedEpisodes);
      toast({
        tone: "error",
        text: err?.message || "Could not update season watched state.",
      });
    } finally {
      removeBusyKeys(epKeys);
    }
  };

  const handleMarkUpToSeasonWatched = async (season: NormalizedSeason) => {
    if (season.season_number == null) return;
    const capSeason = season.season_number;
    const targetKeys = seasons
      .filter(
        (s) =>
          s.season_number != null &&
          ((capSeason === 0 && s.season_number === 0) ||
            (capSeason > 0 && s.season_number > 0 && s.season_number <= capSeason)),
      )
      .flatMap((s) => s.episodes.map((ep) => String(ep.rating_key || "").trim()).filter(Boolean));
    if (!targetKeys.length) return;
    const prevSeasons = seasons;
    const prevWatchedEpisodes = watchedEpisodes;
    const applied = applySeasonsWatchedState(seasons, targetKeys, true);
    if (!applied.changedKeys.length) return;
    setSeasons(applied.seasons);
    setWatchedEpisodes(applied.watchedEpisodes);
    syncResumeAfterWatched(applied.changedKeys, true);
    addBusyKeys(targetKeys);
    const seasonLabel = formatSeasonLabel(capSeason);
    const actionText = `Marked watched through ${seasonLabel}`;
    try {
      await setLibraryItemsWatchedBulk({
        show_id: detail?.library_item_id ?? undefined,
        show_rating_key:
          detail?.library_item_id == null
            ? String(detail?.rating_key || detail?.plex_rating_key || "").trim() || undefined
            : undefined,
        up_to_season_number: capSeason,
        watched: true,
      });
      const undoKeys = applied.changedKeys;
      toast({
        tone: "success",
        text: actionText,
        actionLabel: "Undo",
        onAction: () => {
          void revertKeys(undoKeys, false, actionText.toLowerCase());
        },
        testId: "td-watched-toast",
        actionTestId: "td-watched-toast-undo",
      });
    } catch (err: any) {
      setSeasons(prevSeasons);
      setWatchedEpisodes(prevWatchedEpisodes);
      toast({
        tone: "error",
        text: err?.message || "Could not update watched state.",
      });
    } finally {
      removeBusyKeys(targetKeys);
    }
  };

  return (
    <AppShell
      className="td-page"
      testId="title-detail-page"
      variant="topbar"
      showTitles={false}
      mainLandmark
    >
      <div
        className="td-root"
        data-testid="td-new-root"
        style={
          detail?.accent
            ? ({ ["--td-room-light" as string]: String(detail.accent) } as Record<string, string>)
            : undefined
        }
      >
        {/* 1. Full-bleed hero */}
        <TitleHero
          detail={heroDetail}
          seasonsCount={seasonsCount}
          curator={detail.curator}
          reason={reason}
          actionsProps={{
            multiUserEnabled: interactions.multiUserEnabled,
            userRole: interactions.userRole,
            requestPath: interactions.requestPath,
            onList,
            listBusy,
            onToggleList: handleToggleList,
            addStatus: interactions.addStatus,
            addMessage: interactions.addMessage,
            watchStatus: interactions.watchStatus,
            watchMessage: interactions.watchMessage,
            deleting: interactions.deleting,
            markingBadMedia: interactions.badMediaLoading,
            badMediaMessage: interactions.badMediaMessage,
            onRequestAdd: interactions.handleRequestAdd,
            onToggleWatched: interactions.handleToggleWatched,
            onOpenTrailer: () => setTrailerOpen(true),
            onOpenRecommend: () => setRecommendOpen(true),
            onOpenDelete: interactions.openLibraryDelete,
            onOpenMarkBadMedia: interactions.openMarkBadMedia,
            tasteBusy: tasteBusy,
            onMoreLikeThis: () => {
              void handleTaste("positive");
              document
                .getElementById("related")
                ?.scrollIntoView({ behavior: "smooth", block: "start" });
            },
            onNotForMe: () => {
              void handleTaste("dismiss");
            },
          }}
        />

        <div className="td-content">
          {/* 3. Two-column body */}
          <div className={`td-body${isShow ? " is-show" : " is-movie"}`}>
            <div className="td-col-main">
              {isShow && detail.in_library ? (
                <TitleEpisodes
                  seasons={seasons}
                  activeSeason={activeSeason}
                  onSelectSeason={setActiveSeason}
                  loading={seasonsLoading}
                  error={seasonsError}
                  isOwner={interactions.userRole === "owner"}
                  onRetry={() => setSeasonsAttempt((n) => n + 1)}
                  resume={effectiveResume}
                  onToggleEpisodeWatched={handleToggleEpisodeWatched}
                  onMarkSeasonWatched={handleMarkSeasonWatched}
                  onMarkUpToSeasonWatched={handleMarkUpToSeasonWatched}
                  busyKeys={watchedBusyKeys}
                />
              ) : (
                <>
                  {storyBlock}

                  {concepts.length > 0 || keywords.length > 0 ? (
                    <section className="td-about" aria-label="Tags" data-testid="td-about">
                      {storyBlock ? null : (
                        <h2 className="td-section-heading">What it&apos;s about</h2>
                      )}
                      <div className="td-chip-row">
                        {concepts
                          .filter((concept) => tagPath(concept))
                          .map((concept) => (
                            <Link
                              key={`concept-${concept}`}
                              to={tagPath(concept) as string}
                              className="td-chip td-chip-concept"
                              data-testid="title-tag-link"
                            >
                              {concept}
                            </Link>
                          ))}
                        {keywords
                          .filter((kw) => tagPath(kw))
                          .map((kw) => (
                            <Link
                              key={`kw-${kw}`}
                              to={tagPath(kw) as string}
                              className="td-chip td-chip-keyword"
                              data-testid="title-tag-link"
                            >
                              #{kw}
                            </Link>
                          ))}
                      </div>
                    </section>
                  ) : null}

                  {!isShow ? (
                    <TitleRailsNew
                      mediaType={mediaType}
                      itemId={itemId}
                      idType={idType}
                      detail={detail}
                    />
                  ) : null}
                </>
              )}
            </div>

            <aside className="td-col-aside" aria-label="Title information">
              {isShow && detail.in_library ? storyBlock : null}
              <TitleDetails
                detail={detail}
                seasonsCount={seasonsCount}
                totalEpisodes={totalEpisodes}
                watchedEpisodes={watchedEpisodes}
                onRatingSaved={(savedStars) => {
                  setDetail((prev: any) => (prev ? { ...prev, user_stars: savedStars } : prev));
                }}
              />
              {cast.length > 0 ? (
                <section className="td-cast" aria-label="Cast" data-testid="td-cast">
                  <h2 className="td-section-heading">Cast</h2>
                  <ul className="td-cast-grid">
                    {cast.map((member) => {
                      const to = personPath(member.tmdbPersonId) || exploreCastPath(member.name);
                      const inner = (
                        <>
                          <span className="td-cast-avatar" aria-hidden="true">
                            {member.profileUrl ? (
                              <img src={member.profileUrl} alt="" loading="lazy" decoding="async" />
                            ) : (
                              <span className="td-cast-initials">{member.initials}</span>
                            )}
                          </span>
                          <span className="td-cast-name">{member.name}</span>
                          {member.character ? (
                            <span className="td-cast-role">{member.character}</span>
                          ) : null}
                        </>
                      );
                      return (
                        <li key={member.name} className="td-cast-item">
                          {to ? (
                            <Link to={to} className="td-cast-link" data-testid="title-cast-link">
                              {inner}
                            </Link>
                          ) : (
                            <div className="td-cast-link">{inner}</div>
                          )}
                        </li>
                      );
                    })}
                  </ul>
                </section>
              ) : null}
            </aside>
          </div>

          {isShow ? (
            <TitleRailsNew mediaType={mediaType} itemId={itemId} idType={idType} detail={detail} />
          ) : null}
        </div>
      </div>

      {/* Modals reused from existing app */}
      {trailerOpen && trailerKey ? (
        <div
          className="trailer-modal-backdrop"
          data-testid="trailer-modal"
          onClick={() => setTrailerOpen(false)}
        >
          <div
            className="trailer-modal"
            role="dialog"
            aria-modal="true"
            aria-label={`Trailer for ${detail.title}`}
            onClick={(event) => event.stopPropagation()}
          >
            <div className="trailer-modal-header">
              <h2>Trailer</h2>
              <div className="trailer-modal-actions">
                <a
                  className="btn-link ghost"
                  href={`https://www.youtube.com/watch?v=${encodeURIComponent(trailerKey)}`}
                  target="_blank"
                  rel="noopener noreferrer"
                >
                  Open on YouTube
                </a>
                <Button
                  variant="secondary"
                  size="sm"
                  data-testid="close-trailer-modal"
                  onClick={() => setTrailerOpen(false)}
                >
                  Close
                </Button>
              </div>
            </div>
            <div className="trailer-modal-frame">
              <iframe
                ref={focusTrailerFrame}
                title={`${detail.title} trailer`}
                src={trailerEmbedUrl(trailerKey)}
                allow="accelerometer; autoplay; clipboard-write; encrypted-media; gyroscope; picture-in-picture; fullscreen"
                referrerPolicy="strict-origin-when-cross-origin"
                allowFullScreen
              />
            </div>
          </div>
        </div>
      ) : null}

      <RecommendModal item={detail} open={recommendOpen} onClose={() => setRecommendOpen(false)} />

      <BulkLibraryDeleteDialog
        open={interactions.deleteOpen}
        titles={canDeleteLibrary ? [detail.title || "Untitled"] : []}
        loading={interactions.deleting}
        error={interactions.deleteError}
        onCancel={() => {
          if (interactions.deleting) return;
          interactions.setDeleteOpen(false);
          interactions.setDeleteError("");
        }}
        onConfirm={interactions.handleLibraryDeleteConfirm}
      />

      <MarkBadMediaDialog
        open={interactions.badMediaOpen}
        title={detail.title || "Untitled"}
        mediaType={detail.media_type || "movie"}
        loading={interactions.badMediaLoading}
        error={interactions.badMediaError}
        onCancel={() => {
          if (interactions.badMediaLoading) return;
          interactions.setBadMediaOpen(false);
        }}
        onConfirm={interactions.handleMarkBadMediaConfirm}
      />

      <RemovalSummaryDialog
        open={Boolean(interactions.removalSummary)}
        result={interactions.removalSummary}
        cancelRequested={interactions.removalCancelRequested}
        onCancelRemaining={interactions.cancelRemovalRemaining}
        onClose={interactions.dismissRemovalSummary}
      />
    </AppShell>
  );
}
