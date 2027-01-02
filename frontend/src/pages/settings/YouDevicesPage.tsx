import { useEffect, useRef, useState, type FormEvent } from "react";
import {
  changePassword,
  setPassword,
  getAuthMe,
  linkPlexAccount,
  listLinkedAccounts,
  listMySignIns,
  listSendTargets,
  pollPlexPinLogin,
  unlinkLinkedAccount,
  signOutEverywhere,
  signOutMyBrowser,
  startPlexPinLogin,
  getFeatures,
  beginPasskeyRegister,
  finishPasskeyRegister,
  listMyPasskeys,
  deleteMyPasskey,
} from "../../api/client";
import { credentialToJson, passkeysSupported, publicKeyFromServer } from "../../lib/passkeys";
import AddDeviceSheet from "../../components/settings/AddDeviceSheet";
import SettingsPageHeader from "../../components/settings/SettingsPageHeader";
import SettingsPanel from "../../components/settings/SettingsPanel";
import KitRow from "../../components/kit/KitRow";
import { ActionError, EmptyState, PartError, Skeleton } from "../../components/states";
import { startPlexPinPoll } from "../../lib/plexPinPoll";
import { Link } from "react-router-dom";
import { sendTargetRows, type SendTarget } from "../../lib/sessionRemote";
import AppleTvPage from "./AppleTvPage";
import RoomsPage from "./RoomsPage";

type SignInRow = {
  id: string;
  label: string;
  first_seen: number;
  last_seen: number;
  this_one: boolean;
};

function formatSeen(stamp: number) {
  if (!stamp) return "";
  const date = new Date(stamp * 1000);
  if (Number.isNaN(date.getTime())) return "";
  return date.toLocaleString();
}

