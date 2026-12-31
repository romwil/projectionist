import { Link, useLocation } from "react-router-dom";
import { useOwnerCodeReminder } from "../../hooks/useOwnerCodeReminder";
import KitIcon from "../kit/KitIcon";

/** On Explore and Admin until the owner has a code (design/boards AuthOwnerCodeSetupV3). */
export default function OwnerCodeBanner({ isOwner }: { isOwner: boolean }) {
  const remind = useOwnerCodeReminder(isOwner);
  const { pathname } = useLocation();
  const here = pathname === "/" || pathname === "/explore" || pathname.startsWith("/admin");
  if (!remind || !here) return null;
  return (
    <div className="setup-reminder-banner oc-banner" role="status" data-testid="owner-code-banner">
      <KitIcon name="verified_user" size={20} className="setup-reminder-icon" />
      <p className="setup-reminder-text">
        You run this household. <b>Add an owner code</b> so a stolen Plex password isn’t enough to
        get in.
      </p>
      <Link
        to="/settings/apple-tv?owner-code=1"
        className="setup-reminder-cta"
        data-testid="owner-code-banner-link"
      >
        Set it up
      </Link>
    </div>
  );
}
