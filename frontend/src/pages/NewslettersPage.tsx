import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { getFeatures } from "../api/client";
import WeeklyLetterPanel from "../components/admin/WeeklyLetterPanel";
import WeeklyNewsletterPanel from "../components/admin/WeeklyNewsletterPanel";
import YearInReviewAdminPanel from "../components/admin/YearInReviewAdminPanel";

export default function NewslettersPage() {
  const [mailConfigured, setMailConfigured] = useState<boolean | null>(null);

  useEffect(() => {
    getFeatures()
      .then((features: { notifications?: { mail_configured?: boolean } }) => {
        setMailConfigured(Boolean(features?.notifications?.mail_configured));
      })
      .catch(() => setMailConfigured(null));
  }, []);

  return (
    <div className="settings-stack" data-testid="admin-newsletters">
      <header className="mna-head">
        <div>
          <h1>Newsletters</h1>
          <p className="mna-sub">
            Letters the household gets, and Year in review. Transport is configured under{" "}
            <Link to="/admin/mail">Mail</Link>.
          </p>
        </div>
      </header>

      {mailConfigured === false ? (
        <p className="settings-field-hint" data-testid="newsletters-mail-not-configured">
          Outbound email is not configured yet. Newsletter and Year in Review can still deliver to
          the in-app inbox; email will send once you enable SMTP or Resend under{" "}
          <Link to="/admin/mail">Mail</Link>.
        </p>
      ) : null}

      <div className="mna-g2">
        <div className="mna-stack">
          <section className="mna-card" data-testid="newsletters-weekly-card">
            <h2 className="mna-ch">Weekly letter (members)</h2>
            <div className="mna-panel-embed">
              <WeeklyLetterPanel />
              <WeeklyNewsletterPanel mailConfigured={mailConfigured} />
            </div>
          </section>

          <section className="mna-card" data-testid="newsletters-house-card">
            <h2 className="mna-ch">House letter (owner)</h2>
            <div className="mna-row">
              <div className="mna-row-copy">
                <p className="mna-row-title">House letter</p>
                <p className="mna-row-desc">
                  Your weekly summary: arrivals, health, what got watched.
                </p>
              </div>
              <div className="mna-row-actions">
                <span className="mna-coming-soon">Coming soon</span>
              </div>
            </div>
          </section>
        </div>

        <div className="mna-stack">
          <section className="mna-card" data-testid="newsletters-yir-card">
            <h2 className="mna-ch">Year in review</h2>
            <div className="mna-panel-embed">
              <YearInReviewAdminPanel testIdPrefix="newsletters" mailConfigured={mailConfigured} />
            </div>
            <div className="mna-row">
              <div className="mna-row-copy">
                <p className="mna-row-title">Preview member cards</p>
                <p className="mna-row-desc">Open your Year in review reel in a browser view.</p>
              </div>
              <div className="mna-row-actions">
                <Link to="/year-in-review" className="btn-link ghost" data-testid="newsletters-open-yir">
                  Open Year in review
                </Link>
              </div>
            </div>
          </section>

          <section className="mna-card" data-testid="newsletters-sent-card">
            <h2 className="mna-ch">Sent</h2>
            <div className="mna-row">
              <div className="mna-row-copy">
                <p className="mna-row-title">Delivery log</p>
                <p className="mna-row-desc">Recent member and owner sends.</p>
              </div>
              <div className="mna-row-actions">
                <span className="mna-coming-soon">Coming soon</span>
              </div>
            </div>
          </section>
        </div>
      </div>
    </div>
  );
}
