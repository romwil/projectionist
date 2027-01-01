import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import type { ChatMessage, ChatThread, JsParam, LibraryItem } from "../api/types";
import {
  api,
  createThread,
  deleteThread,
  formatApiError,
  getFeatures,
  getPersona,
  getPersonas,
  getThreadMessages,
  listThreads,
  sendChat,
  sendChatStream,
  sessionId,
  setActiveSession,
  updateThreadTitle,
} from "../api/client";
import { executeSlashCommand, parseSlashCommand } from "../lib/slashCommands.js";
import { usePhone } from "../hooks/usePhone";
import { getMyCuratorContext, type MyCuratorContext } from "../api/curatorPrefs";
import Poster from "../components/Poster";
import TitleDetailLink from "../components/TitleDetailLink";
import YouthAskButton, { YouthLockMark, youthOwnerName } from "../components/YouthAskButton";
import { titleDetailPath, withRec } from "../lib/titleLinks.js";
import CuratorThinking from "../components/CuratorThinking";
import { useConfirmModal } from "../hooks/useConfirmModal";
import AppShell from "../layouts/AppShell";
import {
  CHAT_SYNC_EVENT,
  chatFullSuggestions,
  emitChatSync,
  extractMessageActions,
  formatPickMeta,
  formatThreadRelativeTime,
  pickTitlePath,
  resolveActionFollowUp,
  resolveChatCuratorProfile,
  threadDisplayTitle,
  warnUnlinkedPickOnce,
  type ChatSyncDetail,
} from "../lib/chatFull";
import { CONTINUE_PROMPT, extractMessageCards, extractMessageText } from "../lib/curatorPanel";
import { titleRefsFromBlocks } from "../lib/titleDigIn.js";
import { librarySavedPath } from "../lib/libraryTabs.js";
import MessageText from "../components/MessageText";
import AnswerSources from "../components/AnswerSources";
import CuratorReplyActions from "../components/CuratorReplyActions";
import CuratorPendingActions from "../components/CuratorPendingActions";
import { createId } from "../lib/id.js";

