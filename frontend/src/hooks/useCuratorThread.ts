import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { ChatMessage, JsParam, LibraryItem } from "../api/types";
import { getMyCuratorContext, type MyCuratorContext } from "../api/curatorPrefs";
import {
  addWatchlistPin,
  createThread,
  formatApiError,
  getPersona,
  getPersonas,
  getThreadMessages,
  listThreads,
  sendChat,
  sendChatStream,
  sessionId,
  setActiveSession,
} from "../api/client";
import {
  cardWatchlistKey,
  curatorPanelIdentity,
  serializeCuratorContext,
  type CuratorPanelContext,
  type CuratorPanelIdentity,
} from "../lib/curatorPanel";
import { CHAT_SYNC_EVENT, emitChatSync, type ChatSyncDetail } from "../lib/chatFull";
import { createId } from "../lib/id.js";

export type UseCuratorThreadResult = {
  identity: CuratorPanelIdentity;
  activeSessionId: string;
  messages: ChatMessage[];
  loadingThread: boolean;
  sending: boolean;
  streamingText: string;
  error: string | null;
  savedKeys: Record<string, boolean>;
  savingKey: string | null;
  sendMessage: (text: string, context?: CuratorPanelContext | null) => Promise<void>;
  addWatchlist: (item: LibraryItem) => Promise<void>;
};

/**
 * Shared conversation hook for the Ask-the-curator side panel and the Watch
 * player curator drawer. Always talks to the same active chat thread as `/chat`.
 */
