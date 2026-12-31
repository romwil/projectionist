import { useEffect, useRef, useState } from "react";
import { Link, Navigate, useLocation } from "react-router-dom";
import {
  getAuthMe,
  getCurators,
  getEngagementSummary,
  getMyProfile,
  getPersona,
  getYearInReview,
  patchAuthMe,
  uploadAuthAvatar,
  type CuratorsRosterResponse,
} from "../../api/client";
import SettingsPageHeader from "../../components/settings/SettingsPageHeader";
import { ActionError, EmptyState, PartError, Skeleton } from "../../components/states";
import SettingsPanel from "../../components/settings/SettingsPanel";
import KitRow from "../../components/kit/KitRow";
import { resolveProfileCuratorView } from "../../lib/curatorSettings";
import { toast } from "../../lib/toast";
import { householdPlaybackRedirect } from "../../lib/householdPlaybackRedirect.js";
import WeatherLocationPicker from "../../components/weather/WeatherLocationPicker";
import UserAvatar from "../../components/UserAvatar";
import { signOut } from "../../lib/signOut.js";
import {
  applyUiFontSize,
  applyUiTheme,
  normalizeUiFontSize,
  normalizeUiTheme,
} from "../../lib/uiPrefs.js";

type ProfileSummary = {
  year?: number;
  films?: number;
  episodes?: number;
  hours?: number;
  top_genre?: string | null;
  recent_titles?: Array<{
    rating_key?: string;
    title?: string;
    media_type?: string;
    year?: number;
  }>;
  badges?: number;
  curator_note?: string;
  member_since?: number | null;
  youth_limit?: string | null;
};

function formatMemberSince(stamp: number | null | undefined) {
  const value = Number(stamp || 0);
  if (!value) return "";
  const date = new Date(value * 1000);
  if (Number.isNaN(date.getTime())) return "";
  return date.toLocaleDateString(undefined, { year: "numeric", month: "long" });
}

