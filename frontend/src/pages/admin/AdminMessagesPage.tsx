import { useCallback, useEffect, useId, useMemo, useState } from "react";
import {
  getAuthMe,
  listSentHouseholdMessages,
  listUsers,
  sendHouseholdMessage,
  withdrawHouseholdMessage,
  type SentHouseholdMessage,
} from "../../api/client";
import AdminStatusStrip from "../../components/admin/AdminStatusStrip";
import ConfirmModal from "../../components/ConfirmModal";
import StatusPill from "../../components/kit/StatusPill";
import { refreshHouseholdMessages } from "../../hooks/useHouseholdMessages";
import {
  clearDraft,
  defaultDraft,
  durationHint,
  eligibleMembers,
  formatAudienceSummary,
  formatChannelSummary,
  formatExpirySummary,
  formatMessageDate,
  loadDraft,
  MESSAGE_DAY_OPTIONS,
  MESSAGE_MAX_BODY,
  messageStatus,
  previewBodyText,
  resolveRecipientCount,
  saveDraft,
  sendButtonLabel,
  statusLabel,
  statusTone,
  type HouseholdMember,
  type MessageAudience,
} from "../../lib/adminMessages";
import { toast } from "../../lib/toast";

type AuthMeResponse = {
  user?: {
    id?: string;
    display_name?: string;
  } | null;
};

type UsersResponse = {
  items?: HouseholdMember[];
};

const AUDIENCE_OPTIONS: Array<{ value: MessageAudience; label: string }> = [
  { value: "everyone", label: "Everyone" },
  { value: "adults", label: "Adults" },
  { value: "members", label: "Choose members…" },
];

/**
 * Admin → Household → Messages composer (design/boards/settings-admin/admin-messages,
 * design/specs/system.md §3). Sends household notes to the bell, optional banner,
 * email and push, with live previews and Sent before history with withdraw.
 */
