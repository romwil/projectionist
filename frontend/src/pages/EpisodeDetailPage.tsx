import { useEffect, useRef, useState } from "react";
import { Link, useLocation, useParams } from "react-router-dom";
import {
  getLibraryEpisode,
  setLibraryItemsWatchedBulk,
  setLibraryItemWatched,
} from "../api/client";
import { useCuratorPageContext } from "../components/CuratorPanelProvider";
import PosterArt from "../components/PosterArt";
import { PartError, Skeleton } from "../components/states";
import AppShell from "../layouts/AppShell";
import { usePageName } from "../hooks/useRouteAnnounce";
import { formatEpisodeAirDate, formatFullEpisodeAirDate } from "../lib/airDates";
import { personPath, personRef } from "../lib/browseLinks.js";
import { rememberContinueWatchingProgress } from "../lib/exploreHubCache";
import {
  airedLabel,
  episodeEyebrow,
  episodeShortCode,
  formatSize,
  initialsOf,
  progressPercent,
  resumeLabel,
  seasonHref,
  stripLabel,
  yourProgressLabel,
} from "../lib/episodeNew";
import { episodePageName } from "../lib/routeTitles";
import { formatEpisodeCode } from "../lib/showSeasons.js";
import {
  libraryEpisodePath,
  libraryWatchTo,
  plexWatchUrl,
  titleDetailPath,
} from "../lib/titleLinks.js";
import { usePreparePlay } from "../lib/preparePlay";
import { toast } from "../lib/toast";
import PlayFromStart from "../components/PlayFromStart";
import { peekAuthSnapshot } from "../lib/authGate.js";
import { followLateFacts, withLateEpisodeFacts } from "../lib/lateFacts";

type Credit = {
  name: string;
  tmdb_person_id?: number | null;
  person_id?: number | null;
  character?: string;
  profile_url?: string;
};

/** A 16:9 still with the poster depth language; falls back to the show backdrop, then generated art. */
function Still({
  src,
  fallback,
  title,
  seed,
  progress,
  className = "",
}: {
  src?: string | null;
  fallback?: string | null;
  title: string;
  seed: string;
  progress?: number;
  className?: string;
}) {
  const [failed, setFailed] = useState<string[]>([]);
  const art = [src, fallback].find((url) => url && !failed.includes(url)) || "";
  return (
    <span className={`epd-still-frame ${className}`.trim()}>
      {art ? (
        <img
          src={art}
          alt=""
          className="epd-still-img"
          loading="lazy"
          onError={() => setFailed((prev) => [...prev, art])}
        />
      ) : (
        <PosterArt posterUrl="" title={title} itemId={seed} className="epd-still-fallback" />
      )}
      {progress ? (
        <span className="epd-still-progress" aria-hidden="true">
          <span style={{ width: `${progress}%` }} />
        </span>
      ) : null}
    </span>
  );
}

function CreditFace({ person }: { person: Credit }) {
  const to = personPath(personRef(person));
  const inner = (
    <>
      <span className="td-cast-avatar" aria-hidden="true">
        {person.profile_url ? (
          <img src={person.profile_url} alt="" loading="lazy" decoding="async" />
        ) : (
          <span className="td-cast-initials">{initialsOf(person.name)}</span>
        )}
      </span>
      <span className="td-cast-name">{person.name}</span>
      {person.character ? <span className="td-cast-role">{person.character}</span> : null}
    </>
  );
  return (
    <li className="td-cast-item">
      {to ? (
        <Link to={to} className="td-cast-link">
          {inner}
        </Link>
      ) : (
        <div className="td-cast-link">{inner}</div>
      )}
    </li>
  );
}

export default function EpisodeDetailPage() {
  const { ratingKey } = useParams();
  return <EpisodeDetailPageContent key={String(ratingKey ?? "")} />;
}

