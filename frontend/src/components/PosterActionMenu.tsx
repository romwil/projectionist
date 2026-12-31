import { useEffect, useRef, useState } from "react";
import { toast, type ToastTone } from "../lib/toast";
import { createPortal } from "react-dom";
import { Link, useLocation } from "react-router-dom";
import { useAnchoredPopover } from "../hooks/useAnchoredPopover";
import {
  addCuratedListItem,
  addWatchlistPin,
  deleteLibraryItems,
  listCuratedLists,
  markBadMedia,
  savePreference,
  setLibraryItemWatched,
} from "../api/client";
import { notifyTasteDismissed, tastePayload } from "../lib/memberTouches";
import MarkBadMediaDialog from "./MarkBadMediaDialog";
import { useConfirmModal } from "../hooks/useConfirmModal";
import { useAuthGate } from "./UserMenu";
import ReportMediaIssueModal from "./ReportMediaIssueModal";
import TitleDetailLink from "./TitleDetailLink";
import { chatAboutTitleHref, recommendLikeHref } from "../lib/backNav.js";
import {
  canWatchOnPlex,
  libraryWatchTo,
  plexPlayRatingKey,
  plexWatchUrl,
  titleDetailPath,
} from "../lib/titleLinks.js";
import { commitPosterWatched, posterWatchAction, watchedStatePatch } from "../lib/posterWatchAction.js";
import {
  notifyLibraryItemsDeleted,
  rememberContinueWatchingProgress,
} from "../lib/exploreHubCache.js";

function placePosterMenu(anchor: any, menu: any) {
  const margin = 8;
  const above = anchor.top - margin - menu.height;
  const below = anchor.bottom + margin;
  const top = above >= margin || below + menu.height > window.innerHeight
    ? Math.max(margin, Math.min(above, window.innerHeight - menu.height - margin))
    : Math.min(below, window.innerHeight - menu.height - margin);
  const left = Math.max(margin, Math.min(anchor.left, window.innerWidth - menu.width - margin));
  return { top: `${top}px`, left: `${left}px` };
}

/** Props for PosterActionMenu. `any` = API/handler bags until Wave 4 client generics. */
type PosterActionMenuProps = {
  item?: any;
  onRecommend?: (...args: any[]) => void;
  onSeed?: (...args: any[]) => void;
  onTogglePin?: (...args: any[]) => void;
  pinned?: boolean;
  onRemovedFromList?: (...args: any[]) => void;
  listId?: string;
  listItemId?: string;
  onRemoveFromList?: (...args: any[]) => void;
  onWatchedChange?: (...args: any[]) => void;
  motifWhy?: any;
};

