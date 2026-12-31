import { useCallback, useEffect, useId, useMemo, useRef, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { EmptyState, PartError, Skeleton } from "./states";
import { applyStudioSuggestion } from "../api/liveStudio";
import { toast } from "../lib/toast";
import {
  approveAccessRequest,
  decideJoinRequest,
  decideSessionApproval,
  answerHeldRequest,
  denyAccessRequest,
  denyAllAccessRequests,
  listJobs,
  getNotificationPrefs,
  listJoinRequests,
  listNotifications,
  listRooms,
  listScheduledTasks,
  listSessionApprovals,
  markNotificationsRead,
  relativeTime,
  runScheduledTask,
  setLibraryItemWatched,
  type RoomInfo,
} from "../api/client";
import { normalizeRooms } from "../lib/roomRemote";
import { useBulkProgressState, type BulkProgress } from "./BulkActionProgress";
import {
  activePinnedMessages,
  bellItemView,
  countBellUnread,
  filterOutPinnedNotifications,
  groupActivity,
  isUnread,
  splitBellItems,
  taskToJob,
  workingLine,
  type BellHouseholdMessage,
  type BellJob,
  type BellNotification,
  type BellTab,
} from "../lib/bellPanel";
import {
  markHouseholdMessagesRead,
  refreshHouseholdMessages,
  useHouseholdMessages,
} from "../hooks/useHouseholdMessages";
import { formatSyncJobStatus } from "../lib/jobProgress.js";
import { formatUnreadBadge } from "../lib/recommendationInbox.js";
import { ROUTES } from "../lib/backNav.js";
import { setBrandBusySource } from "../lib/brandMotion";
import { dismissPushPrompt, pushDismissed, subscribeThisBrowser } from "../lib/webPush";
import { approvalSentence, type RoomApproval } from "../lib/sessionApprovalCopy";
import { useConfirmModal } from "../hooks/useConfirmModal";
import type { JsonObject } from "../api/types";

type JoinKnock = {
  sessionId: string;
  requestId: string;
  displayName: string;
  roomName: string;
};

const POLL_MS = 5000;
const INBOX_ROUTE = ROUTES.inbox;

function bulkToJob(item: BulkProgress): BellJob {
  const percent = item.total ? Math.round((item.current / item.total) * 100) : null;
  const state = item.state === "running" ? "running" : item.state === "error" ? "failed" : "done";
  return {
    id: `bulk:${item.id}`,
    label: item.label || "Working",
    detail: item.total ? `${item.current} of ${item.total}` : "",
    percent,
    state,
    finishedAt: item.finishedAt ?? null,
    taskName: null,
  };
}

function syncToJob(job: any): BellJob | null {
  if (!job?.id) return null;
  const status = String(job.status || "");
  const state =
    status === "running" || status === "queued"
      ? "running"
      : status === "failed"
        ? "failed"
        : "done";
  if (job.job_type === "plex_watched_sync") {
    if (state !== "failed") return null;
    const summary = job.summary || {};
    const title = String(summary.title || "").trim() || "Title";
    const ratingKey = String(summary.rating_key || "").trim();
    return {
      id: `job:${job.id}`,
      label: `Plex watched sync · ${title}`,
      detail: String(job.error || "Couldn't sync watched state to Plex."),
      percent: null,
      state: "failed",
      finishedAt: typeof job.finished_at === "number" ? job.finished_at : null,
      taskName: null,
      retryWatched: ratingKey ? { ratingKey, watched: Boolean(summary.watched) } : null,
    };
  }
  const percent = typeof job.progress?.percent === "number" ? job.progress.percent : null;
  return {
    id: `job:${job.id}`,
    label: "Library sync",
    detail: formatSyncJobStatus(job) || "",
    percent,
    state,
    finishedAt: typeof job.finished_at === "number" ? job.finished_at : null,
    taskName: null,
  };
}

function asApproval(row: JsonObject): RoomApproval {
  return {
    id: String(row.id || ""),
    status: String(row.status || ""),
    requester_name: String(row.requester_name || ""),
    ceiling: String(row.ceiling || ""),
    title: String(row.title || ""),
    content_rating: String(row.content_rating || ""),
    title_above: Boolean(row.title_above),
  };
}

type BellMenuProps = {
  unreadCount?: number;
  isOwner?: boolean;
  className?: string;
};

/**
 * The bell and its "Updates" panel (design/specs/bell-v3.md): For you and
 * Needs you, with running work as one quiet line at the bottom.
 */
export default function BellMenu({
  unreadCount = 0,
  isOwner = false,
  className = "shell-icon-button",
}: BellMenuProps) {
  const navigate = useNavigate();
  const panelId = useId();
  const rootRef = useRef<HTMLDivElement | null>(null);
  const buttonRef = useRef<HTMLButtonElement | null>(null);
  const [open, setOpen] = useState(false);
  const [tab, setTab] = useState<BellTab>("for-you");
  const [items, setItems] = useState<BellNotification[]>([]);
  const [itemsLoaded, setItemsLoaded] = useState(false);
  const [unread, setUnread] = useState(unreadCount);
  const [serverJobs, setServerJobs] = useState<BellJob[]>([]);
  const [activeRooms, setActiveRooms] = useState<RoomInfo[]>([]);
  const [knocks, setKnocks] = useState<RoomApproval[]>([]);
  const [joinKnocks, setJoinKnocks] = useState<JoinKnock[]>([]);
  const [error, setError] = useState("");
  const bulk = useBulkProgressState();
  const { items: householdMessages, dismiss: dismissHousehold } = useHouseholdMessages();
  const [pushPrompt, setPushPrompt] = useState(false);
  const [pushKey, setPushKey] = useState("");
  const [pushBusy, setPushBusy] = useState(false);
  const { confirm, modal } = useConfirmModal();

  useEffect(() => setUnread(unreadCount), [unreadCount]);

  const pinnedMessages = useMemo(
    () => activePinnedMessages(householdMessages),
    [householdMessages],
  );
  const visibleItems = useMemo(
    () => filterOutPinnedNotifications(items, pinnedMessages),
    [items, pinnedMessages],
  );
  const split = useMemo(() => splitBellItems(visibleItems), [visibleItems]);

  const bulkJobs = useMemo(
    () => [...(bulk.active ? [bulk.active] : []), ...bulk.history].map(bulkToJob),
    [bulk.active, bulk.history],
  );
  const activity = useMemo(
    () => groupActivity([...bulkJobs, ...serverJobs]),
    [bulkJobs, serverJobs],
  );
  const workLine = workingLine(activity.running);
  const hasRunningActivity = activity.running.length > 0;
  const knockIds = useMemo(() => new Set(knocks.map((row) => String(row.id))), [knocks]);
  const needsYouItems = useMemo(
    () =>
      split.needsYou.filter(
        (item) => !(item.kind === "approval" && knockIds.has(String(item.related_id ?? ""))),
      ),
    [knockIds, split.needsYou],
  );
  const needsYouCount =
    needsYouItems.filter(isUnread).length +
    knocks.length +
    joinKnocks.length +
    activity.needsYou.length;

  useEffect(() => {
    setBrandBusySource("bell-activity", hasRunningActivity);
    return () => setBrandBusySource("bell-activity", false);
  }, [hasRunningActivity]);

  const loadInbox = useCallback(async () => {
    try {
      const data: any = await listNotifications({ limit: 20 });
      setItems(Array.isArray(data?.items) ? data.items : []);
      setItemsLoaded(true);
      if (typeof data?.unread_count === "number") setUnread(data.unread_count);
      setError("");
    } catch (err) {
      setError((err as Error)?.message || "Couldn't load updates.");
    }
  }, []);

  const loadActivity = useCallback(async () => {
    if (!isOwner) return;
    const [jobs, tasks]: any[] = await Promise.all([
      listJobs().catch(() => null),
      listScheduledTasks().catch(() => null),
    ]);
    const allJobRows = (Array.isArray(jobs) ? jobs : [])
      .map(syncToJob)
      .filter(Boolean) as BellJob[];
    const watchedFailures = allJobRows.filter((job) => Boolean(job.retryWatched));
    const syncRows = allJobRows.filter((job) => !job.retryWatched).slice(0, 3);
    const taskRows = (Array.isArray(tasks?.items) ? tasks.items : [])
      .map(taskToJob)
      .filter(Boolean) as BellJob[];
    setServerJobs([...watchedFailures, ...syncRows, ...taskRows]);
  }, [isOwner]);

  const loadRooms = useCallback(async () => {
    const data = await listRooms().catch(() => null);
    if (!data) return;
    const playing = normalizeRooms(data).filter(
      (room) => room.status === "playing" || room.status === "paused",
    );
    setActiveRooms(playing);
  }, []);

  const loadKnocks = useCallback(async () => {
    if (!isOwner) {
      setKnocks([]);
      setJoinKnocks([]);
      return;
    }
    const data = await listSessionApprovals().catch(() => null);
    const waiting = (data?.approvals || [])
      .map(asApproval)
      .filter((row) => row.status === "pending" && row.requester_name);
    setKnocks(waiting);
    const rooms = normalizeRooms((await listRooms().catch(() => null)) || {});
    const pending: JoinKnock[] = [];
    await Promise.all(
      rooms.map(async (room) => {
        const sessionId = String(room.session_id || "");
        if (!sessionId) return;
        const listed = await listJoinRequests(sessionId).catch(() => null);
        for (const row of listed?.requests || []) {
          const requestId = String(row.id || "");
          if (!requestId) continue;
          pending.push({
            sessionId,
            requestId,
            displayName: String(row.display_name || "Someone"),
            roomName: room.name,
          });
        }
      }),
    );
    setJoinKnocks(pending);
  }, [isOwner]);

  useEffect(() => {
    if (!open) return undefined;
    void loadInbox();
    void loadActivity();
    void loadRooms();
    void loadKnocks();
    void refreshHouseholdMessages();
    void getNotificationPrefs()
      .then((prefs) => {
        const missed = Boolean(prefs?.push?.missed);
        const subscribed = Boolean(prefs?.push?.subscribed);
        setPushKey(String(prefs?.push?.public_key || ""));
        setPushPrompt(missed && !subscribed && !pushDismissed());
      })
      .catch(() => setPushPrompt(false));
    const timer = window.setInterval(
      () => {
        if (document.visibilityState !== "visible") return;
        void loadActivity();
        if (tab === "needs-you") {
          void loadInbox();
          void loadKnocks();
        } else {
          void loadInbox();
        }
      },
      POLL_MS * (tab === "needs-you" ? 1 : 6),
    );
    return () => window.clearInterval(timer);
  }, [loadActivity, loadInbox, loadKnocks, loadRooms, open, tab]);

  useEffect(() => {
    if (!open) return undefined;
    function onKey(event: KeyboardEvent) {
      if (event.key === "Escape") {
        setOpen(false);
        buttonRef.current?.focus();
      }
    }
    function onPointer(event: PointerEvent) {
      if (rootRef.current && !rootRef.current.contains(event.target as Node)) setOpen(false);
    }
    document.addEventListener("keydown", onKey);
    document.addEventListener("pointerdown", onPointer);
    return () => {
      document.removeEventListener("keydown", onKey);
      document.removeEventListener("pointerdown", onPointer);
    };
  }, [open]);

  async function markAllRead() {
    const ids = Array.from(
      new Set([
        ...items.filter(isUnread).map((item) => item.id),
        ...pinnedMessages
          .filter((msg) => !msg.read && msg.notification_id)
          .map((msg) => msg.notification_id),
      ]),
    );
    if (!ids.length) return;
    setItems((list) =>
      list.map((item) => (ids.includes(item.id) ? { ...item, read_at: Date.now() / 1000 } : item)),
    );
    markHouseholdMessagesRead(ids);
    setUnread(0);
    await markNotificationsRead({ ids }).catch(() => {});
  }

  async function handleDismissPinned(msg: BellHouseholdMessage) {
    const matchesMessage = (item: BellNotification) =>
      item.id === msg.notification_id ||
      (item.kind === "household-message" && String(item.related_id ?? "") === msg.id);
    const hadUnreadRow = items.some((item) => matchesMessage(item) && isUnread(item));
    setItems((list) => list.filter((item) => !matchesMessage(item)));
    if (hadUnreadRow || (!itemsLoaded && !msg.read)) {
      setUnread((n) => Math.max(0, n - 1));
    }
    await dismissHousehold(msg.id);
  }

  async function answerAccess(item: BellNotification, approve: boolean) {
    const requestId = item.related_id as string | number;
    try {
      if (approve) await approveAccessRequest(requestId);
      else await denyAccessRequest(requestId);
      await markNotificationsRead({ ids: [item.id] }).catch(() => {});
      setItems((list) =>
        list.map((row) => (row.id === item.id ? { ...row, read_at: Date.now() / 1000 } : row)),
      );
    } catch (err) {
      setError((err as Error)?.message || "Couldn't answer the request.");
    }
  }

  async function declineAllRequests() {
    const ok = await confirm({
      title: "Decline every join request?",
      body: "Everyone waiting is declined. They can ask again later.",
      confirmLabel: "Decline all",
      danger: true,
    });
    if (!ok) return;
    try {
      await denyAllAccessRequests();
      const ids = split.needsYou
        .filter((item) => item.kind === "access-request")
        .map((item) => item.id);
      if (ids.length) await markNotificationsRead({ ids }).catch(() => {});
      await loadInbox();
    } catch (err) {
      setError((err as Error)?.message || "Couldn't decline those requests.");
    }
  }

  async function answerKnock(id: string, decision: "approve" | "not_now") {
    try {
      await decideSessionApproval(id, decision);
      await loadKnocks();
    } catch (err) {
      setError((err as Error)?.message || "That request is not available.");
    }
  }

  async function answerJoinKnock(knock: JoinKnock, decision: "approve" | "not_now") {
    try {
      await decideJoinRequest(knock.sessionId, knock.requestId, decision);
      await loadKnocks();
    } catch (err) {
      setError((err as Error)?.message || "That request is not available.");
    }
  }

  async function answerHeld(item: BellNotification, decision: "send" | "decline") {
    const heldId = String((item.payload as { held_id?: string } | null)?.held_id || "");
    if (!heldId) return;
    try {
      await answerHeldRequest(heldId, decision);
      await markNotificationsRead({ ids: [item.id] }).catch(() => {});
      setItems((list) =>
        list.map((row) => (row.id === item.id ? { ...row, read_at: Date.now() / 1000 } : row)),
      );
    } catch (err) {
      setError((err as Error)?.message || "That request is not available.");
    }
  }

  async function applySuggestion(item: BellNotification) {
    const suggestionId = String(item.payload?.suggestion_id || "");
    try {
      await applyStudioSuggestion(suggestionId);
      await markNotificationsRead({ ids: [item.id] }).catch(() => {});
      setItems((list) =>
        list.map((row) => (row.id === item.id ? { ...row, read_at: Date.now() / 1000 } : row)),
      );
      toast({ text: "Applied. The channel rebuilds with the changes.", tone: "success" });
    } catch (err) {
      setError((err as Error)?.message || "Couldn't apply the tune-up.");
    }
  }

  function openItem(item: BellNotification, href: string | null) {
    void markNotificationsRead({ ids: [item.id] }).catch(() => {});
    setOpen(false);
    navigate(href || INBOX_ROUTE);
  }

  const { forYouUnread, bellUnread } = useMemo(
    () =>
      countBellUnread({
        items,
        pinned: pinnedMessages,
        serverUnread: unread,
        itemsLoaded,
      }),
    [items, pinnedMessages, unread, itemsLoaded],
  );
  const badge = formatUnreadBadge(bellUnread);
  const showDot = Boolean(badge);
  const accessRequests = needsYouItems.filter(
    (item) => item.kind === "access-request" && isUnread(item),
  );

  function renderItem(item: BellNotification) {
    const view = bellItemView(item, { isOwner });
    return (
      <li
        key={view.id}
        className={`bell-it${view.unread ? " is-unread" : ""}`}
        data-testid="bell-item"
      >
        {view.posterUrl ? (
          <img className="bell-ic bell-ic--poster" src={view.posterUrl} alt="" />
        ) : view.initial ? (
          <span className="bell-ic bell-ic--av" aria-hidden="true">
            {view.initial}
          </span>
        ) : (
          <span className="bell-ic" aria-hidden="true">
            <span className="material-symbols-outlined">{view.icon}</span>
          </span>
        )}
        <div className="bell-b">
          <button type="button" className="bell-title" onClick={() => openItem(item, view.href)}>
            {view.title}
          </button>
          {view.body ? <p className="bell-text">{view.body}</p> : null}
          {view.createdAt ? <p className="bell-m">{relativeTime(view.createdAt)}</p> : null}
          {view.actions.includes("approve-access") ? (
            <div className="bell-act">
              <button
                type="button"
                className="is-primary"
                data-testid="bell-approve"
                onClick={() => answerAccess(item, true)}
              >
                Approve
              </button>
              <button
                type="button"
                data-testid="bell-decline"
                onClick={() => answerAccess(item, false)}
              >
                Not now
              </button>
            </div>
          ) : view.actions.includes("send-seerr") ? (
            <div className="bell-act">
              <button
                type="button"
                className="is-primary"
                data-testid="bell-send-seerr"
                onClick={() => answerHeld(item, "send")}
              >
                Send to Seerr
              </button>
              <button
                type="button"
                data-testid="bell-decline-held"
                onClick={() => answerHeld(item, "decline")}
              >
                Decline
              </button>
            </div>
          ) : view.actions.includes("let-in") ? (
            <div className="bell-act">
              <button
                type="button"
                className="is-primary"
                data-testid="bell-let-in"
                onClick={() => answerKnock(String(item.related_id), "approve")}
              >
                Let in
              </button>
              <button
                type="button"
                data-testid="bell-no"
                onClick={() => answerKnock(String(item.related_id), "not_now")}
              >
                No
              </button>
            </div>
          ) : view.actions.includes("apply-suggestion") ? (
            <div className="bell-act">
              <button
                type="button"
                className="is-primary"
                data-testid="bell-apply"
                onClick={() => applySuggestion(item)}
              >
                Apply
              </button>
              <button
                type="button"
                data-testid="bell-review"
                onClick={() => openItem(item, view.href)}
              >
                Review
              </button>
            </div>
          ) : null}
        </div>
      </li>
    );
  }

  const forYouHasRows = pinnedMessages.length > 0 || split.forYou.length > 0;
  const needsYouHasRows =
    knocks.length > 0 ||
    joinKnocks.length > 0 ||
    needsYouItems.length > 0 ||
    activity.needsYou.length > 0;

  return (
    <div className="bell-root" ref={rootRef}>
      <button
        ref={buttonRef}
        type="button"
        className={`${className}${open ? " is-active" : ""}`}
        data-testid="topbar-inbox-button"
        aria-label={badge ? `Inbox, ${bellUnread} unread` : "Inbox"}
        aria-haspopup="dialog"
        aria-expanded={open}
        aria-controls={open ? panelId : undefined}
        onClick={() => setOpen((value) => !value)}
      >
        <span className="material-symbols-outlined" aria-hidden="true">
          notifications
        </span>
        {showDot ? (
          <span className="shell-dot" data-testid="topbar-inbox-badge" aria-hidden="true" />
        ) : null}
      </button>
      {open ? (
        <>
          <div className="bell-backdrop" aria-hidden="true" onClick={() => setOpen(false)} />
          <section
            id={panelId}
            className="bell-panel"
            role="dialog"
            aria-label="Updates"
            data-testid="bell-panel"
          >
            <span className="bell-grab" aria-hidden="true" />
            <header className="bell-head">
              <b>Updates</b>
              <button
                type="button"
                className="bell-x"
                aria-label="Close"
                onClick={() => setOpen(false)}
              >
                <span className="material-symbols-outlined" aria-hidden="true">
                  close
                </span>
              </button>
            </header>
            <div className="bell-tabs" role="tablist">
              <button
                type="button"
                role="tab"
                aria-selected={tab === "for-you"}
                className={tab === "for-you" ? "is-on" : ""}
                data-testid="bell-tab-for-you"
                onClick={() => setTab("for-you")}
              >
                For you{forYouUnread ? <i>{forYouUnread}</i> : null}
              </button>
              <button
                type="button"
                role="tab"
                aria-selected={tab === "needs-you"}
                className={tab === "needs-you" ? "is-on" : ""}
                data-testid="bell-tab-needs-you"
                onClick={() => setTab("needs-you")}
              >
                Needs you{needsYouCount ? <i>{needsYouCount}</i> : null}
              </button>
            </div>
            <div className="bell-body">
              {error ? (
                <PartError
                  cause={error}
                  isOwner={isOwner}
                  onRetry={() => void loadInbox()}
                  testId="bell-error"
                />
              ) : null}
              {tab === "for-you" && pushPrompt ? (
                <div className="web-push-prompt" data-testid="bell-push-prompt">
                  <p>Get these on this device?</p>
                  <div className="web-push-prompt-actions">
                    <button
                      type="button"
                      className="is-primary"
                      data-testid="bell-push-turn-on"
                      disabled={pushBusy}
                      onClick={() => {
                        setPushBusy(true);
                        void subscribeThisBrowser(pushKey)
                          .then((ok) => {
                            if (ok) setPushPrompt(false);
                          })
                          .finally(() => setPushBusy(false));
                      }}
                    >
                      Turn on
                    </button>
                    <button
                      type="button"
                      data-testid="bell-push-not-now"
                      onClick={() => {
                        dismissPushPrompt();
                        setPushPrompt(false);
                      }}
                    >
                      Not now
                    </button>
                  </div>
                </div>
              ) : null}
              {activeRooms.length ? (
                <ul className="bell-list" data-testid="bell-active-rooms">
                  {activeRooms.map((room) => (
                    <li key={room.id} className="bell-it" data-testid={`bell-room-${room.id}`}>
                      <span className="bell-ic" aria-hidden="true">
                        <span className="material-symbols-outlined">tv</span>
                      </span>
                      <div className="bell-b">
                        <p className="bell-title-text">{room.name}</p>
                        {room.now_playing?.title ? (
                          <p className="bell-m">
                            {room.status === "paused" ? "Paused" : "Playing"} ·{" "}
                            {room.now_playing.title}
                          </p>
                        ) : null}
                        <div className="bell-act">
                          <Link
                            to={`/rooms/${encodeURIComponent(room.id)}/remote`}
                            onClick={() => setOpen(false)}
                            data-testid={`bell-open-remote-${room.id}`}
                          >
                            Open remote
                          </Link>
                        </div>
                      </div>
                    </li>
                  ))}
                </ul>
              ) : null}
              {tab === "for-you" ? (
                forYouHasRows ? (
                  <>
                    {pinnedMessages.length ? (
                      <div className="bp-msg-stack" data-testid="bell-pinned-messages">
                        {pinnedMessages.map((msg) => (
                          <article
                            key={msg.id}
                            className="bp-msg"
                            data-testid="bell-pinned-message"
                            aria-label={`Pinned message from ${msg.from_name}`}
                          >
                            <div className="bp-msg-k">
                              <span
                                className="material-symbols-outlined bp-msg-ic"
                                aria-hidden="true"
                              >
                                campaign
                              </span>
                              <span className="bp-msg-k-text">From {msg.from_name} · pinned</span>
                              <button
                                type="button"
                                className="bp-msg-close"
                                aria-label={`Dismiss message from ${msg.from_name}`}
                                data-testid="bell-pinned-message-dismiss"
                                onClick={() => void handleDismissPinned(msg)}
                              >
                                <span className="material-symbols-outlined" aria-hidden="true">
                                  close
                                </span>
                              </button>
                            </div>
                            <p className="bp-msg-b">{msg.body}</p>
                            {msg.created_at ? (
                              <p className="bp-msg-m">{relativeTime(msg.created_at)}</p>
                            ) : null}
                          </article>
                        ))}
                      </div>
                    ) : null}
                    {split.forYou.length ? (
                      <ul className="bell-list" data-testid="bell-for-you">
                        {split.forYou.map((item) => renderItem(item))}
                      </ul>
                    ) : null}
                  </>
                ) : !itemsLoaded && !error ? (
                  <Skeleton kind="row" count={3} testId="bell-loading" label="Loading updates" />
                ) : error ? null : (
                  <EmptyState
                    title="Nothing new. You're all caught up."
                    body="Recommendations, arrivals, and letters land here."
                    isOwner={isOwner}
                    allClear={isOwner}
                    testId="bell-empty"
                  />
                )
              ) : (
                <div data-testid="bell-needs-you">
                  {isOwner && accessRequests.length ? (
                    <div className="bell-act bell-group-act">
                      <Link
                        to="/admin/people/invites"
                        data-testid="bell-review-all"
                        onClick={() => setOpen(false)}
                      >
                        Review
                      </Link>
                      <button
                        type="button"
                        data-testid="bell-decline-all"
                        onClick={() => void declineAllRequests()}
                      >
                        Decline all
                      </button>
                    </div>
                  ) : null}
                  {knocks.length ? (
                    <ul className="bell-list" data-testid="bell-knocks">
                      {knocks.map((row) => (
                        <li
                          key={row.id}
                          className="bell-it is-unread"
                          data-testid={`bell-knock-${row.id}`}
                        >
                          <span className="bell-ic" aria-hidden="true">
                            <span className="material-symbols-outlined">how_to_reg</span>
                          </span>
                          <div className="bell-b">
                            <p className="bell-title-text">{approvalSentence(row)}</p>
                            <div className="bell-act">
                              <button
                                type="button"
                                className="is-primary"
                                data-testid="bell-let-in"
                                onClick={() => void answerKnock(String(row.id), "approve")}
                              >
                                Let in
                              </button>
                              <button
                                type="button"
                                data-testid="bell-no"
                                onClick={() => void answerKnock(String(row.id), "not_now")}
                              >
                                No
                              </button>
                            </div>
                          </div>
                        </li>
                      ))}
                    </ul>
                  ) : null}
                  {joinKnocks.length ? (
                    <ul className="bell-list" data-testid="bell-join-knocks">
                      {joinKnocks.map((knock) => (
                        <li
                          key={`${knock.sessionId}:${knock.requestId}`}
                          className="bell-it is-unread"
                          data-testid={`bell-join-${knock.requestId}`}
                        >
                          <span className="bell-ic" aria-hidden="true">
                            <span className="material-symbols-outlined">door_front</span>
                          </span>
                          <div className="bell-b">
                            <p className="bell-title-text">{knock.displayName} wants to join</p>
                            <p className="bell-m">{knock.roomName}</p>
                            <div className="bell-act">
                              <button
                                type="button"
                                className="is-primary"
                                data-testid="bell-let-in"
                                onClick={() => void answerJoinKnock(knock, "approve")}
                              >
                                Let in
                              </button>
                              <button
                                type="button"
                                data-testid="bell-no"
                                onClick={() => void answerJoinKnock(knock, "not_now")}
                              >
                                No
                              </button>
                            </div>
                          </div>
                        </li>
                      ))}
                    </ul>
                  ) : null}
                  {needsYouItems.length ? (
                    <ul className="bell-list">{needsYouItems.map((item) => renderItem(item))}</ul>
                  ) : null}
                  {activity.needsYou.length ? (
                    <ul className="bell-list">
                      {activity.needsYou.map((job) => (
                        <li key={job.id} className="bell-it" data-testid="bell-job-needsYou">
                          <span className="bell-ic" aria-hidden="true">
                            <span className="material-symbols-outlined">error</span>
                          </span>
                          <div className="bell-b">
                            <p className="bell-title-text">{job.label}</p>
                            {job.detail ? <p className="bell-m">{job.detail}</p> : null}
                            {job.taskName && isOwner ? (
                              <div className="bell-act">
                                <button
                                  type="button"
                                  className="is-primary"
                                  onClick={() => {
                                    void runScheduledTask(job.taskName as string)
                                      .then(loadActivity)
                                      .catch(() => {});
                                  }}
                                >
                                  Retry now
                                </button>
                                <Link
                                  to={`/admin/tasks?task=${encodeURIComponent(job.taskName)}`}
                                  onClick={() => setOpen(false)}
                                >
                                  View log
                                </Link>
                              </div>
                            ) : job.retryWatched && isOwner ? (
                              <div className="bell-act">
                                <button
                                  type="button"
                                  className="is-primary"
                                  onClick={() => {
                                    const retry = job.retryWatched;
                                    if (!retry) return;
                                    void setLibraryItemWatched(retry.ratingKey, retry.watched)
                                      .then(() => {
                                        window.setTimeout(() => void loadActivity(), 600);
                                      })
                                      .catch(() => {});
                                  }}
                                >
                                  Retry now
                                </button>
                              </div>
                            ) : null}
                          </div>
                        </li>
                      ))}
                    </ul>
                  ) : null}
                  {!needsYouHasRows && !error ? (
                    <EmptyState
                      title="Nothing new. You're all caught up."
                      body="Joins, knocks, and alerts that need an answer land here."
                      isOwner={isOwner}
                      allClear={isOwner}
                      testId="bell-empty"
                    />
                  ) : null}
                </div>
              )}
            </div>
            {workLine ? (
              <p className="bell-working" data-testid="bell-working">
                {workLine}
              </p>
            ) : null}
            <footer className="bell-f">
              <button type="button" onClick={markAllRead} data-testid="bell-mark-all">
                Mark all as read
              </button>
              <Link to={INBOX_ROUTE} onClick={() => setOpen(false)} data-testid="bell-see-all">
                Open inbox
              </Link>
            </footer>
            {modal}
          </section>
        </>
      ) : null}
    </div>
  );
}
