import { useEffect, useRef, useState } from "react";
import {
  cancelWeeklyNewsletter,
  cancelYearInReview,
  generateWeeklyNewsletter,
  generateYearInReview,
  getAuthMe,
  getFeatures,
  getNotificationPrefs,
  getWeeklyLetterPreview,
  getWeeklyNewsletterStatus,
  getYearInReviewStatus,
  patchAuthMe,
  putNotificationPrefs,
  sendMyLetterTest,
  sendTestPush,
  type NotificationPrefChannel,
  type NotificationPrefKind,
  type NotificationPrefsMatrix,
  type WeeklyLetterPreviewResponse,
} from "../../api/client";
import AdminExecutionCard from "../../components/AdminExecutionCard";
import InlineAlert from "../../components/InlineAlert";
import KitRow from "../../components/kit/KitRow";
import StatusPill from "../../components/kit/StatusPill";
import AppriseDestinationsEditor from "../../components/settings/AppriseDestinationsEditor";
import { EmailFrame } from "../../components/settings/EmailPreview";
import SettingsPageHeader from "../../components/settings/SettingsPageHeader";
import SettingsPanel from "../../components/settings/SettingsPanel";
import { Skeleton } from "../../components/states";
import { useConfirmModal } from "../../hooks/useConfirmModal";
import {
  parseAppriseDestinationRows,
  serializeAppriseDestinationRows,
} from "../../lib/appriseDestinations.js";
import {
  DEFAULT_LOCKED_NOTIFICATION_PREFS,
  DEFAULT_NOTIFICATION_PREFS,
  NOTIFICATION_CHANNELS,
  NOTIFICATION_MATRIX_ROWS,
  describeTestPushResult,
  isLockedNotificationPref,
  normalizeNotificationPrefs,
  toggleNotificationPref,
} from "../../lib/notificationPrefs";
import { toast } from "../../lib/toast";
import { newsletterConfirmOptions, newsletterResultMessage } from "../../lib/weeklyNewsletter.js";
import { YIR_SELF_GENERATE_CONFIRM, runConfirmedYirGenerate } from "../../lib/yearInReview.js";
import { dismissPushPrompt, pushDismissed, subscribeThisBrowser } from "../../lib/webPush";

function errorMessage(error: unknown, fallback: string): string {
  return (error as { message?: string })?.message || fallback;
}