export default function PosterActionMenu({
  item,
  onRecommend,
  onSeed,
  onTogglePin,
  pinned = false,
  onRemovedFromList,
  listId,
  listItemId,
  onRemoveFromList,
  onWatchedChange,
  motifWhy,
}: PosterActionMenuProps) {
  const { isOwner, multiUserEnabled, role } = useAuthGate();
  const location = useLocation();
  const { confirm, modal } = useConfirmModal();
  const [lists, setLists] = useState<any[]>([]);
  const [listOpen, setListOpen] = useState(false);
  const [reportOpen, setReportOpen] = useState(false);
  const [badMediaOpen, setBadMediaOpen] = useState(false);
  const [badMediaLoading, setBadMediaLoading] = useState(false);
  // Optimistic overlay so the menu label + card reflect a completed scrobble
  // without waiting on a parent refresh.
  const [watchPatch, setWatchPatch] = useState<any | null>(null);
  const { open, setOpen, rootRef, popoverRef, popoverStyle } = useAnchoredPopover({
    closeOnEscape: true,
    anchorSelector: ".poster-action-grip",
    placement: placePosterMenu,
    repositionKey: `${listOpen}`,
  });
  const detailPath = titleDetailPath({ ...item, in_library: true });
  const playHref = canWatchOnPlex(item) ? libraryWatchTo(plexPlayRatingKey(item), location as never) : null;
  const plexHref = item?.plex_watch_url || (canWatchOnPlex(item) ? plexWatchUrl(item.rating_key) : "");
  const effectiveItem = watchPatch ? { ...item, ...watchPatch } : item;
  const watchAction = posterWatchAction(effectiveItem, { role, multiUserEnabled });


  function flashStatus(message: any, tone: ToastTone = "info") {
    setOpen(false);
    setListOpen(false);
    toast({ id: "poster-action-flash", text: message, tone, testId: "poster-action-flash" });
  }

  async function openLists() {
    setListOpen(true);
    try {
      const payload = await listCuratedLists();
      setLists(payload?.items || payload || []);
    } catch (error: unknown) {
      flashStatus((error as { message?: string }).message || "Could not load lists.", "error");
    }
  }

  async function addToList(list: any) {
    try {
      await addCuratedListItem(list.id, {
        tmdb_id: item?.tmdb_id || undefined,
        tvdb_id: item?.tvdb_id || undefined,
        media_type: item?.media_type,
        title: item?.title,
        library_item_id: item?.id && Number.isInteger(Number(item.id)) ? Number(item.id) : undefined,
      });
      flashStatus(`Added to ${list.name || "list"}.`);
    } catch (error: unknown) {
      flashStatus((error as { message?: string }).message || "Could not add to list.", "error");
    }
  }

  async function togglePin() {
    try {
      if (onTogglePin) await onTogglePin(item);
      else await addWatchlistPin({ tmdb_id: item?.tmdb_id, tvdb_id: item?.tvdb_id, media_type: item?.media_type, title: item?.title });
      flashStatus(pinned ? "Removed from watchlist." : "Pinned to watchlist.");
    } catch (error: unknown) {
      flashStatus((error as { message?: string }).message || "Could not update watchlist.", "error");
    }
  }

  async function toggleWatched() {
    if (!watchAction) return;
    const nextWatched = watchAction.nextWatched;
    const previousPatch = watchPatch;
    const optimisticPatch = watchedStatePatch(nextWatched);
    setWatchPatch(optimisticPatch);
    onWatchedChange?.(item, optimisticPatch, null);
    try {
      const { patch, result } = await commitPosterWatched(effectiveItem, {
        watched: nextWatched,
        setWatched: setLibraryItemWatched,
        rememberProgress: rememberContinueWatchingProgress,
      });
      setWatchPatch(patch);
      onWatchedChange?.(item, patch, result);
      flashStatus(nextWatched ? "Marked as watched." : "Marked as unwatched.");
    } catch (error: unknown) {
      setWatchPatch(previousPatch);
      onWatchedChange?.(item, previousPatch, null);
      flashStatus((error as { message?: string }).message || "Could not update watched state.", "error");
    }
  }

  async function deleteIndex() {
    setOpen(false);
    if (
      !(await confirm({
        title: "Remove from index",
        body: `Remove "${item.title || "this title"}" from the Projectionist index? Plex files are not deleted.`,
        confirmLabel: "Remove",
        danger: true,
      }))
    ) {
      return;
    }
    try {
      const ratingKey = item.rating_key || item.plex_rating_key;
      await deleteLibraryItems([ratingKey]);
      notifyLibraryItemsDeleted({
        ratingKeys: [ratingKey],
        tmdbIds: item?.tmdb_id != null ? [item.tmdb_id] : [],
        mediaType: item?.media_type,
      });
      flashStatus("Removed from the Projectionist index.");
    } catch (error: unknown) {
      flashStatus((error as { message?: string }).message || "Could not remove title.", "error");
    }
  }

  async function handleMarkBadMedia() {
    setBadMediaLoading(true);
    try {
      await markBadMedia({
        rating_key: item.rating_key || item.plex_rating_key || undefined,
        tmdb_id: item?.tmdb_id ?? undefined,
        tvdb_id: item?.tvdb_id ?? undefined,
        media_type: item?.media_type || undefined,
      });
      setBadMediaOpen(false);
      flashStatus("Asked Radarr/Sonarr to replace the bad file. No exclusion added.");
    } catch (error: unknown) {
      flashStatus((error as { message?: string }).message || "Could not mark media for replacement.", "error");
    } finally {
      setBadMediaLoading(false);
    }
  }

  const popover = open && typeof document !== "undefined" ? createPortal(
    <div className="poster-action-popover" ref={popoverRef} role="menu" style={popoverStyle || { visibility: "hidden" }}>
      {detailPath ? (
        <TitleDetailLink className="poster-action-item" item={{ ...item, in_library: true }} onClick={() => setOpen(false)}>
          Open details
        </TitleDetailLink>
      ) : null}
      {playHref ? <Link className="poster-action-item" to={playHref} onClick={() => setOpen(false)}>Play</Link> : null}
      {plexHref ? <a className="poster-action-item" href={plexHref} target="_blank" rel="noopener noreferrer">Open in Plex</a> : null}
      {watchAction ? <button type="button" className="poster-action-item" onClick={toggleWatched}>{watchAction.label}</button> : null}
      <button type="button" className="poster-action-item" onClick={togglePin}>{pinned ? "Remove from watchlist" : "Add to watchlist"}</button>
      {listId && onRemoveFromList ? <button type="button" className="poster-action-item" onClick={async () => { await onRemoveFromList(listId, listItemId); onRemovedFromList?.(); flashStatus("Removed from this collection."); }}>Remove from this collection</button> : null}
      <button type="button" className="poster-action-item" onClick={openLists}>Add to list or playlist…</button>
      {listOpen ? <div className="poster-action-submenu">
        {lists.length ? lists.map((list) => <button key={list.id} type="button" className="poster-action-item" onClick={() => addToList(list)}>{list.name} <span>{list.list_kind === "playlist" ? "Playlist" : "List"}</span></button>) : <span className="poster-action-label">No lists yet</span>}
      </div> : null}
      {onRecommend && multiUserEnabled ? <button type="button" className="poster-action-item" onClick={() => { onRecommend(item); setOpen(false); }}>Recommend</button> : null}
      {item?.title ? <Link className="poster-action-item" to={recommendLikeHref(item)} onClick={() => setOpen(false)}>Recommend like this in chat</Link> : null}
      {item?.title ? <Link className="poster-action-item" to={chatAboutTitleHref(item)} onClick={() => setOpen(false)}>Chat about this</Link> : null}
      {item?.title ? (
        <button
          type="button"
          className="poster-action-item"
          data-testid="poster-action-more-like"
          onClick={() => {
            void savePreference(tastePayload(item, "positive"))
              .then(() => {
                onSeed?.(item);
                flashStatus("We’ll look for more like this.");
              })
              .catch((error: unknown) =>
                flashStatus((error as { message?: string }).message || "Could not save that.", "error"),
              );
            setOpen(false);
          }}
        >
          More like this
        </button>
      ) : null}
      {item?.title ? (
        <button
          type="button"
          className="poster-action-item"
          data-testid="poster-action-not-for-me"
          onClick={() => {
            void savePreference(tastePayload(item, "dismiss"))
              .then(() => {
                notifyTasteDismissed(item);
                flashStatus("We’ll leave this one off Explore.");
              })
              .catch((error: unknown) =>
                flashStatus((error as { message?: string }).message || "Could not save that.", "error"),
              );
            setOpen(false);
          }}
        >
          Not for me
        </button>
      ) : null}
      {motifWhy ? <button type="button" className="poster-action-item" onClick={() => { flashStatus(motifWhy.summary || "This title matches the current context."); }}>Why this?</button> : null}
      <button type="button" className="poster-action-item" onClick={() => setReportOpen(true)}>Report issue…</button>
      {isOwner ? <div className="poster-action-owner">
        <span className="poster-action-label">Owner tools</span>
        {item?.rating_key || item?.plex_rating_key ? (
          <>
            <button type="button" className="poster-action-item" data-testid="poster-action-mark-bad-media" onClick={() => { setOpen(false); setBadMediaOpen(true); }}>
              Mark as bad media
            </button>
            <button type="button" className="poster-action-item" data-tone="danger" onClick={deleteIndex}>Delete from index</button>
          </>
        ) : null}
      </div> : null}
    </div>,
    document.body,
  ) : null;

  return <div className="poster-action-menu" ref={rootRef}>
    <button type="button" className="poster-action-grip" aria-label={`Actions for ${item?.title || "title"}`} aria-expanded={open} onClick={(event) => { event.preventDefault(); event.stopPropagation(); setOpen((value: any) => !value); }}>
      <span aria-hidden="true">⋮</span>
    </button>
    {popover}
    <ReportMediaIssueModal item={item} open={reportOpen} onClose={() => setReportOpen(false)} onReported={() => flashStatus("Issue reported to the owner queue.")} />
    <MarkBadMediaDialog
      open={badMediaOpen}
      title={item?.title || "Untitled"}
      mediaType={item?.media_type || "movie"}
      loading={badMediaLoading}
      onCancel={() => setBadMediaOpen(false)}
      onConfirm={handleMarkBadMedia}
    />
    {modal}
  </div>;
}