export default function ChatFullPage() {
  const [searchParams, setSearchParams] = useSearchParams();
  const { confirm, modal } = useConfirmModal();

  const transcriptRef = useRef<HTMLDivElement | null>(null);
  const composerRef = useRef<HTMLInputElement | null>(null);
  const renameInputRef = useRef<HTMLInputElement | null>(null);
  const abortRef = useRef<AbortController | null>(null);
  const consumedAskRef = useRef<string | null>(null);
  const userInteractedRef = useRef(false);

  const phone = usePhone();
  const [curatorCtx, setCuratorCtx] = useState<MyCuratorContext | null>(null);
  const [persona, setPersona] = useState<JsParam | null>(null);
  const [voices, setVoices] = useState<JsParam[]>([]);
  const [activePersonaId, setActivePersonaId] = useState<string | null>(null);

  const [threads, setThreads] = useState<ChatThread[]>([]);
  const [activeSessionId, setActiveSessionId] = useState<string>(() => {
    const fromQuery = searchParams.get("thread");
    if (fromQuery) {
      setActiveSession(fromQuery);
      return fromQuery;
    }
    return sessionId();
  });
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [loadingThreads, setLoadingThreads] = useState(true);
  const [loadingMessages, setLoadingMessages] = useState(false);

  const [draft, setDraft] = useState("");
  const [sending, setSending] = useState(false);
  const [streamingText, setStreamingText] = useState("");
  const [error, setError] = useState<string | null>(null);

  const [drawerOpen, setDrawerOpen] = useState(false);
  const [renamingId, setRenamingId] = useState<string | null>(null);
  const [renameDraft, setRenameDraft] = useState("");
  const [savingRename, setSavingRename] = useState(false);

  const curator = useMemo(
    () => resolveChatCuratorProfile(curatorCtx, persona, voices, activePersonaId),
    [curatorCtx, persona, voices, activePersonaId],
  );
  const suggestions = useMemo(
    () => chatFullSuggestions(Boolean(curatorCtx?.isYouth)),
    [curatorCtx?.isYouth],
  );
  const activeThread = useMemo(
    () => threads.find((t) => t.id === activeSessionId) || null,
    [threads, activeSessionId],
  );

  const refreshThreads = useCallback(async () => {
    try {
      const next = await listThreads();
      setThreads(next);
      return next;
    } catch {
      return [];
    }
  }, []);

  const loadThreadMessages = useCallback(async (sid: string) => {
    if (!sid) {
      setMessages([]);
      return;
    }
    setLoadingMessages(true);
    try {
      const res = await getThreadMessages(sid);
      setMessages(Array.isArray(res?.messages) ? res.messages : []);
    } catch {
      setMessages([]);
    } finally {
      setLoadingMessages(false);
    }
  }, []);

  // Initial load: curator identity + member's thread list + active thread messages.
  useEffect(() => {
    let cancelled = false;
    async function init() {
      setLoadingThreads(true);
      try {
        const [myCurator, personaRes, voicesRes, list] = await Promise.all([
          getMyCuratorContext().catch(() => null),
          getPersona().catch(() => null),
          getPersonas().catch(() => null),
          listThreads().catch(() => [] as ChatThread[]),
        ]);
        if (cancelled) return;
        if (myCurator) {
          setCuratorCtx(myCurator);
          setActivePersonaId(myCurator.activeCuratorId || null);
        }
        if (personaRes) setPersona(personaRes);
        const voiceList = Array.isArray(voicesRes?.personas)
          ? voicesRes.personas
          : Array.isArray(voicesRes)
            ? voicesRes
            : [];
        setVoices(voiceList);
        setThreads(list);

        const requestedThread = searchParams.get("thread")?.trim() || "";
        let sid = requestedThread || sessionId();
        let initialMessages: ChatMessage[] = [];
        try {
          const msgRes = await getThreadMessages(sid);
          if (Array.isArray(msgRes?.messages)) {
            initialMessages = msgRes.messages;
          }
        } catch {
          initialMessages = [];
        }

        const sidInList = list.some((t) => t.id === sid);
        if (!sidInList && initialMessages.length === 0 && list.length > 0 && !requestedThread) {
          sid = String(list[0].id || sid);
          try {
            const msgRes = await getThreadMessages(sid);
            if (Array.isArray(msgRes?.messages)) {
              initialMessages = msgRes.messages;
            }
          } catch {
            initialMessages = [];
          }
        }

        if (cancelled) return;
        if (!userInteractedRef.current) {
          setActiveSession(sid);
          setActiveSessionId(sid);
          setMessages((prev) => (prev.length > 0 ? prev : initialMessages));
        }
      } finally {
        if (!cancelled) setLoadingThreads(false);
      }
    }
    init();
    return () => {
      cancelled = true;
      abortRef.current?.abort();
    };
    // Run on mount only; query params handled in dedicated effect below.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Sync with CuratorPanel when it updates the shared active thread.
  useEffect(() => {
    function onSync(event: Event) {
      const detail = (event as CustomEvent<ChatSyncDetail>).detail;
      if (detail?.source === "full") return;
      const syncedId = detail?.sessionId || sessionId();
      refreshThreads();
      if (syncedId && syncedId !== activeSessionId) {
        setActiveSessionId(syncedId);
        loadThreadMessages(syncedId);
      } else if (syncedId) {
        loadThreadMessages(syncedId);
      }
    }
    window.addEventListener(CHAT_SYNC_EVENT, onSync);
    return () => window.removeEventListener(CHAT_SYNC_EVENT, onSync);
  }, [activeSessionId, loadThreadMessages, refreshThreads]);

  // Focus inline rename input when opened.
  useEffect(() => {
    if (renamingId) {
      renameInputRef.current?.focus();
      renameInputRef.current?.select();
    }
  }, [renamingId]);

  // Keep transcript scrolled to the latest message.
  useEffect(() => {
    const el = transcriptRef.current;
    if (el) {
      el.scrollTop = el.scrollHeight;
    }
  }, [messages, streamingText, sending]);

  const handleSelectThread = useCallback(
    async (sid: string) => {
      if (!sid) return;
      userInteractedRef.current = true;
      abortRef.current?.abort();
      setSending(false);
      setStreamingText("");
      setError(null);
      setRenamingId(null);
      setDrawerOpen(false);
      setActiveSession(sid);
      setActiveSessionId(sid);
      emitChatSync(sid, "full");
      await loadThreadMessages(sid);
    },
    [loadThreadMessages],
  );

  const handleNewConversation = useCallback(async () => {
    userInteractedRef.current = true;
    abortRef.current?.abort();
    setSending(false);
    setStreamingText("");
    setError(null);
    setRenamingId(null);
    setDrawerOpen(false);
    try {
      const created = await createThread({
        persona_id: curator.id || undefined,
      });
      const sid = String(created.session_id || created.id || createId({ compact: true }));
      setActiveSession(sid);
      setActiveSessionId(sid);
      setMessages([]);
      setThreads((prev) => [
        {
          ...created,
          id: sid,
          title: created.title || created.thread_title || "New conversation",
          updated_at: created.updated_at || Date.now() / 1000,
        },
        ...prev.filter((t) => t.id !== sid),
      ]);
      emitChatSync(sid, "full");
    } catch {
      const sid = createId({ compact: true });
      setActiveSession(sid);
      setActiveSessionId(sid);
      setMessages([]);
      emitChatSync(sid, "full");
    }
    composerRef.current?.focus();
  }, [curator.id]);

  const handleSend = useCallback(
    async (rawText?: string) => {
      const text = String(rawText ?? draft).trim();
      if (!text || sending) return;
      userInteractedRef.current = true;

      setError(null);
      setDraft("");
      setSending(true);
      setStreamingText("");

      const targetSessionId = activeSessionId || sessionId();
      setActiveSession(targetSessionId);

      const userMsg: ChatMessage = {
        id: `user-${createId({ compact: true })}`,
        role: "user",
        content: text,
        blocks: [{ type: "text", content: text }],
      };
      setMessages((prev) => [...prev, userMsg]);

      const slash = parseSlashCommand(text);
      if (slash) {
        try {
          const assistantMsg = await executeSlashCommand(slash, {
            api,
            getFeatures,
            curatorName: curator.name,
          });
          setMessages((prev) => [...prev, assistantMsg]);
        } catch (err) {
          setError(formatApiError(err) || "Could not run command.");
        } finally {
          setSending(false);
        }
        return;
      }

      const controller = new AbortController();
      abortRef.current = controller;

      let receivedDone = false;
      let accumulated = "";
      let resolvedSid = targetSessionId;

      try {
        await sendChatStream(text, {
          sessionId: targetSessionId,
          personaId: curator.id || undefined,
          signal: controller.signal,
          onToken: (payload) => {
            const chunk = typeof payload?.content === "string" ? payload.content : "";
            if (chunk) {
              accumulated += chunk;
              setStreamingText(accumulated);
            }
          },
          onDone: (payload) => {
            receivedDone = true;
            if (payload?.session_id && String(payload.session_id) !== targetSessionId) {
              resolvedSid = String(payload.session_id);
              setActiveSession(resolvedSid);
              setActiveSessionId(resolvedSid);
            }
            const msgObj = payload?.message;
            const blocks = Array.isArray(msgObj?.blocks)
              ? msgObj.blocks
              : Array.isArray(payload?.blocks)
                ? payload.blocks
                : accumulated
                  ? [{ type: "text", content: accumulated }]
                  : [];
            const actions = Array.isArray(msgObj?.actions)
              ? msgObj.actions
              : Array.isArray(payload?.actions)
                ? payload.actions
                : undefined;
            const singleAction = msgObj?.action ?? payload?.action;
            const assistantMsg: ChatMessage = {
              id: String(
                msgObj?.id || payload?.message_id || `asst-${createId({ compact: true })}`,
              ),
              role: "assistant",
              blocks,
              actions,
              action: singleAction,
              content: accumulated || undefined,
              // Proposals waiting on the member (Confirm card under the reply).
              pending_tokens: Array.isArray(payload?.pending_tokens)
                ? payload.pending_tokens
                : undefined,
            };
            setMessages((prev) => [...prev, assistantMsg]);
            setStreamingText("");
          },
          onError: (payload) => {
            receivedDone = true;
            setError(String(payload?.error || "Could not reach your curator."));
            setStreamingText("");
          },
        });

        if (!receivedDone && !controller.signal.aborted) {
          const reply: JsParam = await sendChat(text, undefined, {
            sessionId: targetSessionId,
            personaId: curator.id || undefined,
          });
          const msgObj = reply?.message;
          const blocks = Array.isArray(msgObj?.blocks)
            ? msgObj.blocks
            : Array.isArray(reply?.blocks)
              ? reply.blocks
              : reply?.reply
                ? [{ type: "text", content: String(reply.reply) }]
                : [];
          if (blocks.length) {
            setMessages((prev) => [
              ...prev,
              {
                id: String(
                  msgObj?.id || reply?.message_id || `asst-${createId({ compact: true })}`,
                ),
                role: "assistant",
                blocks,
                actions: msgObj?.actions ?? reply?.actions,
                action: msgObj?.action ?? reply?.action,
              },
            ]);
          }
        }
        await refreshThreads();
        emitChatSync(resolvedSid, "full");
      } catch (err) {
        if (!controller.signal.aborted) {
          setError(formatApiError(err) || "Could not reach your curator.");
          setStreamingText("");
        }
      } finally {
        if (abortRef.current === controller) {
          abortRef.current = null;
        }
        setSending(false);
      }
    },
    [activeSessionId, curator.id, curator.name, draft, refreshThreads, sending],
  );

  // Consume ?prefill= and ?ask= URL params cleanly.
  useEffect(() => {
    const prefill = searchParams.get("prefill");
    const ask = searchParams.get("ask");
    if (!prefill && !ask) return;
    const next = new URLSearchParams(searchParams);
    next.delete("prefill");
    next.delete("ask");
    setSearchParams(next, { replace: true });
    if (prefill) {
      setDraft(prefill);
      composerRef.current?.focus();
    } else if (ask && consumedAskRef.current !== ask) {
      consumedAskRef.current = ask;
      void handleSend(ask);
    }
  }, [handleSend, searchParams, setSearchParams]);

  const startRename = useCallback((thread: ChatThread) => {
    if (!thread.id) return;
    setRenamingId(thread.id);
    setRenameDraft(threadDisplayTitle(thread));
  }, []);

  const submitRename = useCallback(
    async (sid: string) => {
      const cleaned = renameDraft.trim();
      if (!cleaned || savingRename) {
        setRenamingId(null);
        return;
      }
      setSavingRename(true);
      try {
        const updated = await updateThreadTitle(sid, cleaned);
        setThreads((prev) =>
          prev.map((t) =>
            t.id === sid
              ? {
                  ...t,
                  title: updated.title || cleaned,
                  thread_title: updated.thread_title || cleaned,
                  updated_at: updated.updated_at || t.updated_at,
                }
              : t,
          ),
        );
        emitChatSync(activeSessionId, "full");
      } catch (err) {
        setError(formatApiError(err) || "Could not rename conversation.");
      } finally {
        setSavingRename(false);
        setRenamingId(null);
      }
    },
    [activeSessionId, renameDraft, savingRename],
  );

  const handleDeleteThread = useCallback(
    async (thread: ChatThread) => {
      const sid = thread.id;
      if (!sid) return;
      const title = threadDisplayTitle(thread);
      const ok = await confirm({
        title: "Delete conversation?",
        body: `Remove "${title}" and its messages? This cannot be undone.`,
        confirmLabel: "Delete",
        cancelLabel: "Cancel",
        danger: true,
      });
      if (!ok) return;
      try {
        await deleteThread(sid);
        const remaining = threads.filter((t) => t.id !== sid);
        setThreads(remaining);
        if (sid === activeSessionId) {
          if (remaining.length > 0 && remaining[0].id) {
            const nextId = remaining[0].id;
            setActiveSession(nextId);
            setActiveSessionId(nextId);
            await loadThreadMessages(nextId);
            emitChatSync(nextId, "full");
          } else {
            const fresh = createId({ compact: true });
            setActiveSession(fresh);
            setActiveSessionId(fresh);
            setMessages([]);
            emitChatSync(fresh, "full");
          }
        } else {
          emitChatSync(activeSessionId, "full");
        }
      } catch (err) {
        setError(formatApiError(err) || "Could not delete conversation.");
      }
    },
    [activeSessionId, confirm, loadThreadMessages, threads],
  );

  return (
    <AppShell
      variant="topbar"
      className="chat-full-shell"
      testId="chat-full-page"
      mainLandmark={false}
    >
      <div className="cf-layout" data-testid="chat-full-layout">
        {/* Mobile switcher bar (<= 960px) */}
        <div className="cf-mobile-bar" data-testid="chat-mobile-bar">
          <button
            type="button"
            className="cf-mobile-switcher"
            aria-expanded={drawerOpen}
            aria-controls="cf-threads-drawer"
            data-testid="chat-threads-toggle"
            onClick={() => setDrawerOpen((prev) => !prev)}
          >
            <span className="material-symbols-outlined" aria-hidden="true">
              forum
            </span>
            <span className="cf-mobile-switcher-label">
              {activeThread ? threadDisplayTitle(activeThread) : "Conversations"}
            </span>
          </button>
          <div className="cf-mobile-actions">
            <Link
              to="/settings/curator"
              className="cf-mobile-curator-link"
              aria-label={`Curator settings for ${curator.name}`}
            >
              {curator.name}
            </Link>
          </div>
        </div>

        {/* Backdrop for mobile thread drawer */}
        <div
          className={`cf-drawer-backdrop${drawerOpen ? " is-open" : ""}`}
          aria-hidden="true"
          onClick={() => setDrawerOpen(false)}
        />

        {/* Left column: conversations */}
        <aside
          id="cf-threads-drawer"
          className={`cf-threads${drawerOpen ? " is-open" : ""}`}
          aria-label="Conversations"
          data-testid="chat-threads-column"
        >
          <div className="cf-threads-head">
            <button
              type="button"
              className="cf-new-btn"
              data-testid="chat-new-thread"
              onClick={handleNewConversation}
            >
              <span className="material-symbols-outlined" aria-hidden="true">
                edit_note
              </span>
              New conversation
            </button>
            <Link to={librarySavedPath()} className="cf-saved-link" data-testid="chat-saved-link">
              <svg
                viewBox="0 0 24 24"
                width="18"
                height="18"
                fill="none"
                stroke="currentColor"
                strokeWidth="1.8"
                strokeLinejoin="round"
                aria-hidden="true"
              >
                <path d="M6 4h12v16l-6-4.5L6 20V4z" />
              </svg>
              Saved
            </Link>
            <button
              type="button"
              className="cf-drawer-close"
              aria-label="Close conversations"
              onClick={() => setDrawerOpen(false)}
            >
              <span className="material-symbols-outlined" aria-hidden="true">
                close
              </span>
            </button>
          </div>

          {loadingThreads && threads.length === 0 ? (
            <p className="cf-thread-empty">Loading conversations…</p>
          ) : threads.length === 0 ? (
            <p className="cf-thread-empty" data-testid="chat-threads-empty">
              No saved conversations yet. Start one below.
            </p>
          ) : (
            <ul className="cf-thread-list" data-testid="chat-thread-list">
              {threads.map((thread) => {
                const sid = String(thread.id || "");
                const title = threadDisplayTitle(thread);
                const isActive = sid === activeSessionId;
                const isRenaming = renamingId === sid;
                const relTime = formatThreadRelativeTime(thread.updated_at);
                return (
                  <li
                    key={sid}
                    className={`cf-thread-item${isActive ? " is-active" : ""}`}
                    data-testid="chat-thread-item"
                    data-thread-id={sid}
                  >
                    {isRenaming ? (
                      <form
                        className="cf-rename-form"
                        onSubmit={(event) => {
                          event.preventDefault();
                          void submitRename(sid);
                        }}
                      >
                        <input
                          ref={renameInputRef}
                          type="text"
                          className="cf-rename-input"
                          value={renameDraft}
                          onChange={(event) => setRenameDraft(event.target.value)}
                          onKeyDown={(event) => {
                            if (event.key === "Escape") {
                              event.preventDefault();
                              setRenamingId(null);
                            }
                          }}
                          aria-label="Conversation title"
                          data-testid="chat-thread-rename-input"
                          maxLength={200}
                          disabled={savingRename}
                        />
                        <button
                          type="submit"
                          className="cf-thread-icon-btn"
                          aria-label="Save title"
                          data-testid="chat-thread-rename-save"
                          disabled={savingRename}
                        >
                          <span className="material-symbols-outlined" aria-hidden="true">
                            check
                          </span>
                        </button>
                        <button
                          type="button"
                          className="cf-thread-icon-btn"
                          aria-label="Cancel rename"
                          onClick={() => setRenamingId(null)}
                        >
                          <span className="material-symbols-outlined" aria-hidden="true">
                            close
                          </span>
                        </button>
                      </form>
                    ) : (
                      <>
                        <button
                          type="button"
                          className="cf-thread-select"
                          aria-current={isActive ? "true" : undefined}
                          onClick={() => void handleSelectThread(sid)}
                        >
                          <span className="cf-thread-title">{title}</span>
                          {relTime ? <span className="cf-thread-time">{relTime}</span> : null}
                        </button>
                        <div className="cf-thread-actions">
                          <button
                            type="button"
                            className="cf-thread-icon-btn"
                            aria-label={`Rename ${title}`}
                            title="Rename"
                            data-testid="chat-thread-rename"
                            onClick={() => startRename(thread)}
                          >
                            <span className="material-symbols-outlined" aria-hidden="true">
                              edit_note
                            </span>
                          </button>
                          <button
                            type="button"
                            className="cf-thread-icon-btn is-danger"
                            aria-label={`Delete ${title}`}
                            title="Delete"
                            data-testid="chat-thread-delete"
                            onClick={() => void handleDeleteThread(thread)}
                          >
                            <span className="material-symbols-outlined" aria-hidden="true">
                              delete
                            </span>
                          </button>
                        </div>
                      </>
                    )}
                  </li>
                );
              })}
            </ul>
          )}
        </aside>

        {/* Center column: active conversation + pinned composer */}
        <main id="main-content" className="cf-conv" data-testid="chat-conversation-column">
          <h1 className="sr-only">Ask {curator.name}</h1>

          <div
            ref={transcriptRef}
            className="cf-transcript"
            data-testid="chat-transcript"
            aria-live="polite"
            aria-relevant="additions"
          >
            {loadingMessages ? (
              <p className="cf-typing">Loading conversation…</p>
            ) : messages.length === 0 && !sending ? (
              <div className="cf-empty-conv" data-testid="chat-empty-state">
                <span className="cf-empty-avatar" aria-hidden="true">
                  {curator.initial}
                </span>
                <h2 className="cf-empty-title">Ask {curator.name}</h2>
                <p className="cf-empty-sub">{curator.description}</p>
                <div className="cf-empty-chips">
                  {suggestions.map((prompt) => (
                    <button
                      key={prompt}
                      type="button"
                      className="cf-suggestion-chip"
                      disabled={sending}
                      onClick={() => void handleSend(prompt)}
                    >
                      {prompt}
                    </button>
                  ))}
                </div>
              </div>
            ) : null}

            {messages.map((msg, idx) => {
              const role = msg.role === "user" ? "user" : "assistant";
              const text = extractMessageText(msg);
              const cards = role === "assistant" ? extractMessageCards(msg) : [];
              const rec = msg.id ? `chat:${msg.id}` : "";
              const actions = role === "assistant" ? extractMessageActions(msg) : [];
              const msgKey = String(msg.id || `${role}-${idx}`);

              if (role === "user") {
                return (
                  <div key={msgKey} className="cf-msg cf-msg--me" data-testid="chat-message-user">
                    <p className="cf-msg-text">{text}</p>
                  </div>
                );
              }

              return (
                <div key={msgKey} className="cf-msg cf-msg--cu" data-testid="chat-message-curator">
                  <div className="cf-who">
                    <span className="cf-who-badge" aria-hidden="true">
                      {curator.initial}
                    </span>
                    <span>{curator.name}</span>
                  </div>
                  {text ? (
                    <MessageText
                      content={text}
                      rec={rec}
                      markdown
                      className="cf-msg-text cf-msg-md"
                      titleRefs={titleRefsFromBlocks(msg.blocks)}
                    />
                  ) : null}
                  <AnswerSources blocks={msg.blocks} />

                  {cards.length > 0 ? (
                    <div className="cf-picks" data-testid="chat-inline-picks">
                      {cards.map((item: LibraryItem, cardIdx: number) => {
                        const meta = formatPickMeta(item);
                        const detailHref = withRec(pickTitlePath(item), rec);
                        if (!detailHref) {
                          warnUnlinkedPickOnce(item, "ChatFullPage");
                        }
                        const cardKey = String(
                          item.rating_key ||
                            item.plex_rating_key ||
                            item.tmdb_id ||
                            item.id ||
                            cardIdx,
                        );
                        if (item.locked) {
                          return (
                            <div
                              key={cardKey}
                              className="cf-pick ya-locked"
                              data-testid="chat-inline-pick-locked"
                            >
                              <Poster
                                src={item.poster_url}
                                title={item.title}
                                year={item.year}
                                itemId={cardKey}
                              />
                              <span className="cf-pick-title">{item.title || "Untitled"}</span>
                              <p className="ya-lock-line">
                                <YouthLockMark />
                                {item.above_limit_label || "above your limit"}
                              </p>
                              <YouthAskButton
                                ratingKey={item.rating_key}
                                ownerName={youthOwnerName()}
                              />
                            </div>
                          );
                        }
                        const overlayPath = titleDetailPath(item);
                        const content = (
                          <>
                            <Poster
                              src={item.poster_url}
                              title={item.title}
                              year={item.year}
                              itemId={cardKey}
                            />
                            <span className="cf-pick-title">{item.title || "Untitled"}</span>
                            {meta ? <span className="cf-pick-meta">{meta}</span> : null}
                          </>
                        );
                        return overlayPath ? (
                          <TitleDetailLink
                            key={cardKey}
                            item={item}
                            rec={rec}
                            className="cf-pick"
                            data-testid="chat-inline-pick"
                          >
                            {content}
                          </TitleDetailLink>
                        ) : detailHref ? (
                          <Link
                            key={cardKey}
                            to={detailHref}
                            className="cf-pick"
                            data-testid="chat-inline-pick"
                          >
                            {content}
                          </Link>
                        ) : (
                          <div
                            key={cardKey}
                            className="cf-pick is-unlinked"
                            data-testid="chat-inline-pick"
                          >
                            {content}
                          </div>
                        );
                      })}
                    </div>
                  ) : null}

                  {actions.length > 0 ? (
                    <div className="cf-actions-list" data-testid="chat-action-results">
                      {actions.map((action, actionIdx) => {
                        const followUp = resolveActionFollowUp(action);
                        return (
                          <div
                            key={`${action.type}-${actionIdx}`}
                            className={`cf-action-chip${followUp.status === "error" ? " is-error" : ""}`}
                            data-testid="chat-action-chip"
                          >
                            <span
                              className="material-symbols-outlined cf-action-icon"
                              aria-hidden="true"
                            >
                              {followUp.status === "error" ? "error" : "check_circle"}
                            </span>
                            <span>{followUp.label}</span>
                            {followUp.to && followUp.linkLabel ? (
                              <>
                                <span className="cf-action-sep" aria-hidden="true">
                                  ·
                                </span>
                                <Link
                                  to={followUp.to}
                                  className="cf-action-link"
                                  data-testid="chat-action-link"
                                >
                                  {followUp.linkLabel}
                                </Link>
                              </>
                            ) : null}
                          </div>
                        );
                      })}
                    </div>
                  ) : null}

                  {idx === messages.length - 1 ? (
                    <CuratorPendingActions tokens={msg.pending_tokens} disabled={sending} />
                  ) : null}
                  <CuratorReplyActions
                    message={msg}
                    sessionId={activeSessionId}
                    curatorName={curator.name}
                    disabled={sending}
                    onContinue={
                      idx === messages.length - 1
                        ? () => void handleSend(CONTINUE_PROMPT)
                        : undefined
                    }
                  />
                </div>
              );
            })}

            {sending ? (
              <div
                className="cf-msg cf-msg--cu"
                data-testid={streamingText ? "chat-streaming-message" : "chat-typing"}
              >
                <div className="cf-who">
                  <span className="cf-who-badge" aria-hidden="true">
                    {curator.initial}
                  </span>
                  <span>{curator.name}</span>
                </div>
                {streamingText ? (
                  <MessageText content={streamingText} markdown className="cf-msg-text cf-msg-md" />
                ) : (
                  <CuratorThinking className="cf-typing" />
                )}
              </div>
            ) : null}

            {error ? (
              <div className="cf-error" role="alert" data-testid="chat-error">
                {error}
              </div>
            ) : null}
          </div>

          <div className="cf-composer-wrap">
            <form
              className="cf-composer"
              onSubmit={(event) => {
                event.preventDefault();
                void handleSend();
              }}
            >
              <input
                ref={composerRef}
                type="text"
                className="cf-composer-input"
                value={draft}
                onChange={(event) => setDraft(event.target.value)}
                placeholder={phone ? `Ask ${curator.name}…` : `Ask ${curator.name} anything about the collection…`}
                aria-label={`Ask ${curator.name} anything about the collection`}
                data-testid="composer-input"
                disabled={sending}
              />
              <button
                type="submit"
                className="cf-send-btn"
                aria-label="Send message"
                data-testid="chat-send-btn"
                disabled={sending || !draft.trim()}
              >
                <span className="material-symbols-outlined" aria-hidden="true">
                  arrow_upward
                </span>
              </button>
            </form>
          </div>
        </main>

        {/* Right column: about the curator */}
        <aside
          className="cf-about"
          aria-label="About your curator"
          data-testid="chat-curator-column"
        >
          <p className="cf-eyebrow">Your curator</p>
          <div className="cf-curator-card">
            <span className="cf-curator-avatar" aria-hidden="true">
              {curator.initial}
            </span>
            <div>
              <div className="cf-curator-name" data-testid="chat-curator-name">
                {curator.name}
              </div>
              <div className="cf-curator-tagline" data-testid="chat-curator-tagline">
                {curator.tagline}
              </div>
            </div>
          </div>
          <p className="cf-curator-bio">{curator.description}</p>
          <Link
            to="/settings/curator"
            className="cf-curator-link"
            data-testid="chat-curator-settings-link"
          >
            Curator settings
            <span className="material-symbols-outlined" aria-hidden="true">
              arrow_forward
            </span>
          </Link>

          <p className="cf-eyebrow cf-eyebrow--try">Try</p>
          <div className="cf-suggestions" data-testid="chat-suggestions">
            {suggestions.map((prompt) => (
              <button
                key={prompt}
                type="button"
                className="cf-suggestion-chip"
                data-testid="chat-suggestion-chip"
                disabled={sending}
                onClick={() => void handleSend(prompt)}
              >
                {prompt}
              </button>
            ))}
          </div>
        </aside>
      </div>
      {modal}
    </AppShell>
  );
}
