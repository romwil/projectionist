import { useEffect, useRef, useState } from "react";
import type { FormEvent } from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";
import {
  approveDeviceCode,
  formatApiError,
  getAuthMe,
  getFeatures,
} from "../api/client";
import BrandLamp from "../components/BrandLamp";
import AuthHostStrip from "../components/auth/AuthHostStrip";
import KitIcon from "../components/kit/KitIcon";
import ProjectorIllustration from "../components/brand/ProjectorIllustration";
import { resolveDefaultHome } from "../lib/defaultHome";
import {
  buildLinkLoginRedirect,
  formatDeviceCode,
  isCompleteDeviceCode,
} from "../lib/deviceCode";
import { applyUiTheme, loadStoredUiTheme } from "../lib/uiPrefs";
import { lookAtDeviceCode, type DeviceRequest } from "../api/ownerCode";
import DeviceApproval from "../components/ownerCode/DeviceApproval";

export default function DeviceLinkPage() {
  const navigate = useNavigate();
  const location = useLocation();

  const initialCode = (() => {
    try {
      const param = new URLSearchParams(location.search).get("code");
      return param ? formatDeviceCode(param) : "";
    } catch {
      return "";
    }
  })();

  const [ready, setReady] = useState(false);
  const [user, setUser] = useState<any | null>(null);
  const [homePath, setHomePath] = useState("/");
  const [code, setCode] = useState(initialCode);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");
  const [request, setRequest] = useState<DeviceRequest | null>(null);
  const [approvedLabel, setApprovedLabel] = useState<string | null>(null);
  const inputRef = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    const pref = loadStoredUiTheme();
    applyUiTheme(pref, { persist: false });
    if (pref !== "system" || typeof window === "undefined" || !window.matchMedia) {
      return undefined;
    }
    const mq = window.matchMedia("(prefers-color-scheme: light)");
    const onChange = () => applyUiTheme("system", { persist: false });
    mq.addEventListener("change", onChange);
    return () => mq.removeEventListener("change", onChange);
  }, []);

  useEffect(() => {
    let active = true;
    getFeatures()
      .then(async (data) => {
        if (!active) return;
        if (data?.setup_state === "setup") {
          navigate("/setup", { replace: true });
          return;
        }
        const llmConfigured = Boolean(data?.features?.llm_configured);
        const me = await getAuthMe().catch(() => null);
        if (!active) return;
        if (data?.features?.multi_user_enabled && !me?.user) {
          navigate(buildLinkLoginRedirect(location.search), { replace: true });
          return;
        }
        setUser(me?.user || null);
        setHomePath(
          resolveDefaultHome({
            defaultPage: me?.user?.default_page,
            llmConfigured,
          }),
        );
        setReady(true);
      })
      .catch((err) => {
        if (!active) return;
        setError(formatApiError(err));
        setReady(true);
      });
    return () => {
      active = false;
    };
  }, [navigate, location.search]);

  useEffect(() => {
    if (ready && !approvedLabel) {
      inputRef.current?.focus();
    }
  }, [ready, approvedLabel]);

  async function handleSubmit(event: FormEvent) {
    event.preventDefault();
    setError("");
    if (!isCompleteDeviceCode(code)) {
      setError("Enter the 6-character code shown on the other screen.");
      inputRef.current?.focus();
      return;
    }
    setSubmitting(true);
    try {
      setRequest(await lookAtDeviceCode(code));
    } catch (err) {
      setError(formatApiError(err));
      inputRef.current?.focus();
    } finally {
      setSubmitting(false);
    }
  }

  function handleReset() {
    setApprovedLabel(null);
    setRequest(null);
    setCode("");
    setError("");
  }

  const hostLabel = typeof window !== "undefined" ? window.location.host : "";
  const displayName = String(user?.display_name || user?.username || "your account");
  const initial = displayName.trim().charAt(0).toUpperCase() || "P";

  return (
    <div className="au" data-testid="device-link-page">
      <aside className="au-l" aria-label="Projectionist" data-testid="device-link-brand">
        <div className={`au-art${error ? " au-art--error" : ""}`}>
          <ProjectorIllustration width={440} auth />
        </div>
        <div className="au-wm">
          <span className="au-wm-mark" aria-hidden="true">
            <BrandLamp pulse={error ? "error" : "idle"} />
          </span>
          Projectionist
        </div>
        <p className="au-tag">
          Approve another browser in your household using the code shown on its screen.
        </p>
        <p className="au-srv">
          {hostLabel ? `Projectionist at ${hostLabel}` : "Projectionist"}
          {" · "}
          <span className="au-srv-ok">signed in</span>
        </p>
      </aside>

      <main id="main" tabIndex={-1} className="au-r">
        <div className="au-card" data-testid="device-link-card">
          {request && !approvedLabel ? null : (
            <>
              <h1 className="au-h">Sign in another device</h1>
              <AuthHostStrip />
              <p className="au-s">
                Enter the 6-character code shown on the browser you want to sign in.
              </p>
            </>
          )}

          {!ready ? (
            <div className="auc-wait" role="status" aria-live="polite">
              <span className="auc-dot" aria-hidden="true" />
              <span>Checking your session…</span>
            </div>
          ) : approvedLabel ? (
            <div className="auc-success" role="status" data-testid="device-link-success">
              <div className="auc-success-head">
                <span className="material-symbols-outlined auc-success-icon" aria-hidden="true">
                  check_circle
                </span>
                <div>
                  <p className="auc-success-title">That browser is signed in</p>
                  <p className="auc-success-sub">
                    Approved for <strong>{displayName}</strong>. You can close this page or head
                    back to Projectionist.
                  </p>
                </div>
              </div>
              <div className="auc-actions">
                <Link
                  to={homePath}
                  className="au-btn au-btn--primary"
                  data-testid="device-link-done"
                >
                  Back to Projectionist
                </Link>
                <div className="auc-back-row">
                  <button
                    type="button"
                    className="au-ln auc-ln-btn"
                    data-testid="device-link-another"
                    onClick={handleReset}
                  >
                    Approve another device
                  </button>
                </div>
              </div>
            </div>
          ) : request ? (
            <DeviceApproval
              request={request}
              heading="h1"
              name={displayName}
              approve={async (ownerCode) => {
                const res = await approveDeviceCode(request.code, ownerCode);
                setApprovedLabel(res.label || "Browser");
              }}
              onRefused={() => {
                handleReset();
                setError("Refused. That code no longer works.");
              }}
            />
          ) : (
            <>
              {user ? (
                <div className="auc-member" data-testid="device-link-member">
                  <span className="auc-avatar" aria-hidden="true">
                    {initial}
                  </span>
                  <div className="auc-member-text">
                    <span className="auc-member-label">Signing in as</span>
                    <strong className="auc-member-name">{displayName}</strong>
                  </div>
                </div>
              ) : null}

              {error ? (
                <div className="au-error" role="alert" data-testid="device-link-error">
                  <span className="material-symbols-outlined" aria-hidden="true">
                    error
                  </span>
                  <span className="au-error-text">{error}</span>
                </div>
              ) : null}

              <form className="auc-form" onSubmit={handleSubmit} noValidate>
                <label className="auc-field" htmlFor="device-link-code">
                  <span className="auc-field-label">Sign-in code</span>
                  <input
                    ref={inputRef}
                    id="device-link-code"
                    type="text"
                    inputMode="text"
                    autoCapitalize="characters"
                    autoComplete="one-time-code"
                    autoCorrect="off"
                    spellCheck={false}
                    maxLength={7}
                    className="auc-input"
                    data-testid="device-link-code-input"
                    placeholder="K7Q-4ZP"
                    value={code}
                    aria-invalid={Boolean(error)}
                    disabled={submitting}
                    onChange={(event) => {
                      setError("");
                      setCode(formatDeviceCode(event.target.value));
                    }}
                  />
                </label>

                <div className="auc-actions">
                  <button
                    type="submit"
                    className="au-btn au-btn--primary"
                    data-testid="device-link-approve"
                    disabled={submitting || !isCompleteDeviceCode(code)}
                  >
                    <KitIcon name="verified_user" size={18} />
                    {submitting ? "Checking…" : "Continue"}
                  </button>
                  <div className="auc-back-row">
                    <Link to={homePath} className="au-ln" data-testid="device-link-cancel">
                      Cancel
                    </Link>
                  </div>
                </div>
              </form>
            </>
          )}
        </div>
      </main>
    </div>
  );
}