export default function AdminMessagesPage() {
  const toLabelId = useId();
  const bodyId = useId();
  const whereLabelId = useId();
  const whenLabelId = useId();
  const daysId = useId();

  const initialDraft = useMemo(() => loadDraft() ?? defaultDraft(), []);
  const [body, setBody] = useState(initialDraft.body);
  const [audience, setAudience] = useState<MessageAudience>(initialDraft.audience);
  const [memberIds, setMemberIds] = useState<string[]>(initialDraft.memberIds);
  const [banner, setBanner] = useState(initialDraft.banner);
  const [email, setEmail] = useState(initialDraft.email);
  const [push, setPush] = useState(initialDraft.push);
  const [days, setDays] = useState(initialDraft.days);

  const [currentUserId, setCurrentUserId] = useState<string | null>(null);
  const [senderName, setSenderName] = useState("the house");
  const [members, setMembers] = useState<HouseholdMember[]>([]);
  const [membersLoaded, setMembersLoaded] = useState(false);

  const [history, setHistory] = useState<SentHouseholdMessage[]>([]);
  const [historyLoading, setHistoryLoading] = useState(true);
  const [historyError, setHistoryError] = useState<string | null>(null);

  const [sending, setSending] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);
  const [withdrawTarget, setWithdrawTarget] = useState<SentHouseholdMessage | null>(null);
  const [withdrawing, setWithdrawing] = useState(false);

  const loadHistory = useCallback(async () => {
    setHistoryLoading(true);
    setHistoryError(null);
    try {
      const data = await listSentHouseholdMessages();
      setHistory(Array.isArray(data?.items) ? data.items : []);
    } catch (error) {
      setHistoryError((error as { message?: string })?.message || "Could not load sent messages.");
    } finally {
      setHistoryLoading(false);
    }
  }, []);

  useEffect(() => {
    let alive = true;
    void loadHistory();
    Promise.allSettled([getAuthMe(), listUsers()]).then(([meResult, usersResult]) => {
      if (!alive) return;
      if (meResult.status === "fulfilled") {
        const me = meResult.value as AuthMeResponse;
        const uid = me?.user?.id ? String(me.user.id) : null;
        const name = String(me?.user?.display_name || "").trim();
        setCurrentUserId(uid);
        if (name) setSenderName(name);
      }
      if (usersResult.status === "fulfilled") {
        const payload = usersResult.value as UsersResponse;
        setMembers(Array.isArray(payload?.items) ? payload.items : []);
      }
      setMembersLoaded(true);
    });
    return () => {
      alive = false;
    };
  }, [loadHistory]);

  const selectableMembers = useMemo(
    () => eligibleMembers(members, currentUserId),
    [members, currentUserId],
  );

  // Drop stale member IDs from restored drafts once the member list loads.
  useEffect(() => {
    if (!membersLoaded) return;
    const valid = new Set(selectableMembers.map((member) => member.id));
    setMemberIds((prev) => {
      const filtered = prev.filter((id) => valid.has(id));
      return filtered.length === prev.length ? prev : filtered;
    });
  }, [membersLoaded, selectableMembers]);

  const recipientCount = useMemo(
    () => resolveRecipientCount(members, { audience, memberIds, currentUserId }),
    [members, audience, memberIds, currentUserId],
  );

  const trimmedBody = body.replace(/\s+/g, " ").trim();
  const hasBody = trimmedBody.length > 0;
  const canSend = hasBody && (!membersLoaded || recipientCount > 0) && !sending;
  const previewText = previewBodyText(body);

  function toggleMember(memberId: string) {
    setFormError(null);
    setMemberIds((prev) =>
      prev.includes(memberId) ? prev.filter((id) => id !== memberId) : [...prev, memberId],
    );
  }

  function handleSaveDraft() {
    saveDraft({ body, audience, memberIds, banner, email, push, days });
    toast({
      id: "household-message-draft",
      text: "Draft saved",
      tone: "success",
      testId: "message-draft-toast",
    });
  }

  async function handleSend(event: React.FormEvent) {
    event.preventDefault();
    setFormError(null);
    if (!hasBody) {
      setFormError("Write a message first.");
      return;
    }
    if (audience === "members" && memberIds.length === 0) {
      setFormError("Choose at least one member.");
      return;
    }
    setSending(true);
    try {
      const result = await sendHouseholdMessage({
        body: trimmedBody,
        audience,
        member_ids: audience === "members" ? memberIds : [],
        banner,
        email,
        push,
        days,
      });
      const sentCount = Number(result?.message?.recipients ?? recipientCount);
      clearDraft();
      setBody("");
      toast({
        id: "household-message-sent",
        text: sentCount === 1 ? "Sent to 1 person" : `Sent to ${sentCount} people`,
        tone: "success",
        testId: "message-sent-toast",
      });
      await loadHistory();
      void refreshHouseholdMessages({ force: true });
    } catch (error) {
      const message =
        (error as { message?: string })?.message || "Could not send that message.";
      setFormError(message);
      toast({
        id: "household-message-error",
        text: message,
        tone: "error",
        testId: "message-error-toast",
      });
    } finally {
      setSending(false);
    }
  }

  async function handleConfirmWithdraw() {
    if (!withdrawTarget || withdrawing) return;
    const targetId = withdrawTarget.id;
    setWithdrawing(true);
    try {
      await withdrawHouseholdMessage(targetId);
      setWithdrawTarget(null);
      toast({
        id: "household-message-withdrawn",
        text: "Message withdrawn",
        tone: "success",
        testId: "message-withdrawn-toast",
      });
      await loadHistory();
      void refreshHouseholdMessages({ force: true });
    } catch (error) {
      const message =
        (error as { message?: string })?.message || "Could not withdraw that message.";
      toast({
        id: "household-message-withdraw-error",
        text: message,
        tone: "error",
        testId: "message-withdraw-error-toast",
      });
    } finally {
      setWithdrawing(false);
    }
  }

  return (
    <div className="admin-page adm-msg-page" data-testid="admin-messages-page">
      <header className="settings-page-header adm-msg-header">
        <h1 className="settings-page-title">Household messages</h1>
        <p className="settings-page-lead">
          Send a note to everyone, or a few people. It shows in the bell and, if you like, as a
          banner, an email or a push.
        </p>
      </header>
      <AdminStatusStrip testId="people-messages-status">
        {historyLoading
          ? "Loading household messages."
          : `${history.length} sent ${history.length === 1 ? "message" : "messages"}.`}
      </AdminStatusStrip>

      <div className="adm-msg-grid">
        <form
          className="kit-card adm-msg-composer"
          data-testid="message-composer"
          onSubmit={(event) => void handleSend(event)}
          noValidate
        >
          <div className="kit-field">
            <span id={toLabelId} className="kit-field-label">
              To
            </span>
            <div
              className="adm-msg-chips"
              role="group"
              aria-labelledby={toLabelId}
              data-testid="message-audience-group"
            >
              {AUDIENCE_OPTIONS.map((option) => (
                <button
                  key={option.value}
                  type="button"
                  className="kit-chip"
                  aria-pressed={audience === option.value}
                  data-testid={`message-audience-${option.value}`}
                  onClick={() => {
                    setFormError(null);
                    setAudience(option.value);
                  }}
                >
                  {option.label}
                </button>
              ))}
            </div>
            <span className="kit-field-hint">
              Youth members only get messages sent to them by name.
            </span>

            {audience === "members" ? (
              <div
                className="adm-msg-member-picker"
                role="group"
                aria-label="Choose household members"
                data-testid="message-member-picker"
              >
                {selectableMembers.length > 0 ? (
                  selectableMembers.map((member) => {
                    const selected = memberIds.includes(member.id);
                    return (
                      <button
                        key={member.id}
                        type="button"
                        className="kit-chip adm-msg-member-chip"
                        aria-pressed={selected}
                        data-testid={`message-member-${member.id}`}
                        onClick={() => toggleMember(member.id)}
                      >
                        <span>{member.display_name}</span>
                        {member.is_youth ? (
                          <span className="adm-msg-member-tag">Youth</span>
                        ) : null}
                      </button>
                    );
                  })
                ) : (
                  <p className="adm-msg-empty-note" data-testid="message-no-members">
                    No other active household members yet.
                  </p>
                )}
              </div>
            ) : null}
          </div>

          <div className="kit-field">
            <label htmlFor={bodyId} className="kit-field-label">
              Message
            </label>
            <textarea
              id={bodyId}
              className="kit-input adm-msg-textarea"
              maxLength={MESSAGE_MAX_BODY}
              rows={4}
              value={body}
              placeholder="Write a short note to the household…"
              data-testid="message-body-input"
              onChange={(event) => {
                setFormError(null);
                setBody(event.target.value.slice(0, MESSAGE_MAX_BODY));
              }}
            />
            <span className="kit-field-hint" data-testid="message-char-count">
              One or two sentences reads best. {body.length} of {MESSAGE_MAX_BODY}.
            </span>
          </div>

          <div className="kit-field">
            <span id={whereLabelId} className="kit-field-label">
              Where
            </span>
            <div
              className="adm-msg-chips"
              role="group"
              aria-labelledby={whereLabelId}
              data-testid="message-channels-group"
            >
              <span
                className="kit-chip is-on adm-msg-chip-fixed"
                title="Messages always appear in the bell"
                data-testid="message-channel-bell"
              >
                <span className="material-symbols-outlined" aria-hidden="true">
                  notifications
                </span>
                Bell
                <span className="sr-only"> (always on)</span>
              </span>
              <button
                type="button"
                className="kit-chip"
                aria-pressed={banner}
                data-testid="message-channel-banner"
                onClick={() => setBanner((prev) => !prev)}
              >
                <span className="material-symbols-outlined" aria-hidden="true">
                  campaign
                </span>
                Banner
              </button>
              <button
                type="button"
                className="kit-chip"
                aria-pressed={email}
                data-testid="message-channel-email"
                onClick={() => setEmail((prev) => !prev)}
              >
                <span className="material-symbols-outlined" aria-hidden="true">
                  mail
                </span>
                Email
              </button>
              <button
                type="button"
                className="kit-chip"
                aria-pressed={push}
                data-testid="message-channel-push"
                onClick={() => setPush((prev) => !prev)}
              >
                <span className="material-symbols-outlined" aria-hidden="true">
                  devices
                </span>
                Push
              </button>
            </div>
          </div>

          <div className="kit-field">
            <span id={whenLabelId} className="kit-field-label">
              When
            </span>
            <div className="adm-msg-when" role="group" aria-labelledby={whenLabelId}>
              <span className="kit-chip is-on adm-msg-chip-fixed" data-testid="message-when-now">
                Now
              </span>
              <label className="sr-only" htmlFor={daysId}>
                How long to show
              </label>
              <select
                id={daysId}
                className="kit-input adm-msg-days-select"
                value={days}
                data-testid="message-days-select"
                onChange={(event) => setDays(Number(event.target.value) || 7)}
              >
                {MESSAGE_DAY_OPTIONS.map((option) => (
                  <option key={option} value={option}>
                    {option === 1 ? "1 day" : `${option} days`}
                  </option>
                ))}
              </select>
              <span className="adm-msg-when-note" data-testid="message-when-hint">
                {durationHint(days)}
              </span>
            </div>
          </div>

          {formError ? (
            <p className="adm-msg-error" role="alert" data-testid="message-form-error">
              {formError}
            </p>
          ) : null}

          {membersLoaded && recipientCount === 0 ? (
            <p className="kit-field-hint" data-testid="message-zero-recipients-hint">
              {audience === "members"
                ? "Choose at least one member above to send."
                : "No other active adult members in the household yet."}
            </p>
          ) : null}

          <div className="adm-msg-actions">
            <button
              type="button"
              className="ghost"
              disabled={!hasBody || sending}
              data-testid="message-save-draft"
              onClick={handleSaveDraft}
            >
              Save draft
            </button>
            <button
              type="submit"
              className="primary"
              disabled={!canSend}
              data-testid="message-send-button"
            >
              <span className="material-symbols-outlined adm-msg-send-icon" aria-hidden="true">
                send
              </span>
              {sendButtonLabel(recipientCount, sending)}
            </button>
          </div>
        </form>

        <aside className="kit-card adm-msg-side" aria-label="Message preview and history">
          <section className="adm-msg-preview-section" data-testid="message-preview-banner">
            <h2 className="adm-msg-side-label">Banner</h2>
            {banner ? (
              <div className="adm-msg-prev-banner">
                <span
                  className="material-symbols-outlined adm-msg-prev-banner-icon"
                  aria-hidden="true"
                >
                  campaign
                </span>
                <p className={`adm-msg-prev-banner-text${hasBody ? "" : " is-placeholder"}`}>
                  <b>From {senderName}:</b> {previewText}
                </p>
              </div>
            ) : (
              <p className="adm-msg-prev-off" data-testid="message-preview-banner-off">
                Banner is off — only the bell will show this.
              </p>
            )}
          </section>

          <section className="adm-msg-preview-section" data-testid="message-preview-bell">
            <h2 className="adm-msg-side-label">In the bell</h2>
            <div className="adm-msg-prev-bell">
              <div className="adm-msg-prev-bell-kicker">
                FROM {senderName.toUpperCase()} · PINNED
              </div>
              <p className={`adm-msg-prev-bell-body${hasBody ? "" : " is-placeholder"}`}>
                {previewText}
              </p>
            </div>
          </section>

          <section className="adm-msg-history-section" data-testid="message-history">
            <h2 className="adm-msg-side-label">Sent before</h2>
            {historyLoading ? (
              <p className="adm-msg-empty-note" data-testid="message-history-loading">
                Loading sent messages…
              </p>
            ) : historyError ? (
              <div className="adm-msg-history-error" data-testid="message-history-error">
                <p className="adm-msg-error">{historyError}</p>
                <button
                  type="button"
                  className="ghost adm-msg-retry"
                  onClick={() => void loadHistory()}
                >
                  Try again
                </button>
              </div>
            ) : history.length === 0 ? (
              <p className="adm-msg-empty-note" data-testid="message-history-empty">
                No messages sent yet.
              </p>
            ) : (
              <ul className="adm-msg-history-list" data-testid="message-history-list">
                {history.map((item) => {
                  const status = messageStatus(item);
                  const dateLabel = formatMessageDate(item.created_at);
                  const audienceSummary = formatAudienceSummary(item);
                  const channelSummary = formatChannelSummary(item);
                  const expirySummary = formatExpirySummary(item);
                  const recipients = Number(item.recipients ?? 0);
                  const readCount = Number(item.read_count ?? 0);
                  return (
                    <li
                      key={item.id}
                      className={`adm-msg-history-item${status !== "live" ? " is-past" : ""}`}
                      data-testid={`message-history-item-${item.id}`}
                    >
                      <div className="adm-msg-history-top">
                        <span className="adm-msg-history-date">{dateLabel}</span>
                        <StatusPill
                          tone={statusTone(status)}
                          testId={`message-status-${item.id}`}
                        >
                          {statusLabel(status)}
                        </StatusPill>
                        {status === "live" ? (
                          <button
                            type="button"
                            className="ghost adm-msg-withdraw-btn"
                            data-testid={`message-withdraw-${item.id}`}
                            onClick={() => setWithdrawTarget(item)}
                          >
                            Withdraw
                          </button>
                        ) : null}
                      </div>
                      <p className="adm-msg-history-body">{item.body}</p>
                      <p className="adm-msg-history-meta">
                        <span>{audienceSummary}</span>
                        <span aria-hidden="true">·</span>
                        <span>{channelSummary}</span>
                        {recipients > 0 ? (
                          <>
                            <span aria-hidden="true">·</span>
                            <span>
                              {readCount} of {recipients} read
                            </span>
                          </>
                        ) : null}
                        {status === "live" ? (
                          <>
                            <span aria-hidden="true">·</span>
                            <span>{expirySummary}</span>
                          </>
                        ) : null}
                      </p>
                    </li>
                  );
                })}
              </ul>
            )}
          </section>
        </aside>
      </div>

      <ConfirmModal
        open={Boolean(withdrawTarget)}
        danger
        title="Withdraw this message?"
        body="It leaves everyone's bell and banner right away. Any email or push already delivered stays sent."
        confirmLabel={withdrawing ? "Withdrawing…" : "Withdraw message"}
        cancelLabel="Keep it"
        onConfirm={() => void handleConfirmWithdraw()}
        onCancel={() => {
          if (!withdrawing) setWithdrawTarget(null);
        }}
      />
    </div>
  );
}
