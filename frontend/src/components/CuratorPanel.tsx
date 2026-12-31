import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";
import type { LibraryItem } from "../api/types";
import { setActiveSession } from "../api/client";
import {
  CONTINUE_PROMPT,
  cardWatchlistKey,
  curatorContextIcon,
  curatorContextLabel,
  curatorPanelSuggestions,
  extractMessageCards,
  extractMessageText,
  formatCardSubtitle,
} from "../lib/curatorPanel";
import {
  extractMessageActions,
  pickTitlePath,
  resolveActionFollowUp,
  warnUnlinkedPickOnce,
} from "../lib/chatFull";
import { libraryWatchTo } from "../lib/theaterPlayer";
import { titleRefsFromBlocks } from "../lib/titleDigIn.js";
import { withRec } from "../lib/titleLinks";
import { titleDetailPath } from "../lib/titleLinks.js";
import CuratorReplyText, { useMessageText } from "./CuratorReplyText";
import CuratorThinking from "./CuratorThinking";
import TitleDetailLink from "./TitleDetailLink";
import CuratorReplyActions from "./CuratorReplyActions";
import CuratorPendingActions from "./CuratorPendingActions";
import YouthAskButton, { YouthLockMark, youthOwnerName } from "./YouthAskButton";
import { useCuratorThread } from "../hooks/useCuratorThread";
import { useCuratorPanel } from "./CuratorPanelProvider";

const FOCUSABLE_SELECTOR =
  'a[href], button:not([disabled]), input:not([disabled]), textarea:not([disabled]), select:not([disabled]), [tabindex]:not([tabindex="-1"])';

