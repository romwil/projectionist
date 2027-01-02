import { type FormEvent, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import {
  type JoinInviteInfo,
  type PublicCurator,
  formatApiError,
  getCurators,
  getFeatures,
  pollPlexPinLogin,
  finishNativeSheet,
  redeemInviteLocal,
  startOidcLogin,
  startPlexPinLogin,
  validateInvite,
} from "../api/client";
import BrandLamp from "../components/BrandLamp";
import KitIcon from "../components/kit/KitIcon";
import ProjectorIllustration from "../components/brand/ProjectorIllustration";
import { InlineBusy } from "../components/states";
import { resolveDefaultHome } from "../lib/defaultHome";
import {
  type JoinStep,
  formatInviteExpiry,
  isLocalOnlyJoin,
  joinCuratorWelcome,
  joinLede,
  joinMethods,
  joinSeatHeading,
  joinStepLabel,
  joinYouthApproval,
  openInAppUrl,
  resolveInitialCuratorId,
} from "../lib/joinPage";
import { resolveAuthMethods } from "../lib/loginScreen";
import { nativeSheetSearch, readNativeSheet } from "../lib/nativeSheet";
import { startPlexPinPoll } from "../lib/plexPinPoll";
import { applyUiTheme, loadStoredUiTheme } from "../lib/uiPrefs";

import type { Features } from "../api/types";

const PIN_TIMEOUT_MS = 15 * 60 * 1000;

type JoinedResult = {
  displayName: string;
  preferredName: string;
  defaultPage?: string;
  isYouth: boolean;
  curatorId: string;
};

const VALID_TONES = new Set(["accent", "success", "warning", "rose", "slate"]);

function toneClass(tone: string | undefined): string {
  const cleaned = String(tone || "")
    .trim()
    .toLowerCase();
  return VALID_TONES.has(cleaned) ? `auj-av--${cleaned}` : "auj-av--accent";
}

function errorHeadingFor(token: string, errorMessage: string): string {
  if (!token) return "Missing invite link";
  const lower = errorMessage.toLowerCase();
  if (lower.includes("expired")) return "This invite has expired";
  if (lower.includes("used") || lower.includes("redeemed")) return "This invite was already used";
  if (lower.includes("revoked")) return "This invite was revoked";
  return "This invite isn’t available";
}

/**
 * Public invite onboarding page: /join?token=… (also /invite/:token).
 */
export default function JoinPage() {
  const navigate = useNavigate();
  const params = useParams<{ token?: string }>();
  const [searchParams] = useSearchParams();
  const token = (params.token || searchParams.get("token") || "").trim();
  const pollRef = useRef<(() => void) | null>(null);

  const [features, setFeatures] = useState<Features | null>(null);
  const [invite, setInvite] = useState<JoinInviteInfo | null>(null);
  const [curators, setCurators] = useState<PublicCurator[]>([]);
  const [selectedCuratorId, setSelectedCuratorId] = useState("");
  const [preferredName, setPreferredName] = useState("");
  const [step, setStep] = useState<JoinStep>(1);
  const [joined, setJoined] = useState<JoinedResult | null>(null);

  const [error, setError] = useState("");
  const [finishError, setFinishError] = useState("");
  const [stepError, setStepError] = useState("");
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [waitingForPlex, setWaitingForPlex] = useState(false);
  const [authUrl, setAuthUrl] = useState("");
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [showLocal, setShowLocal] = useState(false);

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

  const reloadInvite = useCallback(() => {
    if (!token) {
      setInvite(null);
      setError(
        "This join link is missing a token. Ask the person who invited you for the full link.",
      );
      setLoading(false);
      getFeatures()
        .then((feat) => setFeatures(feat))
        .catch(() => {});
      return;
    }
    setLoading(true);
    setError("");
    setStepError("");
    Promise.all([getFeatures(), validateInvite(token), getCurators().catch(() => null)])
      .then(([feat, data, roster]) => {
        setFeatures(feat);
        const inv = data?.invite || null;
        setInvite(inv);
        const list = Array.isArray(roster?.curators) ? roster.curators : [];
        setCurators(list);
        setSelectedCuratorId(
          resolveInitialCuratorId({
            invite: inv,
            curators: list,
            defaultCuratorId: roster?.default_curator_id,
            defaultYouthCuratorId: roster?.default_youth_curator_id,
          }),
        );
        setStep(1);
        setError("");
      })
      .catch((err) => {
        setInvite(null);
        setError(formatApiError(err) || "This invite is not valid.");
        getFeatures()
          .then((feat) => setFeatures(feat))
          .catch(() => {});
      })
      .finally(() => setLoading(false));
  }, [token]);

  useEffect(() => {
    reloadInvite();
  }, [reloadInvite]);

  useEffect(() => {
    return () => {
      if (typeof pollRef.current === "function") pollRef.current();
    };
  }, []);

  const methods = useMemo(
    () => joinMethods(resolveAuthMethods(features?.auth_methods), invite?.allowed_methods),
    [features?.auth_methods, invite?.allowed_methods],
  );
  const inviter = (invite?.inviter_display_name || "").trim();
  const isYouth = Boolean(invite?.is_youth);
  const curatorLocked = Boolean(invite?.curator_locked || isYouth);
  const appHref =
    token && typeof window !== "undefined" ? openInAppUrl(window.location.origin, token) : "";
  const hostLabel = typeof window !== "undefined" ? window.location.host : "";
  const plexMatched = Boolean(invite?.plex_matched);
  const plexEnabled = methods.plex && !(plexMatched && (methods.local || methods.oidc));
  const oidcEnabled = methods.oidc;
  const localEnabled = methods.local;
  const localOnly = isLocalOnlyJoin(methods);
  const oidcName = (features?.oidc_provider_name || "Household SSO").trim() || "Household SSO";
  const expiryLabel = formatInviteExpiry(invite?.expires_at);

  const activeCurator: PublicCurator | null = useMemo(() => {
    if (curatorLocked && invite?.curator) return invite.curator;
    const found = curators.find((c) => c.id === selectedCuratorId);
    if (found) return found;
    if (invite?.curator) return invite.curator;
    return curators[0] || null;
  }, [curatorLocked, curators, invite?.curator, selectedCuratorId]);

  const effectiveCuratorId = curatorLocked
    ? invite?.curator_id || activeCurator?.id || ""
    : selectedCuratorId || activeCurator?.id || "";

  function stopPinWait() {
    if (typeof pollRef.current === "function") {
      pollRef.current();
      pollRef.current = null;
    }
    setWaitingForPlex(false);
    setAuthUrl("");
    setBusy(false);
  }

  function finishJoin(userObj?: Record<string, unknown>, returnedCuratorId?: string) {
    const displayName = String(
      userObj?.display_name || username.trim() || preferredName.trim() || "",
    ).trim();
    const pref = String(userObj?.preferred_name || preferredName.trim() || "").trim();
    const defaultPage =
      typeof userObj?.default_page === "string" ? userObj.default_page : undefined;
    setJoined({
      displayName,
      preferredName: pref,
      defaultPage,
      isYouth: Boolean(userObj?.is_youth ?? isYouth),
      curatorId: String(returnedCuratorId || effectiveCuratorId || ""),
    });
    setStep(3);
  }

  function schedulePinPoll(pinId: string | number, deadline: number) {
    if (typeof pollRef.current === "function") {
      pollRef.current();
    }
    pollRef.current = startPlexPinPoll({
      deadline,
      poll: () => pollPlexPinLogin(String(pinId)),
      onSuccess: (res: Record<string, unknown>) => {
        stopPinWait();
        const userObj = (res?.user as Record<string, unknown> | undefined) || undefined;
        finishJoin(userObj, effectiveCuratorId);
      },
      onTimeout: () => {
        stopPinWait();
        setStepError("Sign-in timed out. Try again.");
      },
      onError: (err: unknown) => {
        stopPinWait();
        setStepError(formatApiError(err) || "Sign-in failed.");
      },
    });
  }

  async function handlePlex() {
    setBusy(true);
    setStepError("");
    try {
      const pin = await startPlexPinLogin({
        inviteToken: token,
        preferredName: preferredName.trim() || undefined,
        curatorId: curatorLocked ? undefined : effectiveCuratorId || undefined,
      });
      setWaitingForPlex(true);
      setAuthUrl(pin?.auth_url || "");
      if (pin?.auth_url) {
        window.open(pin.auth_url, "projectionist-plex-join", "noopener,noreferrer");
      }
      schedulePinPoll(pin.id, Date.now() + PIN_TIMEOUT_MS);
    } catch (err) {
      setBusy(false);
      setStepError(formatApiError(err) || "Could not start sign-in.");
    }
  }

  async function handleOidc() {
    setBusy(true);
    setStepError("");
    try {
      const data = await startOidcLogin({
        inviteToken: token,
        preferredName: preferredName.trim() || undefined,
        curatorId: curatorLocked ? undefined : effectiveCuratorId || undefined,
      });
      if (data?.authorize_url) {
        window.location.href = data.authorize_url;
        return;
      }
      setStepError("SSO did not return an authorize URL.");
      setBusy(false);
    } catch (err) {
      setBusy(false);
      setStepError(formatApiError(err) || "Could not start SSO.");
    }
  }

  async function handleLocal(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true);
    setStepError("");
    try {
      const res = await redeemInviteLocal({
        token,
        username: username.trim(),
        password,
        preferredName: preferredName.trim() || undefined,
        curatorId: curatorLocked ? undefined : effectiveCuratorId || undefined,
      });
      finishJoin(res?.user, res?.curator_id);
    } catch (err) {
      setStepError(formatApiError(err) || "Could not complete invite.");
    } finally {
      setBusy(false);
    }
  }

  function handleContinueFromStep1(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setStepError("");
    if (localEnabled && !username.trim() && preferredName.trim().length >= 2) {
      setUsername(preferredName.trim());
    }
    setStep(2);
  }

  function handleEnterApp() {
    const sheet = readNativeSheet(window.location.search);
    if (sheet) {
      void finishNativeSheet(sheet)
        .then((finished) => {
          window.location.href = String(finished.redirect || "");
        })
        .catch((caught) => setFinishError(formatApiError(caught)));
      return;
    }
    const flags = features?.features as Record<string, unknown> | undefined;
    const target = resolveDefaultHome({
      defaultPage: joined?.defaultPage,
      llmConfigured: Boolean(flags?.llm_configured),
    });
    navigate(target, { replace: true });
  }

  const hasFatalError = !loading && (!invite || Boolean(error));
  const greetingName = joined?.preferredName || joined?.displayName || preferredName.trim();
  const lede = joinLede({
    loading,
    hasInvite: Boolean(invite),
    methods,
    plexMatched: Boolean(invite?.plex_matched),
  });

  return (
    <div className="au" data-testid="auth-join-page">
      <aside className="au-l" aria-label="Projectionist" data-testid="auth-join-brand">
        <div className={`au-art${hasFatalError ? " au-art--error" : ""}`}>
          <ProjectorIllustration width={440} auth />
        </div>
        <div className="au-wm">
          <span className="au-wm-mark" aria-hidden="true">
            <BrandLamp pulse={hasFatalError ? "error" : "idle"} />
          </span>
          Projectionist
        </div>
        <p className="au-home" data-testid="auth-join-home">
          Lights down. You&apos;re home.
        </p>
        <p className="au-srv" data-testid="auth-join-status">
          {hostLabel ? `Projectionist at ${hostLabel}` : "Projectionist"}
          {" · "}
          {features ? (
            <span className="au-srv-ok">connected</span>
          ) : hasFatalError ? (
            <span className="au-srv-err">unavailable</span>
          ) : (
            <span>connecting…</span>
          )}
        </p>
      </aside>

      <main id="main" tabIndex={-1} className="au-r">
        <div className="au-card auj-card" data-testid="auth-join-card">
          {loading ? (
            <>
              <h1 className="au-h">Checking your invite</h1>
              <p className="au-s">{lede}</p>
              <div data-testid="join-loading">
                <InlineBusy label="Checking your invite" testId="join-loading-busy" />
              </div>
            </>
          ) : hasFatalError ? (
            <div data-testid="join-invalid-state">
              <p className="auj-eyebrow">Invite link</p>
              <h1 className="au-h">{errorHeadingFor(token, error)}</h1>
              <p className="au-s">{lede}</p>
              <div className="au-error" role="alert" data-testid="join-error">
                <span className="material-symbols-outlined" aria-hidden="true">
                  error
                </span>
                <span className="au-error-text">{error || "This invite is not valid."}</span>
              </div>
              <div className="auj-actions">
                <Link
                  to="/login"
                  className="au-btn au-btn--primary"
                  data-testid="join-back-to-login"
                >
                  Go to sign in
                </Link>
              </div>
            </div>
          ) : (
            <>
              <ol
                className="auj-steps"
                aria-label={`Onboarding progress: step ${step} of 3, ${joinStepLabel(step, isYouth)}`}
                data-testid="join-steps"
              >
                {[1, 2, 3].map((idx) => (
                  <li
                    key={idx}
                    className={`auj-step${idx <= step ? " auj-step--on" : ""}`}
                    aria-current={idx === step ? "step" : undefined}
                  />
                ))}
              </ol>

              {step === 1 ? (
                <form onSubmit={handleContinueFromStep1} data-testid="join-step-1">
                  <p className="auj-eyebrow">
                    Step 1 of 3 · {isYouth ? "Youth account" : "Pick your curator"}
                  </p>
                  <h1 className="au-h">{joinSeatHeading(inviter)}</h1>
                  {joinCuratorWelcome(activeCurator?.name || "") ? (
                    <p className="auj-welcome" data-testid="join-curator-welcome">
                      {joinCuratorWelcome(activeCurator?.name || "")}
                    </p>
                  ) : null}
                  <p className="au-s">
                    {isYouth
                      ? joinYouthApproval(inviter)
                      : "Choose who you’d like to talk to about movies and TV. You can switch curators anytime in Settings."}
                  </p>

                  <div className="auj-inviter-meta">
                    {isYouth ? (
                      <span className="auj-badge auj-badge--youth" data-testid="join-youth-badge">
                        <KitIcon name="verified_user" size={16} />
                        Youth account · Up to {invite?.youth_max_rating || "PG-13"}
                      </span>
                    ) : (
                      <span className="auj-badge">
                        <span className="material-symbols-outlined" aria-hidden="true">
                          group
                        </span>
                        Household member
                      </span>
                    )}
                    {expiryLabel ? <span>Link expires {expiryLabel}</span> : null}
                  </div>

                  {curatorLocked ? (
                    <section
                      className="auj-youth-card"
                      aria-label="Assigned Youth curator"
                      data-testid="join-youth-curator-card"
                    >
                      <div className="auj-youth-row">
                        <span
                          className={`auj-av ${toneClass(activeCurator?.accent_tone)}`}
                          aria-hidden="true"
                        >
                          {activeCurator?.avatar || "S"}
                        </span>
                        <div>
                          <p className="auj-youth-title">{activeCurator?.name || "Spark"}</p>
                          <p className="auj-youth-sub">
                            {activeCurator?.tagline || "Youth-friendly curator"} · chosen for Youth
                            accounts
                          </p>
                        </div>
                      </div>
                      {activeCurator?.sample_note ? (
                        <p className="auj-sample">“{activeCurator.sample_note}”</p>
                      ) : null}
                      <p className="auj-youth-note">
                        Ratings are capped at <strong>{invite?.youth_max_rating || "PG-13"}</strong>{" "}
                        and unrated titles stay hidden.
                      </p>
                    </section>
                  ) : (
                    <div
                      className="auj-grid"
                      role="radiogroup"
                      aria-label="Choose your curator"
                      data-testid="join-curator-grid"
                    >
                      {curators.map((curator) => {
                        const selected = curator.id === effectiveCuratorId;
                        return (
                          <button
                            key={curator.id}
                            type="button"
                            role="radio"
                            aria-checked={selected}
                            className={`auj-pc${selected ? " auj-pc--on" : ""}`}
                            data-testid={`join-curator-${curator.id}`}
                            onClick={() => setSelectedCuratorId(curator.id)}
                          >
                            <span className="auj-pc-head">
                              <span
                                className={`auj-av ${toneClass(curator.accent_tone)}`}
                                aria-hidden="true"
                              >
                                {curator.avatar}
                              </span>
                              <span className="auj-pc-meta">
                                <span className="auj-pc-name">{curator.name}</span>
                                <span className="auj-pc-tag">{curator.tagline}</span>
                              </span>
                              {selected ? (
                                <span
                                  className="material-symbols-outlined auj-pc-check"
                                  aria-hidden="true"
                                >
                                  check_circle
                                </span>
                              ) : null}
                            </span>
                            <span className="auj-sample">“{curator.sample_note}”</span>
                          </button>
                        );
                      })}
                    </div>
                  )}

                  <div className="auj-field">
                    <label className="auj-label" htmlFor="join-preferred-name">
                      What should we call you?
                    </label>
                    <input
                      id="join-preferred-name"
                      type="text"
                      className="auj-input"
                      data-testid="join-preferred-name"
                      value={preferredName}
                      onChange={(e) => setPreferredName(e.target.value)}
                      placeholder="Your first name or nickname (optional)"
                      maxLength={80}
                      autoComplete="given-name"
                    />
                    <p className="auj-hint">
                      Used by your curator in greetings and notes. You can change it anytime.
                    </p>
                  </div>

                  <div className="auj-actions">
                    <button
                      type="submit"
                      className="au-btn au-btn--primary"
                      data-testid="join-step1-continue"
                    >
                      Continue
                      <span className="material-symbols-outlined" aria-hidden="true">
                        arrow_forward
                      </span>
                    </button>
                  </div>
                </form>
              ) : step === 2 ? (
                <div data-testid="join-step-2">
                  <p className="auj-eyebrow">Step 2 of 3 · Sign in</p>
                  <h1 className="au-h">Set up your sign-in</h1>
                  <p className="au-s">{lede}</p>
                  {invite?.plex_matched ? (
                    <p className="au-s" data-testid="join-plex-matched">
                      Your viewing is already matched to your Plex user. Connect Plex later only if
                      you want your watchlist.
                    </p>
                  ) : null}

                  {activeCurator ? (
                    <div className="auj-summary" data-testid="join-step2-summary">
                      <div className="auj-summary-left">
                        <span
                          className={`auj-av ${toneClass(activeCurator.accent_tone)}`}
                          aria-hidden="true"
                        >
                          {activeCurator.avatar}
                        </span>
                        <div>
                          <p className="auj-summary-title">
                            {activeCurator.name}
                            {preferredName.trim() ? ` · ${preferredName.trim()}` : ""}
                          </p>
                          <p className="auj-summary-sub">
                            {isYouth
                              ? `Youth account · Up to ${invite?.youth_max_rating || "PG-13"}`
                              : activeCurator.tagline}
                          </p>
                        </div>
                      </div>
                      <button
                        type="button"
                        className="au-text-btn"
                        disabled={busy}
                        onClick={() => {
                          stopPinWait();
                          setStepError("");
                          setStep(1);
                        }}
                      >
                        Change
                      </button>
                    </div>
                  ) : null}

                  {stepError ? (
                    <div className="au-error" role="alert" data-testid="join-step-error">
                      <span className="material-symbols-outlined" aria-hidden="true">
                        error
                      </span>
                      <span className="au-error-text">{stepError}</span>
                    </div>
                  ) : null}

                  {waitingForPlex ? (
                    <div
                      className="au-subform"
                      role="status"
                      aria-live="polite"
                      data-testid="join-plex-wait"
                    >
                      <h2 className="au-subform-title">Waiting for Plex</h2>
                      <p className="au-subform-help">
                        Finish signing in with Plex in the window that opened. This page continues
                        automatically.
                      </p>
                      <div className="au-subform-actions">
                        {authUrl ? (
                          <a
                            href={authUrl}
                            target="_blank"
                            rel="noopener noreferrer"
                            className="au-link-btn"
                          >
                            Open Plex sign-in
                          </a>
                        ) : null}
                        <button type="button" className="au-text-btn" onClick={stopPinWait}>
                          Cancel
                        </button>
                      </div>
                    </div>
                  ) : (
                    <>
                      {plexEnabled ? (
                        <div className="au-method">
                          <button
                            type="button"
                            className="au-btn au-btn--primary"
                            data-testid="join-plex-btn"
                            disabled={busy}
                            onClick={handlePlex}
                          >
                            <span className="material-symbols-outlined" aria-hidden="true">
                              movie
                            </span>
                            Continue with Plex
                          </button>
                        </div>
                      ) : null}

                      {oidcEnabled ? (
                        <div className="au-method">
                          <button
                            type="button"
                            className={`au-btn ${plexEnabled ? "au-btn--ghost" : "au-btn--primary"}`}
                            data-testid="join-oidc-btn"
                            disabled={busy}
                            onClick={handleOidc}
                          >
                            <span className="material-symbols-outlined" aria-hidden="true">
                              passkey
                            </span>
                            Continue with {oidcName}
                          </button>
                        </div>
                      ) : null}

                      {localEnabled ? (
                        showLocal || localOnly ? (
                          <form
                            onSubmit={handleLocal}
                            className="au-subform"
                            data-testid="join-local-form"
                          >
                            <div className="au-subform-head">
                              <h2 className="au-subform-title">Username and password</h2>
                            </div>
                            <div className="au-subform-fields">
                              <div>
                                <label className="auj-label" htmlFor="join-username">
                                  Username
                                </label>
                                <input
                                  id="join-username"
                                  type="text"
                                  className="auj-input"
                                  data-testid="join-username"
                                  value={username}
                                  onChange={(e) => setUsername(e.target.value)}
                                  minLength={2}
                                  maxLength={120}
                                  autoComplete="username"
                                  required
                                />
                              </div>
                              <div>
                                <label className="auj-label" htmlFor="join-password">
                                  Password
                                </label>
                                <input
                                  id="join-password"
                                  type="password"
                                  className="auj-input"
                                  data-testid="join-password"
                                  value={password}
                                  onChange={(e) => setPassword(e.target.value)}
                                  minLength={8}
                                  maxLength={200}
                                  autoComplete="new-password"
                                  required
                                />
                                <p className="auj-hint">At least 8 characters.</p>
                              </div>
                            </div>
                            <div className="auj-actions">
                              <button
                                type="button"
                                className="auj-back"
                                disabled={busy}
                                onClick={() => {
                                  setStepError("");
                                  setStep(1);
                                }}
                              >
                                <span className="material-symbols-outlined" aria-hidden="true">
                                  arrow_back
                                </span>
                                Back
                              </button>
                              <button
                                type="submit"
                                className="au-btn au-btn--primary"
                                data-testid="join-local-submit"
                                disabled={busy}
                              >
                                {busy ? "Creating account…" : "Create account"}
                              </button>
                            </div>
                          </form>
                        ) : (
                          <div className="au-method">
                            <button
                              type="button"
                              className="au-btn au-btn--ghost"
                              data-testid="join-show-local"
                              disabled={busy}
                              onClick={() => setShowLocal(true)}
                            >
                              <span className="material-symbols-outlined" aria-hidden="true">
                                password
                              </span>
                              Use a username and password instead
                            </button>
                          </div>
                        )
                      ) : null}

                      {!(localEnabled && (showLocal || localOnly)) ? (
                        <div className="auj-actions">
                          <button
                            type="button"
                            className="auj-back"
                            disabled={busy}
                            onClick={() => {
                              setStepError("");
                              setStep(1);
                            }}
                          >
                            <span className="material-symbols-outlined" aria-hidden="true">
                              arrow_back
                            </span>
                            Back
                          </button>
                        </div>
                      ) : null}
                    </>
                  )}

                  {appHref ? (
                    <p className="auj-app-row">
                      Have the native app?{" "}
                      <a href={appHref} data-testid="join-open-in-app">
                        Open this invite in the app
                      </a>
                    </p>
                  ) : null}
                </div>
              ) : (
                <div data-testid="join-step-3">
                  <p className="auj-eyebrow">Step 3 of 3 · Ready</p>
                  <h1 className="au-h">
                    {greetingName ? `Welcome, ${greetingName}` : "You’re all set"}
                  </h1>
                  <p className="au-s">
                    Your account is active and your curator is ready to help you find something good
                    tonight.
                  </p>

                  <div className="auj-done-card" data-testid="join-done-summary">
                    <div className="auj-done-icon" aria-hidden="true">
                      <span className="material-symbols-outlined">check_circle</span>
                    </div>
                    {activeCurator ? (
                      <div className="auj-youth-row">
                        <span
                          className={`auj-av ${toneClass(activeCurator.accent_tone)}`}
                          aria-hidden="true"
                        >
                          {activeCurator.avatar}
                        </span>
                        <div>
                          <p className="auj-youth-title">{activeCurator.name}</p>
                          <p className="auj-youth-sub">{activeCurator.tagline}</p>
                        </div>
                      </div>
                    ) : null}
                    {activeCurator?.sample_note ? (
                      <p className="auj-sample">“{activeCurator.sample_note}”</p>
                    ) : null}
                    {joined?.isYouth ? (
                      <div>
                        <span className="auj-badge auj-badge--youth">
                          <KitIcon name="verified_user" size={16} />
                          Youth account · Up to {invite?.youth_max_rating || "PG-13"}
                        </span>
                      </div>
                    ) : null}
                  </div>

                  <div className="auj-actions">
                    {finishError ? (
                      <p className="au-s" data-testid="join-finish-error">
                        {finishError}
                      </p>
                    ) : null}
                    <button
                      type="button"
                      className="au-btn au-btn--primary"
                      data-testid="join-finish-enter"
                      onClick={handleEnterApp}
                    >
                      Start exploring
                      <span className="material-symbols-outlined" aria-hidden="true">
                        arrow_forward
                      </span>
                    </button>
                  </div>
                </div>
              )}
            </>
          )}

          <footer className="au-foot">
            <Link
              to={
                readNativeSheet(window.location.search)
                  ? `/login?${nativeSheetSearch(readNativeSheet(window.location.search)!)}`
                  : "/login"
              }
            >
              Sign in
            </Link>
            <span aria-hidden="true">·</span>
            <Link to="/privacy">Privacy</Link>
            <span aria-hidden="true">·</span>
            <Link to="/help">Help</Link>
          </footer>
        </div>
      </main>
    </div>
  );
}