export function useCuratorThread(): UseCuratorThreadResult {
  const abortRef = useRef<AbortController | null>(null);
  // Set once a question is sent: from then on the first load must not replace
  // the messages or move to another conversation.
  const userInteractedRef = useRef(false);

  const [persona, setPersona] = useState<JsParam | null>(null);
  const [myCurator, setMyCurator] = useState<MyCuratorContext | null>(null);
  const [voices, setVoices] = useState<JsParam[]>([]);
  const [activePersonaId, setActivePersonaId] = useState<string | null>(null);
  const [activeSessionId, setActiveSessionId] = useState<string>(() => sessionId());
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [loadingThread, setLoadingThread] = useState(true);
  const [sending, setSending] = useState(false);
  const [streamingText, setStreamingText] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [savedKeys, setSavedKeys] = useState<Record<string, boolean>>({});
  const [savingKey, setSavingKey] = useState<string | null>(null);

  const identity = useMemo(
    () => curatorPanelIdentity(persona, voices, activePersonaId, myCurator),
    [persona, voices, activePersonaId, myCurator],
  );

  // Load curator persona + shared active chat thread.
  useEffect(() => {
    let cancelled = false;
    async function load() {
      setLoadingThread(true);
      try {
        const [personaRes, voicesRes, threadsRes, myCuratorRes] = await Promise.all([
          getPersona().catch(() => null),
          getPersonas().catch(() => null),
          listThreads().catch(() => []),
          getMyCuratorContext().catch(() => null),
        ]);
        if (cancelled) return;
        if (personaRes) setPersona(personaRes);
        setMyCurator(myCuratorRes);
        const voiceList = Array.isArray(voicesRes?.personas)
          ? voicesRes.personas
          : Array.isArray(voicesRes)
            ? voicesRes
            : [];
        setVoices(voiceList);

        let sid = sessionId();
        const threads = Array.isArray(threadsRes) ? threadsRes : [];
        let threadMessages: ChatMessage[] = [];
        try {
          const msgRes = await getThreadMessages(sid);
          if (Array.isArray(msgRes?.messages)) {
            threadMessages = msgRes.messages;
          }
        } catch {
          threadMessages = [];
        }
        const sidExists = threads.some((t) => t.id === sid);
        if (!sidExists && threadMessages.length === 0 && !cancelled && !userInteractedRef.current) {
          if (threads.length > 0 && threads[0]?.id) {
            sid = threads[0].id;
            try {
              const msgRes = await getThreadMessages(sid);
              if (Array.isArray(msgRes?.messages)) {
                threadMessages = msgRes.messages;
              }
            } catch {
              threadMessages = [];
            }
          } else {
            try {
              const created: JsParam = await createThread();
              if (created?.session_id) {
                sid = String(created.session_id);
              }
            } catch {
              // Keep client-generated sessionId
            }
          }
        }
        if (cancelled) return;
        if (userInteractedRef.current) {
          sid = sessionId();
        } else {
          setActiveSession(sid);
          setActiveSessionId(sid);
          setMessages(threadMessages);
        }
        const activeThread = threads.find((t) => t.id === sid);
        if (activeThread?.persona_id) {
          setActivePersonaId(String(activeThread.persona_id));
        } else if (voicesRes?.default_persona_id) {
          setActivePersonaId(String(voicesRes.default_persona_id));
        }
      } finally {
        if (!cancelled) setLoadingThread(false);
      }
    }
    void load();
    return () => {
      cancelled = true;
      abortRef.current?.abort();
    };
  }, []);

  // Stay in sync if another surface updates the active thread.
  useEffect(() => {
    function onChatSync(event: Event) {
      const detail = (event as CustomEvent<ChatSyncDetail>).detail;
      if (detail?.source === "panel") return;
      const syncedId = String(detail?.sessionId || "").trim();
      if (!syncedId || syncedId !== activeSessionId || sending) return;
      void getThreadMessages(syncedId)
        .then((res) => {
          if (Array.isArray(res?.messages)) setMessages(res.messages);
        })
        .catch(() => {});
    }
    window.addEventListener(CHAT_SYNC_EVENT, onChatSync);
    return () => window.removeEventListener(CHAT_SYNC_EVENT, onChatSync);
  }, [activeSessionId, sending]);

  const sendMessage = useCallback(
    async (rawText: string, context?: CuratorPanelContext | null) => {
      const text = String(rawText ?? "").trim();
      if (!text || sending) return;
      userInteractedRef.current = true;

      setError(null);
      setSending(true);
      setStreamingText("");

      const userMsg: ChatMessage = {
        id: `user-${createId({ compact: true })}`,
        role: "user",
        content: text,
        blocks: [{ type: "text", content: text }],
      };
      setMessages((prev) => [...prev, userMsg]);

      const wireContext = serializeCuratorContext(context);
      const controller = new AbortController();
      abortRef.current = controller;

      let receivedDone = false;
      let accumulated = "";

      try {
        await sendChatStream(text, {
          sessionId: activeSessionId,
          personaId: activePersonaId || undefined,
          context: wireContext,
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
            let sid = activeSessionId;
            if (payload?.session_id && payload.session_id !== activeSessionId) {
              sid = String(payload.session_id);
              setActiveSession(sid);
              setActiveSessionId(sid);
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
            emitChatSync(sid, "panel");
          },
          onError: (payload) => {
            receivedDone = true;
            setError(String(payload?.error || "Could not reach your curator."));
            setStreamingText("");
          },
        });

        if (!receivedDone && !controller.signal.aborted) {
          // Stream ended cleanly without a done event; fall back to /api/chat.
          const reply: JsParam = await sendChat(text, undefined, {
            sessionId: activeSessionId,
            personaId: activePersonaId || undefined,
            context: wireContext,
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
            emitChatSync(activeSessionId, "panel");
          }
        }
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
    [activePersonaId, activeSessionId, sending],
  );

  const addWatchlist = useCallback(
    async (item: LibraryItem) => {
      const key = cardWatchlistKey(item);
      if (savedKeys[key] || savingKey === key) return;
      setSavingKey(key);
      try {
        await addWatchlistPin({
          media_type: item.media_type === "show" ? "show" : "movie",
          title: item.title || "Untitled",
          tmdb_id: item.tmdb_id ?? null,
          tvdb_id: item.tvdb_id ?? null,
          plex_rating_key: item.rating_key || item.plex_rating_key || null,
        });
        setSavedKeys((prev) => ({ ...prev, [key]: true }));
      } catch (err) {
        setError(formatApiError(err) || "Could not save to watchlist.");
      } finally {
        setSavingKey(null);
      }
    },
    [savedKeys, savingKey],
  );

  return {
    identity,
    activeSessionId,
    messages,
    loadingThread,
    sending,
    streamingText,
    error,
    savedKeys,
    savingKey,
    sendMessage,
    addWatchlist,
  };
}