export default function CuratorPanel() {
  const navigate = useNavigate();
  const location = useLocation();
  const { context, closeCuratorPanel, clearContext, pendingPrefill, clearPrefill } =
    useCuratorPanel();

  const panelRef = useRef<HTMLElement | null>(null);
  const inputRef = useRef<HTMLInputElement | null>(null);
  const bodyRef = useRef<HTMLDivElement | null>(null);
  const [draft, setDraft] = useState("");
  const formatter = useMessageText();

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
  const suggestions = useMemo(
    () => curatorPanelSuggestions(context, messages),
    [context, messages],
  );

  // Consume prefill when opened with a suggested prompt (e.g. from "Ask more").
  useEffect(() => {
    if (!pendingPrefill) return;
    setDraft(pendingPrefill);
    clearPrefill();
  }, [pendingPrefill, clearPrefill]);

  // Move focus into the composer on mount.
  useEffect(() => {
    const timer = window.requestAnimationFrame(() => {
      inputRef.current?.focus();
    });
    return () => window.cancelAnimationFrame(timer);
  }, []);

  // Scroll transcript to the newest message.
  useEffect(() => {
    const el = bodyRef.current;
    if (el) {
      el.scrollTop = el.scrollHeight;
    }
  }, [messages, streamingText, sending, formatter]);

  // Esc to close + focus trap within the dialog.
  useEffect(() => {
    function onKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape") {
        event.preventDefault();
        closeCuratorPanel();
        return;
      }
      if (event.key !== "Tab") return;
      const root = panelRef.current;
      if (!root) return;
      const focusables = Array.from(root.querySelectorAll<HTMLElement>(FOCUSABLE_SELECTOR)).filter(
        (el) => el.offsetParent !== null,
      );
      if (focusables.length === 0) return;
      const first = focusables[0];
      const last = focusables[focusables.length - 1];
      const active = document.activeElement as HTMLElement | null;
      if (event.shiftKey) {
        if (!active || active === first || !root.contains(active)) {
          event.preventDefault();
          last.focus();
        }
      } else if (!active || active === last || !root.contains(active)) {
        event.preventDefault();
        first.focus();
      }
    }
    document.addEventListener("keydown", onKeyDown);
    return () => document.removeEventListener("keydown", onKeyDown);
  }, [closeCuratorPanel]);

  const handleSend = useCallback(
    async (rawText?: string) => {
      const text = String(rawText ?? draft).trim();
      if (!text || sending) return;
      setDraft("");
      await sendMessage(text, context);
    },
    [context, draft, sendMessage, sending],
  );

  const handlePlayCard = useCallback(
    (item: LibraryItem, rec: string) => {
      const key = String(item.rating_key || item.plex_rating_key || "").trim();
      if (!key) return;
      closeCuratorPanel();
      const to = libraryWatchTo(key, location, { rec });
      if (to) navigate(to);
    },
    [closeCuratorPanel, location, navigate],
  );

  const handleAddWatchlist = useCallback((item: LibraryItem) => addWatchlist(item), [addWatchlist]);

  return (
    <div className="cp-layer">
      <div
        className="cp-backdrop"
        aria-hidden="true"
        onClick={closeCuratorPanel}
        data-testid="curator-panel-backdrop"
      />
      <section
        ref={panelRef}
        className="cp-panel"
        role="dialog"
        aria-modal="true"
        aria-labelledby="curator-panel-title"
        data-testid="curator-panel"
      >
        <div className="cp-grab" aria-hidden="true" />

        <header className="cp-head">
          <span className="cp-av" aria-hidden="true">
            {identity.initial}
          </span>
          <div className="cp-who">
            <h2 id="curator-panel-title" className="cp-title">
              {identity.name}
            </h2>
            <span className="cp-tagline">{identity.tagline}</span>
          </div>
          <div className="cp-head-actions">
            <Link
              to={activeSessionId ? `/chat?thread=${encodeURIComponent(activeSessionId)}` : "/chat"}
              className="cp-icon-btn"
              aria-label="Open full chat"
              title="Open full chat"
              data-testid="curator-panel-open-full"
              onClick={() => {
                if (activeSessionId) setActiveSession(activeSessionId);
                closeCuratorPanel();
              }}
            >
              <span className="material-symbols-outlined" aria-hidden="true">
                open_in_new
              </span>
            </Link>
            <button
              type="button"
              className="cp-icon-btn"
              aria-label="Close curator panel"
              title="Close"
              data-testid="curator-panel-close"
              onClick={closeCuratorPanel}
            >
              <span className="material-symbols-outlined" aria-hidden="true">
                close
              </span>
            </button>
          </div>
        </header>

        {context && contextLabel ? (
          <div className="cp-ctx-row">
            <div className="cp-ctx" data-testid="curator-panel-context">
              <span className="material-symbols-outlined" aria-hidden="true">
                {curatorContextIcon(context.type)}
              </span>
              <span className="cp-ctx-text">
                About <b>{contextLabel}</b>
              </span>
              <button
                type="button"
                className="cp-ctx-clear"
                aria-label="Clear page context"
                title="Clear context"
                data-testid="curator-panel-clear-context"
                onClick={clearContext}
              >
                <span className="material-symbols-outlined" aria-hidden="true">
                  close
                </span>
              </button>
            </div>
          </div>
        ) : null}

        <div
          ref={bodyRef}
          className="cp-body"
          aria-live="polite"
          data-testid="curator-panel-messages"
        >
          {loadingThread ? (
            <p className="cp-empty">Loading conversation…</p>
          ) : messages.length === 0 && !sending ? (
            <p className="cp-empty">
              {contextLabel
                ? `Ask about ${contextLabel}, or anything else in your library.`
                : `Ask ${identity.name} for a recommendation, a mood match, or a quick lookup.`}
            </p>
          ) : null}

          {messages.map((msg, index) => {
            const text = extractMessageText(msg);
            const cards = msg.role === "assistant" ? extractMessageCards(msg) : [];
            const rec = msg.id ? `chat:${msg.id}` : "";
            const key = msg.id || `${msg.role}-${index}`;
            if (msg.role === "user") {
              return (
                <div key={key} className="cp-me" data-testid="curator-panel-msg-user">
                  {text}
                </div>
              );
            }
            return (
              <div key={key} className="cp-them" data-testid="curator-panel-msg-assistant">
                {text ? (
                  <CuratorReplyText
                    formatter={formatter}
                    content={text}
                    rec={rec}
                    className="cp-them-text cf-msg-md"
                    titleRefs={titleRefsFromBlocks(msg.blocks)}
                  />
                ) : null}
                {cards.map((item) => {
                  const wlKey = cardWatchlistKey(item);
                  const saved = Boolean(savedKeys[wlKey]);
                  const playableKey = String(item.rating_key || item.plex_rating_key || "").trim();
                  const detailHref = withRec(pickTitlePath(item), rec);
                  const overlayPath = titleDetailPath(item);
                  if (!detailHref) {
                    warnUnlinkedPickOnce(item, "CuratorPanel");
                  }
                  const subtitle = formatCardSubtitle(item);
                  const cardTitleLabel = `${item.title}${item.year ? ` (${item.year})` : ""}`;
                  if (item.locked) {
                    return (
                      <div
                        key={wlKey}
                        className="cp-card ya-locked"
                        data-testid="curator-panel-title-card-locked"
                      >
                        <div className="cp-card-poster">
                          {item.poster_url ? (
                            <img src={item.poster_url} alt="" loading="lazy" />
                          ) : (
                            <span className="material-symbols-outlined" aria-hidden="true">
                              movie
                            </span>
                          )}
                        </div>
                        <div className="cp-card-info">
                          <div className="cp-card-title">{cardTitleLabel}</div>
                          <p className="ya-lock-line">
                            <YouthLockMark />
                            {[item.content_rating, item.above_limit_label || "above your limit"]
                              .filter(Boolean)
                              .join(" · ")}
                          </p>
                          <YouthAskButton
                            ratingKey={item.rating_key}
                            ownerName={youthOwnerName()}
                          />
                        </div>
                      </div>
                    );
                  }
                  const posterEl = (
                    <div className="cp-card-poster">
                      {item.poster_url ? (
                        <img src={item.poster_url} alt="" loading="lazy" />
                      ) : (
                        <span className="material-symbols-outlined" aria-hidden="true">
                          movie
                        </span>
                      )}
                    </div>
                  );
                  return (
                    <div key={wlKey} className="cp-card" data-testid="curator-panel-title-card">
                      {overlayPath ? (
                        <TitleDetailLink
                          item={item}
                          rec={rec}
                          className="cp-card-poster-link"
                          aria-hidden="true"
                          tabIndex={-1}
                          onClick={closeCuratorPanel}
                        >
                          {posterEl}
                        </TitleDetailLink>
                      ) : detailHref ? (
                        <Link
                          to={detailHref}
                          className="cp-card-poster-link"
                          aria-hidden="true"
                          tabIndex={-1}
                          onClick={closeCuratorPanel}
                        >
                          {posterEl}
                        </Link>
                      ) : (
                        posterEl
                      )}
                      <div className="cp-card-info">
                        <div className="cp-card-title">
                          {overlayPath ? (
                            <TitleDetailLink
                              item={item}
                              rec={rec}
                              className="cp-card-title-link"
                              data-testid="curator-panel-card-link"
                              onClick={closeCuratorPanel}
                            >
                              {cardTitleLabel}
                            </TitleDetailLink>
                          ) : detailHref ? (
                            <Link
                              to={detailHref}
                              className="cp-card-title-link"
                              data-testid="curator-panel-card-link"
                              onClick={closeCuratorPanel}
                            >
                              {cardTitleLabel}
                            </Link>
                          ) : (
                            cardTitleLabel
                          )}
                        </div>
                        {subtitle ? <div className="cp-card-meta">{subtitle}</div> : null}
                        <div className="cp-card-actions">
                          {playableKey ? (
                            <button
                              type="button"
                              className="cp-card-btn is-primary"
                              onClick={() => handlePlayCard(item, rec)}
                            >
                              <span className="material-symbols-outlined" aria-hidden="true">
                                play_arrow
                              </span>
                              Play
                            </button>
                          ) : null}
                          <button
                            type="button"
                            className={`cp-card-btn${saved ? " is-saved" : ""}`}
                            aria-pressed={saved}
                            disabled={savingKey === wlKey}
                            onClick={() => handleAddWatchlist(item)}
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
                  return (
                    <div
                      key={`cp-action-${action.type}-${actionIdx}`}
                      className={`cf-action-chip${followUp.status === "error" ? " is-error" : ""}`}
                    >
                      <span className="material-symbols-outlined cf-action-icon" aria-hidden="true">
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
                            onClick={closeCuratorPanel}
                          >
                            {followUp.linkLabel}
                          </Link>
                        </>
                      ) : null}
                    </div>
                  );
                })}
                {index === messages.length - 1 ? (
                  <CuratorPendingActions tokens={msg.pending_tokens} disabled={sending} />
                ) : null}
                <CuratorReplyActions
                  message={msg}
                  sessionId={activeSessionId}
                  curatorName={identity.name}
                  disabled={sending}
                  onContinue={
                    index === messages.length - 1
                      ? () => void handleSend(CONTINUE_PROMPT)
                      : undefined
                  }
                />
              </div>
            );
          })}

          {sending ? (
            streamingText ? (
              <div className="cp-them" data-testid="curator-panel-streaming">
                <CuratorReplyText
                  formatter={formatter}
                  content={streamingText}
                  className="cp-them-text cf-msg-md"
                />
              </div>
            ) : (
              <div className="cp-typing" data-testid="curator-panel-typing">
                <span className="cp-typing-dots" aria-hidden="true">
                  <i />
                  <i />
                  <i />
                </span>
                <CuratorThinking className="cp-typing-phrase" />
              </div>
            )
          ) : null}

          {error ? (
            <div className="cp-error" role="alert" data-testid="curator-panel-error">
              {error}
            </div>
          ) : null}
        </div>

        <div className="cp-sugg" aria-label="Suggested prompts">
          {suggestions.map((prompt) => (
            <button
              key={prompt}
              type="button"
              className="cp-chip"
              disabled={sending}
              data-testid="curator-panel-suggestion"
              onClick={() => handleSend(prompt)}
            >
              {prompt}
            </button>
          ))}
        </div>

        <form
          className="cp-in"
          onSubmit={(event) => {
            event.preventDefault();
            handleSend();
          }}
        >
          <input
            ref={inputRef}
            type="text"
            className="cp-input"
            value={draft}
            onChange={(event) => setDraft(event.target.value)}
            placeholder={identity.placeholder}
            aria-label={identity.placeholder}
            data-testid="curator-panel-input"
            disabled={sending}
          />
          <button
            type="submit"
            className="cp-send"
            aria-label="Send message"
            data-testid="curator-panel-send"
            disabled={sending || !draft.trim()}
          >
            <span className="material-symbols-outlined" aria-hidden="true">
              arrow_upward
            </span>
          </button>
        </form>
      </section>
    </div>
  );
}
