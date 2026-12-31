import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import {
  formatApiError,
  getAuthMe,
  getFeatures,
  getSetupHandshake,
  commitSetup,
  testPlex,
  testTmdb,
} from "../api/client";
import GlassDoor from "../components/GlassDoor";
import FirstRunSetupView from "../components/FirstRunSetupView";
import InlineAlert from "../components/InlineAlert";
import SetupFlowBar from "../components/SetupFlowBar";
import { resolveDefaultHome } from "../lib/defaultHome";
import {
  setupCommitHouseholdDomain,
  setupCommitInviteOnly,
  setupCommitTrustProxy,
  setupInviteOnlyDefault,
} from "../lib/setupWizard";

export default function SetupWizardPage() {
  const navigate = useNavigate();
  const [mode, setMode] = useState<"checking" | "bootstrap" | "first-run">("checking");
  const [step, setStep] = useState(1);
  const [handshake, setHandshake] = useState<any | null>(null);
  const [error, setError] = useState("");
  const [profile, setProfile] = useState("private");
  const [trustProxy, setTrustProxy] = useState(false);
  const [proxyKind, setProxyKind] = useState("");
  const [domain, setDomain] = useState("");
  const [inviteOnly, setInviteOnly] = useState(setupInviteOnlyDefault("private"));
  const [accessRequests, setAccessRequests] = useState(true);
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [plexUrl, setPlexUrl] = useState("");
  const [plexToken, setPlexToken] = useState("");
  const [plexCheck, setPlexCheck] = useState<any | null>(null);
  const [tmdbCheck, setTmdbCheck] = useState<any | null>(null);
  const [busy, setBusy] = useState(false);
  const [householdLocked, setHouseholdLocked] = useState(false);
  const [enterTarget, setEnterTarget] = useState("/chat");

  useEffect(() => {
    let cancelled = false;
    async function init() {
      try {
        const feat = await getFeatures();
        if (cancelled) return;
        if (feat?.setup_state === "setup") {
          setMode("bootstrap");
          const data = await getSetupHandshake();
          if (cancelled || !data) return;
          setHandshake(data);
          setProxyKind(String(data.proxy_kind || ""));
          const pre = data.preselect_profile === "public" ? "public" : "private";
          setProfile(pre);
          setInviteOnly(setupInviteOnlyDefault(pre));
          if (pre === "public") {
            setAccessRequests(true);
            setTrustProxy(Boolean(data.trusted_proxy));
          }
          return;
        }
        const multiUser = Boolean(feat?.features?.multi_user_enabled);
        if (multiUser) {
          const me = await getAuthMe().catch(() => null);
          if (cancelled) return;
          if (!me?.user) {
            navigate("/login", { replace: true, state: { from: "/setup" } });
            return;
          }
          if (String(me.user.role || "").toLowerCase() !== "owner") {
            navigate("/explore", { replace: true });
            return;
          }
        }
        setMode("first-run");
      } catch (err) {
        if (!cancelled) {
          setMode("bootstrap");
          setError(formatApiError(err));
        }
      }
    }
    void init();
    return () => {
      cancelled = true;
    };
  }, [navigate]);

  if (mode === "first-run") {
    return <FirstRunSetupView />;
  }

  const halt = Boolean(handshake?.halt);
  const snapshot = handshake?.snapshot || {};

  async function runChecks() {
    setPlexCheck({ pending: true });
    setTmdbCheck({ pending: true });
    try {
      const plex = await testPlex({});
      setPlexCheck(plex);
    } catch (err: any) {
      setPlexCheck({ ok: false, message: formatApiError(err) });
    }
    try {
      const tmdb = await testTmdb({});
      setTmdbCheck(tmdb);
    } catch (err: any) {
      setTmdbCheck({ ok: false, message: formatApiError(err) });
    }
  }

  async function handleCommit(event: any) {
    event.preventDefault();
    const url = plexUrl.trim();
    const token = plexToken.trim();
    if ((url && !token) || (!url && token)) {
      setError("Enter both a Plex URL and a token, or leave both blank.");
      return;
    }
    setBusy(true);
    setError("");
    try {
      await commitSetup({
        profile,
        username: username.trim(),
        password,
        household_domain: setupCommitHouseholdDomain(profile, domain),
        trust_proxy: setupCommitTrustProxy(profile, trustProxy),
        proxy_kind: setupCommitTrustProxy(profile, trustProxy) ? proxyKind : "",
        allow_access_requests: accessRequests,
        invite_only: setupCommitInviteOnly(profile, inviteOnly),
        ...(url && token ? { plex_url: url, plex_token: token } : {}),
      });
      setHouseholdLocked(true);
      try {
        const [features, me] = await Promise.all([getFeatures(), getAuthMe()]);
        setEnterTarget(
          resolveDefaultHome({
            defaultPage: me?.user?.default_page,
            llmConfigured: Boolean(features?.features?.llm_configured),
          }),
        );
      } catch {
        setEnterTarget("/chat");
      }
    } catch (err: any) {
      setError(formatApiError(err) || "Could not finish setup.");
    } finally {
      setBusy(false);
    }
  }

  if (householdLocked) {
    return (
      <GlassDoor
        testId="setup-wizard"
        eyebrow="Projectionist Setup"
        title="Household locked"
        lede="Your owner account is ready. If you forget your password, reset it from the login page or ask another owner to reset it from Admin → Members."
      >
        <p className="login-help">
          {profile === "public"
            ? "Public Household: invite-only join, multi-user on, registration off."
            : "Private Household: you can invite members later from Admin."}
        </p>
        <button
          type="button"
          className="login-primary"
          data-testid="setup-enter"
          onClick={() => navigate(enterTarget)}
        >
          Enter Projectionist
        </button>
      </GlassDoor>
    );
  }

  return (
    <GlassDoor
      testId="setup-wizard"
      halt={halt}
      eyebrow="Projectionist Setup"
      title={halt ? "Direct public exposure" : "Set up this household"}
      lede={handshake?.message || "Profiling how this instance is reached…"}
    >
      {error ? <InlineAlert type="error" message={error} /> : null}
      {halt ? (
        <p className="login-help" data-testid="setup-halt">
          Complete initial setup from your local network or a trusted tunnel — not from a raw public
          :8788 bind.
        </p>
      ) : (
        <>
          <SetupFlowBar current="you" />
          <p className="glass-door-steps" data-testid="setup-steps">
            <span aria-current={step === 1 ? "step" : undefined}>1 Environment</span>
            <span aria-current={step === 2 ? "step" : undefined}>2 Connections</span>
            <span aria-current={step === 3 ? "step" : undefined}>3 Owner</span>
          </p>

          {step === 1 ? (
            <div className="glass-door-cards">
              <button
                type="button"
                className={`glass-door-choice${profile === "private" ? " is-selected" : ""}`}
                aria-pressed={profile === "private"}
                data-testid="setup-profile-private"
                onClick={() => {
                  setProfile("private");
                  setInviteOnly(setupInviteOnlyDefault("private"));
                  setTrustProxy(false);
                  setDomain("");
                }}
              >
                <h2>Private Household</h2>
                <p>
                  LAN, Tailscale, or a private VPN. Multi-user is optional. Invite-only stays off
                  unless you opt in.
                </p>
              </button>
              <button
                type="button"
                className={`glass-door-choice${profile === "public" ? " is-selected" : ""}`}
                aria-pressed={profile === "public"}
                data-testid="setup-profile-public"
                onClick={() => {
                  setProfile("public");
                  setInviteOnly(setupInviteOnlyDefault("public"));
                  setAccessRequests(true);
                }}
              >
                <h2>Public Household</h2>
                <p>
                  Custom domain or Cloudflare Tunnel. Multi-user and invite-only are required. No
                  anonymous owner.
                </p>
              </button>
              {profile === "public" ? (
                <>
                  <label className="login-field">
                    <span>Household domain</span>
                    <input
                      className="glass-door-mono"
                      data-testid="setup-domain"
                      value={domain}
                      onChange={(e) => setDomain(e.target.value)}
                      placeholder="movies.example.com"
                    />
                  </label>
                  <label className="login-field">
                    <input
                      type="checkbox"
                      data-testid="setup-trust-proxy"
                      checked={trustProxy}
                      onChange={(e) => setTrustProxy(e.target.checked)}
                    />{" "}
                    This edge is my TLS proxy
                  </label>
                  {trustProxy && handshake?.proxy_kind ? (
                    <label className="login-field">
                      <span>Which proxy is it?</span>
                      <select
                        data-testid="setup-proxy-kind"
                        value={proxyKind}
                        onChange={(e) => setProxyKind(e.target.value)}
                      >
                        <option value="cloudflare">Cloudflare Tunnel</option>
                        <option value="forwarded">Caddy, nginx or another proxy</option>
                      </select>
                    </label>
                  ) : null}
                </>
              ) : (
                <label className="login-field">
                  <input
                    type="checkbox"
                    data-testid="setup-invite-only"
                    checked={inviteOnly}
                    onChange={(e) => setInviteOnly(e.target.checked)}
                  />{" "}
                  Require invite links for new members
                </label>
              )}
              <label className="login-field">
                <input
                  type="checkbox"
                  data-testid="setup-access-requests"
                  checked={accessRequests}
                  onChange={(e) => setAccessRequests(e.target.checked)}
                />{" "}
                Allow household members to request access
              </label>
              <details className="glass-door-advanced" data-testid="setup-advanced">
                <summary>Advanced network & topology</summary>
                <p className="login-help glass-door-mono">
                  Bind {snapshot.bind_host}:{snapshot.bind_port} · peer class{" "}
                  {handshake?.peer_class || "unknown"} · classification {handshake?.classification}
                </p>
                <p className="login-help glass-door-mono">
                  Forwarded proto {snapshot.forwarded_proto_present ? "present" : "absent"},
                  forwarded-for {snapshot.forwarded_for_present ? "present" : "absent"}, trusted
                  proxy {snapshot.trusted_proxy_mode ? "on" : "off"}.
                </p>
              </details>
              <button
                type="button"
                className="login-primary"
                data-testid="setup-step1-next"
                onClick={() => setStep(2)}
              >
                Continue
              </button>
            </div>
          ) : null}

          {step === 2 ? (
            <div className="login-form">
              <p className="login-help">
                Plex is optional. Leave both fields blank to skip, or bind the server now. This is
                the library token, not the owner sign-in.
              </p>
              <label className="login-field">
                <span>Plex server URL</span>
                <input
                  className="glass-door-mono"
                  data-testid="setup-plex-url"
                  value={plexUrl}
                  onChange={(e) => setPlexUrl(e.target.value)}
                  placeholder="http://192.168.1.10:32400"
                  autoComplete="off"
                />
              </label>
              <label className="login-field">
                <span>Plex token</span>
                <input
                  type="password"
                  className="glass-door-mono"
                  data-testid="setup-plex-token"
                  value={plexToken}
                  onChange={(e) => setPlexToken(e.target.value)}
                  autoComplete="off"
                />
              </label>
              <p className="login-help">
                Connection checks are optional. You can continue with warnings.
              </p>
              <button
                type="button"
                className="login-secondary"
                data-testid="setup-run-checks"
                onClick={runChecks}
              >
                Check Plex and TMDB
              </button>
              {plexCheck ? (
                <p className="login-help" data-testid="setup-plex-check">
                  Plex:{" "}
                  {plexCheck.pending
                    ? "checking…"
                    : plexCheck.ok
                      ? plexCheck.message || "ok"
                      : plexCheck.message || "not configured"}
                </p>
              ) : null}
              {tmdbCheck ? (
                <p className="login-help" data-testid="setup-tmdb-check">
                  TMDB:{" "}
                  {tmdbCheck.pending
                    ? "checking…"
                    : tmdbCheck.ok
                      ? tmdbCheck.message || "ok"
                      : tmdbCheck.message || "not configured"}
                </p>
              ) : null}
              {profile === "public" && (handshake?.trusted_proxy || trustProxy) ? (
                <p className="login-help" data-testid="setup-tls-verified">
                  TLS edge proxy{" "}
                  {handshake?.trusted_proxy ? "verified" : "will be trusted after you confirm"}.
                </p>
              ) : null}
              <button type="button" className="login-secondary" onClick={() => setStep(1)}>
                Back
              </button>
              <button
                type="button"
                className="login-primary"
                data-testid="setup-step2-next"
                onClick={() => setStep(3)}
              >
                Continue
              </button>
            </div>
          ) : null}

          {step === 3 ? (
            <form className="login-form" onSubmit={handleCommit} data-testid="setup-commit-form">
              <p className="login-help">
                Profile:{" "}
                <strong>{profile === "public" ? "Public Household" : "Private Household"}</strong>
                {profile === "public"
                  ? " · invite-only · multi-user"
                  : inviteOnly
                    ? " · invite-only"
                    : ""}
              </p>
              <label className="login-field">
                <span>Owner username</span>
                <input
                  data-testid="setup-username"
                  value={username}
                  onChange={(e) => setUsername(e.target.value)}
                  minLength={2}
                  required
                  autoComplete="username"
                />
              </label>
              <label className="login-field">
                <span>Owner password</span>
                <input
                  type="password"
                  data-testid="setup-password"
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  minLength={8}
                  required
                  autoComplete="new-password"
                />
              </label>
              <button type="button" className="login-secondary" onClick={() => setStep(2)}>
                Back
              </button>
              <button
                type="submit"
                className="login-primary"
                data-testid="setup-commit"
                disabled={busy}
              >
                {busy ? "Locking household…" : "Create owner and lock"}
              </button>
            </form>
          ) : null}
        </>
      )}
    </GlassDoor>
  );
}
