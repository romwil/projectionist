import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { getOwnerAlerts, getSettings, saveSettings } from "../../api/client";
import AdminStatusStrip from "../../components/admin/AdminStatusStrip";
import InlineAlert from "../../components/InlineAlert";
import SettingsPageHeader from "../../components/settings/SettingsPageHeader";
import SettingsToggle from "../../components/settings/SettingsToggle";
import OwnerAlertRows from "./OwnerAlertRows";

/** Letters & alerts → Owner alerts: what goes out, and how. */
export default function LettersOwnerAlertsPage() {
  const [line, setLine] = useState("Checking owner alerts.");
  const [securityNotices, setSecurityNotices] = useState(false);
  const [securityReady, setSecurityReady] = useState(false);
  const [securitySaving, setSecuritySaving] = useState(false);
  const [securityStatus, setSecurityStatus] = useState<{ type: string; message: string } | null>(
    null,
  );

  useEffect(() => {
    let live = true;
    Promise.all([getOwnerAlerts(), getSettings()])
      .then(([alerts, settings]) => {
        if (!live) return;
        const email = Boolean(alerts?.email_ready);
        const push = Boolean(alerts?.apprise_ready);
        const onCount = (alerts?.kinds || []).filter((kind) => kind.enabled).length;
        const channel = email && push ? "email and push" : email ? "email" : push ? "push" : "no channel yet";
        setLine(
          `${onCount} of ${(alerts?.kinds || []).length || 4} alert kinds are on. They go out by ${channel}.`,
        );
        setSecurityNotices(Boolean(settings?.apprise?.security_notices));
        setSecurityReady(true);
      })
      .catch(() => {
        if (!live) return;
        setLine("Couldn’t read owner alerts.");
        setSecurityReady(true);
      });
    return () => {
      live = false;
    };
  }, []);

  async function saveSecurityNotices(next: boolean) {
    const previous = securityNotices;
    setSecurityNotices(next);
    setSecuritySaving(true);
    setSecurityStatus(null);
    try {
      const current = await getSettings();
      const saved = await saveSettings({
        ...current,
        apprise: {
          ...(current.apprise || {}),
          urls: "",
          config: "",
          security_notices: next,
        },
      });
      setSecurityNotices(Boolean(saved?.apprise?.security_notices ?? next));
      setSecurityStatus({ type: "success", message: "Saved security notices." });
    } catch (error: unknown) {
      setSecurityNotices(previous);
      setSecurityStatus({
        type: "error",
        message: (error as { message?: string }).message || "Could not save.",
      });
    } finally {
      setSecuritySaving(false);
    }
  }

  return (
    <div className="settings-stack" data-testid="admin-owner-alerts">
      <SettingsPageHeader title="Owner alerts" testId="letters-owner-alerts-header">
        What goes out when something needs you. Transport is on{" "}
        <Link to="/admin/letters/email">Email &amp; push</Link>.
      </SettingsPageHeader>
      <AdminStatusStrip testId="letters-owner-alerts-status">{line}</AdminStatusStrip>

      <section className="mna-card" data-testid="mail-owner-alerts-card">
        <h2 className="mna-ch">Alerts to the owner</h2>
        <OwnerAlertRows />
      </section>

      <section className="mna-card" data-testid="owner-security-notices">
        <h2 className="mna-ch">Security notices</h2>
        <div className="mna-row">
          <div className="mna-row-copy">
            <p className="mna-row-title">Also send security notices by push</p>
            <p className="mna-row-desc">
              Today the owner gets a note in the inbox, and the person who signed in gets email when
              mail is on. Turn this on to send those notices to household push as well.
            </p>
          </div>
          <div className="mna-row-actions">
            <SettingsToggle
              id="apprise-security-notices"
              checked={securityNotices}
              disabled={!securityReady || securitySaving}
              onChange={(value) => void saveSecurityNotices(value)}
              label="Also send security notices by push"
              hideLabel
              testId="apprise-security-notices-toggle"
            />
          </div>
        </div>
        {securityStatus ? (
          <div className="mna-pad">
            <InlineAlert
              type={securityStatus.type}
              message={securityStatus.message}
              testId="apprise-security-notices-status"
              onDismiss={() => setSecurityStatus(null)}
            />
          </div>
        ) : null}
      </section>
    </div>
  );
}
