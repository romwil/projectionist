import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import {
  generateWeeklyNewsletter,
  generateYearInReview,
  getAuthMe,
  getFeatures,
  getNotificationPrefs,
  getWeeklyLetterPreview,
  patchAuthMe,
  putNotificationPrefs,
  sendMyLetterTest,
  sendTestPush,
  type NotificationPrefChannel,
  type NotificationPrefKind,
  type NotificationPrefsMatrix,
  type WeeklyLetterPreviewResponse,
} from "../../api/client";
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
import { newsletterConfirmOptions } from "../../lib/weeklyNewsletter.js";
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
  const [newsletterOn, setNewsletterOn] = useState(false);
  const [nudgeOn, setNudgeOn] = useState(false);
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
      setNewsletterOn(Boolean(user.newsletter_opt_in));
      setNudgeOn(Boolean(user.nudge_opt_in));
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

  async function handleGenerateYir() {
    if (!(await confirm(YIR_SELF_GENERATE_CONFIRM))) return;
    try {
      await runConfirmedYirGenerate({
        confirmed: true,
        generate: generateYearInReview,
      });
      toast({
        id: "yir-self",
        text: "Year in review is generating.",
        tone: "success",
        testId: "notifications-yir-self-status",
      });
    } catch (error: unknown) {
      toast({
        id: "yir-self",
        text: errorMessage(error, "Could not generate Year in Review."),
        tone: "error",
        testId: "notifications-yir-self-status",
      });
    }
  }

  async function handleSendSelf() {
    if (!prefs.weekly_letter.email) {
      toast({
        id: "letter-self",
        text: "Turn on Email for Weekly letter before sending yourself a copy.",
        tone: "error",
        testId: "notifications-newsletter-self-status",
      });
      return;
    }
    if (!(await confirm(newsletterConfirmOptions("self")))) return;
    try {
      await generateWeeklyNewsletter({ scope: "self" });
      toast({
        id: "letter-self",
        text: "Sent to you.",
        tone: "success",
        testId: "notifications-newsletter-self-status",
      });
    } catch (error: unknown) {
      toast({
        id: "letter-self",
        text: errorMessage(error, "Could not send the newsletter."),
        tone: "error",
        testId: "notifications-newsletter-self-status",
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

  if (!ready) {
    return (
      <div className="notif-page" data-testid="settings-notifications">
        <SettingsPageHeader title="Letters & alerts" testId="settings-notifications-header">
          Letters & alerts
        </SettingsPageHeader>
        <Skeleton kind="row" count={4} testId="notifications-loading" label="Loading notifications" />
        {modal}
      </div>
    );
  }

  return (
    <div className="notif-page" data-testid="settings-notifications">
      <SettingsPageHeader title="Letters & alerts" testId="settings-notifications-header">
        Where each kind of update reaches you. The bell always keeps a copy. Locked rows stay on
        because those notices keep the household safe.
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
          className="primary"
          onClick={() => void handleSendSelf()}
          data-testid="notifications-newsletter-self-send"
        >
          Send me a copy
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
          title="This week's letter"
          description="Get the Sunday letter in your inbox. Email needs a ready address."
          testId="notifications-newsletter-row"
        >
          <label className="kit-switch">
            <input
              type="checkbox"
              role="switch"
              aria-label="This week's letter"
              checked={newsletterOn}
              data-testid="notifications-newsletter-toggle"
              onChange={(event) => {
                const next = event.target.checked;
                setNewsletterOn(next);
                void patchAuthMe({ newsletter_opt_in: next })
                  .then((result) => {
                    setNewsletterOn(Boolean(result?.user?.newsletter_opt_in ?? next));
                    toast({
                      id: "settings-saved",
                      text: "Saved",
                      tone: "success",
                      testId: "settings-saved-toast",
                    });
                  })
                  .catch((error: unknown) => {
                    setNewsletterOn(!next);
                    toast({
                      id: "settings-saved",
                      text: errorMessage(error, "Could not save the weekly letter choice."),
                      tone: "error",
                      testId: "settings-error-toast",
                    });
                  });
              }}
            />
            <span className="kit-switch-track" aria-hidden="true" />
          </label>
        </KitRow>

        <KitRow
          title="Gentle nudges"
          description="A quiet reminder when something you started is waiting."
          testId="notifications-nudge-row"
        >
          <label className="kit-switch">
            <input
              type="checkbox"
              role="switch"
              aria-label="Gentle nudges"
              checked={nudgeOn}
              data-testid="notifications-nudge-toggle"
              onChange={(event) => {
                const next = event.target.checked;
                setNudgeOn(next);
                void patchAuthMe({ nudge_opt_in: next })
                  .then((result) => {
                    setNudgeOn(Boolean(result?.user?.nudge_opt_in ?? next));
                    toast({
                      id: "settings-saved",
                      text: "Saved",
                      tone: "success",
                      testId: "settings-saved-toast",
                    });
                  })
                  .catch((error: unknown) => {
                    setNudgeOn(!next);
                    toast({
                      id: "settings-saved",
                      text: errorMessage(error, "Could not save the nudge choice."),
                      tone: "error",
                      testId: "settings-error-toast",
                    });
                  });
              }}
            />
            <span className="kit-switch-track" aria-hidden="true" />
          </label>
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
        <KitRow
          title="Generate my Year in Review"
          description="Builds this year's reel from your own plays and puts it in your inbox."
          testId="notifications-yir-generate-row"
        >
          <button
            type="button"
            className="primary"
            onClick={() => void handleGenerateYir()}
            data-testid="notifications-yir-self-generate"
          >
            Generate & send to me
          </button>
        </KitRow>
      </section>

      <SettingsPanel title="Your push destinations" testId="notifications-member-push">
        <AppriseDestinationsEditor
          rows={appriseRows}
          onChange={(nextRows: any[]) => void handleAppriseRowsChange(nextRows)}
          ownerConfigured={appriseHouseholdOn}
        />
      </SettingsPanel>

      {isOwner ? (
        <p className="field-help" data-testid="notifications-owner-tools">
          Household push destinations and manual sends live in{" "}
          <Link to="/admin/letters/email">Admin · Letters & alerts</Link>.
        </p>
      ) : null}

      {modal}
    </div>
  );
}
