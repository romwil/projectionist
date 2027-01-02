import { useEffect, useState, type ReactNode } from "react";
import { useLocation } from "react-router-dom";
import AppNav, { AppNavToggle } from "../components/AppNav";
import MethodReminderBanner from "../components/MethodReminderBanner";
import PrimaryTopbar from "../components/PrimaryTopbar";
import { useAuthGate } from "../components/UserMenu";
import { libraryDeleteNoticeFromState } from "../lib/bulkLibraryDelete.js";
import { resolveMemberShell, shellRootClass } from "../lib/memberShell.js";
import { applyUiTheme, loadStoredUiTheme } from "../lib/uiPrefs.js";

type AppShellProps = {
  children?: ReactNode;
  className?: string;
  testId?: string;
  variant?: "topbar" | "browse" | "sticky";
  title?: ReactNode;
  eyebrow?: ReactNode;
  leading?: ReactNode;
  actions?: ReactNode;
  headerClassName?: string;
  showTitles?: boolean;
  requireAuth?: boolean;
  chrome?: string;
  showPrimaryNav?: boolean;
  inboxUnreadCount?: number;
  blockUntilAuth?: boolean;
  mainLandmark?: boolean;
};

/**
 * Shared chrome for browse / detail routes.
 *
 * Variants:
 * - topbar  — Explore / Search / My Journey (peer PrimaryTopbar when signed in)
 * - browse  — person / tag / section (toggle + BackLink)
 * - sticky  — title detail sticky header
 *
 * Set requireAuth={false} for public pages (e.g. About) so multi-user mode
 * does not redirect anonymous visitors to /login.
 *
 * Logged-out Help / Privacy / About / Tour use minimal chrome (no hamburger).
 *
 * Children paint immediately. Auth-only chrome (Admin) appears when the
 * shared auth snapshot returns. Opt in with blockUntilAuth only when the
 * page body itself must stay hidden — public pages must not.
 *
 * A11Y-002: pages without their own `<main>` set mainLandmark so the body is
 * the main landmark the skip link lands on. Pages that already render a
 * `<main>` leave it off so no route has two.
 */
