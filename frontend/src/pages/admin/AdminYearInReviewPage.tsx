import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { getFeatures, getYearInReviewStatus } from "../../api/client";
import AdminStatusStrip from "../../components/admin/AdminStatusStrip";
import YearInReviewAdminPanel from "../../components/admin/YearInReviewAdminPanel";
import SettingsPageHeader from "../../components/settings/SettingsPageHeader";

/** Letters & alerts → Year in review: generate a reel and open it. */
export default function AdminYearInReviewPage() {
  const [mailConfigured, setMailConfigured] = useState<boolean | null>(null);
  const [line, setLine] = useState("Checking Year in review.");

  useEffect(() => {
    let live = true;
    getFeatures()
      .then((features: { notifications?: { mail_configured?: boolean } }) => {
        if (live) setMailConfigured(Boolean(features?.notifications?.mail_configured));
      })
      .catch(() => {
        if (live) setMailConfigured(null);
      });
    getYearInReviewStatus()
      .then((snap) => {
        if (!live) return;
        if (snap?.busy) {
          setLine("A Year in review reel is being built.");
          return;
        }
        const year = snap?.result?.year;
        setLine(
          year
            ? `The last reel built was for ${year}.`
            : "No Year in review reel has been built from this page yet.",
        );
      })
      .catch(() => {
        if (live) setLine("Couldn’t read Year in review.");
      });
    return () => {
      live = false;
    };
  }, []);

  return (
    <div className="admin-year-in-review settings-stack" data-testid="admin-year-in-review-page">
      <SettingsPageHeader title="Year in review" testId="letters-year-in-review-header">
        Build a year-to-date reel for this account. The household reel is on{" "}
        <Link to="/year-in-review">Year in review</Link>.
      </SettingsPageHeader>
      <AdminStatusStrip testId="letters-year-in-review-status">{line}</AdminStatusStrip>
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
    </div>
  );
}
