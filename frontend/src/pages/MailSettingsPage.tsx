import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import {
  getSettings,
  saveSettings,
  testAppriseSend,
  testMailSend,
} from "../api/client";
import InlineAlert from "../components/InlineAlert";
import { MailPreviewsPanel } from "../components/settings/EmailPreview";
import SettingsToggle from "../components/settings/SettingsToggle";
import {
  appriseTestResultMessage,
  appriseUrlsLabel,
  mailTestResultMessage,
  savedSecretLabel,
} from "../lib/mailSettingsUi.js";

const PROVIDERS = [
  { value: "off", label: "Off" },
  { value: "smtp", label: "SMTP" },
  { value: "resend", label: "Resend" },
];

const EMPTY_APPRISE = {
  enabled: false,
  urls: "",
  config: "",
  tag: "",
  urls_set: false,
  url_count: 0,
  config_set: false,
  configured: false,
  package_available: true,
};

export default function MailSettingsPage() {
  const [mail, setMail] = useState<any>({
    enabled: false,
    provider: "off",
    from_email: "",
    from_name: "Projectionist",
    smtp_host: "",
    smtp_port: 587,
    smtp_username: "",
    smtp_password: "",
    smtp_use_tls: true,
    resend_api_key: "",
    subject_prefix: "[Projectionist]",
    footer_text: "",
    logo_url: "",
    smtp_password_set: false,
    resend_api_key_set: false,
  });
  const [apprise, setApprise] = useState(EMPTY_APPRISE);
  const [testTo, setTestTo] = useState("");
  const [appriseTestUrls, setAppriseTestUrls] = useState("");
  const [saveStatus, setSaveStatus] = useState<any | null>(null);
  const [mailTestStatus, setMailTestStatus] = useState<any | null>(null);
  const [appriseTestStatus, setAppriseTestStatus] = useState<any | null>(null);
  const [saving, setSaving] = useState(false);
  const [testing, setTesting] = useState(false);
  const [testingApprise, setTestingApprise] = useState(false);
  const [ready, setReady] = useState(false);

  useEffect(() => {
    getSettings()
      .then((data) => {
        setMail((prev: any) => ({ ...prev, ...(data.mail || {}) }));
        setApprise((prev) => ({ ...prev, ...(data.apprise || {}) }));
        setReady(true);
      })
      .catch((error) => {
        setSaveStatus({
          type: "error",
          message: (error as { message?: string }).message || "Could not load settings.",
        });
        setReady(true);
      });
  }, []);

  function patchMail(patch: any) {
    setMail((prev: any) => ({ ...prev, ...patch }));
  }

  function patchApprise(patch: any) {
    setApprise((prev) => ({ ...prev, ...patch }));
  }

  async function handleSave(event: React.FormEvent) {
    event.preventDefault();
    setSaving(true);
    setSaveStatus(null);
    try {
      const current = await getSettings();
      const result = await saveSettings({
        ...current,
        mail: {
          enabled: Boolean(mail.enabled),
          provider: mail.provider || "off",
          from_email: mail.from_email || "",
          from_name: mail.from_name || "Projectionist",
          smtp_host: mail.smtp_host || "",
          smtp_port: Number(mail.smtp_port) || 587,
          smtp_username: mail.smtp_username || "",
          smtp_password: mail.smtp_password || "",
          smtp_use_tls: mail.smtp_use_tls !== false,
          resend_api_key: mail.resend_api_key || "",
          subject_prefix: mail.subject_prefix || "",
          footer_text: mail.footer_text || "",
          logo_url: mail.logo_url || "",
        },
        apprise: {
          enabled: Boolean(apprise.enabled),
          urls: apprise.urls || "",
          config: apprise.config || "",
          tag: apprise.tag || "",
        },
      });
      setMail((prev: any) => ({
        ...prev,
        ...(result.mail || {}),
        smtp_password: "",
        resend_api_key: "",
      }));
      setApprise((prev) => ({ ...prev, ...(result.apprise || {}), urls: "", config: "" }));
      setSaveStatus({ type: "success", message: "Mail & Apprise settings saved." });
    } catch (error: unknown) {
      setSaveStatus({
        type: "error",
        message: (error as { message?: string }).message || "Could not save.",
      });
    } finally {
      setSaving(false);
    }
  }

  async function handleTest() {
    setTesting(true);
    setMailTestStatus(null);
    try {
      const result = await testMailSend(testTo.trim() ? { to_email: testTo.trim() } : {});
      setMailTestStatus({ type: "success", message: mailTestResultMessage(result) });
    } catch (error: unknown) {
      setMailTestStatus({
        type: "error",
        message: (error as { message?: string }).message || "Test send failed.",
      });
    } finally {
      setTesting(false);
    }
  }

  async function handleAppriseTest() {
    setTestingApprise(true);
    setAppriseTestStatus(null);
    try {
      const result = await testAppriseSend(
        appriseTestUrls.trim() ? { urls: appriseTestUrls.trim() } : {},
      );
      setAppriseTestStatus({ type: "success", message: appriseTestResultMessage(result) });
    } catch (error: unknown) {
      setAppriseTestStatus({
        type: "error",
        message: (error as { message?: string }).message || "Apprise test failed.",
      });
    } finally {
      setTestingApprise(false);
    }
  }

  if (!ready) {
    return (
      <div className="settings-stack" data-testid="admin-mail">
        <header className="mna-head">
          <div>
            <h1>Mail &amp; alerts</h1>
            <p className="mna-sub">Loading…</p>
          </div>
        </header>
      </div>
    );
  }

  const mailTransportOpen = Boolean(mail.enabled) || (mail.provider && mail.provider !== "off");

  return (
    <div className="settings-stack" data-testid="admin-mail">
      <header className="mna-head">
        <div>
          <h1>Mail &amp; alerts</h1>
          <p className="mna-sub">
            How Projectionist sends email and push. Weekly letters live under{" "}
            <Link to="/admin/newsletters">Newsletters</Link>.
          </p>
        </div>
      </header>

      <form onSubmit={handleSave} className="mail-settings-form">
        <div className="mna-g2">
          <section className="mna-card" data-testid="mail-transport-panel">
            <h2 className="mna-ch">Outbound email</h2>

            <div className="mna-row">
              <div className="mna-row-copy">
                <p className="mna-row-title">Send email</p>
                <p className="mna-row-desc">Letters, invites and security notices.</p>
              </div>
              <div className="mna-row-actions">
                <SettingsToggle
                  id="mail-enabled"
                  checked={Boolean(mail.enabled)}
                  onChange={(v) => patchMail({ enabled: v })}
                  label="Send email"
                  hideLabel
                  testId="mail-enabled-toggle"
                />
              </div>
            </div>

            <div className="mna-row">
              <div className="mna-row-copy">
                <p className="mna-row-title">Provider</p>
                <p className="mna-row-desc">SMTP server or Resend API.</p>
              </div>
              <div className="mna-row-actions">
                <select
                  className="mna-sel"
                  value={mail.provider || "off"}
                  onChange={(e) => patchMail({ provider: e.target.value })}
                  data-testid="mail-provider-select"
                >
                  {PROVIDERS.map((p) => (
                    <option key={p.value} value={p.value}>
                      {p.label}
                    </option>
                  ))}
                </select>
              </div>
            </div>

            {mailTransportOpen ? (
              <>
                <div className="mna-row">
                  <div className="mna-row-copy">
                    <p className="mna-row-title">From</p>
                    <p className="mna-row-desc">Sender email address.</p>
                  </div>
                  <div className="mna-row-actions">
                    <input
                      type="email"
                      className="mna-inp mna-inp-mono"
                      value={mail.from_email || ""}
                      onChange={(e) => patchMail({ from_email: e.target.value })}
                      placeholder="letters@example.com"
                      data-testid="mail-from-email"
                    />
                  </div>
                </div>
                <div className="mna-row">
                  <div className="mna-row-copy">
                    <p className="mna-row-title">From name</p>
                  </div>
                  <div className="mna-row-actions">
                    <input
                      type="text"
                      className="mna-inp"
                      value={mail.from_name || ""}
                      onChange={(e) => patchMail({ from_name: e.target.value })}
                      placeholder="Projectionist"
                      data-testid="mail-from-name"
                    />
                  </div>
                </div>
              </>
            ) : null}

            {mail.provider === "smtp" ? (
              <div data-testid="mail-smtp-section">
                <div className="mna-row">
                  <div className="mna-row-copy">
                    <p className="mna-row-title">Server</p>
                  </div>
                  <div className="mna-row-actions">
                    <input
                      type="text"
                      className="mna-inp mna-inp-mono"
                      value={mail.smtp_host || ""}
                      onChange={(e) => patchMail({ smtp_host: e.target.value })}
                      placeholder="smtp.example.com"
                      data-testid="mail-smtp-host"
                    />
                  </div>
                </div>
                <div className="mna-row">
                  <div className="mna-row-copy">
                    <p className="mna-row-title">Port</p>
                  </div>
                  <div className="mna-row-actions">
                    <input
                      type="number"
                      className="mna-inp mna-inp-mono"
                      style={{ width: 100, minWidth: 100 }}
                      value={mail.smtp_port ?? 587}
                      onChange={(e) => patchMail({ smtp_port: Number(e.target.value) || 587 })}
                      data-testid="mail-smtp-port"
                    />
                  </div>
                </div>
                <div className="mna-row">
                  <div className="mna-row-copy">
                    <p className="mna-row-title">Use STARTTLS</p>
                  </div>
                  <div className="mna-row-actions">
                    <SettingsToggle
                      id="mail-smtp-tls"
                      checked={mail.smtp_use_tls !== false}
                      onChange={(v) => patchMail({ smtp_use_tls: v })}
                      label="Use STARTTLS"
                      hideLabel
                      testId="mail-smtp-tls-toggle"
                    />
                  </div>
                </div>
                <div className="mna-row">
                  <div className="mna-row-copy">
                    <p className="mna-row-title">Username</p>
                  </div>
                  <div className="mna-row-actions">
                    <input
                      type="text"
                      className="mna-inp mna-inp-mono"
                      value={mail.smtp_username || ""}
                      onChange={(e) => patchMail({ smtp_username: e.target.value })}
                      data-testid="mail-smtp-username"
                      autoComplete="off"
                    />
                  </div>
                </div>
                <div className="mna-row">
                  <div className="mna-row-copy">
                    <p className="mna-row-title">
                      {savedSecretLabel("Password", Boolean(mail.smtp_password_set))}
                    </p>
                    <p className="mna-row-desc">Stored encrypted.</p>
                  </div>
                  <div className="mna-row-actions">
                    <input
                      type="password"
                      className="mna-inp mna-inp-mono"
                      value={mail.smtp_password || ""}
                      onChange={(e) => patchMail({ smtp_password: e.target.value })}
                      data-testid="mail-smtp-password"
                      autoComplete="new-password"
                      placeholder={mail.smtp_password_set ? "••••••••" : ""}
                    />
                  </div>
                </div>
              </div>
            ) : null}

            {mail.provider === "resend" ? (
              <div className="mna-row" data-testid="mail-resend-section">
                <div className="mna-row-copy">
                  <p className="mna-row-title">
                    {savedSecretLabel("Resend API key", Boolean(mail.resend_api_key_set))}
                  </p>
                  <p className="mna-row-desc">Stored encrypted.</p>
                </div>
                <div className="mna-row-actions">
                  <input
                    type="password"
                    className="mna-inp mna-inp-mono"
                    value={mail.resend_api_key || ""}
                    onChange={(e) => patchMail({ resend_api_key: e.target.value })}
                    data-testid="mail-resend-api-key"
                    autoComplete="new-password"
                    placeholder={mail.resend_api_key_set ? "••••••••" : "re_…"}
                  />
                </div>
              </div>
            ) : null}

            <div className="mna-pad">
              <details className="settings-advanced">
                <summary>Email template</summary>
                <div className="settings-advanced-body">
                  <label className="settings-field">
                    <span>Subject prefix</span>
                    <input
                      type="text"
                      value={mail.subject_prefix || ""}
                      onChange={(e) => patchMail({ subject_prefix: e.target.value })}
                      placeholder="[Projectionist]"
                      data-testid="mail-subject-prefix"
                    />
                  </label>
                  <label className="settings-field">
                    <span>Footer text</span>
                    <textarea
                      rows={3}
                      value={mail.footer_text || ""}
                      onChange={(e) => patchMail({ footer_text: e.target.value })}
                      placeholder="Optional sign-off shown at the bottom of emails"
                      data-testid="mail-footer-text"
                    />
                  </label>
                  <label className="settings-field">
                    <span>Logo URL</span>
                    <input
                      type="url"
                      value={mail.logo_url || ""}
                      onChange={(e) => patchMail({ logo_url: e.target.value })}
                      data-testid="mail-logo-url"
                      placeholder="https://…"
                    />
                  </label>
                </div>
              </details>
            </div>

            <div className="mna-row" data-testid="mail-test-section">
              <div className="mna-row-copy">
                <p className="mna-row-title">Test</p>
                <p className="mna-row-desc">Send a test email to verify delivery.</p>
              </div>
              <div className="mna-row-actions">
                <input
                  type="email"
                  className="mna-inp"
                  value={testTo}
                  onChange={(e) => setTestTo(e.target.value)}
                  placeholder="Recipient (optional)"
                  data-testid="mail-test-to"
                />
                <button
                  type="button"
                  className="ghost"
                  onClick={handleTest}
                  disabled={testing}
                  data-testid="mail-test-send"
                >
                  {testing ? "Sending…" : "Send a test"}
                </button>
              </div>
            </div>
            {mailTestStatus ? (
              <div className="mna-pad">
                <InlineAlert
                  type={mailTestStatus.type}
                  message={mailTestStatus.message}
                  testId="mail-test-status"
                  onDismiss={() => setMailTestStatus(null)}
                />
              </div>
            ) : null}
          </section>

          <div className="mna-stack">
            <section className="mna-card" data-testid="mail-apprise-panel">
              <h2 className="mna-ch">Push (Apprise)</h2>

              {!apprise.package_available ? (
                <div className="mna-pad">
                  <InlineAlert
                    type="error"
                    message='The Apprise package is not installed on this server. Reinstall with the web extras (pip install ".[web]") and restart.'
                    testId="apprise-package-missing"
                  />
                </div>
              ) : null}

              <div className="mna-row">
                <div className="mna-row-copy">
                  <p className="mna-row-title">Apprise URLs</p>
                  <p className="mna-row-desc">Push to phones, Discord, ntfy…; one per line.</p>
                </div>
                <div className="mna-row-actions">
                  <SettingsToggle
                    id="apprise-enabled"
                    checked={Boolean(apprise.enabled)}
                    onChange={(v) => patchApprise({ enabled: v })}
                    label="Enable Apprise URLs"
                    hideLabel
                    testId="apprise-enabled-toggle"
                  />
                </div>
              </div>

              <div className="mna-pad">
                <label className="settings-field">
                  <span>{appriseUrlsLabel(apprise)}</span>
                  <textarea
                    rows={3}
                    className="mna-ta"
                    value={apprise.urls || ""}
                    onChange={(e) => patchApprise({ urls: e.target.value })}
                    placeholder={"ntfy://<topic>\ndiscord://…"}
                    data-testid="apprise-urls"
                    spellCheck={false}
                  />
                </label>
                <details className="settings-advanced" style={{ marginTop: 10 }}>
                  <summary>Advanced config</summary>
                  <div className="settings-advanced-body">
                    <label className="settings-field">
                      <span>{savedSecretLabel("Apprise config (YAML/JSON)", Boolean(apprise.config_set))}</span>
                      <textarea
                        rows={4}
                        className="mna-ta"
                        value={apprise.config || ""}
                        onChange={(e) => patchApprise({ config: e.target.value })}
                        placeholder={"urls:\n  - json://hostname/path"}
                        data-testid="apprise-config"
                        spellCheck={false}
                      />
                    </label>
                    <label className="settings-field">
                      <span>Tag filter</span>
                      <input
                        type="text"
                        value={apprise.tag || ""}
                        onChange={(e) => patchApprise({ tag: e.target.value })}
                        placeholder="Optional — blank means all tags"
                        data-testid="apprise-tag"
                      />
                    </label>
                  </div>
                </details>
              </div>

              <div className="mna-row" data-testid="apprise-test-section">
                <div className="mna-row-copy">
                  <p className="mna-row-title">Test</p>
                  <details className="settings-advanced settings-advanced-nested">
                    <summary>Override URLs for this test</summary>
                    <textarea
                      rows={2}
                      className="mna-ta"
                      value={appriseTestUrls}
                      onChange={(e) => setAppriseTestUrls(e.target.value)}
                      placeholder="Leave blank to use saved installation URLs"
                      data-testid="apprise-test-urls"
                      spellCheck={false}
                    />
                  </details>
                </div>
                <div className="mna-row-actions">
                  <button
                    type="button"
                    className="ghost"
                    onClick={handleAppriseTest}
                    disabled={testingApprise}
                    data-testid="apprise-test-send"
                  >
                    {testingApprise ? "Sending…" : "Send a test push"}
                  </button>
                </div>
              </div>
              {appriseTestStatus ? (
                <div className="mna-pad">
                  <InlineAlert
                    type={appriseTestStatus.type}
                    message={appriseTestStatus.message}
                    testId="apprise-test-status"
                    onDismiss={() => setAppriseTestStatus(null)}
                  />
                </div>
              ) : null}
            </section>

            <section className="mna-card" data-testid="mail-owner-alerts-card">
              <h2 className="mna-ch">Alerts to the owner</h2>
              <div className="mna-row">
                <div className="mna-row-copy">
                  <p className="mna-row-title">Security notices</p>
                  <p className="mna-row-desc">New sign-in, new passkey, failed sign-ins.</p>
                </div>
                <div className="mna-row-actions">
                  <div className="mna-ptabs" aria-disabled="true">
                    <span className="mna-ptab">Email</span>
                    <span className="mna-ptab">Push</span>
                    <span className="mna-ptab is-on">Both</span>
                  </div>
                  <span className="mna-coming-soon">Coming soon</span>
                </div>
              </div>
              <div className="mna-row">
                <div className="mna-row-copy">
                  <p className="mna-row-title">Server problems</p>
                  <p className="mna-row-desc">A failed backup, Plex unreachable for an hour.</p>
                </div>
                <div className="mna-row-actions">
                  <div className="mna-ptabs" aria-disabled="true">
                    <span className="mna-ptab">Email</span>
                    <span className="mna-ptab is-on">Push</span>
                    <span className="mna-ptab">Both</span>
                  </div>
                  <span className="mna-coming-soon">Coming soon</span>
                </div>
              </div>
            </section>
          </div>
        </div>

        <MailPreviewsPanel />

        <div className="mail-settings-save-bar">
          <InlineAlert
            type={saveStatus?.type}
            message={saveStatus?.message}
            testId="mail-status"
            onDismiss={() => setSaveStatus(null)}
          />
          <div className="settings-actions">
            <button type="submit" className="primary" disabled={saving} data-testid="mail-save">
              {saving ? "Saving…" : "Save"}
            </button>
            <span className="settings-field-hint">
              Saves outbound email and installation Apprise together.
            </span>
          </div>
        </div>
      </form>
    </div>
  );
}
