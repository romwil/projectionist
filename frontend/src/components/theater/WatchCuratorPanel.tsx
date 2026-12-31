import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { KeyboardEvent as ReactKeyboardEvent } from "react";
import { setActiveSession } from "../../api/client";
import { useCuratorThread } from "../../hooks/useCuratorThread";
import { extractMessageActions, resolveActionFollowUp } from "../../lib/chatFull";
import {
  cardWatchlistKey,
  curatorContextIcon,
  curatorContextLabel,
  extractMessageCards,
  extractMessageText,
  formatCardSubtitle,
  type CuratorPanelContext,
} from "../../lib/curatorPanel";
import { isEditableShortcutTarget } from "../../lib/shortcutsKeymap";
import { titleRefsFromBlocks } from "../../lib/titleDigIn.js";
import { titleDetailPath, withRec } from "../../lib/titleLinks";
import {
  formatWatchCuratorContextPill,
  resolveWatchTitleLinkAction,
  watchCuratorPlayheadMinute,
  watchCuratorSuggestions,
} from "../../lib/watchCurator";
import CuratorThinking from "../CuratorThinking";
import MessageText, { type ConfirmTitleLinkTarget } from "../MessageText";
import YouthAskButton, { YouthLockMark, youthOwnerName } from "../YouthAskButton";

export type WatchCuratorPanelProps = {
  context: CuratorPanelContext | null;
  nowMs: number;
  isSheet: boolean;
  llmConfigured?: boolean;
  onClose: () => void;
  onNavigate?: (href: string) => void;
};

/**
 * Ask the curator drawer inside Watch (New look):
 * - Desktop: 420 px right panel over the dimmed picture; film keeps playing.
 * - Phone (<= 680 px): bottom sheet; playback pauses while open.
 * Reuses the shared chat thread (`useCuratorThread`) and `MessageText` rendering.
 */
