import { useEffect, useRef, useState } from "react";
import { Link, Navigate, useLocation } from "react-router-dom";
import {
  changePassword,
  getAuthMe,
  getCurators,
  getEngagementSummary,
  getFeatures,
  linkPlexAccount,
  getPersona,
  patchAuthMe,
  pollPlexPinLogin,
  signOutEverywhere,
  startPlexPinLogin,
  uploadAuthAvatar,
  type CuratorsRosterResponse,
} from "../../api/client";
import SettingsPageHeader from "../../components/settings/SettingsPageHeader";
import { ActionError, EmptyState, Skeleton } from "../../components/states";
import SettingsPanel from "../../components/settings/SettingsPanel";
import KitRow from "../../components/kit/KitRow";
import { resolveProfileCuratorView } from "../../lib/curatorSettings";
import { toast } from "../../lib/toast";
import { householdPlaybackRedirect } from "../../lib/householdPlaybackRedirect.js";
import WeatherLocationPicker from "../../components/weather/WeatherLocationPicker";
import UserAvatar from "../../components/UserAvatar";
import { startPlexPinPoll } from "../../lib/plexPinPoll";
import { signOut } from "../../lib/signOut.js";
import {
  applyUiFontSize,
  applyUiTheme,
  loadPauseWhenBackgrounded,
  normalizeUiFontSize,
  normalizeUiTheme,
  persistPauseWhenBackgrounded,
} from "../../lib/uiPrefs.js";

const FONT_OPTIONS = [
  { value: "small", label: "Small" },
  { value: "medium", label: "Medium" },
  { value: "large", label: "Large" },
];

const THEME_OPTIONS = [
  { value: "lights_down", label: "Lights Down" },
  { value: "lights_up", label: "Lights Up" },
  { value: "system", label: "Match the device" },
];

