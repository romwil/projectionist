import OwnerCodeModeField from "../../components/ownerCode/OwnerCodeModeField";
import SignInMethodsPanel from "../../components/admin/SignInMethodsPanel";
import { Link } from "react-router-dom";
import AdminStatusStrip from "../../components/admin/AdminStatusStrip";
import InlineAlert from "../../components/InlineAlert";
import MembersTable from "./MembersTable";

/**
 * Admin Household section — multi-user login toggles + user management.
 * Extracted from ConfigPage (H1/M8 incremental carve after LiveChannelsSection).
 */

type SettingsBag = any; // ConfigPage settings blob until Wave 4

type ActionAlert = {
  area?: string;
  type?: string;
  message?: string;
  block?: string;
  details?: unknown;
} | null;

type SetActionFeedback = (
  area: string,
  type?: string,
  message?: string,
  options?: Record<string, unknown>,
) => void;

type PersistSettings = (patch: Record<string, unknown>) => Promise<unknown> | unknown;

type CertifiedBadgeComponent = React.ComponentType<{
  certified?: boolean;
  testing?: boolean;
  serviceId?: string;
}>;

/** Props for HouseholdSection. */
type HouseholdSectionProps = { [key: string]: any }; // Admin section bags until Wave 4

export default function HouseholdSection({
  part = "all",
  settings,
  featureFlags,
  persistSettings,
  updateFeatureFlags,
  updateAuthSettings,
  updateYouthSettings,
  managedUsers,
  usersLoading,
  actionAlert,
  setActionFeedback,
  handleUserRoleChange,
  handleUserDisableToggle,
  handleYouthModeToggle,
  handleAutoconfirmAddsToggle,
  handleUserRemove,
  handleUserSyncSeerr,
  handleUserResetPassword,
}: HouseholdSectionProps) {
  const canManage =
    featureFlags?.user?.role === "owner" || !featureFlags?.features?.multi_user_enabled;
  const showMembers = part !== "sign-in";
  const showSignIn = part !== "members";
  const memberCount = Array.isArray(managedUsers) ? managedUsers.length : 0;
  const signInOn = Boolean(settings?.features?.multi_user_enabled);
  return (
    <>
      {showMembers ? (
        <AdminStatusStrip testId="people-members-status">
          {`${memberCount} household ${memberCount === 1 ? "member" : "members"}. Sign-in is ${signInOn ? "on" : "off"}.`}
        </AdminStatusStrip>
      ) : null}
      {showMembers && canManage ? (
        <MembersTable
          managedUsers={managedUsers || []}
          usersLoading={Boolean(usersLoading)}
          selfId={featureFlags?.user?.id}
          youthRating={settings?.youth?.max_content_rating || "PG-13"}
          alert={actionAlert?.area === "users" ? actionAlert : null}
          handlers={{
            handleUserRoleChange,
            handleUserDisableToggle,
            handleYouthModeToggle,
            handleAutoconfirmAddsToggle,
            handleUserRemove,
            handleUserSyncSeerr,
            handleUserResetPassword,
          }}
        />
      ) : null}
      {showMembers ? (
        <p className="wizard-note">
          Sign-in methods live on <Link to="/admin/people/sign-in">People → Sign-in</Link>. Youth
          rules live on <Link to="/admin/people/youth">People → Youth</Link>. Invites live on{" "}
          <Link to="/admin/people/invites">People → Invites &amp; requests</Link>.
        </p>
      ) : null}
      {showSignIn ? (
        <section className="config-section" data-testid="multi-user-settings">
          <AdminStatusStrip testId="people-sign-in-status">
            {signInOn
              ? "Household sign-in is on. Members sign in before they see the library."
              : "Household sign-in is off. Anyone who can reach the server is the owner."}
          </AdminStatusStrip>
          <h2>Sign-in</h2>
          <p className="wizard-note">
            When this is on, people open Projectionist via <strong>Sign in with Plex</strong>{" "}
            (plex.tv PIN / link on the login page). Sign in from this browser right after you save:
            only this browser can claim the owner account, so a neighbor on your network can't.
            Later accounts join via an invite link from{" "}
            <strong>People → Invites &amp; requests</strong> (invite-only by default). This is
            separate from the Plex <em>server</em> token used for library sync.
          </p>
          <label className="config-toggle" data-testid="multi-user-enabled-toggle">
            <input
              type="checkbox"
              checked={Boolean(settings?.features?.multi_user_enabled)}
              onChange={(event) => {
                const enabled = event.target.checked;
                const nextAuthMode = enabled ? "plex" : "disabled";
                updateFeatureFlags({ multi_user_enabled: enabled });
                updateAuthSettings({ mode: nextAuthMode, plex_login_enabled: true });
                persistSettings({
                  features: { ...(settings.features || {}), multi_user_enabled: enabled },
                  auth: {
                    ...(settings.auth || {}),
                    mode: nextAuthMode,
                    plex_login_enabled: true,
                  },
                })
                  .then(() =>
                    setActionFeedback?.(
                      "multi-user",
                      "success",
                      enabled
                        ? "Household login enabled. Members use Sign in with Plex (PIN) on the login page."
                        : "Household login disabled.",
                    ),
                  )
                  .catch((error: any) =>
                    setActionFeedback?.(
                      "multi-user",
                      "error",
                      (error as { message?: string }).message,
                    ),
                  );
              }}
            />
            <span>Require Plex sign-in for the app</span>
          </label>
          {settings?.features?.multi_user_enabled ? null : (
            <p className="wizard-note" data-testid="single-owner-lan-warning">
              Household login is off, so this network is trusted: anyone who can reach the server is
              the owner. Turn sign-in on unless that is what you want.
            </p>
          )}
          {settings?.features?.multi_user_enabled ? (
            <>
              <p className="wizard-note">
                Who may join is set on{" "}
                <Link to="/admin/people/invites">People → Invites &amp; requests</Link>. What the
                curator may change is set on{" "}
                <Link to="/admin/people/curators">People → Curators</Link>.
              </p>
              <div className="service-fields">
                <label>
                  <span>Sign-in method</span>
                  <select
                    data-testid="auth-mode-select"
                    value={settings?.auth?.mode || "plex"}
                    onChange={(event) => {
                      const mode = event.target.value;
                      updateAuthSettings({ mode });
                      persistSettings({
                        auth: { ...(settings.auth || {}), mode },
                      }).catch((error: any) =>
                        setActionFeedback?.(
                          "multi-user",
                          "error",
                          (error as { message?: string }).message,
                        ),
                      );
                    }}
                  >
                    <option value="plex">Plex (recommended)</option>
                    <option value="disabled">Off</option>
                    <option value="oidc" disabled>
                      Other providers
                    </option>
                    <option value="local" disabled>
                      Local accounts
                    </option>
                  </select>
                </label>
                <label className="config-toggle" data-testid="passkeys-enabled-toggle">
                  <input
                    type="checkbox"
                    checked={settings?.auth?.passkeys_enabled !== false}
                    onChange={(event) => {
                      const enabled = event.target.checked;
                      updateAuthSettings({ passkeys_enabled: enabled });
                      persistSettings({
                        auth: { ...(settings.auth || {}), passkeys_enabled: enabled },
                      }).catch((error: any) =>
                        setActionFeedback?.(
                          "multi-user",
                          "error",
                          (error as { message?: string }).message,
                        ),
                      );
                    }}
                  />
                  <span>Passkeys. Recommended for everyone.</span>
                </label>
                <label className="config-toggle" data-testid="plex-login-enabled-toggle">
                  <input
                    type="checkbox"
                    checked={settings?.auth?.plex_login_enabled !== false}
                    onChange={(event) => {
                      const enabled = event.target.checked;
                      updateAuthSettings({ plex_login_enabled: enabled });
                      persistSettings({
                        auth: { ...(settings.auth || {}), plex_login_enabled: enabled },
                      }).catch((error: any) => {
                        updateAuthSettings({ plex_login_enabled: !enabled });
                        setActionFeedback?.(
                          "multi-user",
                          "error",
                          (error as { message?: string }).message,
                        );
                      });
                    }}
                  />
                  <span>Allow Sign in with Plex (PIN)</span>
                </label>
                <SignInMethodsPanel />
                <p className="wizard-note field-help">
                  Household members sign in with Plex on the login page. New people join with an
                  invite link from People → Invites &amp; requests.
                </p>
                <label className="config-toggle" data-testid="require-totp-toggle">
                  <input
                    type="checkbox"
                    checked={Boolean(settings?.auth?.require_totp)}
                    onChange={(event) => {
                      const enabled = event.target.checked;
                      updateAuthSettings({ require_totp: enabled });
                      persistSettings({
                        auth: { ...(settings.auth || {}), require_totp: enabled },
                      }).catch((error: any) =>
                        setActionFeedback?.(
                          "multi-user",
                          "error",
                          (error as { message?: string }).message,
                        ),
                      );
                    }}
                  />
                  <span>Require a sign-in code for every password</span>
                </label>
                <p className="wizard-note field-help">
                  An owner who uses a password already needs a sign-in code. Turn this on to ask
                  every member for one too. Plex and SSO sign-ins are set below.
                </p>
                <OwnerCodeModeField />
              </div>
              {featureFlags?.user?.role === "owner" ||
              !featureFlags?.features?.multi_user_enabled ? (
                <div className="user-management-feedback">
                  {actionAlert?.area === "multi-user" ? (
                    <InlineAlert
                      type={actionAlert.type}
                      message={actionAlert.message}
                      testId="multi-user-alert"
                    />
                  ) : null}
                </div>
              ) : (
                <p className="wizard-note">Sign in as owner to manage household users.</p>
              )}
              <p className="wizard-note" data-testid="youth-rules-link">
                Youth rating, memory, and chat live on{" "}
                <Link to="/admin/people/youth">People → Youth</Link>.
              </p>
            </>
          ) : null}
        </section>
      ) : null}
    </>
  );
}
