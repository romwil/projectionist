import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type DragEvent,
  type FormEvent,
} from "react";
import { Link, useLocation, useNavigate, useParams } from "react-router-dom";
import {
  addCuratedListItem,
  deleteCuratedList,
  deleteCuratedListItem,
  getCourseSyllabus,
  getCuratedList,
  listHouseholdPeers,
  queryLibrary,
  reorderCuratedListItems,
  shareCuratedList,
  startCourseSyllabus,
  unshareCuratedList,
  updateCuratedList,
  updateCuratedListItem,
  updateSyllabusSession,
  type CuratedList,
  type CuratedListItem,
} from "../api/client";
import ConfirmModal from "../components/ConfirmModal";
import MessageText from "../components/MessageText";
import {
  chatPrefillHref,
  courseNeedsOrganizing,
  courseProgress,
  discussCoursePrompt,
  groupCourseModules,
  isInProgress,
  isWatched,
  nextCourseItem,
  organizeCoursePrompt,
  sessionForModule,
  type CourseModule,
  type SyllabusSessionLike,
} from "../lib/courseView";
import AppShell from "../layouts/AppShell";
import { libraryShelvesDetailPath } from "../lib/libraryTabs.js";
import {
  formatListDetailEyebrow,
  formatSharedWithSummary,
  listPreviewPosters,
  moveListItem,
  pickShuffleItem,
  playableListItems,
} from "../lib/listsFormat";
import { libraryWatchTo } from "../lib/theaterPlayer.js";
import { titleDetailPath } from "../lib/titleLinks.js";
import { toast } from "../lib/toast";

type HouseholdPeer = {
  id: string;
  display_name?: string;
  preferred_name?: string;
  name?: string;
  role?: string;
};

type SearchCandidate = {
  media_type?: string;
  tmdb_id?: number | null;
  rating_key?: string | null;
  title?: string;
  year?: number | null;
  poster_url?: string;
};

function peerDisplayName(peer: HouseholdPeer): string {
  return String(peer.preferred_name || peer.display_name || peer.name || "Member").trim();
}

function DetailPosterStack({ list }: { list: CuratedList }) {
  const posters = listPreviewPosters(list);
  const initial = (list.name || "L").trim().charAt(0).toUpperCase() || "L";
  return (
    <div className="ld-stack" aria-hidden="true">
      {[0, 1, 2].map((idx) => {
        const src = posters[idx];
        return (
          <div className="ld-stack-item" key={idx}>
            {src ? <img src={src} alt="" /> : <span>{idx === 0 ? initial : ""}</span>}
          </div>
        );
      })}
    </div>
  );
}

