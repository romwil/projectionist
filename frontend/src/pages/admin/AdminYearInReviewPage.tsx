import { Link } from "react-router-dom";
import SettingsPageHeader from "../../components/settings/SettingsPageHeader";

/** Temporary home until Letters & alerts moves the Year in review controls. */
export default function AdminYearInReviewPage() {
  return (
    <div className="admin-year-in-review" data-testid="admin-year-in-review-page">
      <SettingsPageHeader
        title="Year in review"
        lead="The household reel is on the Year in review page. Generation still lives with your notification settings until this area is finished."
      />
      <p>
        <Link to="/year-in-review">Open Year in review</Link>
        {" · "}
        <Link to="/settings/notifications">Notification settings</Link>
      </p>
    </div>
  );
}