function EpisodeDetailPageContent() {
  const { ratingKey: rawKey } = useParams();
  const location = useLocation();
  const ratingKey = decodeURIComponent(String(rawKey || "").trim());
  const [payload, setPayload] = useState<any | null>(null);
  const [error, setError] = useState(ratingKey ? "" : "Missing episode.");
  const [episodeAttempt, setEpisodeAttempt] = useState(0);
  const [synOpen, setSynOpen] = useState(false);
  const [watched, setWatched] = useState<boolean | null>(null);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const [moreOpen, setMoreOpen] = useState(false);
  const moreRef = useRef<HTMLDivElement | null>(null);

  // The parent keys this page by rating key, so state starts fresh per episode.
  useEffect(() => {
    if (!ratingKey) return undefined;
    let active = true;
    let stopFollowing = () => {};
    setError("");
    setPayload(null);
    getLibraryEpisode(ratingKey)
      .then((data) => {
        if (!active) return;
        setPayload(data);
        setWatched(Boolean(data?.watched));
        stopFollowing = followLateFacts(
          data,
          () => getLibraryEpisode(ratingKey),
          (late) => setPayload((shown: any) => withLateEpisodeFacts(shown, late)),
        );
      })
      .catch((err) => {
        if (active) setError(err?.message || "Could not load this episode.");
      });
    return () => {
      active = false;
      stopFollowing();
    };
  }, [ratingKey, episodeAttempt]);

  usePreparePlay(String(payload?.episode?.rating_key || ""));

  useEffect(() => {
    if (!moreOpen) return undefined;
    const close = (event: MouseEvent | KeyboardEvent) => {
      if (event instanceof KeyboardEvent && event.key !== "Escape") return;
      if (event instanceof MouseEvent && moreRef.current?.contains(event.target as Node)) return;
      setMoreOpen(false);
    };
    document.addEventListener("mousedown", close);
    document.addEventListener("keydown", close);
    return () => {
      document.removeEventListener("mousedown", close);
      document.removeEventListener("keydown", close);
    };
  }, [moreOpen]);

  const episode = payload?.episode;
  const show = payload?.show || {};
  const season = payload?.season_number;
  const number = payload?.episode_number;
  usePageName(
    episode
      ? episodePageName({
          showTitle: show?.title,
          episodeTitle: episode?.title,
          code: formatEpisodeCode(season, number),
        })
      : "",
  );

  useCuratorPageContext(
    episode && ratingKey
      ? {
          type: "episode",
          id: ratingKey,
          title:
            show?.title && episode?.title
              ? `${show.title}: ${episode.title}`
              : String(episode.title || show?.title || ""),
        }
      : null,
  );

  const shell = (children: React.ReactNode) => (
    <AppShell className="epd-page" testId="episode-detail-page" variant="topbar" mainLandmark>
      {children}
    </AppShell>
  );

  if (error) {
    return shell(
      <PartError
        cause={error}
        isOwner={peekAuthSnapshot()?.isOwner === true}
        onRetry={() => setEpisodeAttempt((n) => n + 1)}
        testId="episode-detail-failed"
      />,
    );
  }
  if (!episode) {
    return shell(
      <div className="epd-state" data-testid="episode-loading">
        <Skeleton kind="hero" testId="episode-loading-hero" label="Opening the episode" />
        <Skeleton kind="line" count={3} testId="episode-loading-lines" label="Opening the episode" />
      </div>,
    );
  }

  const title = String(episode.title || "Episode");
  const showPath =
    show?.tmdb_id != null
      ? titleDetailPath({ media_type: "show", tmdb_id: show.tmdb_id })
      : show?.rating_key
        ? titleDetailPath({ media_type: "show", rating_key: show.rating_key })
        : null;
  const resume = payload.resume;
  const progress = payload.progress;
  const isWatched = Boolean(watched);
  const pct = isWatched ? 0 : progressPercent(progress, episode.runtime_minutes);
  const playTo = episode.rating_key
    ? libraryWatchTo(String(episode.rating_key), location as any)
    : null;
  const startOverTo =
    resume && episode.rating_key
      ? libraryWatchTo(String(episode.rating_key), location as any, { startOver: true })
      : null;
  const plexHref = episode.rating_key
    ? plexWatchUrl(String(episode.rating_key), String(payload.plex_machine_id || ""))
    : "";
  const episodeAirSource = episode.air_date ?? episode.aired_at;
  const airedFull = formatFullEpisodeAirDate(episodeAirSource);
  const airedDetails = airedLabel(episodeAirSource, { long: true });
  const runtime = episode.runtime_minutes ? `${episode.runtime_minutes} min` : "";
  const synopsis = String(episode.summary || "").trim();
  const guests: Credit[] = Array.isArray(payload.guest_stars) ? payload.guest_stars : [];
  const crew = [
    ...(payload.writers || []).map((p: Credit) => ({ ...p, role: "Writer" })),
    ...(payload.directors || []).map((p: Credit) => ({ ...p, role: "Director" })),
  ];
  const strip: any[] = Array.isArray(payload.season_episodes) ? payload.season_episodes : [];
  const size = formatSize(episode.file_size);
  const yourProgress = isWatched ? "Watched" : yourProgressLabel(progress, episode.runtime_minutes);
  const showMeta = [Array.isArray(show.genres) ? show.genres.join(", ") : "", show.year]
    .filter(Boolean)
    .join(" · ");

  function syncStripWatched(keys: Iterable<string>, nextWatched: boolean) {
    const keySet = new Set(Array.from(keys, (k) => String(k || "").trim()).filter(Boolean));
    if (!keySet.size) return;
    setPayload((prev: any) => {
      if (!prev) return prev;
      const nextStrip = Array.isArray(prev.season_episodes)
        ? prev.season_episodes.map((item: any) => {
            if (!keySet.has(String(item?.rating_key || "").trim())) return item;
            return {
              ...item,
              watched: nextWatched,
              progress: {
                ...(item.progress || {}),
                offset_ms: 0,
                completed: nextWatched,
              },
            };
          })
        : prev.season_episodes;
      const affectsCurrent = keySet.has(String(prev?.episode?.rating_key || "").trim());
      return {
        ...prev,
        watched: affectsCurrent ? nextWatched : prev.watched,
        resume: affectsCurrent && nextWatched ? null : prev.resume,
        progress: affectsCurrent
          ? { ...(prev.progress || {}), offset_ms: 0, completed: nextWatched }
          : prev.progress,
        season_episodes: nextStrip,
      };
    });
  }

  async function toggleWatched(desired?: boolean) {
    if (!episode?.rating_key || busy) return;
    const epKey = String(episode.rating_key);
    const prev = watched;
    const next = desired === undefined ? !isWatched : desired;
    setBusy(true);
    setWatched(next);
    syncStripWatched([epKey], next);
    setNotice(next ? "Marked watched." : "Marked unwatched.");
    rememberContinueWatchingProgress({
      ratingKey: epKey,
      showRatingKey: String(show?.rating_key || "").trim(),
      offsetMs: 0,
      finished: next,
    });
    const code = episodeShortCode(season, number) || title;
    const msg = `${code} marked ${next ? "watched" : "unwatched"}`;
    try {
      await setLibraryItemWatched(epKey, next);
      toast({
        tone: "success",
        text: msg,
        actionLabel: "Undo",
        onAction: () => {
          void (async () => {
            setWatched(!next);
            syncStripWatched([epKey], !next);
            setNotice(!next ? "Marked watched." : "Marked unwatched.");
            try {
              await setLibraryItemWatched(epKey, !next);
            } catch {
              setWatched(next);
              syncStripWatched([epKey], next);
            }
          })();
        },
        testId: "episode-watched-toast",
        actionTestId: "episode-watched-toast-undo",
      });
    } catch (err) {
      setWatched(prev);
      syncStripWatched([epKey], Boolean(prev));
      setNotice((err as { message?: string })?.message || "Could not update watched state.");
    } finally {
      setBusy(false);
    }
  }

  async function markWatchedUpToHere() {
    if (!episode?.rating_key || busy) return;
    const epKey = String(episode.rating_key);
    const prevWatched = watched;
    const prevPayload = payload;
    const earlierInSeason = strip
      .filter(
        (item: any) =>
          item?.rating_key &&
          item?.episode_number != null &&
          number != null &&
          Number(item.episode_number) <= Number(number),
      )
      .map((item: any) => String(item.rating_key));
    const optimisticKeys = Array.from(new Set([epKey, ...earlierInSeason]));
    setBusy(true);
    setMoreOpen(false);
    setWatched(true);
    syncStripWatched(optimisticKeys, true);
    const code = episodeShortCode(season, number) || title;
    const msg = `Marked watched through ${code}`;
    setNotice(`${msg}.`);
    try {
      const result: any = await setLibraryItemsWatchedBulk({
        up_to_rating_key: epKey,
        watched: true,
      });
      const changedKeys: string[] = Array.isArray(result?.changed_rating_keys)
        ? result.changed_rating_keys
        : optimisticKeys;
      for (const k of changedKeys) {
        rememberContinueWatchingProgress({
          ratingKey: k,
          showRatingKey: String(show?.rating_key || "").trim(),
          offsetMs: 0,
          finished: true,
        });
      }
      toast({
        tone: "success",
        text: msg,
        actionLabel: changedKeys.length ? "Undo" : undefined,
        onAction: changedKeys.length
          ? () => {
              void (async () => {
                setWatched(prevWatched);
                setPayload(prevPayload);
                setNotice("Undid mark watched up to here.");
                try {
                  await setLibraryItemsWatchedBulk({
                    rating_keys: changedKeys,
                    watched: false,
                  });
                } catch {
                  setWatched(true);
                  syncStripWatched(optimisticKeys, true);
                }
              })();
            }
          : undefined,
        testId: "episode-watched-toast",
        actionTestId: "episode-watched-toast-undo",
      });
    } catch (err) {
      setWatched(prevWatched);
      setPayload(prevPayload);
      setNotice((err as { message?: string })?.message || "Could not update watched state.");
    } finally {
      setBusy(false);
    }
  }

  async function share() {
    const url = typeof window !== "undefined" ? window.location.href : "";
    try {
      if (typeof navigator !== "undefined" && navigator.share) {
        await navigator.share({ title: `${show.title || ""} · ${title}`.trim(), url });
        return;
      }
      await navigator.clipboard.writeText(url);
      setNotice("Link copied.");
    } catch {
      /* closed the share sheet */
    }
  }

  const neighbor = (item: any, dir: "prev" | "next") => {
    if (!item?.rating_key) return <span className="epd-navc epd-navc--empty" aria-hidden="true" />;
    const crossing = item.season_number !== season;
    const code = crossing
      ? episodeShortCode(item.season_number, item.episode_number)
      : `E${item.episode_number}`;
    const neighborAir = formatEpisodeAirDate(item.air_date ?? item.aired_at);
    return (
      <Link
        to={libraryEpisodePath(item.rating_key)}
        className={`epd-navc epd-navc--${dir}`}
        data-testid={dir === "prev" ? "episode-detail-prev" : "episode-detail-next"}
      >
        {dir === "prev" ? (
          <span className="material-symbols-outlined epd-navc-chev" aria-hidden="true">
            chevron_left
          </span>
        ) : null}
        <Still
          src={item.still_url}
          fallback={show.backdrop_url}
          title={item.title || "Episode"}
          seed={String(item.rating_key)}
          className="epd-navc-still"
        />
        <span className="epd-navc-copy">
          <span className="epd-navc-label">
            {dir === "prev" ? "Previous" : "Next"} · {code}
            {neighborAir ? (
              <>
                {" · "}
                <span className={neighborAir.isFuture ? "epd-air-future" : undefined}>
                  {neighborAir.text}
                </span>
              </>
            ) : null}
          </span>
          <span className="epd-navc-title">{item.title || "Episode"}</span>
        </span>
        {dir === "next" ? (
          <span className="material-symbols-outlined epd-navc-chev" aria-hidden="true">
            chevron_right
          </span>
        ) : null}
      </Link>
    );
  };

  return shell(
    <article className="epd-root" data-testid="episode-detail">
      <nav className="epd-crumb" aria-label="Breadcrumb" data-testid="episode-detail-breadcrumb">
        {showPath ? (
          <Link to={showPath} data-testid="episode-detail-show-link">
            {show.title || "Show"}
          </Link>
        ) : (
          <span>{show.title || "Show"}</span>
        )}
        {season != null ? (
          <>
            <span className="material-symbols-outlined" aria-hidden="true">
              chevron_right
            </span>
            {showPath ? (
              <Link to={seasonHref(showPath, season)} data-testid="episode-detail-season-link">
                Season {season}
              </Link>
            ) : (
              <span>Season {season}</span>
            )}
          </>
        ) : null}
        {number != null ? (
          <>
            <span className="material-symbols-outlined epd-crumb-last" aria-hidden="true">
              chevron_right
            </span>
            <span className="epd-crumb-last" aria-current="page">
              Episode {number}
            </span>
          </>
        ) : null}
      </nav>

      <section className="epd-top">
        {playTo ? (
          <Link
            to={playTo}
            className="epd-still"
            aria-label={`${resume ? "Resume" : "Play"} ${title}`}
            data-testid="episode-detail-still"
          >
            <Still
              src={payload.still_url}
              fallback={show.backdrop_url}
              title={title}
              seed={String(episode.rating_key)}
              progress={pct}
            />
            <span className="epd-play" aria-hidden="true">
              <span className="material-symbols-outlined">play_arrow</span>
            </span>
          </Link>
        ) : (
          <div className="epd-still" data-testid="episode-detail-still">
            <Still
              src={payload.still_url}
              fallback={show.backdrop_url}
              title={title}
              seed={String(episode.rating_key)}
              progress={pct}
            />
          </div>
        )}

        <div className="epd-details">
          <div className="epd-show">
            <span className="epd-show-poster">
              <PosterArt
                posterUrl={show.poster_url}
                title={show.title}
                itemId={show.rating_key || show.id}
              />
            </span>
            <span>
              <strong>{show.title}</strong>
              {showMeta ? <span className="epd-show-meta">{showMeta}</span> : null}
            </span>
          </div>
          <p className="epd-no" data-testid="episode-detail-code">
            {episodeEyebrow(season, number)}
          </p>
          <h1 className="epd-title" data-testid="episode-detail-title" title={title}>
            {title}
          </h1>
          <div className="td-facts epd-facts" data-testid="episode-detail-facts">
            {airedFull ? (
              <span
                className={`td-fact${airedFull.isFuture ? " epd-air-future" : ""}`}
                data-testid="episode-detail-air-date"
              >
                {airedFull.text}
              </span>
            ) : null}
            {runtime ? <span className="td-fact">{runtime}</span> : null}
            {show.content_rating ? <span className="td-badge">{show.content_rating}</span> : null}
          </div>

          <div
            className="td-actions epd-actions"
            role="group"
            aria-label="Episode actions"
            data-testid="episode-detail-cta"
          >
            {playTo ? (
              <div className="play-split">
                <Link
                  to={playTo}
                  className={`td-btn-primary${resume ? " is-resume" : ""}`}
                  data-testid="episode-detail-play"
                >
                  <span className="material-symbols-outlined td-btn-icon" aria-hidden="true">
                    play_arrow
                  </span>
                  <span className="td-btn-primary-label">
                    {(() => {
                      const label = resumeLabel(resume);
                      if (!resume || !label.includes(" · ")) return label;
                      const parts = label.split(" · ");
                      return (
                        <>
                          <span>{parts[0]} · </span>
                          <span className="td-btn-time">{parts.slice(1).join(" · ")}</span>
                        </>
                      );
                    })()}
                  </span>
                  {resume && pct > 0 ? (
                    <span className="td-resume-bar" aria-hidden="true">
                      <span className="td-resume-bar-fill" style={{ width: `${pct}%` }} />
                    </span>
                  ) : null}
                </Link>
                <PlayFromStart to={startOverTo} className="td-btn-primary" />
              </div>
            ) : null}
            <button
              type="button"
              className={`td-icon-btn${isWatched ? " is-active" : ""}`}
              aria-pressed={isWatched}
              aria-label={isWatched ? "Mark unwatched" : "Mark watched"}
              title={isWatched ? "Mark unwatched" : "Mark watched"}
              disabled={busy}
              onClick={() => void toggleWatched()}
              data-testid="episode-detail-watched"
            >
              <span className="material-symbols-outlined td-btn-icon" aria-hidden="true">
                check
              </span>
            </button>
            <button
              type="button"
              className="td-icon-btn epd-desktop-only"
              aria-label="Share"
              title="Share"
              onClick={share}
              data-testid="episode-detail-share"
            >
              <span className="material-symbols-outlined td-btn-icon" aria-hidden="true">
                ios_share
              </span>
            </button>
            <div className="epd-more" ref={moreRef}>
              <button
                type="button"
                className="td-icon-btn"
                aria-label="More"
                aria-haspopup="menu"
                aria-expanded={moreOpen}
                onClick={() => setMoreOpen((open) => !open)}
                data-testid="episode-detail-cta-more"
              >
                <span className="material-symbols-outlined td-btn-icon" aria-hidden="true">
                  more_horiz
                </span>
              </button>
              {moreOpen ? (
                <div className="epd-menu" role="menu" data-testid="episode-detail-menu">
                  {startOverTo ? (
                    <Link
                      role="menuitem"
                      to={startOverTo}
                      className="epd-menu-item"
                      onClick={() => setMoreOpen(false)}
                      data-testid="episode-detail-menu-start-over"
                    >
                      <span className="material-symbols-outlined" aria-hidden="true">
                        restart_alt
                      </span>
                      <span>Start over</span>
                    </Link>
                  ) : null}
                  <button
                    type="button"
                    role="menuitem"
                    className="epd-menu-item"
                    disabled={busy}
                    onClick={() => {
                      setMoreOpen(false);
                      void toggleWatched(!isWatched);
                    }}
                    data-testid="episode-detail-menu-watched"
                  >
                    <span className="material-symbols-outlined" aria-hidden="true">
                      {isWatched ? "remove_done" : "check"}
                    </span>
                    <span>{isWatched ? "Mark unwatched" : "Mark watched"}</span>
                  </button>
                  <button
                    type="button"
                    role="menuitem"
                    className="epd-menu-item"
                    disabled={busy}
                    onClick={() => void markWatchedUpToHere()}
                    data-testid="episode-detail-menu-up-to-here"
                  >
                    <span className="material-symbols-outlined" aria-hidden="true">
                      playlist_add_check
                    </span>
                    <span>Mark watched up to here</span>
                  </button>
                  {plexHref ? (
                    <a
                      role="menuitem"
                      href={plexHref}
                      target="_blank"
                      rel="noreferrer"
                      className="epd-menu-item"
                      onClick={() => setMoreOpen(false)}
                      data-testid="episode-detail-plex"
                    >
                      <span className="material-symbols-outlined" aria-hidden="true">
                        open_in_new
                      </span>
                      <span>Open in Plex</span>
                    </a>
                  ) : null}
                </div>
              ) : null}
            </div>
          </div>
          <p className="epd-notice" role="status" aria-live="polite">
            {notice}
          </p>

          {synopsis ? (
            <div className="epd-syn" data-testid="episode-detail-synopsis">
              <p className={`epd-syn-text${synOpen ? " is-open" : ""}`}>{synopsis}</p>
              {synopsis.length > 260 ? (
                <button
                  type="button"
                  className="epd-syn-more"
                  aria-expanded={synOpen}
                  onClick={() => setSynOpen((o) => !o)}
                >
                  {synOpen ? "Less" : "More"}
                </button>
              ) : null}
            </div>
          ) : null}
        </div>
      </section>

      <section className="epd-body">
        <div className="epd-body-main">
          {guests.length ? (
            <section
              className="td-cast"
              aria-labelledby="epd-guests"
              data-testid="episode-detail-guests"
            >
              <h2 className="td-section-heading" id="epd-guests">
                Guest cast
              </h2>
              <ul className="td-cast-grid">
                {guests.map((person) => (
                  <CreditFace key={`${person.name}-${person.character}`} person={person} />
                ))}
              </ul>
            </section>
          ) : null}
          {crew.length ? (
            <section aria-labelledby="epd-crew" data-testid="episode-detail-crew">
              <h2 className="td-section-heading" id="epd-crew">
                Written &amp; directed
              </h2>
              <div className="td-chip-row">
                {crew.map((person) => {
                  const to = personPath(personRef(person));
                  const label = `${person.name} · ${person.role}`;
                  return to ? (
                    <Link key={label} to={to} className="td-chip">
                      {label}
                    </Link>
                  ) : (
                    <span key={label} className="td-chip">
                      {label}
                    </span>
                  );
                })}
              </div>
            </section>
          ) : null}
        </div>
        <section
          className="td-details"
          aria-labelledby="epd-facts"
          data-testid="episode-detail-details"
        >
          <h2 className="td-section-heading" id="epd-facts">
            Details
          </h2>
          <dl className="td-details-list">
            {airedDetails ? (
              <div className="td-detail-row">
                <dt>{airedFull?.isFuture ? "Airs" : "Aired"}</dt>
                <dd>{airedDetails}</dd>
              </div>
            ) : null}
            {runtime ? (
              <div className="td-detail-row">
                <dt>Runtime</dt>
                <dd>{runtime}</dd>
              </div>
            ) : null}
            {size ? (
              <div className="td-detail-row">
                <dt>In your library</dt>
                <dd>{size}</dd>
              </div>
            ) : null}
            {yourProgress ? (
              <div className="td-detail-row">
                <dt>Your progress</dt>
                <dd data-testid="episode-detail-your-progress">{yourProgress}</dd>
              </div>
            ) : null}
            {payload.facts_from ? (
              <div className="td-detail-row">
                <dt>Guests and stills</dt>
                <dd>
                  <a href={payload.facts_from} target="_blank" rel="noreferrer">
                    TVmaze
                  </a>{" "}
                  (CC BY-SA)
                </dd>
              </div>
            ) : null}
          </dl>
        </section>
      </section>

      {strip.length > 1 ? (
        <section
          className="epd-season"
          aria-labelledby="epd-season-title"
          data-testid="episode-detail-season"
        >
          <header className="epd-sechead">
            <h2 className="td-section-heading" id="epd-season-title">
              More in Season {season}
            </h2>
            {showPath ? (
              <Link className="epd-sechead-more" to={seasonHref(showPath, season)}>
                All episodes
              </Link>
            ) : null}
          </header>
          <ul className="epd-strip">
            {strip.map((item) => {
              const itemPct = progressPercent(item.progress, item.runtime_minutes);
              return (
                <li
                  key={item.rating_key}
                  className={`epd-card${item.current ? " is-current" : ""}`}
                  data-testid="episode-detail-season-card"
                >
                  <Link
                    to={libraryEpisodePath(item.rating_key)}
                    className="epd-card-link"
                    aria-current={item.current ? "page" : undefined}
                  >
                    <Still
                      src={item.still_url}
                      fallback={show.backdrop_url}
                      title={item.title || "Episode"}
                      seed={String(item.rating_key)}
                      progress={itemPct}
                      className="epd-card-still"
                    />
                    <span className="epd-card-no">{stripLabel(item)}</span>
                    <span className="epd-card-title">{item.title || "Episode"}</span>
                    {item.runtime_minutes ? (
                      <span className="epd-card-runtime">{item.runtime_minutes} min</span>
                    ) : null}
                  </Link>
                </li>
              );
            })}
          </ul>
        </section>
      ) : null}

      {payload.prev_episode || payload.next_episode ? (
        <nav className="epd-nav" aria-label="Episode neighbors">
          {neighbor(payload.prev_episode, "prev")}
          {neighbor(payload.next_episode, "next")}
        </nav>
      ) : null}
    </article>,
  );
}