export default function ListDetailPage({ listId: propListId }: { listId?: string } = {}) {
  const { listId: paramListId } = useParams();
  const listId = propListId ?? paramListId ?? "";
  const navigate = useNavigate();
  const location = useLocation();
  const [list, setList] = useState<CuratedList | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  // Drag-and-drop state
  const [dragIndex, setDragIndex] = useState<number | null>(null);
  const [dragOverIndex, setDragOverIndex] = useState<number | null>(null);

  // Inline note editing state
  const [editingNoteId, setEditingNoteId] = useState<string | null>(null);
  const [noteDraft, setNoteDraft] = useState("");

  // Share modal state
  const [shareOpen, setShareOpen] = useState(false);
  const [peers, setPeers] = useState<HouseholdPeer[]>([]);
  const [peersLoading, setPeersLoading] = useState(false);
  const [shareBusyId, setShareBusyId] = useState<string | null>(null);
  const [shareError, setShareError] = useState("");
  const shareTriggerRef = useRef<HTMLButtonElement | null>(null);

  // Add title modal state
  const [addOpen, setAddOpen] = useState(false);
  const [searchQuery, setSearchQuery] = useState("");
  const [searchNote, setSearchNote] = useState("");
  const [searchResults, setSearchResults] = useState<SearchCandidate[]>([]);
  const [searchLoading, setSearchLoading] = useState(false);
  const [addingKey, setAddingKey] = useState<string | null>(null);
  const searchInputRef = useRef<HTMLInputElement | null>(null);
  const addTriggerRef = useRef<HTMLButtonElement | null>(null);

  // Edit list details modal state
  const [editOpen, setEditOpen] = useState(false);
  const [editName, setEditName] = useState("");
  const [editDesc, setEditDesc] = useState("");
  const [editError, setEditError] = useState("");
  const editNameRef = useRef<HTMLInputElement | null>(null);

  // Delete confirm modal
  const [deleteOpen, setDeleteOpen] = useState(false);

  const loadList = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const data = (await getCuratedList(listId)) as CuratedList;
      setList(data);
    } catch (err) {
      setError((err as { message?: string })?.message || "Could not load this list.");
      setList(null);
    } finally {
      setLoading(false);
    }
  }, [listId]);

  useEffect(() => {
    void loadList();
  }, [loadList]);

  // Course study sessions (one per module), for Mark studied.
  const [studySessions, setStudySessions] = useState<SyllabusSessionLike[]>([]);
  const [studyBusyKey, setStudyBusyKey] = useState("");
  const courseListId = list?.list_kind === "course" ? list.id : "";
  useEffect(() => {
    if (!courseListId) return undefined;
    let cancelled = false;
    getCourseSyllabus(courseListId)
      .then((res) => {
        if (!cancelled) setStudySessions(Array.isArray(res?.sessions) ? (res.sessions as SyllabusSessionLike[]) : []);
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, [courseListId]);

  // Escape key handling for modals
  useEffect(() => {
    if (!shareOpen && !addOpen && !editOpen) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key !== "Escape") return;
      event.preventDefault();
      if (shareOpen) {
        setShareOpen(false);
        shareTriggerRef.current?.focus();
      } else if (addOpen) {
        setAddOpen(false);
        addTriggerRef.current?.focus();
      } else if (editOpen) {
        setEditOpen(false);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [shareOpen, addOpen, editOpen]);

  // Load peers when Share modal opens
  useEffect(() => {
    if (!shareOpen) return;
    let cancelled = false;
    setPeersLoading(true);
    setShareError("");
    listHouseholdPeers()
      .then((res) => {
        if (cancelled) return;
        const rows = Array.isArray(res?.items) ? res.items : Array.isArray(res?.peers) ? res.peers : Array.isArray(res) ? res : [];
        setPeers(rows);
      })
      .catch((err) => {
        if (!cancelled) {
          setShareError((err as { message?: string })?.message || "Could not load household members.");
        }
      })
      .finally(() => {
        if (!cancelled) setPeersLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [shareOpen]);

  // Search library when Add title modal is open
  useEffect(() => {
    if (!addOpen) return;
    const focusTimer = window.setTimeout(() => searchInputRef.current?.focus(), 0);
    return () => window.clearTimeout(focusTimer);
  }, [addOpen]);

  useEffect(() => {
    if (!addOpen) return;
    let cancelled = false;
    const timer = window.setTimeout(() => {
      setSearchLoading(true);
      const q = searchQuery.trim();
      const filters = q
        ? { query: q, limit: 12, sort: "relevance" }
        : { limit: 12, sort: "added_at", sort_dir: "desc" };
      queryLibrary(filters)
        .then((res) => {
          if (cancelled) return;
          const items = Array.isArray(res?.items) ? res.items : Array.isArray(res) ? res : [];
          setSearchResults(items);
        })
        .catch(() => {
          if (!cancelled) setSearchResults([]);
        })
        .finally(() => {
          if (!cancelled) setSearchLoading(false);
        });
    }, 160);
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [addOpen, searchQuery]);

  useEffect(() => {
    if (!editOpen) return;
    const timer = window.setTimeout(() => editNameRef.current?.focus(), 0);
    return () => window.clearTimeout(timer);
  }, [editOpen]);

  const items: CuratedListItem[] = useMemo(() => (Array.isArray(list?.items) ? list.items : []), [list]);
  const playable = useMemo(() => playableListItems(items), [items]);
  const canEdit = Boolean(list?.can_edit);
  const isOwner = Boolean(list?.is_owner);
  const sharedSummary = useMemo(() => formatSharedWithSummary(list?.shared_with), [list?.shared_with]);

  function adoptUpdatedList(updated: CuratedList, copyMessage?: string) {
    setList(updated);
    if (updated.id && updated.id !== listId) {
      toast({ text: copyMessage || "Saved as your own copy", tone: "success" });
      navigate(libraryShelvesDetailPath(updated.id), { replace: true });
    }
  }

  const isCourse = list?.list_kind === "course";
  const courseModules = useMemo(() => (isCourse ? groupCourseModules(items) : []), [isCourse, items]);
  const progress = useMemo(() => (list && isCourse ? courseProgress(list, items) : null), [list, isCourse, items]);
  const continueItem = useMemo(() => (list && isCourse ? nextCourseItem(list, items) : null), [list, isCourse, items]);

  function playItem(item: CuratedListItem) {
    if (!item.rating_key) return;
    const to = libraryWatchTo(String(item.rating_key), location);
    if (to) navigate(to);
  }

  async function handleMarkStudied(module: CourseModule) {
    if (!list || studyBusyKey) return;
    setStudyBusyKey(module.key);
    try {
      let sessions = studySessions;
      let session = sessionForModule(module, sessions);
      if (!session) {
        const built = await startCourseSyllabus(list.id);
        sessions = Array.isArray(built?.sessions) ? (built.sessions as SyllabusSessionLike[]) : [];
        session = sessionForModule(module, sessions);
      }
      if (!session) throw new Error("This module has no study session yet.");
      const done = !session.completed_at;
      await updateSyllabusSession(session.id, { completed: done });
      const stamp = done ? Date.now() / 1000 : null;
      setStudySessions(sessions.map((entry) => (entry.id === session?.id ? { ...entry, completed_at: stamp } : entry)));
      toast({ tone: "success", text: done ? "Marked studied" : "Marked not studied" });
    } catch (err) {
      toast({ tone: "error", text: (err as { message?: string })?.message || "Could not update this module." });
    } finally {
      setStudyBusyKey("");
    }
  }

  function handlePlayInOrder() {
    const first = playable[0];
    if (!first?.rating_key) return;
    const to = libraryWatchTo(String(first.rating_key), location);
    if (to) navigate(to);
  }

  function handleShuffle() {
    const picked = pickShuffleItem(items);
    if (!picked?.rating_key) return;
    const to = libraryWatchTo(String(picked.rating_key), location);
    if (to) navigate(to);
  }

  async function persistOrder(nextItems: CuratedListItem[], prevItems: CuratedListItem[]) {
    if (!list || !canEdit) return;
    setList({ ...list, items: nextItems.map((it, idx) => ({ ...it, position: idx })) });
    setBusy(true);
    try {
      const updated = (await reorderCuratedListItems(
        list.id,
        nextItems.map((it) => it.id),
      )) as CuratedList;
      adoptUpdatedList(updated, "Reordered in your own copy of this list");
    } catch (err) {
      setList({ ...list, items: prevItems });
      toast({
        text: (err as { message?: string })?.message || "Could not reorder list.",
        tone: "error",
      });
    } finally {
      setBusy(false);
    }
  }

  function handleMove(fromIndex: number, toIndex: number) {
    if (!canEdit || busy) return;
    const next = moveListItem(items, fromIndex, toIndex);
    if (next.every((it, idx) => it.id === items[idx]?.id)) return;
    void persistOrder(next, items);
  }

  function onRowDragStart(event: DragEvent<HTMLLIElement>, index: number) {
    if (!canEdit) return;
    setDragIndex(index);
    event.dataTransfer.effectAllowed = "move";
    try {
      event.dataTransfer.setData("text/plain", String(index));
    } catch {
      // Ignore environments where setData is restricted.
    }
  }

  function onRowDragOver(event: DragEvent<HTMLLIElement>, index: number) {
    if (!canEdit || dragIndex === null) return;
    event.preventDefault();
    event.dataTransfer.dropEffect = "move";
    if (dragOverIndex !== index) setDragOverIndex(index);
  }

  function onRowDrop(event: DragEvent<HTMLLIElement>, dropIndex: number) {
    event.preventDefault();
    const from = dragIndex;
    setDragIndex(null);
    setDragOverIndex(null);
    if (!canEdit || from === null || from === dropIndex) return;
    handleMove(from, dropIndex);
  }

  function onRowDragEnd() {
    setDragIndex(null);
    setDragOverIndex(null);
  }

  async function handleSaveNote(item: CuratedListItem) {
    if (!list || !canEdit) return;
    setBusy(true);
    try {
      const res = await updateCuratedListItem(list.id, item.id, { note: noteDraft.trim() });
      const targetListId = res?.copied_list_id || res?.list_id || list.id;
      const refreshed = (await getCuratedList(targetListId)) as CuratedList;
      setEditingNoteId(null);
      setNoteDraft("");
      adoptUpdatedList(refreshed, "Saved note in your own copy of this list");
      toast({ text: "Note saved", tone: "success" });
    } catch (err) {
      toast({
        text: (err as { message?: string })?.message || "Could not save note.",
        tone: "error",
      });
    } finally {
      setBusy(false);
    }
  }

  async function handleRemoveItem(item: CuratedListItem) {
    if (!list || !canEdit) return;
    setBusy(true);
    try {
      const res = await deleteCuratedListItem(list.id, item.id);
      const targetListId = res?.copied_list_id || list.id;
      const refreshed = (await getCuratedList(targetListId)) as CuratedList;
      adoptUpdatedList(refreshed, "Removed title in your own copy of this list");
      toast({ text: `Removed “${item.title}”`, tone: "info" });
    } catch (err) {
      toast({
        text: (err as { message?: string })?.message || "Could not remove title.",
        tone: "error",
      });
    } finally {
      setBusy(false);
    }
  }

  async function handleAddCandidate(candidate: SearchCandidate) {
    if (!list || !canEdit) return;
    const key = `${candidate.media_type || "movie"}:${candidate.tmdb_id || candidate.rating_key || candidate.title}`;
    setAddingKey(key);
    try {
      const res = await addCuratedListItem(list.id, {
        media_type: candidate.media_type === "show" ? "show" : "movie",
        tmdb_id: candidate.tmdb_id ?? null,
        title: String(candidate.title || "Untitled"),
        note: searchNote.trim(),
      });
      const targetListId = res?.copied_list_id || res?.list_id || list.id;
      const refreshed = (await getCuratedList(targetListId)) as CuratedList;
      setSearchNote("");
      adoptUpdatedList(refreshed, "Added title in your own copy of this list");
      toast({ text: `Added “${candidate.title || "Title"}”`, tone: "success" });
    } catch (err) {
      toast({
        text: (err as { message?: string })?.message || "Could not add title.",
        tone: "error",
      });
    } finally {
      setAddingKey(null);
    }
  }

  async function handleToggleShare(memberId: string, shared: boolean, canMemberEdit: boolean) {
    if (!list || !isOwner) return;
    const prevList = list;
    const peer = peers.find((p) => p.id === memberId);
    const existing = Array.isArray(list.shared_with) ? list.shared_with : [];
    const nextShared = shared
      ? [
          ...existing.filter((entry) => entry.member_id !== memberId),
          {
            member_id: memberId,
            name: peer ? peerDisplayName(peer) : memberId,
            can_edit: canMemberEdit,
          },
        ]
      : existing.filter((entry) => entry.member_id !== memberId);
    setList({ ...list, shared_with: nextShared });
    setShareBusyId(memberId);
    setShareError("");
    try {
      const updated = shared
        ? ((await shareCuratedList(list.id, { member_id: memberId, can_edit: canMemberEdit })) as CuratedList)
        : ((await unshareCuratedList(list.id, memberId)) as CuratedList);
      setList(updated);
    } catch (err) {
      setList(prevList);
      setShareError((err as { message?: string })?.message || "Could not update sharing.");
    } finally {
      setShareBusyId(null);
    }
  }

  async function handleSaveDetails(event: FormEvent) {
    event.preventDefault();
    if (!list || !canEdit) return;
    const trimmed = editName.trim();
    if (!trimmed) {
      setEditError("Name cannot be empty.");
      editNameRef.current?.focus();
      return;
    }
    setBusy(true);
    setEditError("");
    try {
      const updated = (await updateCuratedList(list.id, {
        name: trimmed,
        description: editDesc.trim(),
      })) as CuratedList;
      setEditOpen(false);
      adoptUpdatedList(updated, "Saved your own copy of this list");
      toast({ text: "List updated", tone: "success" });
    } catch (err) {
      setEditError((err as { message?: string })?.message || "Could not update list.");
    } finally {
      setBusy(false);
    }
  }

  async function handleDeleteList() {
    if (!list || !isOwner) return;
    setDeleteOpen(false);
    setBusy(true);
    try {
      await deleteCuratedList(list.id);
      toast({ text: `Deleted “${list.name}”`, tone: "info" });
      navigate("/library?tab=shelves", { replace: true });
    } catch (err) {
      toast({
        text: (err as { message?: string })?.message || "Could not delete list.",
        tone: "error",
      });
    } finally {
      setBusy(false);
    }
  }

  const shareMap = useMemo(() => {
    const map = new Map<string, boolean>();
    for (const entry of list?.shared_with || []) {
      map.set(entry.member_id, Boolean(entry.can_edit));
    }
    return map;
  }, [list?.shared_with]);

  function renderRow(item: CuratedListItem, idx: number) {
    const href = titleDetailPath(item as any);
    const metaBits = [
      item.year ? String(item.year) : "",
      item.runtime_min ? `${item.runtime_min}m` : "",
      item.in_library === false ? "Not in library" : "",
    ].filter(Boolean);
    const isEditingNote = editingNoteId === item.id;
    const rowClass = [
      "ld-row",
      dragIndex === idx ? "is-dragging" : "",
      dragOverIndex === idx && dragIndex !== idx ? "is-drag-over" : "",
    ]
      .filter(Boolean)
      .join(" ");

    return (
      <li
        key={item.id}
        className={rowClass}
        data-testid="list-detail-row"
        data-item-id={item.id}
        draggable={canEdit && !isEditingNote}
        onDragStart={(e) => onRowDragStart(e, idx)}
        onDragOver={(e) => onRowDragOver(e, idx)}
        onDrop={(e) => onRowDrop(e, idx)}
        onDragEnd={onRowDragEnd}
      >
        <span className="ld-num" aria-hidden="true">
          {idx + 1}
        </span>

        <div className="ld-thumb" aria-hidden="true">
          {item.poster_url ? (
            <img src={item.poster_url} alt="" loading="lazy" />
          ) : (
            <span>{(item.title || "?").charAt(0).toUpperCase()}</span>
          )}
        </div>

        <div className="ld-row-main">
          {href && href !== "/library" ? (
            <Link to={href} className="ld-item-title">
              {item.title}
            </Link>
          ) : (
            <span className="ld-item-title">{item.title}</span>
          )}
          {metaBits.length > 0 || (isCourse && (isWatched(item) || isInProgress(item))) ? (
            <div className="ld-item-meta">
              {isCourse && isWatched(item) ? (
                <span className="course-mark is-watched" data-testid="course-item-watched">
                  <span className="material-symbols-outlined" aria-hidden="true">
                    check_circle
                  </span>
                  Watched
                </span>
              ) : isCourse && isInProgress(item) ? (
                <span className="course-mark is-progress" data-testid="course-item-in-progress">
                  <span className="material-symbols-outlined" aria-hidden="true">
                    timelapse
                  </span>
                  In progress
                </span>
              ) : null}
              {metaBits.join(" · ")}
            </div>
          ) : null}

          {isEditingNote ? (
            <form
              className="ld-note-form"
              onSubmit={(e) => {
                e.preventDefault();
                void handleSaveNote(item);
              }}
            >
              <input
                type="text"
                className="ld-note-input"
                aria-label={`Note for ${item.title}`}
                placeholder="Add a short note about this pick"
                maxLength={240}
                value={noteDraft}
                onChange={(e) => setNoteDraft(e.target.value)}
                autoFocus
              />
              <button type="submit" className="ls-btn ls-btn-sm ls-btn-primary" disabled={busy}>
                Save
              </button>
              <button
                type="button"
                className="ls-btn ls-btn-sm"
                onClick={() => {
                  setEditingNoteId(null);
                  setNoteDraft("");
                }}
              >
                Cancel
              </button>
            </form>
          ) : item.note && isCourse ? (
            <div className="ld-item-note course-note" data-testid="course-item-note">
              <MessageText content={item.note} markdown className="message-text course-note-text" />
            </div>
          ) : item.note ? (
            <p className="ld-item-note">
              “{item.note}”
              {item.added_by_name ? (
                <span className="ld-item-note-author">— {item.added_by_name}</span>
              ) : null}
            </p>
          ) : null}
        </div>

        {isCourse ? (
          <div className="course-row-actions">
            {item.rating_key && item.in_library !== false ? (
              <button
                type="button"
                className="ls-btn ls-btn-sm"
                onClick={() => playItem(item)}
                data-testid="course-item-play"
              >
                <span className="material-symbols-outlined" aria-hidden="true">
                  play_arrow
                </span>
                {isInProgress(item) ? "Resume" : "Play"}
              </button>
            ) : null}
            <Link
              to={chatPrefillHref(discussCoursePrompt(list as CuratedList, item))}
              className="ls-btn ls-btn-sm"
              data-testid="course-item-discuss"
            >
              <span className="material-symbols-outlined" aria-hidden="true">
                forum
              </span>
              Discuss
            </Link>
          </div>
        ) : null}

        {canEdit ? (
          <div className="ld-row-controls" data-testid="list-row-controls">
            <span className="ld-drag-handle" aria-hidden="true" title="Drag to reorder">
              <span className="material-symbols-outlined">drag_indicator</span>
            </span>
            <button
              type="button"
              className="ld-icon-btn"
              disabled={idx === 0 || busy}
              aria-label={`Move ${item.title} up`}
              data-testid="list-move-up"
              onClick={() => handleMove(idx, idx - 1)}
            >
              <span className="material-symbols-outlined" aria-hidden="true">
                keyboard_arrow_up
              </span>
            </button>
            <button
              type="button"
              className="ld-icon-btn"
              disabled={idx === items.length - 1 || busy}
              aria-label={`Move ${item.title} down`}
              data-testid="list-move-down"
              onClick={() => handleMove(idx, idx + 1)}
            >
              <span className="material-symbols-outlined" aria-hidden="true">
                keyboard_arrow_down
              </span>
            </button>
            <button
              type="button"
              className="ld-icon-btn"
              disabled={busy}
              aria-label={`Edit note for ${item.title}`}
              onClick={() => {
                setEditingNoteId(item.id);
                setNoteDraft(item.note || "");
              }}
            >
              <span className="material-symbols-outlined" aria-hidden="true">
                edit_note
              </span>
            </button>
            <button
              type="button"
              className="ld-icon-btn is-danger"
              disabled={busy}
              aria-label={`Remove ${item.title} from list`}
              data-testid="list-remove-item"
              onClick={() => void handleRemoveItem(item)}
            >
              <span className="material-symbols-outlined" aria-hidden="true">
                close
              </span>
            </button>
          </div>
        ) : null}
      </li>
    );
  }

  return (
    <AppShell className="app-root" testId="list-detail-page" variant="topbar" mainLandmark>
      <div className="ld-page">
        <Link to="/library?tab=shelves" className="ld-back" data-testid="list-detail-back">
          <span className="material-symbols-outlined" aria-hidden="true">
            arrow_back
          </span>
          Back to Lists &amp; Watchlist
        </Link>

        {loading ? (
          <p className="ls-card-meta">Loading list…</p>
        ) : error || !list ? (
          <div className="ls-empty" role="alert">
            <span>{error || "This list could not be found."}</span>
            <Link to="/library?tab=shelves" className="ls-btn ls-btn-sm">
              Return to Library
            </Link>
          </div>
        ) : (
          <div className="ld-wrap" data-testid="list-detail-new">
            {/* Left column: cover stack, metadata, actions, sharing */}
            <aside className="ld-meta" aria-label="List details">
              <DetailPosterStack list={list} />

              <p className="ld-eyebrow" data-testid="list-detail-eyebrow">
                {formatListDetailEyebrow(list)}
              </p>
              <h1 className="ld-title" data-testid="list-detail-title">
                {list.name}
              </h1>

              {list.description ? <p className="ld-desc">{list.description}</p> : null}

              <p className="ld-attribution" data-testid="list-detail-attribution">
                {list.source === "curator" ? (
                  <>
                    Made by <strong>{list.curator_name || list.owner?.name || "your curator"}</strong> · Editing saves
                    your own copy
                  </>
                ) : list.source === "shared" ? (
                  <>
                    Shared by <strong>{list.owner?.name || "Household member"}</strong> ·{" "}
                    {canEdit ? "You can edit" : "View only"}
                  </>
                ) : list.copied_from_list_id ? (
                  <>Your personal copy · Made by you</>
                ) : (
                  <>Made by you</>
                )}
              </p>

              {isCourse && progress && progress.total > 0 ? (
                <div className="course-progress" data-testid="course-progress">
                  <div
                    className="course-progress-bar"
                    role="progressbar"
                    aria-valuemin={0}
                    aria-valuemax={progress.total}
                    aria-valuenow={progress.watched}
                    aria-label="Course progress"
                  >
                    <span style={{ width: `${progress.pct}%` }} />
                  </div>
                  <span className="course-progress-label">
                    {progress.watched} of {progress.total} watched
                  </span>
                </div>
              ) : null}

              {isCourse && continueItem ? (
                <button
                  type="button"
                  className="ls-btn ls-btn-primary course-continue"
                  onClick={() => playItem(continueItem)}
                  data-testid="course-continue"
                >
                  <span className="material-symbols-outlined" aria-hidden="true">
                    play_circle
                  </span>
                  <span>
                    {progress && progress.watched > 0 ? "Continue course" : "Start course"}
                    <small className="course-continue-next">{continueItem.title}</small>
                  </span>
                </button>
              ) : null}

              <div className="ld-actions">
                <button
                  type="button"
                  className="ls-btn ls-btn-primary"
                  disabled={playable.length === 0}
                  onClick={handlePlayInOrder}
                  data-testid="list-play-order"
                >
                  <span className="material-symbols-outlined" aria-hidden="true">
                    play_arrow
                  </span>
                  {isCourse ? "Play from start" : "Play in order"}
                </button>

                <button
                  type="button"
                  className="ls-btn"
                  disabled={playable.length === 0}
                  onClick={handleShuffle}
                  data-testid="list-shuffle"
                >
                  <span className="material-symbols-outlined" aria-hidden="true">
                    shuffle
                  </span>
                  Shuffle
                </button>

                {isOwner ? (
                  <button
                    ref={shareTriggerRef}
                    type="button"
                    className="ls-btn"
                    onClick={() => setShareOpen(true)}
                    data-testid="list-share-button"
                  >
                    <span className="material-symbols-outlined" aria-hidden="true">
                      group_add
                    </span>
                    Share
                  </button>
                ) : null}
              </div>

              {sharedSummary ? (
                <div className="ld-shared" data-testid="list-shared-summary">
                  <span>{sharedSummary}</span>
                </div>
              ) : null}

              {canEdit ? (
                <div className="ld-meta-footer">
                  <button
                    type="button"
                    className="ls-btn ls-btn-sm"
                    onClick={() => {
                      setEditName(list.name);
                      setEditDesc(list.description || "");
                      setEditError("");
                      setEditOpen(true);
                    }}
                    data-testid="list-edit-details"
                  >
                    Edit details
                  </button>
                  {isOwner ? (
                    <button
                      type="button"
                      className="ls-btn ls-btn-sm ls-btn-danger"
                      onClick={() => setDeleteOpen(true)}
                      data-testid="list-delete-button"
                    >
                      Delete list
                    </button>
                  ) : null}
                </div>
              ) : null}
            </aside>

            {/* Right column: ordered items */}
            <section className="ld-items-col" aria-labelledby="ld-items-heading">
              <div className="ld-list-hd">
                <h2 id="ld-items-heading">
                  {list.list_kind === "course" ? "Course steps" : "In order"}
                </h2>
                {canEdit ? (
                  <button
                    ref={addTriggerRef}
                    type="button"
                    className="ls-btn ls-btn-sm"
                    onClick={() => {
                      setSearchQuery("");
                      setSearchNote("");
                      setAddOpen(true);
                    }}
                    data-testid="list-add-title-button"
                  >
                    <span className="material-symbols-outlined" aria-hidden="true">
                      add
                    </span>
                    Add a title
                  </button>
                ) : null}
              </div>

              {items.length === 0 ? (
                <div className="ls-empty" data-testid="list-detail-empty">
                  <span>This list has no titles yet.</span>
                  {canEdit ? (
                    <button
                      type="button"
                      className="ls-btn ls-btn-sm"
                      onClick={() => {
                        setSearchQuery("");
                        setSearchNote("");
                        setAddOpen(true);
                      }}
                    >
                      Add your first title
                    </button>
                  ) : null}
                </div>
              ) : (
                isCourse ? (
                  <div className="course-modules" data-testid="list-detail-rows">
                    {courseNeedsOrganizing(items) ? (
                      <div className="course-organize" data-testid="course-organize">
                        <span>This course has no modules or notes yet.</span>
                        <Link
                          to={chatPrefillHref(organizeCoursePrompt(list))}
                          className="ls-btn ls-btn-sm"
                          data-testid="course-organize-link"
                        >
                          Ask the Curator to organize this course
                        </Link>
                      </div>
                    ) : null}
                    {courseModules.map((module) => {
                      const session = sessionForModule(module, studySessions);
                      const studied = Boolean(session?.completed_at);
                      return (
                        <section key={module.key} className="course-module" data-testid="course-module">
                          {module.title ? (
                            <header className="course-module-head">
                              <div>
                                <h3 className="course-module-title">{module.title}</h3>
                                {module.subtitle ? <p className="course-module-sub">{module.subtitle}</p> : null}
                              </div>
                              <span className="course-module-count" data-testid="course-module-count">
                                {module.watched} of {module.items.length} watched
                              </span>
                              <button
                                type="button"
                                className={`ls-btn ls-btn-sm${studied ? " is-on" : ""}`}
                                aria-pressed={studied}
                                disabled={studyBusyKey === module.key}
                                onClick={() => void handleMarkStudied(module)}
                                data-testid="course-mark-studied"
                              >
                                <span className="material-symbols-outlined" aria-hidden="true">
                                  {studied ? "task_alt" : "school"}
                                </span>
                                {studied ? "Studied" : "Mark studied"}
                              </button>
                            </header>
                          ) : null}
                          <ol className="ld-rows">
                            {module.items.map((item, offset) => renderRow(item, module.startIndex + offset))}
                          </ol>
                        </section>
                      );
                    })}
                  </div>
                ) : (
                  <ol className="ld-rows" data-testid="list-detail-rows">
                    {items.map((item, idx) => renderRow(item, idx))}
                  </ol>
                )
              )}
            </section>
          </div>
        )}
      </div>

      {/* Share modal (owner only) */}
      {shareOpen && list ? (
        <div
          className="recommend-modal-backdrop confirm-modal-backdrop"
          data-testid="share-list-modal-backdrop"
          onClick={() => {
            setShareOpen(false);
            shareTriggerRef.current?.focus();
          }}
        >
          <div
            className="recommend-modal confirm-modal"
            role="dialog"
            aria-modal="true"
            aria-labelledby="share-list-modal-title"
            data-testid="share-list-modal"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="recommend-modal-header">
              <h2 id="share-list-modal-title" className="confirm-modal-title">
                Share “{list.name}”
              </h2>
            </div>
            <p className="confirm-modal-copy">
              Choose who in your household can see this list, and whether they can reorder or add titles.
            </p>

            {shareError ? (
              <p className="ls-modal-error" role="alert">
                {shareError}
              </p>
            ) : null}

            {peersLoading ? (
              <p className="ls-card-meta">Loading household members…</p>
            ) : peers.length === 0 ? (
              <p className="ls-card-meta">No other household members to share with yet.</p>
            ) : (
              <ul className="ls-share-list" data-testid="share-member-list">
                {peers.map((peer) => {
                  const name = peerDisplayName(peer);
                  const isShared = shareMap.has(peer.id);
                  const memberCanEdit = shareMap.get(peer.id) === true;
                  const rowBusy = shareBusyId === peer.id;
                  return (
                    <li key={peer.id} className="ls-share-row" data-testid={`share-member-${peer.id}`}>
                      <div className="ls-share-member">
                        <span className="ls-share-name">{name}</span>
                        <span className="ls-share-role">
                          {isShared ? (memberCanEdit ? "Can edit" : "Can view") : "Not shared"}
                        </span>
                      </div>
                      <div className="ls-share-controls">
                        <label className="ls-checkbox-label">
                          <input
                            type="checkbox"
                            checked={isShared}
                            disabled={rowBusy}
                            aria-label={`Share with ${name}`}
                            onChange={(e) => void handleToggleShare(peer.id, e.target.checked, memberCanEdit)}
                          />
                          Share
                        </label>
                        {isShared ? (
                          <label className="ls-checkbox-label">
                            <input
                              type="checkbox"
                              checked={memberCanEdit}
                              disabled={rowBusy}
                              aria-label={`Allow ${name} to edit`}
                              onChange={(e) => void handleToggleShare(peer.id, true, e.target.checked)}
                            />
                            Can edit
                          </label>
                        ) : null}
                      </div>
                    </li>
                  );
                })}
              </ul>
            )}

            <div className="ls-modal-actions" style={{ marginTop: "var(--space-5)" }}>
              <button
                type="button"
                className="ls-btn ls-btn-primary"
                onClick={() => {
                  setShareOpen(false);
                  shareTriggerRef.current?.focus();
                }}
              >
                Done
              </button>
            </div>
          </div>
        </div>
      ) : null}

      {/* Add a title modal */}
      {addOpen && list ? (
        <div
          className="recommend-modal-backdrop confirm-modal-backdrop"
          data-testid="add-title-modal-backdrop"
          onClick={() => {
            setAddOpen(false);
            addTriggerRef.current?.focus();
          }}
        >
          <div
            className="recommend-modal confirm-modal"
            role="dialog"
            aria-modal="true"
            aria-labelledby="add-title-modal-title"
            data-testid="add-title-modal"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="recommend-modal-header">
              <h2 id="add-title-modal-title" className="confirm-modal-title">
                Add a title
              </h2>
            </div>

            <div className="ls-modal-form">
              <div className="ls-field">
                <label htmlFor="ld-search-title">Search your library</label>
                <input
                  ref={searchInputRef}
                  id="ld-search-title"
                  className="ls-input"
                  type="search"
                  placeholder="Type a film or series title"
                  value={searchQuery}
                  onChange={(e) => setSearchQuery(e.target.value)}
                />
              </div>

              <div className="ls-field">
                <label htmlFor="ld-search-note">Note (optional)</label>
                <input
                  id="ld-search-note"
                  className="ls-input"
                  type="text"
                  maxLength={240}
                  placeholder="Why this belongs in the list"
                  value={searchNote}
                  onChange={(e) => setSearchNote(e.target.value)}
                />
              </div>

              {searchLoading ? (
                <p className="ls-card-meta">Searching…</p>
              ) : searchResults.length === 0 ? (
                <p className="ls-card-meta">No matching library titles found.</p>
              ) : (
                <ul className="ls-search-results" data-testid="add-title-results">
                  {searchResults.map((cand) => {
                    const key = `${cand.media_type || "movie"}:${cand.tmdb_id || cand.rating_key || cand.title}`;
                    const alreadyIn = items.some(
                      (it) =>
                        (cand.tmdb_id && it.tmdb_id === cand.tmdb_id) ||
                        (cand.rating_key && it.rating_key === cand.rating_key),
                    );
                    return (
                      <li key={key} className="ls-search-item">
                        <div className="ls-search-item-info">
                          <div className="ls-search-item-title">{cand.title || "Untitled"}</div>
                          <div className="ls-search-item-meta">
                            {[cand.year ? String(cand.year) : "", cand.media_type === "show" ? "Series" : "Film"]
                              .filter(Boolean)
                              .join(" · ")}
                          </div>
                        </div>
                        <button
                          type="button"
                          className="ls-btn ls-btn-sm"
                          disabled={alreadyIn || addingKey === key}
                          onClick={() => void handleAddCandidate(cand)}
                        >
                          {alreadyIn ? "Added" : addingKey === key ? "Adding…" : "Add"}
                        </button>
                      </li>
                    );
                  })}
                </ul>
              )}

              <div className="ls-modal-actions">
                <button
                  type="button"
                  className="ls-btn"
                  onClick={() => {
                    setAddOpen(false);
                    addTriggerRef.current?.focus();
                  }}
                >
                  Close
                </button>
              </div>
            </div>
          </div>
        </div>
      ) : null}

      {/* Edit details modal */}
      {editOpen && list ? (
        <div
          className="recommend-modal-backdrop confirm-modal-backdrop"
          onClick={() => setEditOpen(false)}
        >
          <div
            className="recommend-modal confirm-modal"
            role="dialog"
            aria-modal="true"
            aria-labelledby="edit-list-modal-title"
            data-testid="edit-list-modal"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="recommend-modal-header">
              <h2 id="edit-list-modal-title" className="confirm-modal-title">
                Edit list details
              </h2>
            </div>

            <form className="ls-modal-form" onSubmit={handleSaveDetails}>
              <div className="ls-field">
                <label htmlFor="ld-edit-name">Name</label>
                <input
                  ref={editNameRef}
                  id="ld-edit-name"
                  className="ls-input"
                  type="text"
                  maxLength={120}
                  value={editName}
                  onChange={(e) => setEditName(e.target.value)}
                  required
                />
              </div>

              <div className="ls-field">
                <label htmlFor="ld-edit-desc">Description</label>
                <textarea
                  id="ld-edit-desc"
                  className="ls-textarea"
                  maxLength={600}
                  value={editDesc}
                  onChange={(e) => setEditDesc(e.target.value)}
                />
              </div>

              {editError ? (
                <p className="ls-modal-error" role="alert">
                  {editError}
                </p>
              ) : null}

              <div className="ls-modal-actions">
                <button type="button" className="ls-btn" onClick={() => setEditOpen(false)}>
                  Cancel
                </button>
                <button type="submit" className="ls-btn ls-btn-primary" disabled={busy}>
                  Save changes
                </button>
              </div>
            </form>
          </div>
        </div>
      ) : null}

      {/* Delete confirmation dialog */}
      <ConfirmModal
        open={deleteOpen}
        title={list ? `Delete “${list.name}”?` : "Delete list?"}
        body="This removes the list and its order for everyone it was shared with. Titles stay in your library."
        confirmLabel="Delete list"
        cancelLabel="Cancel"
        danger
        onConfirm={() => void handleDeleteList()}
        onCancel={() => setDeleteOpen(false)}
      />
    </AppShell>
  );
}
