import { useEffect, useState } from "react";
import { Link, NavLink, Navigate, Outlet, useLocation, useNavigate } from "react-router-dom";
import { listMediaIssues, listNotifications } from "../api/client";
import { applyAuthSnapshot, loadAuthSnapshot } from "../lib/authGate.js";
import PrimaryTopbar from "../components/PrimaryTopbar";
import AdminPageFrame from "../components/admin/AdminPageFrame";
import { ADMIN_NAV, adminMatch, resolveAdminAreas } from "../lib/adminNav.js";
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

export default function AdminLayout() {
  const navigate = useNavigate();
  const [ready, setReady] = useState(false);
  const [allowed, setAllowed] = useState(false);
  const [wizardMode, setWizardMode] = useState(false);
  const [appNavOpen, setAppNavOpen] = useState(false);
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

  const areas = resolveAdminAreas({ multiUserEnabled, seerrEnabled });
  const match = adminMatch(location.pathname, { multiUserEnabled, seerrEnabled });
  const currentArea = match?.area || areas[0];
  const currentPage = match?.page || currentArea?.pages[0];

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
            adminBadges={{ openIssues } as never}
          />
          <header className="admin-area-menu" data-testid="admin-section-menu">
            <label htmlFor="admin-area-select" className="sr-only">
              Admin area
            </label>
            <select
              id="admin-area-select"
              value={currentArea?.id || ""}
              data-testid="admin-area-select"
              onChange={(event) => {
                const area = areas.find((item) => item.id === event.target.value);
                if (area) navigate(area.to);
              }}
            >
              {areas.map((area) => (
                <option key={area.id} value={area.id}>
                  {area.label}
                </option>
              ))}
            </select>
            {currentArea && currentArea.pages.length > 1 ? (
              <>
                <label htmlFor="admin-subpage-select" className="sr-only">
                  Admin page
                </label>
                <select
                  id="admin-subpage-select"
                  value={currentPage?.to || ""}
                  data-testid="admin-subpage-select"
                  onChange={(event) => {
                    if (event.target.value) navigate(event.target.value);
                  }}
                >
                  {currentArea.pages.map((page) => (
                    <option key={page.id} value={page.to}>
                      {page.label}
                    </option>
                  ))}
                </select>
              </>
            ) : null}
          </header>
          <aside className="admin-rail" id="admin-nav" data-testid="admin-rail">
            <nav className="admin-rail-nav" aria-label="Admin areas">
              {areas.map((area) => {
                const areaActive = currentArea?.id === area.id;
                const showHealthBadge =
                  area.id === "system" && typeof openIssues === "number" && openIssues > 0;
                return (
                  <section
                    key={area.id}
                    className={`admin-rail-group admin-rail-group-${area.id}`}
                    data-testid={`admin-nav-group-heading-${area.id}`}
                    aria-labelledby={`admin-rail-heading-${area.id}`}
                  >
                    <p id={`admin-rail-heading-${area.id}`} className="sr-only">
                      {area.label}
                    </p>
                    <NavLink
                      to={area.to}
                      className={`admin-rail-link admin-rail-area ${areaActive ? "admin-rail-link-active" : ""}`}
                      data-testid={`admin-nav-area-${area.id}`}
                    >
                      <span className="admin-rail-link-text">{area.label}</span>
                      {showHealthBadge ? (
                        <span
                          className="admin-rail-badge"
                          data-testid="admin-nav-badge-health"
                          aria-label={`${openIssues} open`}
                        >
                          {openIssues > 99 ? "99+" : openIssues}
                        </span>
                      ) : null}
                    </NavLink>
                    {areaActive && area.pages.length > 1 ? (
                      <div className="admin-rail-subnav" data-testid={`admin-nav-sub-${area.id}`}>
                        {area.pages.map((page) => (
                          <NavLink
                            key={page.id}
                            to={page.to}
                            className={({ isActive }) =>
                              `admin-rail-link ${isActive ? "admin-rail-link-active" : ""}`
                            }
                            data-testid={`admin-nav-${page.id}`}
                          >
                            <span className="admin-rail-link-text">{page.label}</span>
                          </NavLink>
                        ))}
                      </div>
                    ) : null}
                  </section>
                );
              })}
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
        <AdminPageFrame>
          <Outlet context={{ setWizardMode }} />
        </AdminPageFrame>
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