export default function NotificationsSettingsPage() {
  const { confirm, modal } = useConfirmModal();
  const [ready, setReady] = useState(false);
  const [prefs, setPrefs] = useState<NotificationPrefsMatrix>(DEFAULT_NOTIFICATION_PREFS);
  const [locked, setLocked] = useState<
    Partial<Record<NotificationPrefKind, NotificationPrefChannel[]>>
  >(DEFAULT_LOCKED_NOTIFICATION_PREFS);
  const [emailConfigured, setEmailConfigured] = useState(false);
  const [pushConfigured, setPushConfigured] = useState(false);
  const [pushKey, setPushKey] = useState("");
  const [pushSubscribed, setPushSubscribed] = useState(false);
  const [pushBusy, setPushBusy] = useState(false);

  const [notificationEmail, setNotificationEmail] = useState("");
  const savedEmailRef = useRef("");
  const [yirOn, setYirOn] = useState(false);
  const [isYouth, setIsYouth] = useState(false);
  const [isOwner, setIsOwner] = useState(false);
  const [appriseRows, setAppriseRows] = useState<any[]>([]);
  const [appriseHouseholdOn, setAppriseHouseholdOn] = useState(false);

  const [testingPush, setTestingPush] = useState(false);
  const [letterOpen, setLetterOpen] = useState(false);
  const [letterLoading, setLetterLoading] = useState(false);
  const [letterSending, setLetterSending] = useState(false);
  const [letterPreview, setLetterPreview] = useState<WeeklyLetterPreviewResponse | null>(null);
  const [letterEmpty, setLetterEmpty] = useState<string | null>(null);
  const [letterStatus, setLetterStatus] = useState<{
    type: "success" | "error";
    message: string;
  } | null>(null);

  const [sendingSelf, setSendingSelf] = useState(false);
  const [selfStatus, setSelfStatus] = useState<{
    type: "success" | "error";
    message: string;
  } | null>(null);
  const [newsletterJob, setNewsletterJob] = useState<any | null>(null);
  const [sendingYir, setSendingYir] = useState(false);
  const [yirStatus, setYirStatus] = useState<{
    type: "success" | "error";
    message: string;
  } | null>(null);
  const [yirJob, setYirJob] = useState<any | null>(null);

  const lastSavedPrefsRef = useRef<NotificationPrefsMatrix>(DEFAULT_NOTIFICATION_PREFS);
  const saveSeqRef = useRef(0);

  useEffect(() => {
    let cancelled = false;
    Promise.all([
      getNotificationPrefs().catch(() => null),
      getAuthMe().catch(() => null),
      getFeatures().catch(() => null),
    ]).then(([prefsResp, meResp, features]) => {
      if (cancelled) return;
      if (prefsResp) {
        const nextLocked = prefsResp.locked || DEFAULT_LOCKED_NOTIFICATION_PREFS;
        const normalized = normalizeNotificationPrefs(prefsResp.prefs, nextLocked);
        setLocked(nextLocked);
        setPrefs(normalized);
        lastSavedPrefsRef.current = normalized;
        setEmailConfigured(Boolean(prefsResp.channels?.email_configured));
        setPushConfigured(Boolean(prefsResp.channels?.push_configured));
        setPushKey(String(prefsResp.push?.public_key || ""));
        setPushSubscribed(Boolean(prefsResp.push?.subscribed));
      } else {
        setEmailConfigured(Boolean(features?.notifications?.mail_configured));
      }
      const user = meResp?.user || {};
      const email = String(user.notification_email || user.email || "");
      setNotificationEmail(email);
      savedEmailRef.current = email;
      setYirOn(Boolean(user.year_in_review_opt_in));
      setIsYouth(Boolean(user.is_youth));
      setIsOwner(user.role === "owner");
      setAppriseRows(parseAppriseDestinationRows(user.apprise_urls || ""));
      const offerings = features?.notifications?.channels;
      const appriseMeta = Array.isArray(offerings)
        ? offerings.find((entry: any) => entry?.id === "apprise")
        : null;
      setAppriseHouseholdOn(Boolean(appriseMeta?.owner_configured));
      setReady(true);
    });
    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    if (!isOwner) return undefined;
    let cancelled = false;
    async function poll() {
      try {
        const [nl, yir] = await Promise.all([getWeeklyNewsletterStatus(), getYearInReviewStatus()]);
        if (cancelled) return;
        setNewsletterJob(nl);
        setSendingSelf(Boolean(nl?.busy));
        setYirJob(yir);
        setSendingYir(Boolean(yir?.busy));
      } catch {
        /* keep last snapshot */
      }
    }
    poll();
    const interval = setInterval(poll, 2000);
    return () => {
      cancelled = true;
      clearInterval(interval);
    };
  }, [isOwner]);

  async function handleToggle(kind: NotificationPrefKind, channel: NotificationPrefChannel) {
    const next = toggleNotificationPref(prefs, kind, channel, locked);
    if (!next) return;
    setPrefs(next);
    const seq = ++saveSeqRef.current;
    try {
      const result = await putNotificationPrefs(next);
      if (seq !== saveSeqRef.current) return;
      const nextLocked = result.locked || locked;
      const normalized = normalizeNotificationPrefs(result.prefs, nextLocked);
      setLocked(nextLocked);
      setPrefs(normalized);
      lastSavedPrefsRef.current = normalized;
      if (result.channels) {
        setEmailConfigured(Boolean(result.channels.email_configured));
        setPushConfigured(Boolean(result.channels.push_configured));
      }
      toast({
        id: "settings-saved",
        text: "Saved",
        tone: "success",
        testId: "settings-saved-toast",
      });
    } catch (error: unknown) {
      if (seq !== saveSeqRef.current) return;
      setPrefs(lastSavedPrefsRef.current);
      toast({
        id: "settings-saved",
        text: errorMessage(error, "Could not save notification preference."),
        tone: "error",
        testId: "settings-error-toast",
      });
    }
  }

  async function handlePreviewLetter() {
    setLetterOpen(true);
    setLetterLoading(true);
    setLetterStatus(null);
    setLetterEmpty(null);
    try {
      const result = await getWeeklyLetterPreview();
      if (result.empty) {
        setLetterPreview(null);
        setLetterEmpty(result.message || "Nothing to put in this week's letter yet.");
      } else {
        setLetterPreview(result);
      }
    } catch (error: unknown) {
      setLetterStatus({
        type: "error",
        message: errorMessage(error, "Could not build the weekly letter preview."),
      });
    } finally {
      setLetterLoading(false);
    }
  }

  async function handleSendLetterTest() {
    setLetterSending(true);
    setLetterStatus(null);
    try {
      const result = await sendMyLetterTest();
      setLetterStatus({ type: "success", message: `Sent to ${result.to_email}.` });
      toast({
        id: "letter-test",
        text: `Test letter sent to ${result.to_email}.`,
        tone: "success",
        testId: "notifications-letter-toast",
      });
    } catch (error: unknown) {
      setLetterStatus({
        type: "error",
        message: errorMessage(error, "Could not send the test letter."),
      });
    } finally {
      setLetterSending(false);
    }
  }

  async function handleTestPush() {
    setTestingPush(true);
    try {
      const result = await sendTestPush();
      const summary = describeTestPushResult(result);
      toast({
        id: "test-push",
        text: summary.text,
        tone: summary.tone,
        testId: "notifications-test-push-toast",
      });
    } catch (error: unknown) {
      toast({
        id: "test-push",
        text: errorMessage(error, "Could not send a test push."),
        tone: "error",
        testId: "notifications-test-push-toast",
      });
    } finally {
      setTestingPush(false);
    }
  }

  async function handleSaveEmail() {
    const trimmed = notificationEmail.trim();
    if (trimmed === savedEmailRef.current) return;
    try {
      const result = await patchAuthMe({ notification_email: trimmed || null });
      const user = result?.user || {};
      const nextEmail = String(user.notification_email || user.email || "");
      setNotificationEmail(nextEmail);
      savedEmailRef.current = nextEmail;
      toast({
        id: "settings-saved",
        text: "Saved",
        tone: "success",
        testId: "settings-saved-toast",
      });
    } catch (error: unknown) {
      setNotificationEmail(savedEmailRef.current);
      toast({
        id: "settings-saved",
        text: errorMessage(error, "Could not save notification email."),
        tone: "error",
        testId: "settings-error-toast",
      });
    }
  }

  async function handleToggleYir(next: boolean) {
    setYirOn(next);
    try {
      const result = await patchAuthMe({ year_in_review_opt_in: next });
      setYirOn(Boolean(result?.user?.year_in_review_opt_in ?? next));
      toast({
        id: "settings-saved",
        text: "Saved",
        tone: "success",
        testId: "settings-saved-toast",
      });
    } catch (error: unknown) {
      setYirOn(!next);
      toast({
        id: "settings-saved",
        text: errorMessage(error, "Could not save Year in Review preference."),
        tone: "error",
        testId: "settings-error-toast",
      });
    }
  }

  async function handleAppriseRowsChange(nextRows: any[]) {
    setAppriseRows(nextRows);
    try {
      const serialized = serializeAppriseDestinationRows(nextRows) || null;
      const result = await patchAuthMe({ apprise_urls: serialized });
      const user = result?.user || {};
      setAppriseRows(parseAppriseDestinationRows(user.apprise_urls || ""));
      setPushConfigured(Boolean(serialized) || appriseHouseholdOn);
      toast({
        id: "settings-saved",
        text: "Saved",
        tone: "success",
        testId: "settings-saved-toast",
      });
    } catch (error: unknown) {
      toast({
        id: "settings-saved",
        text: errorMessage(error, "Could not save push destinations."),
        tone: "error",
        testId: "settings-error-toast",
      });
    }
  }

  async function handleSendSelf() {
    if (!prefs.weekly_letter.email) {
      setSelfStatus({
        type: "error",
        message: "Turn on Email for Weekly letter before sending yourself a copy.",
      });
      return;
    }
    if (!(await confirm(newsletterConfirmOptions("self")))) return;
    setSendingSelf(true);
    setSelfStatus(null);
    try {
      const snap = await generateWeeklyNewsletter({ scope: "self" });
      setNewsletterJob(snap);
    } catch (error: unknown) {
      setSelfStatus({
        type: "error",
        message: errorMessage(error, "Could not send the newsletter."),
      });
      setSendingSelf(false);
    }
  }

  async function handleGenerateYir() {
    if (!(await confirm(YIR_SELF_GENERATE_CONFIRM))) return;
    setSendingYir(true);
    setYirStatus(null);
    try {
      const snap = await runConfirmedYirGenerate({
        confirmed: true,
        generate: generateYearInReview,
      });
      setYirJob(snap);
    } catch (error: unknown) {
      setYirStatus({
        type: "error",
        message: errorMessage(error, "Could not generate Year in Review."),
      });
      setSendingYir(false);
    }
  }

  if (!ready) {
    return (
      <div className="notif-page" data-testid="settings-notifications">
        <SettingsPageHeader title="Notifications" testId="settings-notifications-header">
          Notifications
        </SettingsPageHeader>
        <Skeleton kind="row" count={4} testId="notifications-loading" label="Loading notifications" />
        {modal}
      </div>
    );
  }

  return (
    <div className="notif-page" data-testid="settings-notifications">
      <SettingsPageHeader title="Notifications" testId="settings-notifications-header">
        Where each kind of update reaches you. The bell always keeps a copy.
      </SettingsPageHeader>

      <section
        className="kit-card notif-matrix-card"
        aria-label="Notification preferences"
        data-testid="notifications-matrix-card"
      >
        <table className="notif-mx" data-testid="notifications-matrix">
          <thead>
            <tr>
              <th scope="col">What</th>
              {NOTIFICATION_CHANNELS.map((ch) => (
                <th key={ch.id} scope="col">
                  <span className="notif-mx-col-full">{ch.label}</span>
                  <span className="notif-mx-col-short" aria-hidden="true">
                    {ch.shortLabel}
                  </span>
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {NOTIFICATION_MATRIX_ROWS.map((row) => (
              <tr key={row.kind} data-testid={`notifications-row-${row.kind}`}>
                <td>
                  <span className="notif-mx-title">{row.title}</span>
                  <span className="notif-mx-desc">{row.description}</span>
                </td>
                {NOTIFICATION_CHANNELS.map((ch) => {
                  const lockedCell = isLockedNotificationPref(row.kind, ch.id, locked);
                  const checked = lockedCell ? true : Boolean(prefs[row.kind]?.[ch.id]);
                  return (
                    <td key={ch.id}>
                      <button
                        type="button"
                        role="checkbox"
                        className="notif-ck-btn"
                        aria-checked={checked}
                        aria-label={
                          lockedCell
                            ? `${row.title} — ${ch.label} (always on)`
                            : `${row.title} — ${ch.label}`
                        }
                        disabled={lockedCell}
                        data-testid={`notifications-cell-${row.kind}-${ch.id}`}
                        onClick={() => void handleToggle(row.kind, ch.id)}
                      >
                        <span
                          className={`notif-ck${checked ? " is-on" : ""}${lockedCell ? " is-locked" : ""}`}
                          aria-hidden="true"
                        >
                          {lockedCell ? (
                            <span className="material-symbols-outlined">lock</span>
                          ) : checked ? (
                            <span className="material-symbols-outlined">check</span>
                          ) : null}
                        </span>
                      </button>
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </section>

      <section
        className="kit-card web-push-where"
        aria-label="This device"
        data-testid="notifications-push-where"
      >
        <h2>Where</h2>
        <p>
          {pushSubscribed
            ? "This browser can get a short notice. The notice never names a title."
            : "Get these on this device? The notice never names a title."}
        </p>
        <div className="web-push-prompt-actions">
          {pushSubscribed ? null : (
            <button
              type="button"
              data-testid="notifications-push-turn-on"
              disabled={pushBusy || !pushKey}
              onClick={() => {
                setPushBusy(true);
                void subscribeThisBrowser(pushKey)
                  .then((ok) => {
                    if (ok) setPushSubscribed(true);
                  })
                  .finally(() => setPushBusy(false));
              }}
            >
              Turn on
            </button>
          )}
          {pushSubscribed || pushDismissed() ? null : (
            <button
              type="button"
              data-testid="notifications-push-not-now"
              onClick={() => dismissPushPrompt()}
            >
              Not now
            </button>
          )}
        </div>
      </section>

      <div className="notif-actions" data-testid="notifications-actions">
        <button
          type="button"
          className="ghost"
          onClick={() => void handlePreviewLetter()}
          disabled={letterLoading}
          data-testid="notifications-letter-preview"
        >
          <span className="material-symbols-outlined" aria-hidden="true">
            visibility
          </span>
          {letterLoading ? "Building…" : "Preview my weekly letter"}
        </button>
        <button
          type="button"
          className="ghost"
          onClick={() => void handleTestPush()}
          disabled={testingPush}
          data-testid="notifications-test-push"
        >
          {testingPush ? "Sending…" : "Send a test push"}
        </button>
      </div>

      {letterOpen ? (
        <section
          className="kit-card notif-letter-panel"
          aria-label="Weekly letter preview"
          data-testid="notifications-letter-preview-panel"
        >
          <div className="notif-letter-head">
            <h2>This week’s letter</h2>
            <div className="notif-letter-actions">
              <button
                type="button"
                className="ghost"
                onClick={() => void handleSendLetterTest()}
                disabled={letterSending || letterLoading}
                data-testid="notifications-letter-test"
              >
                {letterSending ? "Sending…" : "Send me a test"}
              </button>
              <button
                type="button"
                className="ghost"
                onClick={() => setLetterOpen(false)}
                data-testid="notifications-letter-close"
              >
                Close
              </button>
            </div>
          </div>
          <InlineAlert
            type={letterStatus?.type}
            message={letterStatus?.message}
            testId="notifications-letter-status"
            onDismiss={() => setLetterStatus(null)}
          />
          {letterLoading ? (
            <p className="kit-row-desc" data-testid="notifications-letter-loading">
              Building this week’s letter…
            </p>
          ) : null}
          {letterEmpty ? (
            <p className="kit-row-desc" data-testid="notifications-letter-empty">
              {letterEmpty}
            </p>
          ) : null}
          {letterPreview && letterPreview.subject && letterPreview.html !== undefined ? (
            <EmailFrame
              preview={{
                layout: letterPreview.layout,
                label: letterPreview.label,
                subject: letterPreview.subject,
                preheader: letterPreview.preheader,
                html: letterPreview.html,
                text: letterPreview.text || "",
              }}
              testId="notifications-letter-email"
            />
          ) : null}
        </section>
      ) : null}

      <section
        className="kit-card kit-card--rows notif-details-card"
        aria-label="Delivery details"
        data-testid="notifications-delivery-details"
      >
        <KitRow
          title="Notification email"
          description="Where email updates go. Leave blank to use your account email."
          testId="notifications-email-row"
        >
          <div className="notif-email-control">
            <StatusPill tone={emailConfigured ? "ok" : "mut"} testId="notifications-email-status">
              {emailConfigured ? "Email ready" : "Needs owner setup"}
            </StatusPill>
            <input
              type="email"
              className="kit-input notif-email-input"
              aria-label="Notification email"
              value={notificationEmail}
              onChange={(event) => setNotificationEmail(event.target.value)}
              onBlur={() => void handleSaveEmail()}
              onKeyDown={(event) => {
                if (event.key === "Enter") {
                  event.currentTarget.blur();
                }
              }}
              placeholder="you@example.com"
              autoComplete="email"
              data-testid="notifications-email-input"
            />
          </div>
        </KitRow>

        <KitRow
          title="Push delivery"
          description={
            pushConfigured
              ? "Ready to send push alerts through the configured destinations."
              : "Push alerts need an Apprise destination configured by the owner."
          }
          testId="notifications-push-row"
        >
          <StatusPill tone={pushConfigured ? "ok" : "mut"} testId="notifications-push-status">
            {pushConfigured ? "Push ready" : "Not configured"}
          </StatusPill>
        </KitRow>

        <KitRow
          title="Year in Review"
          description={
            isYouth
              ? "Your private year-end reel, from your own Plex plays. Turn this on to get it in your Inbox and by email."
              : "Your private year-end reel, from your own Plex plays, is in your Inbox each January. Turn this on to get it by email too."
          }
          testId="notifications-yir-row"
        >
          <label className="kit-switch">
            <input
              type="checkbox"
              role="switch"
              aria-label="Year in Review"
              checked={yirOn}
              data-testid="notifications-yir-toggle"
              onChange={(event) => void handleToggleYir(event.target.checked)}
            />
            <span className="kit-switch-track" aria-hidden="true" />
          </label>
        </KitRow>
      </section>

      {isOwner ? (
        <details
          className="settings-advanced notif-owner-more"
          data-testid="notifications-owner-tools"
        >
          <summary>Owner push destinations & manual sends</summary>
          <div className="notif-owner-stack">
            <SettingsPanel title="Push destinations">
              <AppriseDestinationsEditor
                rows={appriseRows}
                onChange={(nextRows: any[]) => void handleAppriseRowsChange(nextRows)}
                ownerConfigured={appriseHouseholdOn}
              />
            </SettingsPanel>

            <SettingsPanel title="Send me this week’s newsletter">
              <p className="settings-field-hint">
                Owners can also push to selected members or everyone under Admin → Newsletters. This
                only sends to you, and only if Email is on for Weekly letter.
              </p>
              <button
                type="button"
                className="primary"
                onClick={handleSendSelf}
                disabled={sendingSelf || Boolean(newsletterJob?.busy)}
                data-testid="notifications-newsletter-self-send"
              >
                {newsletterJob?.busy ? "Sending…" : "Send to me now"}
              </button>
              <AdminExecutionCard
                job={newsletterJob}
                testId="notifications-newsletter-progress"
                onCancel={async () => setNewsletterJob(await cancelWeeklyNewsletter())}
              />
              {selfStatus ? (
                <p
                  className={`status ${selfStatus.type === "error" ? "status-error" : "status-success"}`}
                  data-testid="notifications-newsletter-self-status"
                >
                  {selfStatus.message}
                </p>
              ) : !newsletterJob?.busy && newsletterJob?.result ? (
                <p
                  className="status status-success"
                  data-testid="notifications-newsletter-self-status"
                >
                  {newsletterResultMessage(newsletterJob.result)}
                </p>
              ) : null}
            </SettingsPanel>

            <SettingsPanel title="Generate my Year in Review">
              <p className="settings-field-hint">
                Your Plex plays this year (this account), not the household and not only titles
                played inside Projectionist. Generate builds the current calendar year (year to
                date) and notifies your inbox with a durable link.
              </p>
              <button
                type="button"
                className="primary"
                onClick={handleGenerateYir}
                disabled={sendingYir || Boolean(yirJob?.busy)}
                data-testid="notifications-yir-self-generate"
              >
                {yirJob?.busy ? "Generating…" : "Generate & send to me"}
              </button>
              <AdminExecutionCard
                job={yirJob}
                testId="notifications-yir-progress"
                onCancel={async () => setYirJob(await cancelYearInReview())}
              />
              {yirStatus ? (
                <p
                  className={`status ${yirStatus.type === "error" ? "status-error" : "status-success"}`}
                  data-testid="notifications-yir-self-status"
                >
                  {yirStatus.message}
                </p>
              ) : null}
            </SettingsPanel>
          </div>
        </details>
      ) : null}

      {modal}
    </div>
  );
}
