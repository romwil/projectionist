import { useEffect, useRef, useState } from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";
import {
  createAccessRequest,
  formatApiError,
  getAuthMe,
  getFeatures,
  beginPasskeyLogin,
  finishNativeSheet,
  finishPasskeyLogin,
  loginWithLocal,
  pollPlexPinLogin,
  startOidcLogin,
  startPlexPinLogin,
} from "../api/client";
import { credentialToJson, passkeysSupported, requestKeyFromServer } from "../lib/passkeys";
import BrandLamp from "../components/BrandLamp";
import AuthHostStrip from "../components/auth/AuthHostStrip";
import ProjectorIllustration from "../components/brand/ProjectorIllustration";
import { InlineBusy } from "../components/states";
import { applyUiTheme, loadStoredUiTheme } from "../lib/uiPrefs";
import { resolveDefaultHome } from "../lib/defaultHome";
import {
  hasDeviceCodeSignIn,
  loginDoorDecision,
  parseInviteInput,
  resolveSafeNextPath,
  resolveSignInMethods,
  shouldExpandLocalForm,
  signInSubtitle,
} from "../lib/loginScreen";
import { startPlexPinPoll } from "../lib/plexPinPoll";
import { getOwnerCodeStep, ownerCodeStepFrom, type OwnerCodeStep } from "../api/ownerCode";
import OwnerCodeStepPanel from "../components/ownerCode/OwnerCodeStep";
import {
  nativeSheetDone,
  nativeSheetSearch,
  nativeSheetTitle,
  readNativeSheet,
} from "../lib/nativeSheet";

const PIN_TIMEOUT_MS = 15 * 60 * 1000;

