import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { renderSVG } from "uqr";
import {
  formatApiError,
  getAuthMe,
  getFeatures,
  issueDeviceCode,
  pollDeviceCode,
} from "../api/client";
import BrandLamp from "../components/BrandLamp";
import AuthHostStrip from "../components/auth/AuthHostStrip";
import KitIcon from "../components/kit/KitIcon";
import ProjectorIllustration from "../components/brand/ProjectorIllustration";
import { resolveDefaultHome } from "../lib/defaultHome";
import {
  buildLinkQrUrl,
  formatCountdown,
  splitDeviceCodeChars,
} from "../lib/deviceCode";
import { loginDoorDecision } from "../lib/loginScreen";
import { applyUiTheme, loadStoredUiTheme } from "../lib/uiPrefs";

const POLL_INTERVAL_MS = 2000;

type CodePhase = "loading" | "pending" | "approved" | "expired" | "error";

export default function SignInCodePage() {
  const navigate = useNavigate();
  const [features, setFeatures] = useState<any | null>(null);
  const [phase, setPhase] = useState<CodePhase>("loading");
  const [code, setCode] = useState("");
  const [pollToken, setPollToken] = useState("");
  const [expiresAtMs, setExpiresAtMs] = useState<number>(0);
  const [totalSeconds, setTotalSeconds] = useState<number>(300);
  const [secondsLeft, setSecondsLeft] = useState<number>(0);
  const [error, setError] = useState("");
  const [copied, setCopied] = useState(false);

  const pollTimerRef = useRef<number | null>(null);
  const pollInFlightRef = useRef(false);
  const llmConfiguredRef = useRef(false);
  const unmountedRef = useRef(false);

  useEffect(() => {
    unmountedRef.current = false;
    return () => {
      unmountedRef.current = true;
      if (pollTimerRef.current !== null) {
        window.clearInterval(pollTimerRef.current);
        pollTimerRef.current = null;
      }
    };
  }, []);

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

  const stopPolling = useCallback(() => {
    if (pollTimerRef.current !== null) {
      window.clearInterval(pollTimerRef.current);
      pollTimerRef.current = null;
    }
    pollInFlightRef.current = false;
  }, []);

  const requestNewCode = useCallback(async () => {
    stopPolling();
    setPhase("loading");
    setError("");
    setCopied(false);
    try {
      const issued = await issueDeviceCode();
      if (unmountedRef.current) return;
      const nowMs = Date.now();
      const targetMs =
        typeof issued.expires_at === "number" && issued.expires_at > 0
          ? issued.expires_at * 1000
          : nowMs + (issued.expires_in_seconds || 300) * 1000;
      const initialSeconds = Math.max(1, Math.ceil((targetMs - nowMs) / 1000));
      setCode(issued.code);
      setPollToken(issued.poll_token);
      setExpiresAtMs(targetMs);
      setTotalSeconds(
        typeof issued.expires_in_seconds === "number" && issued.expires_in_seconds > 0
          ? issued.expires_in_seconds
          : initialSeconds,
      );
      setSecondsLeft(Math.max(0, Math.ceil((targetMs - nowMs) / 1000)));
      setPhase("pending");
    } catch (err) {
      if (unmountedRef.current) return;
      setError(formatApiError(err));
      setPhase("error");
    }
  }, [stopPolling]);

  useEffect(() => {
    let active = true;
    getFeatures()
      .then(async (data) => {
        if (!active) return;
        llmConfiguredRef.current = Boolean(data?.features?.llm_configured);
        const me =
          data?.features?.multi_user_enabled && data?.setup_state !== "setup"
            ? await getAuthMe().catch(() => null)
            : null;
        if (!active) return;
        const decision = loginDoorDecision({ features: data, me });
        if (decision === "setup") {
          navigate("/setup", { replace: true });
          return;
        }
        if (decision === "redirect") {
          const to = resolveDefaultHome({
            defaultPage: me?.user?.default_page,
            llmConfigured: llmConfiguredRef.current,
          });
          navigate(to, { replace: true });
          return;
        }
        setFeatures(data);
        await requestNewCode();
      })
      .catch((fetchError) => {
        if (!active) return;
        setError(formatApiError(fetchError));
        setPhase("error");
      });
    return () => {
      active = false;
    };
  }, [navigate, requestNewCode]);

  // Live 1-second countdown while pending.
  useEffect(() => {
    if (phase !== "pending" || !expiresAtMs) return undefined;
    const tick = () => {
      const remaining = Math.max(0, Math.ceil((expiresAtMs - Date.now()) / 1000));
      setSecondsLeft(remaining);
      if (remaining <= 0) {
        stopPolling();
        setPhase("expired");
      }
    };
    tick();
    const timer = window.setInterval(tick, 1000);
    return () => window.clearInterval(timer);
  }, [phase, expiresAtMs, stopPolling]);

  // Poll the server every 2s while waiting for approval.
  useEffect(() => {
    if (phase !== "pending" || !pollToken) return undefined;

    const pollOnce = async () => {
      if (pollInFlightRef.current || unmountedRef.current) return;
      pollInFlightRef.current = true;
      try {
        const res = await pollDeviceCode(pollToken);
        if (unmountedRef.current) return;
        if (res.status === "approved") {
          stopPolling();
          setPhase("approved");
          const defaultPage =
            typeof res.user?.default_page === "string" ? res.user.default_page : undefined;
          const dest = resolveDefaultHome({
            defaultPage,
            llmConfigured: llmConfiguredRef.current,
          });
          navigate(dest, { replace: true });
        } else if (res.status === "expired") {
          stopPolling();
          setPhase("expired");
        } else if (res.status === "pending" && typeof res.expires_at === "number") {
          const nextMs = res.expires_at * 1000;
          setExpiresAtMs(nextMs);
          setSecondsLeft(Math.max(0, Math.ceil((nextMs - Date.now()) / 1000)));
        }
      } catch {
        // Keep polling across transient network blips; expiry timer still bounds the wait.
      } finally {
        pollInFlightRef.current = false;
      }
    };

    pollTimerRef.current = window.setInterval(pollOnce, POLL_INTERVAL_MS);
    return () => {
      stopPolling();
    };
  }, [phase, pollToken, navigate, stopPolling]);

  const chars = useMemo(() => splitDeviceCodeChars(code), [code]);
  const origin = typeof window !== "undefined" ? window.location.origin : "";
  const hostLabel = typeof window !== "undefined" ? window.location.host : "";
  const qrUrl = useMemo(() => buildLinkQrUrl(origin, code), [origin, code]);
  const qrSvg = useMemo(() => {
    if (!qrUrl) return "";
    try {
      return renderSVG(qrUrl, { ecc: "M", border: 2 });
    } catch {
      return "";
    }
  }, [qrUrl]);

  async function handleCopyCode() {
    if (!code || typeof navigator === "undefined" || !navigator.clipboard) return;
    try {
      await navigator.clipboard.writeText(code);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 2000);
    } catch {
      setCopied(false);
    }
  }

  const linkDisplay = hostLabel ? `${hostLabel}/link` : "/link";
  const hasError = Boolean(error) || phase === "error";
  const isExpired = phase === "expired";
  const expiryPct =
    phase === "pending" && totalSeconds > 0
      ? Math.max(0, Math.min(100, Math.round((secondsLeft / totalSeconds) * 100)))
      : 0;

  return (
    <div className="au" data-testid="sign-in-code-page">
      <aside className="au-l" aria-label="Projectionist" data-testid="auth-code-brand">
        <div className={`au-art${hasError ? " au-art--error" : ""}`}>
          <ProjectorIllustration width={440} auth />
        </div>
        <div className="au-wm">
          <span className="au-wm-mark" aria-hidden="true">
            <BrandLamp pulse={hasError ? "error" : "idle"} />
          </span>
          Projectionist
        </div>
        <p className="au-tag">
          Movies and TV from your household&apos;s own collection, with a curator who knows what you
          like.
        </p>
        <p className="au-srv" data-testid="auth-code-status">
          {hostLabel ? `Projectionist at ${hostLabel}` : "Projectionist"}
          {" · "}
          {features ? (
            <span className="au-srv-ok">connected</span>
          ) : hasError ? (
            <span className="au-srv-err">unavailable</span>
          ) : (
            <span>connecting…</span>
          )}
        </p>
      </aside>

      <main id="main" tabIndex={-1} className="au-r">
        <div className="au-card" data-testid="auth-code-card">
          <h1 className="au-h">Approve this browser</h1>
          <AuthHostStrip />
          <p className="au-s">
            Open <strong className="auc-host">{linkDisplay}</strong> on a device that&apos;s already
            signed in, or scan the QR code below, and enter this code.
          </p>

          {error ? (
            <div className="au-error" role="alert" data-testid="auth-code-error">
              <span className="material-symbols-outlined" aria-hidden="true">
                error
              </span>
              <span className="au-error-text">{error}</span>
            </div>
          ) : null}

          <div
            className={`auc-code${isExpired ? " auc-code--expired" : ""}`}
            role="group"
            aria-label={
              code
                ? isExpired
                  ? `Sign-in code ${code} expired`
                  : `Sign-in code ${code}`
                : "Loading sign-in code"
            }
            data-testid="device-code-value"
            data-code={code}
            data-expired={isExpired ? "true" : "false"}
          >
            {chars.slice(0, 3).map((ch, idx) => (
              <span className="auc-ch" key={`a-${idx}`}>
                {phase === "loading" && !code ? "·" : ch || "·"}
              </span>
            ))}
            <span className="auc-dash" aria-hidden="true">
              ·
            </span>
            {chars.slice(3, 6).map((ch, idx) => (
              <span className="auc-ch" key={`b-${idx}`}>
                {phase === "loading" && !code ? "·" : ch || "·"}
              </span>
            ))}
          </div>

          <div
            className={`auc-expiry-track${isExpired ? " auc-expiry-track--expired" : ""}`}
            data-testid="device-code-expiry-bar"
            aria-hidden="true"
          >
            <div
              className="auc-expiry-fill"
              style={{ width: `${expiryPct}%` }}
            />
          </div>

          <div className="auc-wait" role="status" aria-live="polite" data-testid="device-code-status">
            {phase === "loading" ? (
              <>
                <span className="auc-dot" aria-hidden="true" />
                <span>Creating a sign-in code…</span>
              </>
            ) : phase === "pending" ? (
              <>
                <span className="auc-dot" aria-hidden="true" />
                <span>
                  Waiting for approval · the code works for{" "}
                  <strong className="auc-timer" data-testid="device-code-countdown">
                    {formatCountdown(secondsLeft)}
                  </strong>
                </span>
              </>
            ) : phase === "approved" ? (
              <>
                <span
                  className="material-symbols-outlined auc-wait-ok"
                  aria-hidden="true"
                >
                  check_circle
                </span>
                <span>Approved — signing you in…</span>
              </>
            ) : phase === "expired" ? (
              <>
                <span
                  className="material-symbols-outlined auc-wait-expired"
                  aria-hidden="true"
                >
                  schedule
                </span>
                <span>This code expired. Request a new code to try again.</span>
              </>
            ) : (
              <span>Could not create a sign-in code.</span>
            )}
          </div>

          {phase === "pending" && qrSvg ? (
            <div className="auc-qr" data-testid="device-code-qr-block">
              <div
                className="auc-qr-box"
                data-testid="device-code-qr"
                // Local SVG generated by MIT uqr from this origin's /link URL; zero network requests.
                dangerouslySetInnerHTML={{ __html: qrSvg }}
                role="img"
                aria-label={`QR code to open ${linkDisplay} with code ${code}`}
              />
              <div className="auc-qr-copy">
                <p className="auc-qr-title">Scan from a signed-in phone</p>
                <p className="auc-qr-sub">
                  Opens <span className="auc-mono">{linkDisplay}</span> with this code filled in.
                </p>
                <button
                  type="button"
                  className="auc-copy-btn"
                  data-testid="device-code-copy"
                  onClick={handleCopyCode}
                >
                  <span className="material-symbols-outlined" aria-hidden="true">
                    {copied ? "check" : "content_copy"}
                  </span>
                  {copied ? "Code copied" : "Copy code"}
                </button>
              </div>
            </div>
          ) : null}

          <div className="auc-actions">
            <button
              type="button"
              className={
                phase === "expired" || phase === "error"
                  ? "au-btn au-btn--primary"
                  : "au-btn au-btn--ghost"
              }
              data-testid="device-code-refresh"
              disabled={phase === "loading" || phase === "approved"}
              onClick={requestNewCode}
            >
              <KitIcon name="refresh" size={18} />
              {phase === "expired" || phase === "error" ? "Get a new code" : "New code"}
            </button>
            <div className="auc-back-row">
              <Link to="/login" className="au-ln" data-testid="device-code-back">
                Back to sign in
              </Link>
            </div>
          </div>
        </div>
      </main>
    </div>
  );
}
