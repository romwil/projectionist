import { Link, useLocation } from "react-router-dom";
import KitIcon from "./kit/KitIcon";
import { useSetupReminder } from "../hooks/useSetupReminder";

/**
 * Discreet dismissible owner banner shown under the top bar only when
 * `/api/features` reports `setup_reminder: true` (genuinely unfinished
 * install or un-dismissed skipped first-run steps).
 */
export default function SetupReminderBanner({
  enabled = true,
  isOwner = false,
}: {
  enabled?: boolean;
  isOwner?: boolean;
}) {
  const location = useLocation();
  const onSetupPage = location.pathname === "/setup";
  const { reminder, dismiss } = useSetupReminder({ enabled: enabled && !onSetupPage, isOwner });

  if (!reminder || onSetupPage) return null;

  return (
    <div
      className="setup-reminder-banner"
      role="status"
      data-testid="setup-reminder-banner"
    >
      <KitIcon name="checklist" size={20} className="setup-reminder-icon" />
      <p className="setup-reminder-text">
        <b>Finish setting up:</b> choose your libraries or invite your household whenever you’re ready.
      </p>
      <div className="setup-reminder-actions">
        <Link
          to="/setup"
          className="setup-reminder-cta"
          data-testid="setup-reminder-continue"
        >
          Continue setup
        </Link>
        <button
          type="button"
          className="setup-reminder-close"
          aria-label="Dismiss setup reminder"
          data-testid="setup-reminder-dismiss"
          onClick={() => void dismiss()}
        >
          <span className="material-symbols-outlined" aria-hidden="true">
            close
          </span>
        </button>
      </div>
    </div>
  );
}
