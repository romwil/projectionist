import { useEffect, useId, useRef, useState } from "react";
import { trailerPageUrl } from "../../lib/trailerLink";
import { Link, useLocation, useNavigate } from "react-router-dom";
import {
  getFeatures,
  listSendTargets,
  openBrowserTab,
  openSharedSession,
  throwToAppleTv,
} from "../../api/client";
import { resolveAddCapability } from "../../lib/addActions.js";
import { peekViewerAutoconfirmsAdds, peekViewerIsYouth } from "../../lib/authGate.js";
import { canOwnerDeleteLibraryTitle } from "../../lib/bulkLibraryDelete.js";
import {
  capabilityOn,
  openSessionBody,
  playInFailSentence,
  playInSentSentence,
  sendTargetHint,
  sendTargetRows,
  type SendTarget,
} from "../../lib/sessionRemote";
import { canMarkTitleWatched, isTitleWatched } from "../../lib/titleDetailExtras.js";
import PlayFromStart from "../PlayFromStart";
import { formatResumeButtonLabel, type TitleResume } from "../../lib/titleDetailNew";
import { libraryWatchTo, plexPlayRatingKey, plexWatchUrl } from "../../lib/titleLinks.js";

export interface TitleActionsProps {
  detail: Record<string, any>;
  multiUserEnabled: boolean;
  userRole: string;
  requestPath: string;
  onList: boolean;
  listBusy: boolean;
  onToggleList: () => void;
  addStatus: string | null;
  addMessage: string;
  watchStatus: string | null;
  watchMessage: string;
  deleting: boolean;
  markingBadMedia: boolean;
  badMediaMessage: string;
  onRequestAdd: () => void;
  onToggleWatched: () => void;
  onOpenRecommend: () => void;
  onOpenDelete: () => void;
  onOpenMarkBadMedia: () => void;
  onMoreLikeThis?: () => void;
  onNotForMe?: () => void;
  tasteBusy?: boolean;
}

