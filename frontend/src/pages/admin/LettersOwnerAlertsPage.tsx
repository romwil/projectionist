import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { getOwnerAlerts } from "../../api/client";
import AdminStatusStrip from "../../components/admin/AdminStatusStrip";
import SettingsPageHeader from "../../components/settings/SettingsPageHeader";
import OwnerAlertRows from "./OwnerAlertRows";

/** Letters & alerts → Owner alerts: what goes out, and how. */
export default function LettersOwnerAlertsPage() {
  const [line, setLine] = useState("Checking owner alerts.");

  useEffect(() => {
    let live = true;
    getOwnerAlerts()
      .then((alerts) => {
        if (!live) return;
        const email = Boolean(alerts?.email_ready);
        const push = Boolean(alerts?.apprise_ready);
        const onCount = (alerts?.kinds || []).filter((kind) => kind.enabled).length;
        const channel = email && push ? "email and push" : email ? "email" : push ? "push" : "no channel yet";
        setLine(
          `${onCount} of ${(alerts?.kinds || []).length || 4} alert kinds are on. They go out by ${channel}.`,
        );
      })
      .catch(() => {
        if (!live) return;
        setLine("Couldn’t read owner alerts.");
      });
    return () => {
      live = false;
    };
  }, []);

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
        </p>
      </section>
    </div>
  );
}