export default function LoginPage() {
  const navigate = useNavigate();
  const location = useLocation();
  const [features, setFeatures] = useState<any | null>(null);
  const [loading, setLoading] = useState(false);
  const [waitingForPlex, setWaitingForPlex] = useState(false);
  const [authUrl, setAuthUrl] = useState("");
  const [error, setError] = useState("");
  const pollRef = useRef<any>(null);
  const popupRef = useRef<any>(null);

  // Plex or SSO worked and the owner's code is still to come.
  const [ownerStep, setOwnerStep] = useState<OwnerCodeStep | null>(null);

  const [showLocal, setShowLocal] = useState(false);
  const [localUsername, setLocalUsername] = useState("");
  const [localPassword, setLocalPassword] = useState("");
  const [signInCode, setSignInCode] = useState("");
  // Stays once asked for, so a wrong code can be corrected.
  const [codeAsked, setCodeAsked] = useState(false);
  const [signInSetup, setSignInSetup] = useState<{
    secret: string;
    recoveryCodes: string[];
  } | null>(null);

  const [showInvite, setShowInvite] = useState(false);
  const [inviteValue, setInviteValue] = useState("");
  const nativeSheet = readNativeSheet(location.search);
  const [sheetDone, setSheetDone] = useState(false);
  const [inviteError, setInviteError] = useState("");

  const [requestName, setRequestName] = useState("");
  const [requestEmail, setRequestEmail] = useState("");
  const [requestMessage, setRequestMessage] = useState("");
  const [organizationUrl, setOrganizationUrl] = useState("");
  const [requestStatus, setRequestStatus] = useState<any | null>(null);
  const [requestBusy, setRequestBusy] = useState(false);
  const [showRequest, setShowRequest] = useState(false);

  const primaryActionRef = useRef<HTMLButtonElement | null>(null);
  const usernameRef = useRef<HTMLInputElement | null>(null);
  const passwordRef = useRef<HTMLInputElement | null>(null);
  const inviteInputRef = useRef<HTMLInputElement | null>(null);
  const requestNameRef = useRef<HTMLInputElement | null>(null);
  const initialFocusDoneRef = useRef(false);
  const [focusFieldOnError, setFocusFieldOnError] = useState<"username" | "password" | null>(null);

  useEffect(() => {
    if (showRequest) {
      requestNameRef.current?.focus();
    }
  }, [showRequest]);

  useEffect(() => {
    if (showInvite) {
      inviteInputRef.current?.focus();
    }
  }, [showInvite]);

  useEffect(() => {
    if (showLocal) {
      usernameRef.current?.focus();
    }
  }, [showLocal]);

  useEffect(() => {
    const pref = loadStoredUiTheme();
    applyUiTheme(pref, { persist: false });
    if (pref !== "system" || typeof window === "undefined" || !window.matchMedia) return undefined;
    const mq = window.matchMedia("(prefers-color-scheme: light)");
    const onChange = () => applyUiTheme("system", { persist: false });
    mq.addEventListener("change", onChange);
    return () => mq.removeEventListener("change", onChange);
  }, []);

  useEffect(() => {
    if (!focusFieldOnError || loading) return;
    (focusFieldOnError === "username" ? usernameRef : passwordRef).current?.focus();
    setFocusFieldOnError(null);
  }, [focusFieldOnError, loading]);

  /**
   * UX-011: return to the page the user was trying to open before a
   * BD-5-resolved default page. `from` only ever comes from this app's own
   * redirect-to-login (useAuthGate) and is checked for an internal path.
   */
  async function postLoginDestination(featuresData: any = features): Promise<string> {
    const safeNext = resolveSafeNextPath(
      (location.state as { from?: string } | null)?.from,
      location.search,
    );
    if (safeNext) {
      return safeNext;
    }
    const llmConfigured = Boolean(featuresData?.features?.llm_configured);
    try {
      const me = await getAuthMe();
      return resolveDefaultHome({ defaultPage: me?.user?.default_page, llmConfigured });
    } catch {
      return resolveDefaultHome({ llmConfigured });
    }
  }

  async function finishSheetOrGoHome(featuresData: any = features): Promise<void> {
    const sheet = readNativeSheet(location.search);
    if (sheet) {
      const finished = await finishNativeSheet(sheet);
      setSheetDone(true);
      window.setTimeout(() => {
        window.location.href = String(finished.redirect || "");
      }, 900);
      return;
    }
    const to = await postLoginDestination(featuresData);
    navigate(to, { replace: true });
  }

  useEffect(() => {
    if (typeof window !== "undefined" && !readNativeSheet(location.search)) {
      const stored = window.sessionStorage.getItem("projectionist.native-sheet") || "";
      if (stored && readNativeSheet(`?${stored}`)) {
        window.sessionStorage.removeItem("projectionist.native-sheet");
        const next = new URLSearchParams(stored);
        new URLSearchParams(location.search).forEach((value, key) => {
          if (!next.has(key)) next.set(key, value);
        });
        navigate(`${location.pathname}?${next.toString()}`, { replace: true });
        return;
      }
    }
    getFeatures()
      .then(async (data) => {
        const me =
          data?.features?.multi_user_enabled && data?.setup_state !== "setup"
            ? await getAuthMe().catch(() => null)
            : null;
        const decision = loginDoorDecision({ features: data, me });
        if (decision === "setup") {
          navigate("/setup", { replace: true });
          return;
        }
        if (decision === "redirect") {
          finishSheetOrGoHome(data).catch((finishError) => setError(formatApiError(finishError)));
          return;
        }
        setFeatures(data);
      })
      .catch((fetchError) => setError(formatApiError(fetchError)));
    // Mount-only: postLoginDestination reads `location`/`features` by closure at call time.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [navigate]);

  // SSO comes back as a whole new page, so the waiting step is asked for.
  useEffect(() => {
    if (new URLSearchParams(location.search).get("step") !== "code") return;
    getOwnerCodeStep()
      .then(setOwnerStep)
      .catch((stepError) => setError(formatApiError(stepError)));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // auth.md Accessibility: focus lands on the primary button once sign-in options load.
  useEffect(() => {
    if (!features || initialFocusDoneRef.current) return;
    initialFocusDoneRef.current = true;
    const active = document.activeElement;
    if (active && active !== document.body && active !== document.documentElement) return;
    primaryActionRef.current?.focus();
  }, [features]);

  useEffect(() => {
    return () => {
      if (typeof pollRef.current === "function") {
        pollRef.current();
      }
      if (popupRef.current && !(popupRef.current as any).closed) {
        popupRef.current.close();
      }
    };
  }, []);

  function stopPinWait() {
    if (typeof pollRef.current === "function") {
      pollRef.current();
      pollRef.current = null;
    }
    if (popupRef.current && !(popupRef.current as any).closed) {
      popupRef.current.close();
    }
    popupRef.current = null;
    setWaitingForPlex(false);
    setAuthUrl("");
    setLoading(false);
  }

  function schedulePinPoll(pinId: any, deadline: any) {
    if (typeof pollRef.current === "function") {
      pollRef.current();
    }
    pollRef.current = startPlexPinPoll({
      deadline,
      poll: () => pollPlexPinLogin(pinId),
      onSuccess: () => {
        if (popupRef.current && !(popupRef.current as any).closed) {
          popupRef.current.close();
        }
        popupRef.current = null;
        pollRef.current = null;
        setWaitingForPlex(false);
        setLoading(false);
        finishSheetOrGoHome().catch((finishError) => setError(formatApiError(finishError)));
      },
      onTimeout: () => {
        stopPinWait();
        setError("Plex sign-in timed out. Try again.");
      },
      onError: (pollError: any) => {
        stopPinWait();
        const step = ownerCodeStepFrom(pollError);
        if (step) setOwnerStep(step);
        else setError(formatApiError(pollError));
      },
    });
  }

  async function handlePasskeySignIn() {
    if (!passkeysSupported()) {
      setError("This browser can't use a passkey. Choose another way to sign in.");
      return;
    }
    setLoading(true);
    setError("");
    try {
      const began = await beginPasskeyLogin();
      const assertion = (await navigator.credentials.get({
        publicKey: requestKeyFromServer(began.publicKey),
      })) as PublicKeyCredential | null;
      if (!assertion) {
        setError("That didn't finish. Try again.");
        return;
      }
      await finishPasskeyLogin(String(began.challenge_id), credentialToJson(assertion));
      await finishSheetOrGoHome();
    } catch (signInError: unknown) {
      setError(formatApiError(signInError) || "That passkey didn't match. Try again.");
    } finally {
      setLoading(false);
    }
  }

  async function handlePlexSignIn() {
    setLoading(true);
    setError("");
    try {
      const pin = await startPlexPinLogin();
      setAuthUrl(pin.auth_url || "");
      setWaitingForPlex(true);
      const popup = window.open(pin.auth_url, "projectionist-plex-auth", "width=600,height=700");
      if (popup) {
        popup.focus();
        popupRef.current = popup;
      }
      schedulePinPoll(pin.id, Date.now() + PIN_TIMEOUT_MS);
    } catch (signInError: unknown) {
      setWaitingForPlex(false);
      setLoading(false);
      setError(formatApiError(signInError));
    }
  }

  async function handleLocalLogin(event: any) {
    event.preventDefault();
    if (!localUsername.trim() || !localPassword) {
      setError("Enter your username and password.");
      setFocusFieldOnError(localUsername.trim() ? "password" : "username");
      return;
    }
    setLoading(true);
    setError("");
    try {
      await loginWithLocal(localUsername.trim(), localPassword, {
        code: signInCode.trim() || undefined,
      });
      await finishSheetOrGoHome();
    } catch (signInError: unknown) {
      const body = (
        signInError as { body?: { detail?: string; secret?: string; recovery_codes?: string[] } }
      ).body;
      if (body?.secret) {
        // A code that led here (a mistyped one, or a one-time code) is spent.
        setSignInCode("");
        setSignInSetup((current) => ({
          secret: body.secret || "",
          recoveryCodes: body.recovery_codes?.length
            ? body.recovery_codes
            : current?.recoveryCodes || [],
        }));
        setError(
          typeof body.detail === "string"
            ? body.detail
            : "Set up a sign-in code to finish signing in.",
        );
      } else if (body?.detail === "A sign-in code is required.") {
        setCodeAsked(true);
        setError("A sign-in code is required.");
      } else {
        setError(formatApiError(signInError));
      }
      setFocusFieldOnError(localUsername.trim() ? "password" : "username");
    } finally {
      setLoading(false);
    }
  }

  async function handleOidcLogin() {
    setLoading(true);
    setError("");
    try {
      if (nativeSheet && typeof window !== "undefined") {
        window.sessionStorage.setItem("projectionist.native-sheet", nativeSheetSearch(nativeSheet));
      }
      const data = await startOidcLogin();
      if (data?.authorize_url) {
        window.location.href = data.authorize_url;
      } else {
        setError("Sign-in provider did not return an authorization URL.");
        setLoading(false);
      }
    } catch (signInError: unknown) {
      setError(formatApiError(signInError));
      setLoading(false);
    }
  }

  function handleInviteSubmit(event: any) {
    event.preventDefault();
    const token = parseInviteInput(inviteValue);
    if (!token) {
      setInviteError("Paste a join link or invite code to continue.");
      inviteInputRef.current?.focus();
      return;
    }
    setInviteError("");
    const sheetQuery = nativeSheet ? `&${nativeSheetSearch(nativeSheet)}` : "";
    navigate(`/join?token=${encodeURIComponent(token)}${sheetQuery}`);
  }

  if (ownerStep) {
    return (
      <OwnerCodeStepPanel
        step={ownerStep}
        onDone={() =>
          void finishSheetOrGoHome().catch((finishError) => {
            setOwnerStep(null);
            setError(formatApiError(finishError));
          })
        }
        onLeave={(reason) => {
          setOwnerStep(null);
          setError(reason || "");
        }}
      />
    );
  }

  const methods = resolveSignInMethods(features?.auth_methods);
  const featuresLoading = features == null && !error;
  const hostIsIp = /^\d{1,3}(?:\.\d{1,3}){3}$/.test(
    typeof window !== "undefined" ? window.location.hostname : "",
  );
  const passkeyEnabled = methods.includes("passkey") && !hostIsIp;
  const plexEnabled = methods.includes("plex");
  const oidcEnabled = methods.includes("oidc");
  const localEnabled = methods.includes("local");
  const primaryMethod = methods[0] || "";
  const localOnly = shouldExpandLocalForm(features?.auth_methods);
  const localFormVisible = localEnabled && (localOnly || showLocal);
  const oidcProviderName =
    features?.oidc_provider_name || features?.auth?.oidc_provider_name || "SSO";
  const oidcLabel =
    oidcProviderName && oidcProviderName !== "SSO"
      ? `Single sign-on · ${oidcProviderName}`
      : "Single sign-on";
  const noMethods = features != null && methods.length === 0;
  const deviceCodeEnabled = hasDeviceCodeSignIn(features);
  const accessRequestsOn =
    features != null && features?.features?.access_requests_enabled !== false;
  const subtitle = featuresLoading
    ? "Loading sign-in options…"
    : signInSubtitle(features?.auth_methods);
  const hostLabel = typeof window !== "undefined" ? window.location.host : "";
  const setupHash = typeof window !== "undefined" && window.location.hash.startsWith("#setup=");

  if (sheetDone && nativeSheet) {
    return (
      <div className="au" data-testid="login-page">
        <main id="main" tabIndex={-1} className="au-r">
          <div className="au-card native-sheet-done" data-testid="native-sheet-done">
            <h1 className="au-h">You&apos;re in.</h1>
            <p className="au-s">{nativeSheetDone(nativeSheet.kind)}</p>
          </div>
        </main>
      </div>
    );
  }

  return (
    <div className="au" data-testid="login-page">
      {setupHash ? (
        <p className="au-s" data-testid="setup-link-note">
          Open this link in the Projectionist app. It only tells the app where your household is.
        </p>
      ) : null}
      <aside className="au-l" aria-label="Projectionist" data-testid="auth-signin-brand">
        <div className={`au-art${error ? " au-art--error" : ""}`}>
          <ProjectorIllustration width={440} auth />
        </div>
        <div className="au-wm">
          <span className="au-wm-mark" aria-hidden="true">
            <BrandLamp pulse={error ? "error" : "idle"} />
          </span>
          Projectionist
        </div>
        <p className="au-home" data-testid="auth-signin-home">
          Lights down. You&apos;re home.
        </p>
        <p className="au-srv" data-testid="auth-signin-status">
          {hostLabel ? `Projectionist at ${hostLabel}` : "Projectionist"}
          {" · "}
          {featuresLoading ? (
            <span>connecting…</span>
          ) : features ? (
            <span className="au-srv-ok">connected</span>
          ) : (
            <span className="au-srv-err">unavailable</span>
          )}
        </p>
      </aside>

      <main id="main" tabIndex={-1} className="au-r">
        <div className="au-card" data-testid="auth-signin-card">
          <h1 className="au-h">{nativeSheet ? nativeSheetTitle(nativeSheet.kind) : "Sign in"}</h1>
          {nativeSheet ? (
            <p className="au-s">Once. After that it opens straight to Explore.</p>
          ) : null}
          <AuthHostStrip />
          {featuresLoading ? (
            <p className="au-s">
              <InlineBusy label="Checking sign-in options" testId="auth-signin-busy" />
            </p>
          ) : (
            <p className="au-s">{subtitle}</p>
          )}

          {error ? (
            <div className="au-error" role="alert" data-testid="auth-signin-error">
              <span className="material-symbols-outlined" aria-hidden="true">
                error
              </span>
              <span className="au-error-text">{error}</span>
            </div>
          ) : null}

          {noMethods ? (
            <div className="au-error" role="alert" data-testid="auth-signin-no-methods">
              <span className="material-symbols-outlined" aria-hidden="true">
                error
              </span>
              <span className="au-error-text">
                No sign-in methods are enabled. Ask the owner to check Configuration.
              </span>
            </div>
          ) : null}

          {passkeyEnabled ? (
            <div className="au-method" data-testid="passkey-login-section">
              <button
                ref={primaryMethod === "passkey" ? primaryActionRef : undefined}
                type="button"
                className="au-btn au-btn--primary"
                data-testid="sign-in-with-passkey"
                disabled={loading || waitingForPlex}
                onClick={handlePasskeySignIn}
              >
                <span className="material-symbols-outlined" aria-hidden="true">
                  passkey
                </span>
                Sign in with a passkey
              </button>
            </div>
          ) : null}

          {plexEnabled ? (
            <div className="au-method" data-testid="plex-login-section">
              {!waitingForPlex ? (
                <button
                  ref={primaryMethod === "plex" ? primaryActionRef : undefined}
                  type="button"
                  className={
                    primaryMethod === "plex" ? "au-btn au-btn--primary" : "au-btn au-btn--ghost"
                  }
                  data-testid="sign-in-with-plex"
                  disabled={loading}
                  onClick={handlePlexSignIn}
                >
                  <span
                    className={
                      primaryMethod === "plex"
                        ? "material-symbols-outlined"
                        : "material-symbols-outlined au-btn-accent-icon"
                    }
                    aria-hidden="true"
                  >
                    play_circle
                  </span>
                  {loading ? "Starting Plex…" : "Continue with Plex"}
                </button>
              ) : (
                <div className="au-subform" data-testid="plex-pin-waiting">
                  <p className="au-subform-help">
                    Finish signing in in the Plex window. This page updates when you are done.
                  </p>
                  <div className="au-subform-actions">
                    {authUrl ? (
                      <a
                        className="au-link-btn"
                        href={authUrl}
                        target="_blank"
                        rel="noreferrer"
                        data-testid="open-plex-auth-link"
                      >
                        Open Plex sign-in
                      </a>
                    ) : null}
                    <button
                      type="button"
                      className="au-text-btn"
                      data-testid="cancel-plex-login"
                      onClick={stopPinWait}
                    >
                      Cancel
                    </button>
                  </div>
                </div>
              )}
            </div>
          ) : null}

          {oidcEnabled ? (
            <div className="au-method" data-testid="oidc-login-section">
              <button
                ref={primaryMethod === "oidc" ? primaryActionRef : undefined}
                type="button"
                className={
                  primaryMethod === "oidc" ? "au-btn au-btn--primary" : "au-btn au-btn--ghost"
                }
                data-testid="oidc-login-button"
                disabled={loading || waitingForPlex}
                onClick={handleOidcLogin}
              >
                <span className="material-symbols-outlined" aria-hidden="true">
                  badge
                </span>
                {loading ? "Redirecting…" : oidcLabel}
              </button>
            </div>
          ) : null}

          {localEnabled ? (
            <div className="au-method" data-testid="local-login-section">
              {!localOnly ? (
                <button
                  type="button"
                  className="au-btn au-btn--ghost"
                  data-testid="local-login-toggle"
                  aria-expanded={showLocal}
                  disabled={loading || waitingForPlex}
                  onClick={() => setShowLocal((open) => !open)}
                >
                  <span className="material-symbols-outlined" aria-hidden="true">
                    password
                  </span>
                  Username and password
                </button>
              ) : null}

              {localFormVisible ? (
                <form className="au-subform" onSubmit={handleLocalLogin}>
                  <label className="login-field">
                    <span>Username</span>
                    <input
                      ref={usernameRef}
                      type="text"
                      data-testid="local-username"
                      value={localUsername}
                      onChange={(e) => setLocalUsername(e.target.value)}
                      autoComplete="username"
                      disabled={loading || waitingForPlex || featuresLoading}
                    />
                  </label>
                  <label className="login-field">
                    <span>Password</span>
                    <input
                      ref={passwordRef}
                      type="password"
                      data-testid="local-password"
                      value={localPassword}
                      onChange={(e) => setLocalPassword(e.target.value)}
                      autoComplete="current-password"
                      disabled={loading || waitingForPlex || featuresLoading}
                    />
                  </label>
                  {signInSetup ? (
                    <div className="au-subform-help" data-testid="sign-in-code-setup">
                      <p>Add this key to an authenticator app, then enter the 6-digit code.</p>
                      <p className="au-totp-secret" data-testid="sign-in-code-secret">
                        {signInSetup.secret}
                      </p>
                      {signInSetup.recoveryCodes.length ? (
                        <ul className="au-totp-codes" data-testid="sign-in-recovery-codes">
                          {signInSetup.recoveryCodes.map((entry) => (
                            <li key={entry}>{entry}</li>
                          ))}
                        </ul>
                      ) : null}
                    </div>
                  ) : null}
                  {signInSetup || codeAsked ? (
                    <label className="login-field">
                      <span>Sign-in code</span>
                      <input
                        type="text"
                        data-testid="local-sign-in-code"
                        value={signInCode}
                        onChange={(e) => setSignInCode(e.target.value)}
                        autoComplete="one-time-code"
                        autoCapitalize="characters"
                        spellCheck={false}
                        disabled={loading || waitingForPlex || featuresLoading}
                      />
                    </label>
                  ) : null}
                  <button
                    ref={primaryMethod === "local" ? primaryActionRef : undefined}
                    type="submit"
                    className="au-btn au-btn--primary"
                    data-testid="local-login-submit"
                    disabled={loading || waitingForPlex || featuresLoading}
                  >
                    {featuresLoading ? "Loading…" : loading ? "Signing in…" : "Sign in"}
                  </button>
                </form>
              ) : null}
            </div>
          ) : null}

          <div className="au-or" role="separator">
            OR
          </div>

          {deviceCodeEnabled && !nativeSheet ? (
            <Link to="/sign-in/code" className="au-ln" data-testid="sign-in-with-code-link">
              <span className="material-symbols-outlined" aria-hidden="true">
                devices
              </span>
              <span className="au-ln-copy">
                <strong>Use a code from another device</strong>
                <span>Approve this browser from a phone that&apos;s signed in</span>
              </span>
              <span className="material-symbols-outlined au-chev" aria-hidden="true">
                chevron_right
              </span>
            </Link>
          ) : null}

          <div data-testid="invite-link-section">
            <button
              type="button"
              className="au-ln"
              data-testid="invite-link-toggle"
              aria-expanded={showInvite}
              onClick={() => {
                setShowInvite((open) => !open);
                setInviteError("");
              }}
            >
              <span className="material-symbols-outlined" aria-hidden="true">
                mail
              </span>
              <span className="au-ln-copy">
                <strong>I have an invite</strong>
                <span>Paste the link, or open it from your messages</span>
              </span>
              <span className="material-symbols-outlined au-chev" aria-hidden="true">
                chevron_right
              </span>
            </button>
            {showInvite ? (
              <form
                className="au-subform"
                data-testid="invite-link-form"
                onSubmit={handleInviteSubmit}
              >
                <label className="login-field">
                  <span>Invite link or code</span>
                  <input
                    ref={inviteInputRef}
                    type="text"
                    data-testid="invite-link-input"
                    value={inviteValue}
                    onChange={(e) => {
                      setInviteValue(e.target.value);
                      if (inviteError) setInviteError("");
                    }}
                    placeholder="Paste your join link"
                    autoComplete="off"
                  />
                </label>
                {inviteError ? (
                  <p
                    className="au-status au-status--err"
                    role="alert"
                    data-testid="invite-link-error"
                  >
                    {inviteError}
                  </p>
                ) : null}
                <div className="au-subform-actions">
                  <button
                    type="submit"
                    className="au-btn au-btn--primary"
                    data-testid="invite-link-submit"
                  >
                    Continue to invite
                  </button>
                </div>
              </form>
            ) : null}
          </div>

          {accessRequestsOn ? (
            <div data-testid="request-access-section">
              <button
                type="button"
                className="au-ln"
                data-testid="need-invite-toggle"
                aria-expanded={showRequest}
                onClick={() => setShowRequest((open) => !open)}
              >
                <span className="material-symbols-outlined" aria-hidden="true">
                  person_add
                </span>
                <span className="au-ln-copy">
                  <strong>Ask for access</strong>
                  <span>The owner gets a note and can let you in</span>
                </span>
                <span className="material-symbols-outlined au-chev" aria-hidden="true">
                  chevron_right
                </span>
              </button>
              {showRequest ? (
                <div className="au-subform">
                  <div className="au-subform-head">
                    <h2 className="au-subform-title">Ask for access</h2>
                    <button
                      type="button"
                      className="au-text-btn"
                      onClick={() => setShowRequest(false)}
                    >
                      Close
                    </button>
                  </div>
                  <p className="au-subform-help">
                    Ask the household owner for a join link, or send a note below.
                  </p>
                  <form
                    className="au-subform-fields"
                    onSubmit={async (event) => {
                      event.preventDefault();
                      setRequestBusy(true);
                      setRequestStatus(null);
                      try {
                        await createAccessRequest({
                          display_name: requestName.trim(),
                          email: requestEmail.trim() || undefined,
                          message: requestMessage.trim() || undefined,
                          organization_url: organizationUrl,
                        });
                        setRequestStatus({
                          type: "success",
                          message: "Request sent. The owner will see it in their inbox.",
                        });
                        setRequestName("");
                        setRequestEmail("");
                        setRequestMessage("");
                      } catch (err: any) {
                        setRequestStatus({
                          type: "error",
                          message: formatApiError(err) || "Could not send request.",
                        });
                      } finally {
                        setRequestBusy(false);
                      }
                    }}
                  >
                    <label className="hp-field" aria-hidden="true">
                      Organization URL
                      <input
                        type="text"
                        name="organization_url"
                        tabIndex={-1}
                        autoComplete="off"
                        value={organizationUrl}
                        onChange={(e) => setOrganizationUrl(e.target.value)}
                        data-testid="access-request-honeypot"
                      />
                    </label>
                    <label className="login-field">
                      <span>Your name</span>
                      <input
                        ref={requestNameRef}
                        type="text"
                        data-testid="access-request-name"
                        value={requestName}
                        onChange={(e) => setRequestName(e.target.value)}
                        placeholder="Name"
                        required
                        minLength={2}
                        disabled={requestBusy}
                      />
                    </label>
                    <label className="login-field">
                      <span>Email (optional)</span>
                      <input
                        type="email"
                        data-testid="access-request-email"
                        value={requestEmail}
                        onChange={(e) => setRequestEmail(e.target.value)}
                        placeholder="you@example.com"
                        disabled={requestBusy}
                      />
                    </label>
                    <label className="login-field">
                      <span>Note (optional)</span>
                      <textarea
                        data-testid="access-request-message"
                        value={requestMessage}
                        onChange={(e) => setRequestMessage(e.target.value)}
                        placeholder="How do you know this household?"
                        rows={2}
                        disabled={requestBusy}
                      />
                    </label>
                    {requestStatus ? (
                      <p
                        className={`au-status ${requestStatus.type === "error" ? "au-status--err" : "au-status--ok"}`}
                        role={requestStatus.type === "error" ? "alert" : "status"}
                        data-testid="access-request-status"
                      >
                        {requestStatus.message}
                      </p>
                    ) : null}
                    <button
                      type="submit"
                      className="au-btn au-btn--ghost"
                      data-testid="access-request-submit"
                      disabled={requestBusy || requestName.trim().length < 2}
                    >
                      {requestBusy ? "Sending…" : "Send request"}
                    </button>
                  </form>
                </div>
              ) : null}
            </div>
          ) : null}

          <nav className="au-foot" aria-label="Help and legal">
            <Link to="/help" data-testid="help-link">
              Help
            </Link>
            <span aria-hidden="true">·</span>
            <Link to="/privacy" data-testid="privacy-link">
              Privacy &amp; data use
            </Link>
            <span aria-hidden="true">·</span>
            <Link to="/about" data-testid="about-link">
              About
            </Link>
          </nav>
        </div>
      </main>
    </div>
  );
}
