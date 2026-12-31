import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { getOwnerAlerts, getSettings, saveSettings } from "../../api/client";
import AdminStatusStrip from "../../components/admin/AdminStatusStrip";
import SettingsPageHeader from "../../components/settings/SettingsPageHeader";
import OwnerAlertRows from "./OwnerAlertRows";

type SecurityChannel = "email" | "push" | "both";

const CHANNELS: { id: SecurityChannel; label: string }[] = [
  { id: "email", label: "Email" },
  { id: "push", label: "Push" },
  { id: "both", label: "Both" },
];

function channelFromSettings(apprise: { security_notices_channel?: string; security_notices?: boolean }): SecurityChannel {
  const raw = String(apprise?.security_notices_channel || "").toLowerCase();
  if (raw === "email" || raw === "push" || raw === "both") return raw;
  return apprise?.security_notices ? "both" : "email";
}

/** Letters & alerts → Owner alerts: what goes out, and how. */
export default function LettersOwnerAlertsPage() {
  const [line, setLine] = useState("Checking owner alerts.");
  const [channel, setChannel] = useState<SecurityChannel>("email");
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    let live = true;
    Promise.all([getOwnerAlerts(), getSettings().catch(() => null)])
      .then(([alerts, settings]) => {
        if (!live) return;
        const email = Boolean(alerts?.email_ready);
        const push = Boolean(alerts?.apprise_ready);
        const onCount = (alerts?.kinds || []).filter((kind) => kind.enabled).length;
        const ready = email && push ? "email and push" : email ? "email" : push ? "push" : "no channel yet";
        setLine(
          `${onCount} of ${(alerts?.kinds || []).length || 4} alert kinds are on. They go out by ${ready}.`,
        );
        if (settings?.apprise) setChannel(channelFromSettings(settings.apprise));
      })
      .catch(() => {
        if (!live) return;
        setLine("Couldn’t read owner alerts.");
      });
    return () => {
      live = false;
    };
  }, []);

  async function saveChannel(next: SecurityChannel) {
    setSaving(true);
    try {
      const current = await getSettings();
      await saveSettings({
        ...current,
        apprise: {
          enabled: Boolean(current.apprise?.enabled),
          tag: current.apprise?.tag || "",
          security_notices: next !== "email",
          security_notices_channel: next,
        },
      });
      setChannel(next);
    } finally {
      setSaving(false);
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
        <p className="mna-row-desc" data-testid="owner-security-notices-today">
          A new sign-in goes to the owner’s inbox, and to that person by email when an address is set.
          Choose how the owner also hears about it.
        </p>
        <div className="owner-security-channel" role="radiogroup" aria-label="Security notice channel">
          {CHANNELS.map((entry) => (
            <button
              key={entry.id}
              type="button"
              role="radio"
              aria-checked={channel === entry.id}
              data-testid={`owner-security-channel-${entry.id}`}
              disabled={saving}
              onClick={() => void saveChannel(entry.id)}
            >
              {entry.label}
            </button>
          ))}
        </div>
      </section>
    </div>
  );
}
