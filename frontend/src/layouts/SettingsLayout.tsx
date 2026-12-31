import { useEffect, useState } from "react";
import { Link, NavLink, Outlet, useLocation, useNavigate } from "react-router-dom";
import { listNotifications } from "../api/client";
import { applyAuthSnapshot, loadAuthSessionUser, loadAuthSnapshot } from "../lib/authGate.js";
import PrimaryTopbar from "../components/PrimaryTopbar";
import InstallProjectionist from "../components/InstallProjectionist";
import { SETTINGS_FOOTER_LINKS, SETTINGS_NAV, SETTINGS_NAV_GROUPS } from "../lib/settingsNav.js";
import { applyLiveChannelsFeature, initialLiveChannelsReady } from "../lib/liveNavReady.js";
import { applyUiTheme, loadStoredUiTheme } from "../lib/uiPrefs.js";
import { signOut } from "../lib/signOut.js";
import { Skeleton } from "../components/states";

export { SETTINGS_NAV };

type NotificationsPayload = {
  unread_count?: number;
};

function YouNav({
  onNavigate,
}: {
  onNavigate?: () => void;
}) {
  return (
    <nav className="settings-rail-nav" aria-label="You">
      {SETTINGS_NAV_GROUPS.map((group) => (
        <div key={group.id} className="settings-rail-group" data-testid={`settings-nav-group-${group.id}`}>
          <p className="settings-rail-heading">{group.label}</p>
          {group.links.map((item) => (
            <NavLink
              key={item.id}
              to={item.to}
              end={Boolean(item.end)}
              className={({ isActive }) =>
                `settings-rail-link ${isActive ? "settings-rail-link-active" : ""}`
              }
              data-testid={`settings-nav-${item.id}`}
              onClick={onNavigate}
            >
              {item.label}
            </NavLink>
          ))}
        </div>
      ))}
      <div className="settings-rail-hairline" />
      {SETTINGS_FOOTER_LINKS.map((item) => (
        <Link
          key={item.id}
          to={item.to}
          className="settings-rail-link"
          data-testid={`settings-nav-${item.id}`}
          onClick={onNavigate}
        >
          {item.label}
        </Link>
      ))}
      <button
        type="button"
        className="settings-rail-link settings-rail-signout"
        data-testid="settings-nav-signout"
        onClick={() => {
          onNavigate?.();
          void signOut();
        }}
      >
        Sign out
      </button>
    </nav>
  );
}