/** Sign-in & devices: how you sign in, browsers, Apple TVs, rooms. */
export default function YouDevicesPage() {
  const [user, setUser] = useState<any | null>(null);
  const [signIns, setSignIns] = useState<SignInRow[] | null>(null);
  const [signInError, setSignInError] = useState("");
  const [busyId, setBusyId] = useState("");
  const [passwordOpen, setPasswordOpen] = useState(false);
  const [currentPassword, setCurrentPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [passwordStatus, setPasswordStatus] = useState("");
  const [passwordError, setPasswordError] = useState("");
  const [changingPassword, setChangingPassword] = useState(false);
  const [signOutStatus, setSignOutStatus] = useState("");
  const [signOutError, setSignOutError] = useState("");
  const [signingOut, setSigningOut] = useState(false);
  const [linkBusy, setLinkBusy] = useState(false);
  const [linkWaiting, setLinkWaiting] = useState(false);
  const [linkAuthorized, setLinkAuthorized] = useState(false);
  const [linkPinId, setLinkPinId] = useState<any | null>(null);
  const [linkAuthUrl, setLinkAuthUrl] = useState("");
  const [linkPassword, setLinkPassword] = useState("");
  const [linkError, setLinkError] = useState("");
  const [linkStatus, setLinkStatus] = useState("");
  const [linkPollStop, setLinkPollStop] = useState<(() => void) | null>(null);
  const [links, setLinks] = useState<
    { provider: string; label: string; linked_as: string; has_token: boolean; purpose: string }[]
  >([]);
  const [linksReady, setLinksReady] = useState(false);
  const [linksError, setLinksError] = useState("");
  const [linksBusy, setLinksBusy] = useState(false);
  const [accountError, setAccountError] = useState("");
  const [unlinkBusy, setUnlinkBusy] = useState("");
  const [addDeviceOpen, setAddDeviceOpen] = useState(false);
  const [appCanAddDevice, setAppCanAddDevice] = useState(false);
  const [passkeysOn, setPasskeysOn] = useState(false);
  const [passkeys, setPasskeys] = useState<{ id: string; name: string; created_at: number }[]>([]);
  const [passkeyName, setPasskeyName] = useState("");
  const [passkeyNaming, setPasskeyNaming] = useState(false);
  const [passkeyBusy, setPasskeyBusy] = useState(false);
  const [passkeyError, setPasskeyError] = useState("");
  const [passkeyStatus, setPasskeyStatus] = useState("");
  const linksSeq = useRef(0);
  const accountSeq = useRef(0);
  const [accountBusy, setAccountBusy] = useState(false);
  const [otherScreens, setOtherScreens] = useState<SendTarget[] | null>(null);

  function loadAccount() {
    const seq = ++accountSeq.current;
    return getAuthMe()
      .then((payload) => {
        if (seq !== accountSeq.current) return;
        setUser(payload?.user || null);
        setAccountError(payload?.user ? "" : "Could not load your account. Try again.");
      })
      .catch((error: unknown) => {
        if (seq !== accountSeq.current) return;
        setUser(null);
        setAccountError(
          error instanceof Error && error.message
            ? error.message
            : "Could not load your account. Try again.",
        );
      })
      .finally(() => {
        if (seq === accountSeq.current) setAccountBusy(false);
      });
  }

  function loadLinks() {
    const seq = ++linksSeq.current;
    return listLinkedAccounts()
      .then((body) => {
        if (seq !== linksSeq.current) return;
        setLinks(Array.isArray(body?.items) ? body.items : []);
        setLinksReady(true);
        setLinksError("");
      })
      .catch((error: unknown) => {
        if (seq !== linksSeq.current) return;
        setLinksReady(false);
        setLinksError(
          error instanceof Error && error.message
            ? error.message
            : "Could not load linked accounts. Try again.",
        );
      })
      .finally(() => {
        if (seq === linksSeq.current) setLinksBusy(false);
      });
  }

  function loadSignIns() {
    return listMySignIns()
      .then((data) => {
        setSignIns(Array.isArray(data?.sign_ins) ? (data.sign_ins as SignInRow[]) : []);
        setSignInError("");
      })
      .catch((error: unknown) => {
        setSignIns([]);
        setSignInError(
          error instanceof Error && error.message
            ? error.message
            : "Could not load signed-in browsers.",
        );
      });
  }

  useEffect(() => {
    void loadAccount();
    getFeatures()
      .then((features) => {
        setAppCanAddDevice(Number(features?.capabilities?.app_door || 0) >= 1);
        const methods = Array.isArray(features?.auth_methods) ? features.auth_methods : [];
        const on = methods.includes("passkey");
        setPasskeysOn(on);
        if (on) {
          void listMyPasskeys()
            .then((body) => setPasskeys(Array.isArray(body?.passkeys) ? body.passkeys : []))
            .catch(() => setPasskeys([]));
        }
      })
      .catch(() => setAppCanAddDevice(false));
    void loadSignIns();
    void loadLinks();
    void listSendTargets()
      .then((payload) => setOtherScreens(sendTargetRows(payload).filter((row) => !row.own)))
      .catch(() => setOtherScreens([]));
    return () => {
      if (typeof linkPollStop === "function") linkPollStop();
    };
  }, []);

  async function handleChangePassword(event: FormEvent) {
    event.preventDefault();
    setPasswordStatus("");
    setPasswordError("");
    if (newPassword.length < 8) {
      setPasswordError("New password must be at least 8 characters.");
      return;
    }
    if (newPassword !== confirmPassword) {
      setPasswordError("New password and confirmation do not match.");
      return;
    }
    setChangingPassword(true);
    try {
      if (user?.has_password || user?.auth_method === "local") {
        await changePassword(currentPassword, newPassword);
        setPasswordStatus("Password changed. Every other signed-in device was signed out.");
      } else {
        await setPassword(newPassword);
        setUser((current: any) => (current ? { ...current, has_password: true } : current));
        setPasswordStatus("Password added. You can use it if Plex is turned off.");
      }
      setCurrentPassword("");
      setNewPassword("");
      setConfirmPassword("");
      setPasswordOpen(false);
    } catch (error: unknown) {
      setPasswordError(
        error instanceof Error && error.message ? error.message : "Could not change password.",
      );
    } finally {
      setChangingPassword(false);
    }
  }

  async function handleSignOutEverywhere() {
    setSignOutStatus("");
    setSignOutError("");
    setSigningOut(true);
    try {
      await signOutEverywhere();
      setSignOutStatus("Every other signed-in device was signed out. This device stays signed in.");
      await loadSignIns();
    } catch (error: unknown) {
      setSignOutError(
        error instanceof Error && error.message
          ? error.message
          : "Could not sign out other devices.",
      );
    } finally {
      setSigningOut(false);
    }
  }

  async function handleSignOutOne(id: string) {
    setBusyId(id);
    setSignInError("");
    try {
      await signOutMyBrowser(id);
      await loadSignIns();
    } catch (error: unknown) {
      setSignInError(
        error instanceof Error && error.message
          ? error.message
          : "Could not sign out that browser.",
      );
    } finally {
      setBusyId("");
    }
  }

  function stopLinkWait() {
    if (typeof linkPollStop === "function") linkPollStop();
    setLinkPollStop(null);
    setLinkWaiting(false);
    setLinkBusy(false);
  }

  async function handleStartLinkPlex() {
    setLinkBusy(true);
    setLinkError("");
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
      const stop = startPlexPinPoll({
        deadline: Date.now() + 15 * 60 * 1000,
        peek: true,
        poll: () => pollPlexPinLogin(pin.id, { peek: true }),
        onSuccess: () => {
          setLinkPollStop(null);
          setLinkAuthorized(true);
          setLinkWaiting(false);
          setLinkBusy(false);
        },
        onTimeout: () => {
          stopLinkWait();
          setLinkError("Plex sign-in timed out. Try again.");
        },
        onError: (error: unknown) => {
          stopLinkWait();
          setLinkError(
            error instanceof Error && error.message ? error.message : "Could not check Plex.",
          );
        },
      });
      setLinkPollStop(() => stop);
    } catch (error: unknown) {
      setLinkBusy(false);
      setLinkError(
        error instanceof Error && error.message ? error.message : "Could not start Plex linking.",
      );
    }
  }

  const accountReady = Boolean(user);
  const localPassword = user?.auth_method === "local" || Boolean(user?.has_password);
  const needsPassword = !accountReady || localPassword;

  async function handleConfirmLinkPlex(event: FormEvent) {
    event.preventDefault();
    if (!accountReady) {
      setLinkError("Wait until your account loads, then try again.");
      return;
    }
    if (!linkPinId || (needsPassword && !linkPassword)) {
      setLinkError("Enter your password to finish linking Plex.");
      return;
    }
    setLinkBusy(true);
    setLinkError("");
    try {
      const result = await linkPlexAccount({ pinId: linkPinId, password: linkPassword });
      accountSeq.current += 1;
      setUser(result.user);
      setAccountError("");
      setLinkAuthorized(false);
      setLinkPinId(null);
      setLinkAuthUrl("");
      setLinkPassword("");
      setLinkStatus("Plex is linked. Watch history can now map to this account.");
      await loadLinks();
    } catch (error: unknown) {
      setLinkError(
        error instanceof Error && error.message ? error.message : "Could not link Plex.",
      );
    } finally {
      setLinkBusy(false);
    }
  }

  const plexHasToken = links.some((item) => item.provider === "plex" && item.has_token);
  const plexMatched = Boolean(user?.plex_user_id || links.some((item) => item.provider === "plex"));

  return (
    <div className="settings-stack" data-testid="settings-devices">
      <SettingsPageHeader title="Sign-in & devices" testId="settings-devices-header">
        How you sign in, the browsers that are signed in, Apple TVs, and rooms.
      </SettingsPageHeader>
      {appCanAddDevice ? (
        <p>
          <button
            type="button"
            className="primary"
            data-testid="settings-add-device"
            onClick={() => setAddDeviceOpen(true)}
          >
            Add a device
          </button>
        </p>
      ) : null}
      {addDeviceOpen ? <AddDeviceSheet onClose={() => setAddDeviceOpen(false)} /> : null}

      <SettingsPanel
        title="Linked accounts"
        testId="settings-linked-accounts"
        lead="not ways to sign in"
      >
        {linksError ? (
          <>
            <ActionError message={linksError} testId="settings-linked-load" />
            <button
              type="button"
              className="ghost"
              data-testid="settings-linked-retry"
              disabled={linksBusy}
              onClick={() => {
                setLinksBusy(true);
                void loadLinks();
              }}
            >
              {linksBusy ? "Trying…" : "Try again"}
            </button>
          </>
        ) : !linksReady ? (
          <p className="status status-secondary">Checking linked accounts…</p>
        ) : links.length === 0 ? (
          <p className="status status-secondary" data-testid="settings-linked-none">
            Nothing linked yet.
          </p>
        ) : (
          links.map((item) => (
            <KitRow
              key={item.provider}
              title={`${item.label} · ${item.linked_as}`}
              description={item.purpose}
              testId={`settings-linked-${item.provider}`}
            >
              {item.provider === "plex" && item.has_token ? (
                <button
                  type="button"
                  className="ghost"
                  data-testid="settings-unlink-plex"
                  disabled={unlinkBusy === item.provider}
                  onClick={() => {
                    setUnlinkBusy(item.provider);
                    void unlinkLinkedAccount(item.provider)
                      .then(() => loadLinks())
                      .finally(() => setUnlinkBusy(""));
                  }}
                >
                  Unlink
                </button>
              ) : (
                <span data-testid={`settings-linked-state-${item.provider}`}>linked</span>
              )}
            </KitRow>
          ))
        )}
        <p className="status status-secondary" data-testid="settings-unlink-note">
          Unlinking removes the saved token from this server.
        </p>
      </SettingsPanel>

      <SettingsPanel title="How you sign in" testId="settings-how-you-sign-in">
        {passkeysOn ? (
          <div data-testid="settings-passkeys">
            <KitRow
              title="Passkeys"
              description="Face ID, Touch ID or a security key. The quickest way back in."
              testId="settings-passkeys-row"
            >
              <button
                type="button"
                className="primary"
                data-testid="add-passkey"
                disabled={passkeyBusy}
                onClick={() => {
                  setPasskeyNaming(true);
                  setPasskeyError("");
                  setPasskeyStatus("");
                }}
              >
                Add a passkey
              </button>
            </KitRow>
            {passkeys.map((item) => (
              <KitRow
                key={item.id}
                title={item.name}
                description={
                  item.created_at
                    ? `Added ${new Date(item.created_at * 1000).toLocaleDateString()}`
                    : "Added"
                }
                testId={`settings-passkey-${item.id}`}
              >
                <button
                  type="button"
                  className="ghost"
                  data-testid={`remove-passkey-${item.id}`}
                  onClick={() => {
                    void deleteMyPasskey(item.id).then(() =>
                      listMyPasskeys().then((body) =>
                        setPasskeys(Array.isArray(body?.passkeys) ? body.passkeys : []),
                      ),
                    );
                  }}
                >
                  Remove
                </button>
              </KitRow>
            ))}
            {passkeyNaming ? (
              <form
                data-testid="name-passkey-form"
                onSubmit={(event) => {
                  event.preventDefault();
                  if (!passkeysSupported()) {
                    setPasskeyError("This browser can't add a passkey.");
                    return;
                  }
                  setPasskeyBusy(true);
                  setPasskeyError("");
                  void beginPasskeyRegister()
                    .then(async (began) => {
                      const created = (await navigator.credentials.create({
                        publicKey: publicKeyFromServer(began.publicKey),
                      })) as PublicKeyCredential | null;
                      if (!created)
                        throw new Error("That didn't finish. Nothing was saved; try again.");
                      await finishPasskeyRegister(
                        String(began.challenge_id),
                        credentialToJson(created),
                        passkeyName.trim() || "Passkey",
                      );
                      const body = await listMyPasskeys();
                      setPasskeys(Array.isArray(body?.passkeys) ? body.passkeys : []);
                      setPasskeyNaming(false);
                      setPasskeyName("");
                      setPasskeyStatus("Passkey added. Next time, sign in with a glance.");
                    })
                    .catch(() => {
                      setPasskeyError("That didn't finish. Nothing was saved; try again.");
                    })
                    .finally(() => setPasskeyBusy(false));
                }}
              >
                <label>
                  <span>Name this passkey</span>
                  <input
                    data-testid="passkey-name"
                    value={passkeyName}
                    onChange={(event) => setPasskeyName(event.target.value)}
                    placeholder="This phone"
                  />
                </label>
                <p className="status status-secondary">So you know which one to remove later.</p>
                <button type="submit" className="primary" disabled={passkeyBusy}>
                  Continue
                </button>
              </form>
            ) : null}
            {passkeyStatus ? (
              <p className="status" data-testid="passkey-status">
                {passkeyStatus}
              </p>
            ) : null}
            {passkeyError ? <ActionError message={passkeyError} testId="passkey-fail" /> : null}
          </div>
        ) : null}
        <div data-testid="settings-link-plex">
          <KitRow
            title="Plex"
            description={
              plexHasToken
                ? "Connected. Watchlist sync can use this account."
                : plexMatched
                  ? "Matched. Connect Plex if you want your watchlist."
                  : "Not linked yet."
            }
            testId="settings-plex-row"
          >
            {linksError ? (
              <button
                type="button"
                className="ghost"
                data-testid="settings-plex-retry"
                disabled={linksBusy}
                onClick={() => {
                  setLinksBusy(true);
                  void loadLinks();
                }}
              >
                {linksBusy ? "Trying…" : "Try again"}
              </button>
            ) : !linksReady ? (
              <span data-testid="settings-plex-checking">Checking…</span>
            ) : plexHasToken ? (
              <span data-testid="settings-plex-linked">Linked</span>
            ) : (
              <button
                type="button"
                className="primary"
                data-testid="link-plex-start"
                disabled={linkBusy}
                onClick={() => void handleStartLinkPlex()}
              >
                {linkBusy ? "Starting…" : "Link Plex"}
              </button>
            )}
          </KitRow>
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
              .
              <button type="button" className="ghost" onClick={stopLinkWait}>
                Cancel
              </button>
            </p>
          ) : null}
          {linkAuthorized ? (
            <form onSubmit={handleConfirmLinkPlex} data-testid="link-plex-confirm">
              {accountError ? (
                <>
                  <ActionError message={accountError} testId="link-plex-account-load" />
                  <button
                    type="button"
                    className="ghost"
                    data-testid="link-plex-account-retry"
                    disabled={accountBusy}
                    onClick={() => {
                      setAccountBusy(true);
                      void loadAccount();
                    }}
                  >
                    {accountBusy ? "Trying…" : "Try again"}
                  </button>
                </>
              ) : !accountReady ? (
                <p className="status status-secondary">Checking your account…</p>
              ) : needsPassword ? (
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
              ) : (
                <p className="status status-secondary">
                  Confirm to save this Plex token for your watchlist.
                </p>
              )}
              <button
                type="submit"
                className="primary"
                data-testid="link-plex-submit"
                disabled={linkBusy || !accountReady || (needsPassword && !linkPassword)}
              >
                {linkBusy ? "Linking…" : "Confirm and link Plex"}
              </button>
            </form>
          ) : null}
          {linkError ? <ActionError message={linkError} testId="link-plex-error" /> : null}
          {linkStatus ? (
            <p className="status" data-testid="link-plex-status">
              {linkStatus}
            </p>
          ) : null}
        </div>

        <KitRow
          title="Password"
          description={
            user?.has_password || user?.auth_method === "local"
              ? "Changing it signs out every other device."
              : "Add a password so you can still sign in if Plex is turned off."
          }
          testId="settings-password"
        >
          {user?.has_password || user?.auth_method === "local" ? (
            <button
              type="button"
              className="ghost"
              data-testid="password-open"
              onClick={() => setPasswordOpen(true)}
            >
              Change password
            </button>
          ) : (
            <button
              type="button"
              className="ghost"
              data-testid="password-add"
              onClick={() => setPasswordOpen(true)}
            >
              Add a password
            </button>
          )}
        </KitRow>
        {passwordStatus ? (
          <p className="status" data-testid="password-status">
            {passwordStatus}
          </p>
        ) : null}

        <KitRow
          title="Sign-in code"
          description="A code always works if you need to sign in on a new screen."
          testId="settings-sign-in-code"
        >
          <span>Always on</span>
        </KitRow>
      </SettingsPanel>

      {passwordOpen ? (
        <div
          className="you-password-sheet"
          role="dialog"
          aria-modal="true"
          aria-labelledby="password-sheet-title"
          data-testid="password-sheet"
        >
          <form className="you-password-sheet-card settings-form" onSubmit={handleChangePassword}>
            <h2 id="password-sheet-title">
              {user?.has_password || user?.auth_method === "local"
                ? "Change password"
                : "Add a password"}
            </h2>
            {user?.has_password || user?.auth_method === "local" ? (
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
            ) : null}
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
            {passwordError ? <ActionError message={passwordError} testId="password-error" /> : null}
            <div className="settings-actions">
              <button
                type="submit"
                data-testid="change-password-submit"
                disabled={changingPassword}
              >
                {changingPassword ? "Changing…" : "Change password"}
              </button>
              <button
                type="button"
                className="ghost"
                data-testid="password-sheet-close"
                onClick={() => setPasswordOpen(false)}
              >
                Cancel
              </button>
            </div>
          </form>
        </div>
      ) : null}

      <SettingsPanel
        title="Browsers signed in"
        lead="This browser is marked. You can sign out another one."
        testId="settings-sign-ins"
      >
        {signIns === null ? (
          <Skeleton kind="row" count={2} testId="sign-ins-loading" label="Loading browsers" />
        ) : null}
        {signInError ? (
          <PartError
            cause={signInError}
            onRetry={() => void loadSignIns()}
            testId="sign-ins-error"
          />
        ) : null}
        {signIns && signIns.length === 0 && !signInError ? (
          <EmptyState
            title="No other browser is listed."
            body="This sign-in will show here after the server records it."
            testId="sign-ins-empty"
          />
        ) : null}
        {(signIns || []).map((row) => (
          <div key={row.id} className="you-browser-row" data-testid={`sign-in-${row.id}`}>
            <div>
              <strong>{row.label || "A browser"}</strong>
              {row.this_one ? <span data-testid="sign-in-this-one"> · this one</span> : null}
              <p className="kit-row-desc">{formatSeen(row.last_seen)}</p>
            </div>
            {row.this_one ? null : (
              <button
                type="button"
                className="ghost"
                data-testid={`sign-in-out-${row.id}`}
                disabled={busyId === row.id}
                onClick={() => void handleSignOutOne(row.id)}
              >
                Sign out
              </button>
            )}
          </div>
        ))}
      </SettingsPanel>

      <AppleTvPage />
      <RoomsPage />

      <SettingsPanel
        title="Other screens at home"
        lead="Screens other people set up. You can send a title. You cannot see what they last used, and you cannot remove them."
        testId="other-screens"
      >
        {otherScreens === null ? (
          <Skeleton kind="row" count={2} testId="other-screens-loading" label="Loading other screens" />
        ) : null}
        {otherScreens && otherScreens.length === 0 ? (
          <EmptyState
            title="No other screens are signed in."
            body="When someone else sets up a shared screen, it shows here."
            testId="other-screens-none"
          />
        ) : null}
        {(otherScreens || []).map((row) => (
          <div key={row.id} className="other-screens-row" data-testid={`other-screen-${row.id}`}>
            <div>
              <strong>{row.label}</strong>
              <p className="kit-row-desc">{row.kind === "tv" ? "Shared screen" : row.kind}</p>
            </div>
            <Link to="/library" data-testid={`other-screen-send-${row.id}`}>
              Send a title
            </Link>
          </div>
        ))}
      </SettingsPanel>

      <SettingsPanel
        title="Sign out everywhere"
        lead="Sign out every other device signed in as you. This device stays signed in."
        testId="settings-sessions"
      >
        <button
          type="button"
          className="ghost"
          data-testid="sign-out-everywhere"
          disabled={signingOut}
          onClick={() => void handleSignOutEverywhere()}
        >
          {signingOut ? "Signing out other devices…" : "Sign out everywhere else"}
        </button>
        {signOutError ? (
          <ActionError message={signOutError} testId="sign-out-everywhere-error" />
        ) : null}
        {signOutStatus ? (
          <p className="status" data-testid="sign-out-everywhere-status">
            {signOutStatus}
          </p>
        ) : null}
      </SettingsPanel>
    </div>
  );
}
