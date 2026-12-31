import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { getFeatures, getWeeklyLetter } from "../api/client";
import AdminStatusStrip from "../components/admin/AdminStatusStrip";
import WeeklyLetterPanel from "../components/admin/WeeklyLetterPanel";
import WeeklyNewsletterPanel from "../components/admin/WeeklyNewsletterPanel";
import WeeklyRailPanel from "../components/admin/WeeklyRailPanel";
import WeeklyDigestPanel from "../components/WeeklyDigestPanel";
import SettingsPageHeader from "../components/settings/SettingsPageHeader";
import { MailPreviewsPanel } from "../components/settings/EmailPreview";

/** Letters & alerts → Letters: house letter, member newsletter, and previews. */
export default function NewslettersPage() {
  const [mailConfigured, setMailConfigured] = useState<boolean | null>(null);
  const [letterWeekly, setLetterWeekly] = useState<boolean | null>(null);

  useEffect(() => {
    getFeatures()
      .then((features: { notifications?: { mail_configured?: boolean } }) => {
        setMailConfigured(Boolean(features?.notifications?.mail_configured));
      })
      .catch(() => setMailConfigured(null));
    getWeeklyLetter()
      .then((data) => setLetterWeekly(Boolean(data?.weekly)))
      .catch(() => setLetterWeekly(null));
  }, []);

  const mailWords =
    mailConfigured === false
      ? "Email is off, so letters still land in the inbox."
      : mailConfigured
        ? "Email is on for letters."
        : "Checking how letters go out.";
  const letterWords =
    letterWeekly === true
      ? "The house letter is on."
      : letterWeekly === false
        ? "The house letter is off."
        : "";

  return (
    <div className="settings-stack" data-testid="admin-newsletters">
      <SettingsPageHeader title="Letters" testId="letters-letters-header">
        The house letter, the member newsletter, and a preview of every email. Transport is on{" "}
        <Link to="/admin/letters/email">Email &amp; push</Link>. Year in review is on{" "}
        <Link to="/admin/letters/year-in-review">Year in review</Link>.
      </SettingsPageHeader>
      <AdminStatusStrip testId="letters-letters-status">
        {`${mailWords}${letterWords ? ` ${letterWords}` : ""}`}
      </AdminStatusStrip>

      {mailConfigured === false ? (
        <p className="settings-field-hint" data-testid="newsletters-mail-not-configured">
          Outbound email is not configured yet. The newsletter and Year in review can still deliver
          to the in-app inbox; email will send once you enable SMTP or Resend under{" "}
          <Link to="/admin/letters/email">Email &amp; push</Link>.
        </p>
      ) : null}

      <section className="mna-card" data-testid="newsletters-house-card">
        <h2 className="mna-ch">House letter</h2>
        <div className="mna-panel-embed">
          <WeeklyLetterPanel />
        </div>
      </section>

      <section className="mna-card" data-testid="newsletters-weekly-card">
        <h2 className="mna-ch">Weekly newsletter</h2>
        <div className="mna-panel-embed">
          <WeeklyNewsletterPanel mailConfigured={mailConfigured} />
        </div>
      </section>

      <MailPreviewsPanel />

      <details className="settings-advanced" data-testid="letters-more">
        <summary>More weekly work</summary>
        <div className="settings-advanced-body">
          <WeeklyDigestPanel />
          <WeeklyRailPanel />
        </div>
      </details>
    </div>
  );
}