export default function TitleActions({
  detail,
  multiUserEnabled,
  userRole,
  requestPath,
  onList,
  listBusy,
  onToggleList,
  addStatus,
  addMessage,
  watchStatus,
  watchMessage,
  deleting,
  markingBadMedia,
  badMediaMessage,
  onRequestAdd,
  onToggleWatched,
  onOpenRecommend,
  onOpenDelete,
  onOpenMarkBadMedia,
  onMoreLikeThis,
  onNotForMe,
  tasteBusy = false,
}: TitleActionsProps) {
  const location = useLocation();
  const navigate = useNavigate();
  const menuId = useId();
  const moreWrapRef = useRef<HTMLDivElement | null>(null);
  const moreBtnRef = useRef<HTMLButtonElement | null>(null);
  const menuRef = useRef<HTMLDivElement | null>(null);
  const [moreOpen, setMoreOpen] = useState(false);
  const [targets, setTargets] = useState<SendTarget[]>([]);
  const [hostHere, setHostHere] = useState(false);
  const [roomError, setRoomError] = useState("");
  const [playInStatus, setPlayInStatus] = useState("");

  const inLibrary = Boolean(detail?.in_library);
  const mediaType = detail?.media_type === "show" ? "show" : "movie";
  const resume: TitleResume | null =
    inLibrary && detail?.resume && typeof detail.resume === "object"
      ? (detail.resume as TitleResume)
      : null;

  const baseRatingKey = String(plexPlayRatingKey(detail) || "").trim();
  const playRatingKey = String(resume?.plex_rating_key || baseRatingKey).trim();
  const playTo = inLibrary && playRatingKey ? libraryWatchTo(playRatingKey, location) : null;
  const startOverTo =
    inLibrary && resume && playRatingKey
      ? libraryWatchTo(playRatingKey, location, { startOver: true })
      : null;

  const trailerHref = trailerPageUrl(detail);
  const watched = isTitleWatched(detail);
  const canToggleWatched =
    mediaType === "movie" &&
    inLibrary &&
    canMarkTitleWatched(detail, { role: userRole, multiUserEnabled });
  const canShare = Boolean(multiUserEnabled);
  const plexHref = inLibrary
    ? plexWatchUrl(baseRatingKey, String(detail?.plex_machine_id || ""))
    : "";
  const canDeleteLibrary = canOwnerDeleteLibraryTitle(detail, {
    role: userRole,
    multiUserEnabled,
  });

  const addCap = resolveAddCapability({
    role: userRole,
    multiUserEnabled,
    requestPath,
    isYouth: peekViewerIsYouth(),
    autoconfirmAdds: peekViewerAutoconfirmsAdds(),
  });
  const canRequest =
    !inLibrary &&
    Boolean(addCap?.canAdd || addCap?.canRequest) &&
    Boolean(detail?.tmdb_id || detail?.tvdb_id);

  // Fetch send targets lazily only when the More menu opens
  useEffect(() => {
    if (!moreOpen || !inLibrary || !playRatingKey) return undefined;
    let cancelled = false;
    getFeatures()
      .then(async (features) => {
        const canSend = capabilityOn(features, "send_targets") || capabilityOn(features, "throw");
        if (!cancelled) setHostHere(capabilityOn(features, "browser_tab_host"));
        if (!canSend) return [];
        const payload = await listSendTargets(playRatingKey);
        return sendTargetRows(payload);
      })
      .then((rows) => {
        if (!cancelled) setTargets(rows);
      })
      .catch(() => {
        if (!cancelled) setTargets([]);
      });
    return () => {
      cancelled = true;
    };
  }, [moreOpen, inLibrary, playRatingKey]);

  // Outside click and Escape close the More menu and return focus to trigger
  useEffect(() => {
    if (!moreOpen) return undefined;
    const onPointerDown = (event: MouseEvent) => {
      if (moreWrapRef.current && !moreWrapRef.current.contains(event.target as Node)) {
        setMoreOpen(false);
      }
    };
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        event.preventDefault();
        setMoreOpen(false);
        moreBtnRef.current?.focus();
      }
    };
    document.addEventListener("mousedown", onPointerDown);
    document.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("mousedown", onPointerDown);
      document.removeEventListener("keydown", onKeyDown);
    };
  }, [moreOpen]);

  // Focus first item when menu opens
  useEffect(() => {
    if (!moreOpen) return;
    const first = menuRef.current?.querySelector<HTMLElement>('[role="menuitem"]');
    first?.focus();
  }, [moreOpen]);

  function onMenuKeyDown(event: React.KeyboardEvent<HTMLDivElement>) {
    const items = Array.from(
      menuRef.current?.querySelectorAll<HTMLElement>('[role="menuitem"]:not([disabled])') || [],
    );
    if (!items.length) return;
    const current = items.indexOf(document.activeElement as HTMLElement);
    if (event.key === "ArrowDown") {
      event.preventDefault();
      items[(current + 1 + items.length) % items.length]?.focus();
    } else if (event.key === "ArrowUp") {
      event.preventDefault();
      items[(current - 1 + items.length) % items.length]?.focus();
    } else if (event.key === "Home") {
      event.preventDefault();
      items[0]?.focus();
    } else if (event.key === "End") {
      event.preventDefault();
      items[items.length - 1]?.focus();
    } else if (event.key === "Tab") {
      setMoreOpen(false);
    }
  }

  async function handlePlayIn(target: SendTarget) {
    if (target.above_limit) return;
    setRoomError("");
    setPlayInStatus("");
    try {
      const result = (await throwToAppleTv(target.id, {
        kind: "title",
        media_type: mediaType,
        item_id: playRatingKey,
        id_type: "rating_key",
      })) as { status?: string; detail?: string };
      setPlayInStatus(
        playInSentSentence(target, String(result?.status || ""), String(result?.detail || "")),
      );
      setMoreOpen(false);
    } catch (err) {
      setRoomError(playInFailSentence(err instanceof Error ? err.message : ""));
    }
  }

  async function handleWatchHere() {
    setRoomError("");
    setPlayInStatus("");
    try {
      const tab = await openBrowserTab("This browser");
      const tabId = String(tab?.id || "");
      if (!tabId) throw new Error("This tab cannot host right now.");
      sessionStorage.setItem("pj-watch-together-tab", tabId);
      const session = await openSharedSession(openSessionBody(tabId, playRatingKey));
      const id = String(session?.id || "");
      if (!id) throw new Error("That room is not available.");
      setMoreOpen(false);
      navigate(`/watch-together/${encodeURIComponent(id)}`, {
        state: { tabId, ratingKey: playRatingKey },
      });
    } catch (err) {
      setRoomError(
        err instanceof Error && err.message ? err.message : "This tab cannot host right now.",
      );
    }
  }

  const resumeLabel = resume ? formatResumeButtonLabel(resume, mediaType) : "Play";
  const resumeParts = resume && resumeLabel.includes(" · ") ? resumeLabel.split(" · ") : null;
  const resumePct = resume ? Math.max(0, Math.min(100, Number(resume.progress_pct || 0))) : 0;
  const listLabel = onList ? "On My list" : "Add to My list";
  const watchedLabel = watched ? "Marked watched" : "Mark watched";

  const requestLabel =
    addStatus === "loading"
      ? "Requesting…"
      : addStatus === "success"
        ? "Requested"
        : requestPath === "seerr"
          ? "Request"
          : mediaType === "show"
            ? "Add show"
            : "Add movie";

  const hasMoreItems = Boolean(
    startOverTo ||
    plexHref ||
    canDeleteLibrary ||
    canToggleWatched ||
    canShare ||
    targets.length > 0 ||
    hostHere ||
    inLibrary,
  );

  return (
    <div className="td-actions-block">
      <div className="td-actions" role="group" aria-label="Title actions" data-testid="td-actions">
        {/* 1. Primary action: Play / Resume / Request / Not in library — never two amber buttons */}
        {inLibrary && playTo ? (
          <div className="play-split">
            <Link
              to={playTo}
              className={`td-btn-primary${resume ? " is-resume" : ""}`}
              aria-label={resume ? resumeLabel : `Play ${detail?.title || "title"}`}
              data-testid={resume ? "td-resume-btn" : "td-play-btn"}
            >
              <span className="material-symbols-outlined td-btn-icon" aria-hidden="true">
                play_arrow
              </span>
              <span className="td-btn-primary-label">
                {resumeParts ? (
                  <>
                    <span>{resumeParts[0]} · </span>
                    <span className="td-btn-time">{resumeParts.slice(1).join(" · ")}</span>
                  </>
                ) : (
                  resumeLabel
                )}
              </span>
              {resume && resumePct > 0 ? (
                <span className="td-resume-bar" aria-hidden="true">
                  <span className="td-resume-bar-fill" style={{ width: `${resumePct}%` }} />
                </span>
              ) : null}
            </Link>
            {Number(resume?.offset_ms || 0) > 0 ? (
              <PlayFromStart to={startOverTo} className="td-btn-primary" />
            ) : null}
          </div>
        ) : canRequest ? (
          <button
            type="button"
            className="td-btn-primary"
            disabled={addStatus === "loading" || addStatus === "success"}
            onClick={onRequestAdd}
            data-testid="td-request-btn"
          >
            <span className="td-btn-primary-label">{requestLabel}</span>
          </button>
        ) : (
          <span className="td-btn-unavailable" data-testid="td-not-in-library">
            Not in your library
          </span>
        )}

        {/* Secondary row (stays beside Play on desktop; compact icon cluster beside Play on phone) */}
        <div className="td-actions-secondary">
          {/* 2. Trailer */}
          {trailerHref ? (
            <a
              className="td-btn-ghost td-btn-trailer"
              href={trailerHref}
              target="_blank"
              rel="noopener noreferrer"
              aria-label="Trailer on TMDB, opens in a new tab"
              title="Trailer on TMDB"
              data-testid="td-trailer-btn"
            >
              <span className="material-symbols-outlined td-btn-icon" aria-hidden="true">
                movie
              </span>
              <span className="td-btn-trailer-label">Trailer</span>
            </a>
          ) : null}

          {onMoreLikeThis ? (
            <button
              type="button"
              className="td-btn-ghost td-btn-taste"
              onClick={onMoreLikeThis}
              disabled={tasteBusy}
              data-testid="td-more-like-btn"
            >
              ＋ More like this
            </button>
          ) : null}

          {onNotForMe ? (
            <button
              type="button"
              className="td-btn-ghost td-btn-taste"
              onClick={onNotForMe}
              disabled={tasteBusy}
              data-testid="td-not-for-me-btn"
            >
              Not for me
            </button>
          ) : null}

          {/* 3. My list */}
          <button
            type="button"
            className={`td-icon-btn${onList ? " is-active" : ""}`}
            aria-pressed={onList}
            aria-label={listLabel}
            title={listLabel}
            disabled={listBusy}
            onClick={onToggleList}
            data-testid="td-mylist-btn"
          >
            <span className="material-symbols-outlined td-btn-icon" aria-hidden="true">
              bookmark_add
            </span>
          </button>

          {/* 4. Watched (movies only; desktop/iPad visible, phone moves into More) */}
          {canToggleWatched ? (
            <button
              type="button"
              className={`td-icon-btn td-desktop-action${watched ? " is-active" : ""}`}
              aria-pressed={watched}
              aria-label={watchedLabel}
              title={watchedLabel}
              disabled={watchStatus === "loading"}
              onClick={onToggleWatched}
              data-testid="td-watched-btn"
            >
              <span className="material-symbols-outlined td-btn-icon" aria-hidden="true">
                {watched ? "check_circle" : "check"}
              </span>
            </button>
          ) : null}

          {/* 5. Share (desktop/iPad visible, phone moves into More) */}
          {canShare ? (
            <button
              type="button"
              className="td-icon-btn td-desktop-action"
              aria-label="Share with household"
              title="Share with household"
              onClick={onOpenRecommend}
              data-testid="td-share-btn"
            >
              <span className="material-symbols-outlined td-btn-icon" aria-hidden="true">
                ios_share
              </span>
            </button>
          ) : null}

          {/* 6. More menu */}
          {hasMoreItems ? (
            <div className="td-more-wrap" ref={moreWrapRef}>
              <button
                ref={moreBtnRef}
                type="button"
                className="td-icon-btn"
                aria-label="More actions"
                title="More actions"
                aria-haspopup="menu"
                aria-expanded={moreOpen}
                aria-controls={menuId}
                onClick={() => setMoreOpen((v) => !v)}
                data-testid="td-more-btn"
              >
                <span className="material-symbols-outlined td-btn-icon" aria-hidden="true">
                  more_horiz
                </span>
              </button>

              {moreOpen ? (
                <div
                  id={menuId}
                  ref={menuRef}
                  role="menu"
                  aria-label="More title actions"
                  className="td-more-menu"
                  onKeyDown={onMenuKeyDown}
                  data-testid="td-more-menu"
                >
                  {startOverTo ? (
                    <Link
                      role="menuitem"
                      to={startOverTo}
                      className="td-more-item"
                      onClick={() => setMoreOpen(false)}
                      data-testid="td-more-start-over"
                    >
                      <span className="material-symbols-outlined td-icon-sm" aria-hidden="true">
                        play_arrow
                      </span>
                      <span>Start over</span>
                    </Link>
                  ) : null}

                  {targets.length > 0 || hostHere ? (
                    <div className="td-more-group">
                      <p className="td-more-heading">Play in…</p>
                      {targets.filter((row) => row.group !== "yours").length ? (
                        <p className="play-in-group">Screens in the house</p>
                      ) : null}
                      {targets
                        .filter((row) => row.group !== "yours")
                        .map((target) => (
                          <button
                            key={target.id}
                            type="button"
                            role="menuitem"
                            className="td-more-item"
                            data-testid={`play-in-${target.id}`}
                            disabled={target.above_limit}
                            onClick={() => void handlePlayIn(target)}
                          >
                            <span className="material-symbols-outlined td-icon-sm" aria-hidden="true">
                              play_arrow
                            </span>
                            <span>
                              {target.label}
                              <span className="play-in-hint"> · {sendTargetHint(target)}</span>
                            </span>
                          </button>
                        ))}
                      {targets.filter((row) => row.group === "yours").length ? (
                        <p className="play-in-group">Your devices</p>
                      ) : null}
                      {targets
                        .filter((row) => row.group === "yours")
                        .map((target) => (
                          <button
                            key={target.id}
                            type="button"
                            role="menuitem"
                            className="td-more-item"
                            data-testid={`play-in-${target.id}`}
                            disabled={target.above_limit}
                            onClick={() => void handlePlayIn(target)}
                          >
                            <span className="material-symbols-outlined td-icon-sm" aria-hidden="true">
                              play_arrow
                            </span>
                            <span>
                              {target.label}
                              <span className="play-in-hint"> · {sendTargetHint(target)}</span>
                            </span>
                          </button>
                        ))}
                      {hostHere ? (
                        <button
                          type="button"
                          role="menuitem"
                          className="td-more-item"
                          data-testid="play-in-here"
                          onClick={() => void handleWatchHere()}
                        >
                          <span className="material-symbols-outlined td-icon-sm" aria-hidden="true">
                            play_arrow
                          </span>
                          <span>Watch together here</span>
                        </button>
                      ) : null}
                    </div>
                  ) : moreOpen && inLibrary && playRatingKey ? (
                    <div className="td-more-group">
                      <p className="td-more-heading">Play in…</p>
                      <p className="play-in-empty" data-testid="play-in-empty">
                        No other screens are signed in. Set one up and it shows here.
                      </p>
                    </div>
                  ) : null}

                  {plexHref ? (
                    <a
                      role="menuitem"
                      href={plexHref}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="td-more-item"
                      onClick={() => setMoreOpen(false)}
                      data-testid="td-more-plex"
                    >
                      <span className="material-symbols-outlined td-icon-sm" aria-hidden="true">
                        open_in_new
                      </span>
                      <span>Open in Plex</span>
                    </a>
                  ) : null}

                  {/* Phone-overflow actions */}
                  {canToggleWatched ? (
                    <button
                      type="button"
                      role="menuitem"
                      className="td-more-item td-phone-only-item"
                      onClick={() => {
                        setMoreOpen(false);
                        onToggleWatched();
                      }}
                    >
                      <span className="material-symbols-outlined td-icon-sm" aria-hidden="true">
                        {watched ? "check_circle" : "check"}
                      </span>
                      <span>{watched ? "Mark unwatched" : "Mark watched"}</span>
                    </button>
                  ) : null}

                  {canShare ? (
                    <button
                      type="button"
                      role="menuitem"
                      className="td-more-item td-phone-only-item"
                      onClick={() => {
                        setMoreOpen(false);
                        onOpenRecommend();
                      }}
                    >
                      <span className="material-symbols-outlined td-icon-sm" aria-hidden="true">
                        ios_share
                      </span>
                      <span>Share with household</span>
                    </button>
                  ) : null}

                  {inLibrary && canDeleteLibrary ? (
                    <>
                      <hr className="td-more-sep" />
                      <button
                        type="button"
                        role="menuitem"
                        className="td-more-item"
                        disabled={markingBadMedia}
                        onClick={() => {
                          setMoreOpen(false);
                          onOpenMarkBadMedia();
                        }}
                        data-testid="td-more-report"
                      >
                        <span className="material-symbols-outlined td-icon-sm" aria-hidden="true">
                          auto_awesome
                        </span>
                        <span>Report a problem</span>
                      </button>
                      <button
                        type="button"
                        role="menuitem"
                        className="td-more-item is-danger"
                        disabled={deleting}
                        onClick={() => {
                          setMoreOpen(false);
                          onOpenDelete();
                        }}
                        data-testid="td-more-remove"
                      >
                        <span className="material-symbols-outlined td-icon-sm" aria-hidden="true">
                          delete
                        </span>
                        <span>Remove from library</span>
                      </button>
                    </>
                  ) : null}
                </div>
              ) : null}
            </div>
          ) : null}
        </div>
      </div>

      {/* Inline status feedback */}
      {addMessage || watchMessage || badMediaMessage || roomError || playInStatus ? (
        <p className="td-action-feedback" role="status" aria-live="polite">
          {roomError || playInStatus || addMessage || watchMessage || badMediaMessage}
        </p>
      ) : null}
    </div>
  );
}