export default function ProfilePage() {
  const location = useLocation();
  const [user, setUser] = useState<any | null>(null);
  const [preferredName, setPreferredName] = useState("");
  const [fontSize, setFontSize] = useState("medium");
  const [uiTheme, setUiTheme] = useState("system");
  const [pauseWhenBackgrounded, setPauseWhenBackgrounded] = useState(() =>
    loadPauseWhenBackgrounded(),
  );
  const [status, setStatus] = useState<any | null>(null);
  const [saving, setSaving] = useState(false);
  const [uploadingAvatar, setUploadingAvatar] = useState(false);
  const [avatarBust, setAvatarBust] = useState("");
  const [requestPath, setRequestPath] = useState("direct");
  const [seerrLinked, setSeerrLinked] = useState(false);
  const [linkBusy, setLinkBusy] = useState(false);
  const [linkWaiting, setLinkWaiting] = useState(false);
  const [linkAuthorized, setLinkAuthorized] = useState(false);
  const [linkPinId, setLinkPinId] = useState<any | null>(null);
  const [linkAuthUrl, setLinkAuthUrl] = useState("");
  const [linkPassword, setLinkPassword] = useState("");
  const linkPollRef = useRef<any>(null);
  const avatarInputRef = useRef<HTMLInputElement | null>(null);
  const [currentPassword, setCurrentPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [passwordStatus, setPasswordStatus] = useState<any | null>(null);
  const [changingPassword, setChangingPassword] = useState(false);
  const [signOutEverywhereStatus, setSignOutEverywhereStatus] = useState<any | null>(null);
  const [signingOutEverywhere, setSigningOutEverywhere] = useState(false);
  const [defaultPage, setDefaultPage] = useState("explore");
  const [llmConfigured, setLlmConfigured] = useState(true);
  const [engagement, setEngagement] = useState<any>({ loading: true, data: null, error: "" });
  const [curator, setCurator] = useState<{ curator_name?: string; persona_identity?: string } | null>(null);
  const [curatorRoster, setCuratorRoster] = useState<CuratorsRosterResponse | null>(null);

  useEffect(() => {
    let cancelled = false;
    getPersona()
      .then((row: any) => {
        if (!cancelled) setCurator(row || null);
      })
      .catch(() => {});
    getCurators()
      .then((roster) => {
        if (!cancelled) setCuratorRoster(roster || null);
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    getAuthMe()
      .then((payload) => {
        const next = payload?.user || null;
        setUser(next);
        setPreferredName(next?.preferred_name || "");
        const nextFont = normalizeUiFontSize(next?.ui_font_size);
        setFontSize(nextFont);
        applyUiFontSize(nextFont);
        const nextTheme = normalizeUiTheme(next?.ui_theme);
        setUiTheme(nextTheme);
        applyUiTheme(nextTheme);
        setSeerrLinked(Boolean(next?.seerr_user_id));
        setDefaultPage(String(next?.default_page || "explore"));
      })
      .catch(() => setUser(null));
    getFeatures()
      .then((data) => {
        setRequestPath(data?.request_path || data?.features?.request_path || "direct");
        setLlmConfigured(Boolean(data?.features?.llm_configured));
      })
      .catch(() => {});
    getEngagementSummary()
      .then((data) => setEngagement({ loading: false, data, error: "" }))
      .catch((err) =>
        setEngagement({
          loading: false,
          data: null,
          error: (err as { message?: string }).message || "Could not load badges.",
        }),
      );
  }, []);

  // BD-2: /my-journey redirects here with #badges — land on the badges panel.
  useEffect(() => {
    if (typeof window === "undefined" || window.location.hash !== "#badges") return;
    const el = document.getElementById("badges");
    if (el && typeof el.scrollIntoView === "function") el.scrollIntoView();
  }, [engagement.loading]);

  useEffect(() => {
    return () => {
      if (typeof linkPollRef.current === "function") linkPollRef.current();
    };
  }, []);

  function stopLinkWait() {
    if (typeof linkPollRef.current === "function") {
      linkPollRef.current();
      linkPollRef.current = null;
    }
    setLinkWaiting(false);
    setLinkBusy(false);
  }

  function scheduleLinkPoll(pinId: any, deadline: any) {
    if (typeof linkPollRef.current === "function") {
      linkPollRef.current();
    }
    linkPollRef.current = startPlexPinPoll({
      deadline,
      peek: true,
      poll: () => pollPlexPinLogin(pinId, { peek: true }),
      onSuccess: () => {
        linkPollRef.current = null;
        setLinkAuthorized(true);
        setLinkWaiting(false);
        setLinkBusy(false);
      },
      onTimeout: () => {
        stopLinkWait();
        setStatus({ type: "error", message: "Plex sign-in timed out. Try again." });
      },
      onError: (error: any) => {
        stopLinkWait();
        setStatus({ type: "error", message: (error as { message?: string }).message || "Could not check Plex." });
      },
    });
  }

  async function handleStartLinkPlex() {
    setLinkBusy(true);
    setStatus(null);
    setLinkAuthorized(false);
    setLinkPassword("");
    try {
      const pin = await startPlexPinLogin();
      setLinkPinId(pin.id);
      setLinkAuthUrl(pin.auth_url || "");
      setLinkWaiting(true);
      if (pin.auth_url) {
        window.open(pin.auth_url, "projectionist-plex-link", "width=600,height=700");
      }
      scheduleLinkPoll(pin.id, Date.now() + 15 * 60 * 1000);
    } catch (error: unknown) {
      setLinkBusy(false);
      setStatus({ type: "error", message: (error as { message?: string }).message || "Could not start Plex linking." });
    }
  }

  async function handleConfirmLinkPlex(event: any) {
    event.preventDefault();
    if (!linkPinId || !linkPassword) {
      setStatus({ type: "error", message: "Enter your password to finish linking Plex." });
      return;
    }
    setLinkBusy(true);
    setStatus(null);
    try {
      const result = await linkPlexAccount({ pinId: linkPinId, password: linkPassword });
      setUser(result.user);
      setLinkAuthorized(false);
      setLinkPinId(null);
      setLinkAuthUrl("");
      setLinkPassword("");
      setStatus({
        type: "success",
        message: "Plex is linked. Watch history can now map to this account.",
      });
    } catch (error: unknown) {
      setStatus({ type: "error", message: (error as { message?: string }).message || "Could not link Plex." });
    } finally {
      setLinkBusy(false);
    }
  }

  async function savePreferredName() {
    const next = preferredName.trim();
    if (!user || next === String(user.preferred_name || "").trim()) return;
    setSaving(true);
    try {
      const result = await patchAuthMe({ preferred_name: next });
      setUser(result.user);
      setPreferredName(result.user?.preferred_name || "");
      toast({ id: "settings-saved", text: "Saved", tone: "success", testId: "settings-saved-toast" });
    } catch (error: unknown) {
      toast({ text: (error as { message?: string }).message || "Could not save your name.", tone: "error" });
    } finally {
      setSaving(false);
    }
  }

  /** Look and text size save on their own (settings-admin.md: no Save buttons). */
  async function saveLook(patch: { ui_theme?: string; ui_font_size?: string }) {
    if (patch.ui_theme) {
      setUiTheme(patch.ui_theme);
      applyUiTheme(patch.ui_theme);
    }
    if (patch.ui_font_size) {
      setFontSize(patch.ui_font_size);
      applyUiFontSize(patch.ui_font_size);
    }
    try {
      const result = await patchAuthMe(patch);
      const nextTheme = normalizeUiTheme(result.user?.ui_theme);
      setUiTheme(nextTheme);
      applyUiTheme(nextTheme);
      const nextFont = normalizeUiFontSize(result.user?.ui_font_size);
      setFontSize(nextFont);
      applyUiFontSize(nextFont);
      toast({ id: "settings-saved", text: "Saved", tone: "success", testId: "settings-saved-toast" });
    } catch (error: unknown) {
      toast({ text: (error as { message?: string }).message || "Could not save.", tone: "error" });
    }
  }

  async function handleSignOut() {
    await signOut();
  }

  async function handleDefaultPageChange(next: string) {
    const previous = defaultPage;
    setDefaultPage(next);
    try {
      const result = await patchAuthMe({ default_page: next });
      setDefaultPage(String(result.user?.default_page || next));
    } catch (error: unknown) {
      setDefaultPage(previous);
      setStatus({ type: "error", message: (error as { message?: string }).message || "Could not save default page." });
    }
  }

  async function handleChangePassword(event: any) {
    event.preventDefault();
    setPasswordStatus(null);
    if (newPassword.length < 8) {
      setPasswordStatus({ type: "error", message: "New password must be at least 8 characters." });
      return;
    }
    if (newPassword !== confirmPassword) {
      setPasswordStatus({ type: "error", message: "New password and confirmation do not match." });
      return;
    }
    setChangingPassword(true);
    try {
      await changePassword(currentPassword, newPassword);
      setCurrentPassword("");
      setNewPassword("");
      setConfirmPassword("");
      setPasswordStatus({
        type: "success",
        message: "Password changed. Every other signed-in device was signed out.",
      });
    } catch (error: unknown) {
      setPasswordStatus({ type: "error", message: (error as { message?: string }).message || "Could not change password." });
    } finally {
      setChangingPassword(false);
    }
  }

  async function handleSignOutEverywhere() {
    setSignOutEverywhereStatus(null);
    setSigningOutEverywhere(true);
    try {
      await signOutEverywhere();
      setSignOutEverywhereStatus({
        type: "success",
        message: "Every other signed-in device was signed out. This device stays signed in.",
      });
    } catch (error: unknown) {
      setSignOutEverywhereStatus({
        type: "error",
        message: (error as { message?: string }).message || "Could not sign out other devices.",
      });
    } finally {
      setSigningOutEverywhere(false);
    }
  }

  async function handleAvatarChange(event: any) {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (!file) return;
    setUploadingAvatar(true);
    setStatus(null);
    try {
      const result = await uploadAuthAvatar(file);
      setUser(result.user);
      setAvatarBust(String(Date.now()));
      setStatus({ type: "success", message: "Profile photo updated." });
    } catch (error: unknown) {
      setStatus({ type: "error", message: (error as { message?: string }).message || "Could not upload photo." });
    } finally {
      setUploadingAvatar(false);
    }
  }

  const householdRedirect = householdPlaybackRedirect(location.pathname, location.hash);
  if (householdRedirect) {
    return <Navigate to={householdRedirect} replace />;
  }

  if (!user) {
    return (
      <div className="settings-stack" data-testid="settings-profile">
        <SettingsPageHeader title="Profile">Profile</SettingsPageHeader>
        <Skeleton kind="line" count={4} testId="profile-loading" label="Loading profile" />
      </div>
    );
  }

  const roleLabel = user.role === "owner" ? "Owner" : user.is_youth ? "Youth" : "Member";
  const signInLabel = user.plex_linked || user.plex_username ? "Plex linked" : user.email || "";
  const profileCurator = resolveProfileCuratorView({
    user,
    roster: curatorRoster,
    householdPersona: curator,
  });

  return (
    <div className="settings-stack" data-testid="settings-profile">
      <SettingsPageHeader title="Profile" testId="settings-profile-header">
        Your name, look and sign-in.
      </SettingsPageHeader>

      <div className="profile-grid">
        <div className="profile-main">
          <section className="kit-card kit-card--rows" aria-label="You">
            <div className="kit-row profile-identity" data-testid="settings-profile-identity">
              <UserAvatar
                user={user}
                className="settings-avatar"
                fallbackClassName="settings-avatar settings-avatar-fallback"
                cacheBust={avatarBust}
              />
              <div className="kit-row-copy">
                <p className="profile-identity-name">{user.display_name}</p>
                <p className="kit-row-desc">
                  {roleLabel}
                  {signInLabel ? ` · ${signInLabel}` : ""}
                </p>
                {user.is_youth ? (
                  <p className="kit-row-desc" data-testid="youth-mode-badge">
                    Youth mode · the owner can review curator notes saved since Youth mode started. Older
                    memory stays private.
                  </p>
                ) : null}
              </div>
              <input
                ref={avatarInputRef}
                type="file"
                accept="image/jpeg,image/png,image/webp,image/gif"
                hidden
                data-testid="avatar-file-input"
                onChange={handleAvatarChange}
              />
              <button
                type="button"
                className="ghost"
                data-testid="avatar-upload-button"
                disabled={uploadingAvatar}
                title="JPEG, PNG, WebP or GIF, up to 2 MB"
                onClick={() => avatarInputRef.current?.click()}
              >
                {uploadingAvatar ? "Uploading…" : "Change photo"}
              </button>
            </div>

            <KitRow
              title="Name"
              description="How the household and your curator see you"
              testId="settings-profile-name"
            >
              <input
                type="text"
                className="profile-name-input"
                aria-label="Name"
                data-testid="preferred-name-input"
                value={preferredName}
                maxLength={80}
                placeholder={user.display_name || "How should we address you?"}
                onChange={(event) => setPreferredName(event.target.value)}
                onBlur={() => void savePreferredName()}
                onKeyDown={(event) => {
                  if (event.key === "Enter") (event.target as HTMLInputElement).blur();
                }}
              />
            </KitRow>

            <KitRow
              title="Look"
              description="Lights Down is the dark theater; Lights Up for daytime"
              testId="ui-theme-fieldset"
            >
              <div className="kit-segment" role="radiogroup" aria-label="Look">
                {THEME_OPTIONS.map((option) => (
                  <label key={option.value} className="kit-chip">
                    <input
                      type="radio"
                      name="ui-theme"
                      value={option.value}
                      checked={uiTheme === option.value}
                      data-testid={`ui-theme-${option.value}`}
                      onChange={() => void saveLook({ ui_theme: option.value })}
                    />
                    {option.label}
                  </label>
                ))}
              </div>
            </KitRow>

            <KitRow title="Text size" description="Scales text across Projectionist" testId="font-size-fieldset">
              <div className="kit-segment" role="radiogroup" aria-label="Text size">
                {FONT_OPTIONS.map((option) => (
                  <label key={option.value} className="kit-chip">
                    <input
                      type="radio"
                      name="ui-font-size"
                      value={option.value}
                      checked={fontSize === option.value}
                      data-testid={`font-size-${option.value}`}
                      onChange={() => void saveLook({ ui_font_size: option.value })}
                    />
                    {option.label}
                  </label>
                ))}
              </div>
            </KitRow>

            <KitRow
              title="Opens to"
              description={
                llmConfigured
                  ? "Where Projectionist opens after you sign in"
                  : "Where Projectionist opens after you sign in. Chat needs a language model first."
              }
              testId="default-page-fieldset"
            >
              <div className="kit-segment" role="radiogroup" aria-label="Default page">
                {[
                  { value: "auto", label: "Auto" },
                  { value: "chat", label: "Chat" },
                  { value: "explore", label: "Explore" },
                ].map((option) => (
                  <label key={option.value} className="kit-chip">
                    <input
                      type="radio"
                      name="default-page"
                      value={option.value}
                      checked={defaultPage === option.value}
                      data-testid={`default-page-${option.value}`}
                      onChange={() => handleDefaultPageChange(option.value)}
                    />
                    {option.label}
                  </label>
                ))}
              </div>
            </KitRow>

            <KitRow
              title="Pause when in the background"
              description="Pause the picture when you switch away from Projectionist. This browser only."
              testId="playback-prefs-fieldset"
            >
              <label className="kit-switch">
                <input
                  type="checkbox"
                  role="switch"
                  aria-label="Pause when in the background"
                  checked={pauseWhenBackgrounded}
                  data-testid="pause-when-backgrounded"
                  onChange={(event) => {
                    const next = event.target.checked;
                    setPauseWhenBackgrounded(next);
                    persistPauseWhenBackgrounded(next);
                    toast({ id: "settings-saved", text: "Saved", tone: "success", testId: "settings-saved-toast" });
                  }}
                />
                <span className="kit-switch-track" aria-hidden="true" />
              </label>
            </KitRow>
          </section>

          <SettingsPanel
            title="Weather place"
            lead="Used by the Weather Channel. The household default applies until you save a place."
            testId="settings-weather-place"
          >
            <WeatherLocationPicker
              savedPlace={user.weather_place || ""}
              source={user.weather_place && user.weather_lat != null ? "profile" : "household"}
              householdPlace=""
              onSaved={(next) => {
                if (next) setUser((prev: any) => ({ ...(prev || {}), ...next }));
              }}
            />
          </SettingsPanel>
        </div>

        <aside className="profile-aside">
          <section className="kit-card profile-curator" data-testid="settings-profile-curator">
            <p className="profile-aside-label">Your curator</p>
            <div className="profile-curator-head">
              <span
                className={`profile-curator-initial cur-tone--${profileCurator.tone}`}
                aria-hidden="true"
              >
                {profileCurator.initial}
              </span>
              <div>
                <p className="profile-curator-name">{profileCurator.name}</p>
                {profileCurator.subtitle ? (
                  <p className="kit-row-desc">{profileCurator.subtitle}</p>
                ) : null}
              </div>
            </div>
            <p className="profile-curator-note">{profileCurator.note}</p>
            <Link
              to="/settings/curator"
              className="ghost profile-curator-change"
              data-testid="profile-curator-change"
            >
              {user.is_youth ? "View curator" : "Change curator"}
            </Link>
          </section>
        </aside>
      </div>

      {status?.type === "error" ? (
        <ActionError message={status.message} testId="profile-status" />
      ) : status ? (
        <p className="status" data-testid="profile-status">
          {status.message}
        </p>
      ) : null}

      <SettingsPanel
        id="badges"
        title="Badges &amp; achievements"
        lead="Milestones from rating what you watch and finishing curated paths."
        testId="settings-badges"
      >
        {engagement.loading ? <Skeleton kind="row" count={3} testId="profile-badges-loading" label="Loading badges" /> : null}
        {engagement.error ? <ActionError message={engagement.error} testId="profile-badges-error" /> : null}
        {!engagement.loading && engagement.data ? (
          <>
            {(engagement.data.badges || []).length ? (
              <ul className="engagement-card-list" data-testid="badges-earned-list">
                {engagement.data.badges.map((badge: any) => (
                  <li key={badge.id} className="engagement-card">
                    <strong>{badge.name}</strong>
                    <p>{badge.description}</p>
                  </li>
                ))}
              </ul>
            ) : (
              <EmptyState
                title="No badges yet"
                body="No badges yet — rate something you watched to start."
                testId="badges-empty"
              />
            )}
            {(engagement.data.challenges || []).length ? (
              <ul className="engagement-card-list" data-testid="badges-challenges-list">
                {engagement.data.challenges.map((challenge: any) => (
                  <li key={challenge.id} className="engagement-card">
                    <strong>{challenge.title}</strong>
                    <p>{challenge.description}</p>
                    <span className="status status-secondary">
                      {challenge.progress || 0} / {challenge.target_count}
                      {challenge.completed_at ? " · done" : ""}
                    </span>
                  </li>
                ))}
              </ul>
            ) : null}
          </>
        ) : null}
      </SettingsPanel>

      <SettingsPanel title="Requests" testId="settings-profile-requests">
        <p className="status status-secondary">
          Request path: <strong>{requestPath}</strong>
          {requestPath === "seerr" ? (
            <> · Seerr {seerrLinked ? "linked" : "not linked — re-sign in with Plex to refresh"}</>
          ) : null}
        </p>
      </SettingsPanel>

      {!user.plex_user_id ? (
        <SettingsPanel
          title="Link Plex"
          lead="Link Plex to count watches from the server. Confirm with your household password in the same step — the PIN poll never binds on its own."
          testId="settings-link-plex"
        >
          {!linkWaiting && !linkAuthorized ? (
            <button
              type="button"
              className="primary"
              data-testid="link-plex-start"
              disabled={linkBusy}
              onClick={handleStartLinkPlex}
            >
              {linkBusy ? "Starting…" : "Link Plex"}
            </button>
          ) : null}
          {linkWaiting ? (
            <p className="status status-secondary" data-testid="link-plex-waiting">
              Finish signing in with Plex
              {linkAuthUrl ? (
                <>
                  {" "}
                  <a href={linkAuthUrl} target="_blank" rel="noreferrer">
                    Open Plex
                  </a>
                </>
              ) : null}
              . This page waits until Plex authorizes — it does not attach yet.
              <button type="button" className="ghost" onClick={stopLinkWait}>
                Cancel
              </button>
            </p>
          ) : null}
          {linkAuthorized ? (
            <form onSubmit={handleConfirmLinkPlex} data-testid="link-plex-confirm">
              <label>
                <span>Confirm with your password</span>
                <input
                  type="password"
                  data-testid="link-plex-password"
                  value={linkPassword}
                  onChange={(event) => setLinkPassword(event.target.value)}
                  autoComplete="current-password"
                  required
                />
              </label>
              <button
                type="submit"
                className="primary"
                data-testid="link-plex-submit"
                disabled={linkBusy || !linkPassword}
              >
                {linkBusy ? "Linking…" : "Confirm and link Plex"}
              </button>
            </form>
          ) : null}
        </SettingsPanel>
      ) : (
        <SettingsPanel title="Plex" testId="settings-plex-linked">
          <p className="status status-secondary">
            Plex account linked. Watch history maps to this household member.
          </p>
        </SettingsPanel>
      )}

      {user.auth_method === "local" ? (
        <SettingsPanel
          title="Password"
          lead="Changing your password signs out every other device that is signed in as you."
          testId="settings-password"
        >
          <form className="settings-form" onSubmit={handleChangePassword}>
            <label>
              <span>Current password</span>
              <input
                type="password"
                data-testid="current-password-input"
                value={currentPassword}
                autoComplete="current-password"
                onChange={(event) => setCurrentPassword(event.target.value)}
                required
              />
            </label>
            <label>
              <span>New password</span>
              <input
                type="password"
                data-testid="new-password-input"
                value={newPassword}
                autoComplete="new-password"
                minLength={8}
                onChange={(event) => setNewPassword(event.target.value)}
                required
              />
            </label>
            <label>
              <span>Confirm new password</span>
              <input
                type="password"
                data-testid="confirm-password-input"
                value={confirmPassword}
                autoComplete="new-password"
                minLength={8}
                onChange={(event) => setConfirmPassword(event.target.value)}
                required
              />
            </label>
            <div className="settings-actions">
              <button type="submit" data-testid="change-password-submit" disabled={changingPassword}>
                {changingPassword ? "Changing…" : "Change password"}
              </button>
            </div>
          </form>
          {passwordStatus ? (
            <p
              className={`status ${passwordStatus.type === "error" ? "status-error" : ""}`}
              data-testid="password-status"
            >
              {passwordStatus.message}
            </p>
          ) : null}
        </SettingsPanel>
      ) : null}

      <SettingsPanel
        title="Sessions"
        lead="Sign out every other device signed in as you (phones, tablets, shared TVs). This device stays signed in."
        testId="settings-sessions"
      >
        <button
          type="button"
          className="ghost"
          data-testid="sign-out-everywhere"
          disabled={signingOutEverywhere}
          onClick={handleSignOutEverywhere}
        >
          {signingOutEverywhere ? "Signing out other devices…" : "Sign out everywhere else"}
        </button>
        {signOutEverywhereStatus ? (
          <p
            className={`status ${signOutEverywhereStatus.type === "error" ? "status-error" : ""}`}
            data-testid="sign-out-everywhere-status"
          >
            {signOutEverywhereStatus.message}
          </p>
        ) : null}
      </SettingsPanel>

      <div className="settings-actions">
        <button
          type="button"
          className="ghost"
          data-testid="settings-sign-out"
          onClick={handleSignOut}
        >
          Sign out
        </button>
      </div>
    </div>
  );
}
