import { useState } from "react";
import {
  getMailPreviews,
  getMyLetterPreview,
  sendMailPreviewTest,
  sendMyLetterTest,
} from "../../api/client";
import InlineAlert from "../InlineAlert";
import SettingsPanel from "./SettingsPanel";

type Preview = {
  layout?: string;
  label?: string;
  subject: string;
  preheader?: string;
  html: string;
  text: string;
};

type Status = { type: "success" | "error"; message: string } | null;

function errorMessage(error: unknown, fallback: string) {
  return (error as { message?: string }).message || fallback;
}

/**
 * One email, shown the way a mail client would: the subject and preheader line,
 * then the HTML in a sandboxed frame (no scripts, no network). The text part sits
 * underneath for anyone whose client shows plain text.
 */
export function EmailFrame({ preview, testId }: { preview: Preview; testId: string }) {
  const [width, setWidth] = useState<"desktop" | "phone">("desktop");
  return (
    <div className="email-preview" data-testid={testId}>
      <div className="email-preview-head">
        <p className="email-preview-subject" data-testid={`${testId}-subject`}>
          {preview.subject}
        </p>
        {preview.preheader ? <p className="email-preview-preheader">{preview.preheader}</p> : null}
        <div className="email-preview-widths" role="group" aria-label="Preview width">
          <button
            type="button"
            className={width === "desktop" ? "ghost is-active" : "ghost"}
            aria-pressed={width === "desktop"}
            onClick={() => setWidth("desktop")}
          >
            Desktop
          </button>
          <button
            type="button"
            className={width === "phone" ? "ghost is-active" : "ghost"}
            aria-pressed={width === "phone"}
            onClick={() => setWidth("phone")}
          >
            Phone
          </button>
        </div>
      </div>
      <iframe
        title={`Preview: ${preview.subject}`}
        sandbox=""
        srcDoc={preview.html}
        className={`email-preview-frame is-${width}`}
        data-testid={`${testId}-frame`}
      />
      <details className="settings-advanced">
        <summary>Plain-text version</summary>
        <pre className="email-preview-text" data-testid={`${testId}-text`}>
          {preview.text}
        </pre>
      </details>
    </div>
  );
}

/** Settings → Notifications: this week's letter for the signed-in member. */
export function MyLetterPreviewPanel() {
  const [preview, setPreview] = useState<Preview | null>(null);
  const [empty, setEmpty] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [sending, setSending] = useState(false);
  const [status, setStatus] = useState<Status>(null);

  async function handlePreview() {
    setLoading(true);
    setStatus(null);
    setEmpty(null);
    try {
      const result = await getMyLetterPreview();
      if (result.empty) {
        setPreview(null);
        setEmpty(result.message || "Nothing to put in this week's letter yet.");
      } else {
        setPreview(result as Preview);
      }
    } catch (error: unknown) {
      setStatus({ type: "error", message: errorMessage(error, "Could not build the preview.") });
    } finally {
      setLoading(false);
    }
  }

  async function handleSend() {
    setSending(true);
    setStatus(null);
    try {
      const result = await sendMyLetterTest();
      setStatus({ type: "success", message: `Sent to ${result.to_email}.` });
    } catch (error: unknown) {
      setStatus({ type: "error", message: errorMessage(error, "Could not send the test.") });
    } finally {
      setSending(false);
    }
  }

  return (
    <SettingsPanel
      title="Preview this week's letter"
      lead="See the letter as it would arrive, with your curator's name and voice. Nothing is sent until you ask."
      testId="notifications-letter-preview-panel"
    >
      <div className="settings-actions">
        <button
          type="button"
          className="primary"
          onClick={handlePreview}
          disabled={loading}
          data-testid="notifications-letter-preview"
        >
          {loading ? "Building…" : "Preview this week's letter"}
        </button>
        <button
          type="button"
          className="ghost"
          onClick={handleSend}
          disabled={sending}
          data-testid="notifications-letter-test"
        >
          {sending ? "Sending…" : "Send me a test"}
        </button>
      </div>
      <InlineAlert
        type={status?.type}
        message={status?.message}
        testId="notifications-letter-status"
        onDismiss={() => setStatus(null)}
      />
      {empty ? (
        <p className="settings-field-hint" data-testid="notifications-letter-empty">
          {empty}
        </p>
      ) : null}
      {preview ? <EmailFrame preview={preview} testId="notifications-letter-email" /> : null}
    </SettingsPanel>
  );
}

/** Admin → Letters: every layout with sample data. */
export function MailPreviewsPanel() {
  const [previews, setPreviews] = useState<Preview[] | null>(null);
  const [loading, setLoading] = useState(false);
  const [sendingLayout, setSendingLayout] = useState<string | null>(null);
  const [status, setStatus] = useState<Status>(null);

  async function handleLoad() {
    setLoading(true);
    setStatus(null);
    try {
      const result = await getMailPreviews();
      setPreviews((result.layouts || []) as Preview[]);
    } catch (error: unknown) {
      setStatus({ type: "error", message: errorMessage(error, "Could not build the previews.") });
    } finally {
      setLoading(false);
    }
  }

  async function handleSend(layout: string) {
    setSendingLayout(layout);
    setStatus(null);
    try {
      const result = await sendMailPreviewTest({ layout });
      setStatus({
        type: "success",
        message: `Sent the ${layout.replace(/_/g, " ")} sample to ${result.to_email}.`,
      });
    } catch (error: unknown) {
      setStatus({ type: "error", message: errorMessage(error, "Could not send the test.") });
    } finally {
      setSendingLayout(null);
    }
  }

  return (
    <SettingsPanel
      title="Preview each email"
      lead="Every kind of email Projectionist sends, drawn with sample data. Send any of them to your own notification email to check it in your mail app."
      testId="mail-previews-panel"
    >
      <div className="settings-actions">
        <button
          type="button"
          className="ghost"
          onClick={handleLoad}
          disabled={loading}
          data-testid="mail-previews-load"
        >
          {loading ? "Building…" : previews ? "Refresh previews" : "Preview each email"}
        </button>
      </div>
      <InlineAlert
        type={status?.type}
        message={status?.message}
        testId="mail-previews-status"
        onDismiss={() => setStatus(null)}
      />
      {previews
        ? previews.map((preview) => (
            <div key={preview.layout} className="email-preview-item">
              <h4 className="settings-subsection-title">{preview.label}</h4>
              <EmailFrame preview={preview} testId={`mail-preview-${preview.layout}`} />
              <div className="settings-actions">
                <button
                  type="button"
                  className="ghost"
                  onClick={() => handleSend(String(preview.layout))}
                  disabled={sendingLayout !== null}
                  data-testid={`mail-preview-send-${preview.layout}`}
                >
                  {sendingLayout === preview.layout ? "Sending…" : "Send me a test"}
                </button>
              </div>
            </div>
          ))
        : null}
    </SettingsPanel>
  );
}