export default function ProfilePage() {
  const location = useLocation();
  const [user, setUser] = useState<any | null>(null);
  const [preferredName, setPreferredName] = useState("");
  const [status, setStatus] = useState<any | null>(null);
  const [saving, setSaving] = useState(false);
  const [uploadingAvatar, setUploadingAvatar] = useState(false);
  const [avatarBust, setAvatarBust] = useState("");
  const avatarInputRef = useRef<HTMLInputElement | null>(null);
  const [engagement, setEngagement] = useState<any>({ loading: true, data: null, error: "" });
  const [curator, setCurator] = useState<{
    curator_name?: string;
    persona_identity?: string;
  } | null>(null);
  const [curatorRoster, setCuratorRoster] = useState<CuratorsRosterResponse | null>(null);
  const [summary, setSummary] = useState<{
    loading: boolean;
    data: ProfileSummary | null;
    error: string;
  }>({
    loading: true,
    data: null,
    error: "",
  });
  const [yearReady, setYearReady] = useState(false);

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
        applyUiFontSize(normalizeUiFontSize(next?.ui_font_size));
        applyUiTheme(normalizeUiTheme(next?.ui_theme));
      })
      .catch(() => setUser(null));
    getMyProfile()
      .then((data) => {
        const next = (data || {}) as ProfileSummary;
        setSummary({ loading: false, data: next, error: "" });
        const year = Number(next.year || new Date().getUTCFullYear()) - 1;
        if (year > 2000) {
          getYearInReview(year)
            .then(() => setYearReady(true))
            .catch(() => setYearReady(false));
        }
      })
      .catch((err) =>
        setSummary({
          loading: false,
          data: null,
          error: (err as { message?: string }).message || "Could not load your year.",
        }),
      );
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

  useEffect(() => {
    if (typeof window === "undefined" || window.location.hash !== "#badges") return;
    const el = document.getElementById("badges");
    if (el && typeof el.scrollIntoView === "function") el.scrollIntoView();
  }, [engagement.loading]);

  async function savePreferredName() {
    const next = preferredName.trim();
    if (!user || next === String(user.preferred_name || "").trim()) return;
    setSaving(true);
    try {
      const result = await patchAuthMe({ preferred_name: next });
      setUser(result.user);
      setPreferredName(result.user?.preferred_name || "");
      toast({
        id: "settings-saved",
        text: "Saved",
        tone: "success",
        testId: "settings-saved-toast",
      });
    } catch (error: unknown) {
      toast({
        text: (error as { message?: string }).message || "Could not save your name.",
        tone: "error",
      });
    } finally {
      setSaving(false);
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
      setStatus({
        type: "error",
        message: (error as { message?: string }).message || "Could not upload photo.",
      });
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
  const profileCurator = resolveProfileCuratorView({
    user,
    roster: curatorRoster,
    householdPersona: curator,
  });
  const curatorNote = String(summary.data?.curator_note || "").trim() || profileCurator.note;
  const memberSince = formatMemberSince(summary.data?.member_since);
  const films = Number(summary.data?.films || 0);
  const episodes = Number(summary.data?.episodes || 0);
  const hours = Number(summary.data?.hours || 0);
  const emptyYear = !summary.loading && !summary.error && films + episodes === 0;
  const lately = summary.data?.recent_titles || [];
  const youthLimit = String(summary.data?.youth_limit || "").trim();

  return (
    <div className="settings-stack" data-testid="settings-profile">
      <SettingsPageHeader title="Profile" testId="settings-profile-header">
        Your picture, your year, and the curator who knows you.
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
                <p className="profile-identity-name">{user.preferred_name || user.display_name}</p>
                <p className="kit-row-desc">
                  {roleLabel}
                  {memberSince ? ` · Member since ${memberSince}` : ""}
                </p>
                {user.is_youth ? (
                  <p className="kit-row-desc" data-testid="youth-mode-badge">
                    Youth mode · the owner can review curator notes saved since Youth mode started.
                    Older memory stays private.
                  </p>
                ) : null}
                {user.is_youth && youthLimit ? (
                  <p className="kit-row-desc" data-testid="profile-youth-limit">
                    Your household allows titles up to {youthLimit}.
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
                disabled={saving}
                onChange={(event) => setPreferredName(event.target.value)}
                onBlur={() => void savePreferredName()}
                onKeyDown={(event) => {
                  if (event.key === "Enter") (event.target as HTMLInputElement).blur();
                }}
              />
            </KitRow>
          </section>

          <SettingsPanel
            title="Home town"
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

          <SettingsPanel title="This year so far" testId="profile-year-strip">
            {summary.loading ? (
              <Skeleton
                kind="line"
                count={2}
                testId="profile-year-loading"
                label="Loading this year"
              />
            ) : null}
            {summary.error ? (
              <PartError
                cause={summary.error}
                onRetry={() => window.location.reload()}
                testId="profile-year-error"
              />
            ) : null}
            {emptyYear ? (
              <EmptyState
                title="Your first film starts the count."
                body="Films, episodes and hours show here after you finish something."
                testId="profile-year-empty"
              />
            ) : null}
            {!summary.loading && !summary.error && !emptyYear ? (
              <ul className="profile-year-stats" data-testid="profile-year-stats">
                <li>
                  <strong>{films}</strong>
                  <span>Films</span>
                </li>
                <li>
                  <strong>{episodes}</strong>
                  <span>Episodes</span>
                </li>
                <li>
                  <strong>{hours}</strong>
                  <span>Hours</span>
                </li>
                {summary.data?.top_genre ? (
                  <li>
                    <strong>{summary.data.top_genre}</strong>
                    <span>Top genre</span>
                  </li>
                ) : null}
              </ul>
            ) : null}
          </SettingsPanel>

          <SettingsPanel title="Lately" lead="The last seven days." testId="profile-lately">
            {summary.loading ? (
              <Skeleton
                kind="row"
                count={3}
                testId="profile-lately-loading"
                label="Loading lately"
              />
            ) : null}
            {!summary.loading && lately.length === 0 ? (
              <EmptyState
                title="Nothing finished this week."
                body="Titles you finish show up here."
                testId="profile-lately-empty"
              />
            ) : null}
            {lately.length ? (
              <ul className="profile-lately-list" data-testid="profile-lately-list">
                {lately.map((item) => (
                  <li key={String(item.rating_key || item.title)}>
                    {item.title || "A title"}
                    {item.year ? ` · ${item.year}` : ""}
                  </li>
                ))}
              </ul>
            ) : null}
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
            <p className="profile-curator-note">{curatorNote}</p>
            {user.is_youth ? null : (
              <Link
                to="/settings/curator"
                className="ghost profile-curator-change"
                data-testid="profile-curator-change"
              >
                Change curator
              </Link>
            )}
          </section>

          {yearReady ? (
            <section className="kit-card" data-testid="profile-year-in-review">
              <p className="profile-aside-label">Year in review</p>
              <p className="kit-row-desc">Your reel from last year is ready.</p>
              <Link
                to="/year-in-review"
                className="ghost"
                data-testid="profile-year-in-review-open"
              >
                Open Year in review
              </Link>
            </section>
          ) : null}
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
        title="Badges"
        lead="Milestones from rating what you watch and finishing curated paths."
        testId="settings-badges"
      >
        {engagement.loading ? (
          <Skeleton kind="row" count={3} testId="profile-badges-loading" label="Loading badges" />
        ) : null}
        {engagement.error ? (
          <ActionError message={engagement.error} testId="profile-badges-error" />
        ) : null}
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

      <div className="settings-actions">
        <button
          type="button"
          className="ghost"
          data-testid="settings-sign-out"
          onClick={() => void signOut()}
        >
          Sign out
        </button>
      </div>
    </div>
  );
}
