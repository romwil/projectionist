import { Link, useLocation } from "react-router-dom";
import AccountMenu from "./AccountMenu";
import ProjectionistBrand from "./ProjectionistBrand";
import BellMenu from "./BellMenu";
import { useCuratorPanel } from "./CuratorPanelProvider";
import OfflineBar from "./OfflineBar";
import { useInboxUnreadCount } from "../hooks/useInboxUnreadCount";
import { buildShellNav, isPrimaryNavActive } from "../lib/primaryNav.js";

/**
 * The app shell's top bar (design/specs/app-shell.md).
 *
 * 900px and wider: brand, labelled tabs (Explore, Live, Library, Search, Chat),
 * then "Ask the curator", the Inbox bell and the account menu.
 * Below 900px: brand, bell and avatar. The tabs and Ask move to the bottom bar.
 *
 * Tab order: brand → tabs → Ask → bell → avatar.
 */
type PrimaryTopbarProps = {
  isOwner?: boolean;
  isYouth?: boolean;
  role?: string;
  multiUserEnabled?: boolean;
  authReady?: boolean;
  liveChannelsReady?: boolean;
  brandPulse?: string;
  chatError?: string;
  /** A count the page already keeps. Without one, the bar fetches its own. */
  inboxUnreadCount?: number;
  uiTheme?: any;
  onThemeChange?: (next: string) => void;
  /** Extra control before the brand (Chat's conversations button on phones). */
  leadingExtra?: any;
  className?: string;
  showUserMenu?: boolean;
  /** Ignored. Kept so callers written for the old drawer still compile. */
  showNavToggle?: boolean;
  seerrEnabled?: boolean;
  navOpen?: any;
  onNavOpenChange?: (...args: any[]) => void;
  showThemeToggle?: boolean;
  adminBadges?: any;
};

export default function PrimaryTopbar({
  isOwner = false,
  isYouth = false,
  role = "owner",
  multiUserEnabled = false,
  authReady = true,
  liveChannelsReady = false,
  brandPulse = "idle",
  chatError = "",
  inboxUnreadCount,
  uiTheme,
  onThemeChange,
  leadingExtra = null,
  className = "",
  showUserMenu = true,
}: PrimaryTopbarProps) {
  const location = useLocation();
  const { open: panelOpen, toggleCuratorPanel } = useCuratorPanel();
  const fetchedUnread = useInboxUnreadCount({ enabled: authReady && inboxUnreadCount == null });
  const unread = inboxUnreadCount ?? fetchedUnread;
  const { tabs, action, inbox } = buildShellNav({
    role,
    isOwner,
    isYouth,
    multiUserEnabled,
    authReady,
    liveChannelsReady,
  });
  const askActive = action ? isPrimaryNavActive(action, location.pathname) : false;

  return (
    <>
      <header className={`shell-bar ${className}`.trim()} data-testid="primary-topbar">
        {leadingExtra}
        <ProjectionistBrand pulse={brandPulse} chatError={chatError} homeTo="/" />
        <nav className="shell-tabs" aria-label="Primary" data-testid="app-topbar-peers">
          {tabs.map((item) => {
            const active = isPrimaryNavActive(item, location.pathname);
            return (
              <Link
                key={item.id}
                to={item.to}
                className={`shell-tab${active ? " is-active" : ""}`}
                data-testid={item.testId}
                aria-current={active ? "page" : undefined}
              >
                {item.label}
              </Link>
            );
          })}
          {action ? (
            // Full-page chat as a peer tab; "Ask the curator" stays the quick panel.
            <Link
              to={action.to}
              className={`shell-tab${askActive ? " is-active" : ""}`}
              data-testid="topbar-chat-link"
              aria-current={askActive ? "page" : undefined}
            >
              Chat
            </Link>
          ) : null}
        </nav>
        <div className="shell-bar-end" data-testid="app-topbar-cluster">
          {action ? (
            <Link
              to={action.to}
              className={`shell-ask${askActive || panelOpen ? " is-active" : ""}`}
              data-testid={action.testId}
              aria-current={askActive ? "page" : undefined}
              aria-expanded={askActive ? undefined : panelOpen}
              onClick={(event) => {
                if (
                  !askActive &&
                  !event.defaultPrevented &&
                  event.button === 0 &&
                  !event.metaKey &&
                  !event.ctrlKey &&
                  !event.shiftKey &&
                  !event.altKey
                ) {
                  event.preventDefault();
                  toggleCuratorPanel();
                }
              }}
            >
              <span className="material-symbols-outlined" aria-hidden="true">
                {action.icon}
              </span>
              {action.label}
            </Link>
          ) : null}
          {inbox ? (
            <BellMenu unreadCount={unread} isOwner={isOwner} className="shell-icon-button" />
          ) : null}
          {showUserMenu ? (
            <AccountMenu
              role={role}
              isOwner={isOwner}
              isYouth={isYouth}
              multiUserEnabled={multiUserEnabled}
              authReady={authReady}
              uiTheme={uiTheme}
              onThemeChange={onThemeChange}
            />
          ) : null}
        </div>
      </header>
      <OfflineBar />
    </>
  );
}