export default function AppShell({
  children,
  className = "app-root",
  testId,
  variant = "topbar",
  title,
  eyebrow,
  leading = null,
  actions = null,
  headerClassName,
  showTitles = true,
  requireAuth = true,
  chrome,
  showPrimaryNav,
  inboxUnreadCount,
  blockUntilAuth = false,
  mainLandmark = false,
}: AppShellProps) {
  const {
    authReady,
    isOwner,
    role,
    isYouth,
    multiUserEnabled,
    authenticated,
    liveChannelsReady,
    seerrEnabled,
  } = useAuthGate({
    redirect: requireAuth,
  });
  const location = useLocation();
  const [navOpen, setNavOpen] = useState(false);
  const [libraryDeleteNotice, setLibraryDeleteNotice] = useState("");
  const [uiTheme, setUiTheme] = useState(() => loadStoredUiTheme());

  useEffect(() => {
    const notice = libraryDeleteNoticeFromState(location.state);
    if (notice) setLibraryDeleteNotice(notice);
  }, [location.key, location.state]);

  useEffect(() => {
    applyUiTheme(uiTheme);
  }, [uiTheme]);

  // Opt-in only. The default paints children while auth is in flight.
  // Admin stays out of primaryNav until authReady.
  if (blockUntilAuth && !authReady) {
    return (
      <div className="app-root" data-testid={testId || "app-shell-auth-loading"}>
        <PrimaryTopbar
          showNavToggle
          isOwner={false}
          isYouth={false}
          role="member"
          multiUserEnabled={false}
          seerrEnabled={false}
          authReady={false}
          liveChannelsReady={liveChannelsReady}
          navOpen={navOpen}
          onNavOpenChange={setNavOpen}
          uiTheme={uiTheme}
          onThemeChange={setUiTheme}
        />
        <div className="app-loading">
          <p className="login-lede">Loading…</p>
        </div>
      </div>
    );
  }

  const shell = resolveMemberShell({ role, isYouth, multiUserEnabled });
  const rootClass = shellRootClass(shell, className);

  const forcePublic = chrome === "public" || showPrimaryNav === false;
  const loggedOutPublic = !requireAuth && multiUserEnabled && !authenticated;
  const isPublicChrome = forcePublic || loggedOutPublic;

  const headerClass =
    headerClassName ||
    (variant === "browse"
      ? "browse-page-header"
      : variant === "sticky"
        ? "title-detail-sticky-header"
        : "app-topbar");

  const leftClass = variant === "topbar" ? "app-topbar-brand" : "browse-page-header-left";
  const showTopbarTitles = variant === "topbar" && showTitles !== false && title != null;
  let shellEyebrow = eyebrow;
  if (!shellEyebrow && shell === "youth" && !isPublicChrome) shellEyebrow = "Youth mode";

  const usePrimaryToolbar = variant === "topbar" && !isPublicChrome;
  const useLeafHeader = !usePrimaryToolbar && !isPublicChrome;
  const usePublicHeader = isPublicChrome;

  return (
    <div className={rootClass} data-testid={testId || `${shell}-shell`} data-shell={shell}>
      {authenticated && !isPublicChrome ? <MethodReminderBanner /> : null}
      {usePrimaryToolbar ? (
        <>
          <PrimaryTopbar
            showNavToggle
            isOwner={isOwner}
            isYouth={isYouth}
            role={role}
            multiUserEnabled={multiUserEnabled}
            seerrEnabled={seerrEnabled}
            authReady={authReady}
            liveChannelsReady={liveChannelsReady}
            navOpen={navOpen}
            onNavOpenChange={setNavOpen}
            inboxUnreadCount={inboxUnreadCount}
            uiTheme={uiTheme}
            onThemeChange={setUiTheme}
            className={isYouth ? "youth-shell-topbar" : ""}
          />
          {title != null || actions != null ? (
            <div className="app-shell-page-bar" data-testid="app-shell-page-bar">
              {title != null ? (
                <div className="app-shell-page-titles">
                  {shellEyebrow ? <p className="app-shell-page-eyebrow">{shellEyebrow}</p> : null}
                  <h1>{title}</h1>
                </div>
              ) : (
                <div />
              )}
              {actions != null ? <div className="app-shell-page-actions">{actions}</div> : null}
            </div>
          ) : null}
        </>
      ) : null}

      {useLeafHeader ? (
        <header className={headerClass} data-testid="app-shell-header">
          <div className={leftClass}>
            <AppNav
              open={navOpen}
              onClose={() => setNavOpen(false)}
              isOwner={isOwner}
              isYouth={isYouth}
              role={role}
              multiUserEnabled={multiUserEnabled}
              seerrEnabled={seerrEnabled}
              authReady={authReady}
            />
            <AppNavToggle open={navOpen} onClick={() => setNavOpen(true)} />
            {leading}
            {showTopbarTitles ? (
              <div className="app-topbar-titles">
                <h1>{title}</h1>
                {shellEyebrow ? <p className="app-topbar-eyebrow">{shellEyebrow}</p> : null}
              </div>
            ) : null}
          </div>
          {actions != null ? (
            variant === "topbar" ? (
              <div className="app-topbar-actions">{actions}</div>
            ) : (
              actions
            )
          ) : null}
        </header>
      ) : null}

      {usePublicHeader ? (
        <header className={headerClass} data-testid="app-shell-header">
          <div className={leftClass}>
            {leading}
            {showTopbarTitles ? (
              <div className="app-topbar-titles">
                <h1>{title}</h1>
                {shellEyebrow ? <p className="app-topbar-eyebrow">{shellEyebrow}</p> : null}
              </div>
            ) : null}
          </div>
          {actions != null ? <div className="app-topbar-actions">{actions}</div> : null}
        </header>
      ) : null}

      {libraryDeleteNotice ? (
        <p className="app-shell-flash status status-secondary" data-testid="library-delete-notice">
          <span>{libraryDeleteNotice}</span>
          <button
            type="button"
            className="ghost"
            data-testid="library-delete-notice-dismiss"
            onClick={() => setLibraryDeleteNotice("")}
          >
            Dismiss
          </button>
        </p>
      ) : null}
      {mainLandmark ? (
        <main id="main" tabIndex={-1} className="app-shell-main">
          {children}
        </main>
      ) : (
        children
      )}
    </div>
  );
}