export default function SettingsLayout() {
  const navigate = useNavigate();
  const location = useLocation();
  const [ready, setReady] = useState(false);
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [appNavOpen, setAppNavOpen] = useState(false);
  const [isOwner, setIsOwner] = useState(false);
  const [role, setRole] = useState("owner");
  const [isYouth, setIsYouth] = useState(false);
  const [multiUserEnabled, setMultiUserEnabled] = useState(false);
  const [seerrEnabled, setSeerrEnabled] = useState(false);
  const [liveChannelsReady, setLiveChannelsReady] = useState(initialLiveChannelsReady);
  const [inboxUnreadCount, setInboxUnreadCount] = useState(0);
  const [uiTheme, setUiTheme] = useState(() => loadStoredUiTheme());
  const [phone, setPhone] = useState(false);

  const onProfile =
    location.pathname === "/settings" || location.pathname === "/settings/profile";

  useEffect(() => {
    const media = window.matchMedia("(max-width: 700px)");
    const sync = () => setPhone(media.matches);
    sync();
    media.addEventListener("change", sync);
    return () => media.removeEventListener("change", sync);
  }, []);

  useEffect(() => {
    let cancelled = false;

    async function gate() {
      try {
        const snap = await loadAuthSnapshot();
        if (cancelled) return;
        const view = applyAuthSnapshot(snap, { redirect: true });
        const liveFromFeatures = applyLiveChannelsFeature(snap.features);
        const user = snap.user || (snap.multiUserEnabled ? null : await loadAuthSessionUser());
        if (cancelled) return;
        if (user?.ui_font_size || user?.ui_theme) {
          const { applyUiFontSize, applyUiTheme: applyTheme } = await import("../lib/uiPrefs.js");
          if (user.ui_font_size) applyUiFontSize(user.ui_font_size);
          if (user.ui_theme) applyTheme(user.ui_theme);
        }
        if (view.navigateTo) {
          navigate(view.navigateTo, { replace: true });
          return;
        }
        setIsOwner(view.isOwner);
        setRole(view.role || "member");
        setIsYouth(view.isYouth);
        setMultiUserEnabled(view.multiUserEnabled);
        setSeerrEnabled(view.seerrEnabled);
        if (liveFromFeatures !== null) setLiveChannelsReady(liveFromFeatures);
        setReady(true);
      } catch {
        if (!cancelled) {
          navigate("/login", { replace: true });
        }
      }
    }

    gate();
    return () => {
      cancelled = true;
    };
  }, [navigate]);

  useEffect(() => {
    if (!ready) return undefined;
    let cancelled = false;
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
  }, [ready]);

  useEffect(() => {
    applyUiTheme(uiTheme);
  }, [uiTheme]);

  if (!ready) {
    return (
      <div className="settings-shell" data-testid="settings-layout-loading">
        <PrimaryTopbar
          showNavToggle
          isOwner={false}
          isYouth={false}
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
        <div className="settings-shell-loading">
          <Skeleton kind="row" count={4} testId="settings-layout-loading-rows" label="Loading settings" />
        </div>
      </div>
    );
  }

  return (
    <div
      className={`settings-shell you-shell ${drawerOpen ? "settings-drawer-open" : ""} ${phone ? "you-shell-phone" : ""}`}
      data-testid="settings-layout"
    >
      <PrimaryTopbar
        showNavToggle
        isOwner={isOwner}
        isYouth={isYouth}
        role={role}
        multiUserEnabled={multiUserEnabled}
        seerrEnabled={seerrEnabled}
        authReady
        liveChannelsReady={liveChannelsReady}
        navOpen={appNavOpen}
        onNavOpenChange={setAppNavOpen}
        inboxUnreadCount={inboxUnreadCount}
        uiTheme={uiTheme}
        onThemeChange={setUiTheme}
      />
      {phone && !onProfile ? (
        <header className="you-phone-back">
          <Link to="/settings/profile" className="you-phone-back-link" data-testid="you-phone-back">
            Back
          </Link>
        </header>
      ) : null}
      {!phone ? (
        <>
          <header className="shell-app-chrome" data-testid="settings-app-chrome">
            <button
              type="button"
              className="settings-drawer-toggle"
              data-testid="settings-drawer-toggle"
              aria-expanded={drawerOpen}
              aria-controls="settings-nav"
              onClick={() => setDrawerOpen((open) => !open)}
            >
              {drawerOpen ? "Close menu" : "You menu"}
            </button>
          </header>
          {drawerOpen ? (
            <button
              type="button"
              className="settings-drawer-backdrop"
              aria-label="Close You menu"
              onClick={() => setDrawerOpen(false)}
            />
          ) : null}
          <aside className="settings-rail" id="settings-nav" data-testid="settings-rail">
            <div className="settings-rail-brand">
              <p className="eyebrow">Projectionist</p>
              <h1 className="settings-rail-title">You</h1>
            </div>
            <YouNav onNavigate={() => setDrawerOpen(false)} />
            <div className="settings-rail-footer">
              <InstallProjectionist className="settings-rail-meta-link" />
              {isOwner ? (
                <Link to="/admin" className="settings-rail-meta-link">
                  Admin
                </Link>
              ) : null}
            </div>
          </aside>
        </>
      ) : null}
      <main className="settings-main">
        <Outlet />
        {phone && onProfile ? (
          <aside className="you-phone-menu" data-testid="you-phone-menu">
            <YouNav />
          </aside>
        ) : null}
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
