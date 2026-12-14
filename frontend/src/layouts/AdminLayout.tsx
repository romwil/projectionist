import { useEffect, useState } from "react";
import { Link, NavLink, Navigate, Outlet, useLocation, useNavigate } from "react-router-dom";
import { listMediaIssues, listNotifications } from "../api/client";
import { applyAuthSnapshot, loadAuthSnapshot } from "../lib/authGate.js";
import PrimaryTopbar from "../components/PrimaryTopbar";
import { ADMIN_NAV, adminNavGroups } from "../lib/adminNav.js";
import { ROUTES } from "../lib/backNav.js";
import { applyLiveChannelsFeature, initialLiveChannelsReady } from "../lib/liveNavReady.js";
import { applyUiTheme, loadStoredUiTheme } from "../lib/uiPrefs.js";

export { ADMIN_NAV };

type MediaIssuesPayload = {
  count?: number;
  items?: unknown[];
};

type NotificationsPayload = {
  unread_count?: number;
};

type AdminNavLink = {
  id: string;
  to: string;
  label: string;
  subtitle?: string;
  badge?: string;
};

type AdminNavGroup = {
  id: string;
  label: string;
  subtitle?: string | null;
  hideHeading?: boolean;
  links: AdminNavLink[];
};

export default function AdminLayout() {
  const navigate = useNavigate();
  const [ready, setReady] = useState(false);
  const [allowed, setAllowed] = useState(false);
  const [wizardMode, setWizardMode] = useState(false);
  const [appNavOpen, setAppNavOpen] = useState(false);
  // Below 1024px the sidebar becomes a select-style menu at the top (design/specs/admin.md).
  const location = useLocation();
  const [openIssues, setOpenIssues] = useState<number | null>(null);
  const [inboxUnreadCount, setInboxUnreadCount] = useState(0);
  const [uiTheme, setUiTheme] = useState(() => loadStoredUiTheme());
  const [multiUserEnabled, setMultiUserEnabled] = useState(false);
  const [seerrEnabled, setSeerrEnabled] = useState(false);
  const [liveChannelsReady, setLiveChannelsReady] = useState(initialLiveChannelsReady);

  useEffect(() => {
    let cancelled = false;

    async function guard() {
      try {
        const snap = await loadAuthSnapshot();
        if (cancelled) return;
        applyLiveChannelsFeature(snap.features, setLiveChannelsReady);
        const view = applyAuthSnapshot(snap, { redirect: true });
        if (view.navigateTo) {
          navigate(view.navigateTo, { replace: true });
          return;
        }
        setMultiUserEnabled(view.multiUserEnabled);
        setSeerrEnabled(view.seerrEnabled);
        const allowedNext = !view.multiUserEnabled || view.isOwner;
        setAllowed(allowedNext);
        setReady(true);
      } catch {
        if (!cancelled) {
          setAllowed(false);
          setReady(true);
        }
      }
    }

    guard();
    return () => {
      cancelled = true;
    };
  }, [navigate]);

  useEffect(() => {
    if (!allowed) return undefined;
    let cancelled = false;
    listMediaIssues({ status: "open" })
      .then((data: MediaIssuesPayload) => {
        if (cancelled) return;
        const count = typeof data?.count === "number" ? data.count : (data?.items || []).length;
        setOpenIssues(count);
      })
      .catch(() => {
        if (!cancelled) setOpenIssues(null);
      });
    listNotifications({ unread_only: true, limit: 1 })
      .then((data: NotificationsPayload) => {
        if (!cancelled) setInboxUnreadCount(Number(data.unread_count) || 0);
      })
      .catch(() => {
        if (!cancelled) setInboxUnreadCount(0);
      });
    return () => {
      cancelled = true;
    };
  }, [allowed]);

  useEffect(() => {
    applyUiTheme(uiTheme);
  }, [uiTheme]);

  const badgeValue = { openIssues };
  const groups = adminNavGroups({ multiUserEnabled, seerrEnabled }) as AdminNavGroup[];
  const currentLink = groups
    .flatMap((group) => group.links)
    .filter((link) => location.pathname === link.to || location.pathname.startsWith(`${link.to}/`))
    .sort((a, b) => b.to.length - a.to.length)[0];

  if (!ready) {
    return (
      <div className="admin-shell" data-density="compact" data-testid="admin-layout-loading">
        <PrimaryTopbar
          showNavToggle
          isOwner={false}
          role="member"
          multiUserEnabled={false}
          seerrEnabled={false}
          authReady={false}
          liveChannelsReady={liveChannelsReady}
          navOpen={appNavOpen}
          onNavOpenChange={setAppNavOpen}
          uiTheme={uiTheme}
          onThemeChange={setUiTheme}
        />
        <div className="admin-shell-loading">
          <p className="status status-secondary">Loading admin…</p>
        </div>
      </div>
    );
  }

  if (!allowed) {
    return <Navigate to="/settings" replace />;
  }

  return (
    <div
      className={`admin-shell ${wizardMode ? "admin-shell-wizard" : ""}`}
      data-density="compact"
      data-testid="admin-layout"
    >
      {!wizardMode ? (
        <>
          <PrimaryTopbar
            showNavToggle
            isOwner
            role="owner"
            multiUserEnabled={multiUserEnabled}
            seerrEnabled={seerrEnabled}
            authReady
            liveChannelsReady={liveChannelsReady}
            navOpen={appNavOpen}
            onNavOpenChange={setAppNavOpen}
            inboxUnreadCount={inboxUnreadCount}
            uiTheme={uiTheme}
            onThemeChange={setUiTheme}
            adminBadges={badgeValue as never} // PrimaryTopbar still infers adminBadges as null
          />
          <header className="admin-section-menu" data-testid="admin-section-menu">
            <label htmlFor="admin-section-select" className="sr-only">
              Admin section
            </label>
            <select
              id="admin-section-select"
              value={currentLink?.to || ""}
              data-testid="admin-section-select"
              onChange={(event) => {
                if (event.target.value) navigate(event.target.value);
              }}
            >
              {currentLink ? null : <option value="">Admin</option>}
              {groups.map((group) => (
                <optgroup key={group.id} label={group.label}>
                  {group.links.map((item) => (
                    <option key={item.id} value={item.to}>
                      {item.label}
                    </option>
                  ))}
                </optgroup>
              ))}
            </select>
          </header>
          <aside className="admin-rail" id="admin-nav" data-testid="admin-rail">
            <nav className="admin-rail-nav" aria-label="Admin sections">
              {groups.map((group) => (
                <section
                  key={group.id}
                  className={`admin-rail-group admin-rail-group-${group.id.replace(/^heading-/, "")}`}
                  data-testid={`admin-nav-group-${group.id}`}
                  {...(group.hideHeading
                    ? { "aria-label": group.label }
                    : { "aria-labelledby": `admin-rail-${group.id}` })}
                >
                  <div className="admin-rail-group-band">
                    {group.hideHeading ? null : (
                      <p
                        id={`admin-rail-${group.id}`}
                        className="admin-rail-heading"
                        data-testid={`admin-nav-${group.id}`}
                      >
                        {group.label}
                      </p>
                    )}
                    <div className="admin-rail-group-links">
                      {group.links.map((item) => {
                        const count = item.badge
                          ? badgeValue[item.badge as keyof typeof badgeValue]
                          : null;
                        const showBadge = typeof count === "number" && count > 0;
                        return (
                          <NavLink
                            key={item.id}
                            to={item.to}
                            className={({ isActive }) =>
                              `admin-rail-link ${isActive ? "admin-rail-link-active" : ""}`
                            }
                            data-testid={`admin-nav-${item.id}`}
                          >
                            <span className="admin-rail-link-text">{item.label}</span>
                            {showBadge ? (
                              <span
                                className="admin-rail-badge"
                                data-testid={`admin-nav-badge-${item.id}`}
                                aria-label={`${count} open`}
                              >
                                {count > 99 ? "99+" : count}
                              </span>
                            ) : null}
                          </NavLink>
                        );
                      })}
                    </div>
                  </div>
                </section>
              ))}
            </nav>
            <div className="admin-rail-footer">
              <Link to="/settings" className="admin-rail-meta-link">
                Personal settings
              </Link>
              <Link to={ROUTES.chat} className="admin-rail-meta-link">
                Back to chat
              </Link>
            </div>
          </aside>
        </>
      ) : null}
      <main className="admin-main">
        <Outlet context={{ setWizardMode }} />
      </main>
      <footer className="app-footer app-footer-full" data-testid="app-footer">
        <Link to="/help" className="app-footer-link">Help</Link>
        <span className="app-footer-sep">·</span>
        <Link to="/privacy" className="app-footer-link">Privacy</Link>
        <span className="app-footer-sep">·</span>
        <Link to="/about" className="app-footer-link">About</Link>
      </footer>
    </div>
  );
}