export default function WatchCuratorPanel({
  context,
  nowMs,
  isSheet,
  llmConfigured = true,
  onClose,
  onNavigate,
}: WatchCuratorPanelProps) {
  const inputRef = useRef<HTMLInputElement | null>(null);
  const bodyRef = useRef<HTMLDivElement | null>(null);

  const [draft, setDraft] = useState("");
  const [pendingNav, setPendingNav] = useState<ConfirmTitleLinkTarget | null>(null);

  const {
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
  } = useCuratorThread();

  const contextLabel = useMemo(() => curatorContextLabel(context), [context]);
  const contextPill = useMemo(
    () => formatWatchCuratorContextPill(context, nowMs),
    [context, nowMs],
  );
  const playheadMinute = watchCuratorPlayheadMinute(nowMs);
  const suggestions = useMemo(
    () => watchCuratorSuggestions(context, messages),
    [context, messages],
  );
  const fullChatHref = activeSessionId
    ? `/chat?thread=${encodeURIComponent(activeSessionId)}`
    : "/chat";

  // Move focus into the composer on mount when chat is configured.
  useEffect(() => {
    if (!llmConfigured) return undefined;
    const timer = window.requestAnimationFrame(() => {
      inputRef.current?.focus();
    });
    return () => window.cancelAnimationFrame(timer);
  }, [llmConfigured]);

  // Keep transcript scrolled to the newest message.
  useEffect(() => {
    const el = bodyRef.current;
    if (el) {
      el.scrollTop = el.scrollHeight;
    }
  }, [messages, streamingText, sending]);

  // Esc closes an open phone link confirmation first, then closes the panel.
  useEffect(() => {
    function onDocKeyDown(event: KeyboardEvent) {
      if (event.key !== "Escape") return;
      event.preventDefault();
      event.stopPropagation();
      if (pendingNav) {
        setPendingNav(null);
        return;
      }
      onClose();
    }
    document.addEventListener("keydown", onDocKeyDown, true);
    return () => document.removeEventListener("keydown", onDocKeyDown, true);
  }, [onClose, pendingNav]);

  const handlePanelKeyDown = useCallback((event: ReactKeyboardEvent<HTMLElement>) => {
    if (event.key === "Escape") return;
    if (isEditableShortcutTarget(event.target)) {
      event.stopPropagation();
      return;
    }
    const tag = String((event.target as HTMLElement | null)?.tagName || "").toLowerCase();
    if (event.key === " " && (tag === "button" || tag === "a")) {
      event.stopPropagation();
    }
  }, []);

  const handleSend = useCallback(
    async (rawText?: string) => {
      if (!llmConfigured) return;
      const text = String(rawText ?? draft).trim();
      if (!text || sending) return;
      setDraft("");
      await sendMessage(text, context);
    },
    [context, draft, llmConfigured, sendMessage, sending],
  );

  const handleConfirmLeave = useCallback(() => {
    if (!pendingNav) return;
    const href = pendingNav.href;
    setPendingNav(null);
    if (href.startsWith("/chat") && activeSessionId) {
      setActiveSession(activeSessionId);
    }
    onNavigate?.(href);
  }, [activeSessionId, onNavigate, pendingNav]);

  const titleLinkMode = isSheet ? "confirm" : "new-tab";

  return (
    <section
      className={`pl-panel pl-curator-panel${isSheet ? " pl-curator-panel--sheet" : ""}`}
      role="dialog"
      aria-modal={isSheet ? "true" : "false"}
      aria-labelledby="pl-curator-title"
      data-theater-chrome="true"
      data-testid="pl-curator-panel"
      onKeyDown={handlePanelKeyDown}
    >
      <div className="pl-curator-grab" aria-hidden="true" />

      <header className="pl-curator-head">
        <span className="pl-curator-av" aria-hidden="true">
          {identity.initial}
        </span>
        <div className="pl-curator-who">
          <h3 id="pl-curator-title" className="pl-curator-title">
            {identity.name}
          </h3>
          <span className="pl-curator-tagline">{identity.tagline}</span>
        </div>
        <div className="pl-curator-head-actions">
          {isSheet ? (
            <button
              type="button"
              className="pl-icon-btn"
              aria-label="Open full chat"
              title="Open full chat"
              data-testid="pl-curator-open-full"
              onClick={() => setPendingNav({ href: fullChatHref, label: "full chat" })}
            >
              <span className="material-symbols-outlined" aria-hidden="true">
                open_in_new
              </span>
            </button>
          ) : (
            <a
              href={fullChatHref}
              target="_blank"
              rel="noopener noreferrer"
              className="pl-icon-btn"
              aria-label="Open full chat in new tab"
              title="Open full chat"
              data-testid="pl-curator-open-full"
              onClick={() => {
                if (activeSessionId) setActiveSession(activeSessionId);
              }}
            >
              <span className="material-symbols-outlined" aria-hidden="true">
                open_in_new
              </span>
            </a>
          )}
          <button
            type="button"
            className="pl-icon-btn"
            aria-label="Close curator panel"
            title="Close"
            data-testid="pl-curator-close"
            onClick={onClose}
          >
            <span className="material-symbols-outlined" aria-hidden="true">
              close
            </span>
          </button>
        </div>
      </header>

      {contextPill ? (
        <div className="pl-curator-ctx-row">
          <div
            className="pl-curator-ctx"
            data-testid="pl-curator-context"
            aria-label={`Watching ${contextPill}, minute ${playheadMinute}`}
          >
            <span className="material-symbols-outlined" aria-hidden="true">
              {curatorContextIcon(context?.type)}
            </span>
            <span className="pl-curator-ctx-text">{contextPill}</span>
          </div>
        </div>
      ) : null}

      <div
        ref={bodyRef}
        className="pl-curator-body"
        aria-live="polite"
        data-testid="pl-curator-messages"
      >
        {!llmConfigured ? (
          <div className="pl-curator-notice" role="status" data-testid="pl-curator-unconfigured">
            <p className="pl-curator-notice-title">Curator chat isn’t set up yet.</p>
            <p className="pl-curator-notice-copy">
              Connect an AI provider in Settings → Connections to ask questions while you watch.
            </p>
          </div>
        ) : loadingThread ? (
          <p className="pl-curator-empty">Loading conversation…</p>
        ) : messages.length === 0 && !sending ? (
          <p className="pl-curator-empty">
            {contextLabel
              ? `Ask about ${contextLabel} at this moment, or anything else in your library.`
              : `Ask ${identity.name} about what you’re watching.`}
          </p>
        ) : null}

        {messages.map((msg, index) => {
          const text = extractMessageText(msg);
          const cards = msg.role === "assistant" ? extractMessageCards(msg) : [];
          const rec = msg.id ? `chat:${msg.id}` : "";
          const titleRefs = msg.role === "assistant" ? titleRefsFromBlocks(msg.blocks) : [];
          const key = msg.id || `${msg.role}-${index}`;

          if (msg.role === "user") {
            return (
              <div key={key} className="pl-curator-me" data-testid="pl-curator-msg-user">
                {text}
              </div>
            );
          }

          return (
            <div key={key} className="pl-curator-them" data-testid="pl-curator-msg-assistant">
              {text ? (
                <MessageText
                  content={text}
                  rec={rec}
                  markdown
                  className="pl-curator-them-text"
                  titleRefs={titleRefs}
                  titleLinkMode={titleLinkMode}
                  onConfirmTitleLink={setPendingNav}
                />
              ) : null}

              {cards.map((item) => {
                const wlKey = cardWatchlistKey(item);
                const saved = Boolean(savedKeys[wlKey]);
                const detailHref = withRec(titleDetailPath(item), rec);
                const subtitle = formatCardSubtitle(item);
                const linkAction = detailHref
                  ? resolveWatchTitleLinkAction(detailHref, isSheet)
                  : "default";
                const cardTitleLabel = `${item.title}${item.year ? ` (${item.year})` : ""}`;
                if (item.locked) {
                  return (
                    <div
                      key={wlKey}
                      className="pl-curator-card ya-locked"
                      data-testid="pl-curator-title-card-locked"
                    >
                      <div className="pl-curator-card-poster">
                        {item.poster_url ? (
                          <img src={item.poster_url} alt="" loading="lazy" />
                        ) : (
                          <span className="material-symbols-outlined" aria-hidden="true">
                            movie
                          </span>
                        )}
                      </div>
                      <div className="pl-curator-card-info">
                        <div className="pl-curator-card-title">{cardTitleLabel}</div>
                        <p className="ya-lock-line">
                          <YouthLockMark />
                          {item.above_limit_label || "above your limit"}
                        </p>
                        <YouthAskButton ratingKey={item.rating_key} ownerName={youthOwnerName()} />
                      </div>
                    </div>
                  );
                }

                return (
                  <div key={wlKey} className="pl-curator-card" data-testid="pl-curator-title-card">
                    <div className="pl-curator-card-poster">
                      {item.poster_url ? (
                        <img src={item.poster_url} alt="" loading="lazy" />
                      ) : (
                        <span className="material-symbols-outlined" aria-hidden="true">
                          movie
                        </span>
                      )}
                    </div>
                    <div className="pl-curator-card-info">
                      <div className="pl-curator-card-title">
                        {detailHref && linkAction === "new-tab" ? (
                          <a
                            href={detailHref}
                            target="_blank"
                            rel="noopener noreferrer"
                            className="pl-curator-card-link"
                            data-testid="pl-curator-card-link"
                          >
                            {cardTitleLabel}
                          </a>
                        ) : detailHref && linkAction === "confirm" ? (
                          <a
                            href={detailHref}
                            className="pl-curator-card-link"
                            data-testid="pl-curator-card-link"
                            onClick={(event) => {
                              event.preventDefault();
                              setPendingNav({
                                href: detailHref,
                                label: item.title || "this title",
                              });
                            }}
                          >
                            {cardTitleLabel}
                          </a>
                        ) : (
                          cardTitleLabel
                        )}
                      </div>
                      {subtitle ? <div className="pl-curator-card-meta">{subtitle}</div> : null}
                      <div className="pl-curator-card-actions">
                        <button
                          type="button"
                          className={`pl-curator-card-btn${saved ? " is-saved" : ""}`}
                          aria-pressed={saved}
                          disabled={savingKey === wlKey}
                          onClick={() => void addWatchlist(item)}
                        >
                          <span className="material-symbols-outlined" aria-hidden="true">
                            {saved ? "check" : "bookmark_add"}
                          </span>
                          {saved ? "On watchlist" : "Add to watchlist"}
                        </button>
                      </div>
                    </div>
                  </div>
                );
              })}

              {extractMessageActions(msg).map((action, actionIdx) => {
                const followUp = resolveActionFollowUp(action);
                const actionHref = followUp.to || "";
                const actionMode = actionHref
                  ? resolveWatchTitleLinkAction(actionHref, isSheet)
                  : "default";

                return (
                  <div
                    key={`pl-cu-action-${action.type}-${actionIdx}`}
                    className={`cf-action-chip${followUp.status === "error" ? " is-error" : ""}`}
                  >
                    <span className="material-symbols-outlined cf-action-icon" aria-hidden="true">
                      {followUp.status === "error" ? "error" : "check_circle"}
                    </span>
                    <span>{followUp.label}</span>
                    {actionHref && followUp.linkLabel ? (
                      <>
                        <span className="cf-action-sep" aria-hidden="true">
                          ·
                        </span>
                        {actionMode === "confirm" || isSheet ? (
                          <button
                            type="button"
                            className="cf-action-link pl-curator-action-btn"
                            onClick={() =>
                              setPendingNav({
                                href: actionHref,
                                label: followUp.linkLabel || "this page",
                              })
                            }
                          >
                            {followUp.linkLabel}
                          </button>
                        ) : (
                          <a
                            href={actionHref}
                            target="_blank"
                            rel="noopener noreferrer"
                            className="cf-action-link"
                          >
                            {followUp.linkLabel}
                          </a>
                        )}
                      </>
                    ) : null}
                  </div>
                );
              })}
            </div>
          );
        })}

        {sending ? (
          streamingText ? (
            <div className="pl-curator-them" data-testid="pl-curator-streaming">
              <MessageText
                content={streamingText}
                markdown
                className="pl-curator-them-text"
                titleLinkMode={titleLinkMode}
                onConfirmTitleLink={setPendingNav}
              />
            </div>
          ) : (
            <div className="pl-curator-typing" data-testid="pl-curator-typing">
              <span className="pl-curator-typing-dots" aria-hidden="true">
                <i />
                <i />
                <i />
              </span>
              <CuratorThinking className="pl-curator-typing-phrase" />
            </div>
          )
        ) : null}

        {error ? (
          <div className="pl-curator-error" role="alert" data-testid="pl-curator-error">
            {error}
          </div>
        ) : null}
      </div>

      {pendingNav ? (
        <div
          className="pl-curator-confirm"
          role="alertdialog"
          aria-label="Leave the film?"
          data-testid="pl-curator-confirm"
        >
          <p className="pl-curator-confirm-text">
            Leave the film to open <strong>{pendingNav.label}</strong>?
          </p>
          <div className="pl-curator-confirm-actions">
            <button
              type="button"
              className="pl-curator-confirm-btn"
              data-testid="pl-curator-confirm-cancel"
              onClick={() => setPendingNav(null)}
            >
              Cancel
            </button>
            <button
              type="button"
              className="pl-curator-confirm-btn is-primary"
              data-testid="pl-curator-confirm-open"
              onClick={handleConfirmLeave}
            >
              Open
            </button>
          </div>
        </div>
      ) : null}

      {llmConfigured ? (
        <>
          <div className="pl-curator-sugg" aria-label="Suggested prompts">
            {suggestions.map((prompt) => (
              <button
                key={prompt}
                type="button"
                className="pl-curator-chip"
                disabled={sending}
                data-testid="pl-curator-suggestion"
                onClick={() => void handleSend(prompt)}
              >
                {prompt}
              </button>
            ))}
          </div>

          <form
            className="pl-curator-in"
            data-testid="pl-curator-form"
            onSubmit={(event) => {
              event.preventDefault();
              void handleSend();
            }}
          >
            <input
              ref={inputRef}
              type="text"
              className="pl-curator-input"
              value={draft}
              onChange={(event) => setDraft(event.target.value)}
              placeholder={identity.placeholder}
              aria-label={identity.placeholder}
              data-testid="pl-curator-input"
              disabled={sending}
            />
            <button
              type="submit"
              className="pl-curator-send"
              aria-label="Send message"
              data-testid="pl-curator-send"
              disabled={sending || !draft.trim()}
            >
              <span className="material-symbols-outlined" aria-hidden="true">
                arrow_upward
              </span>
            </button>
          </form>
        </>
      ) : null}
    </section>
  );
}
