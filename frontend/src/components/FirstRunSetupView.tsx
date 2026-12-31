import { useCallback, useEffect, useMemo, useRef, useState, type FormEvent } from "react";
import { Link, useNavigate } from "react-router-dom";
import { renderSVG } from "uqr";
import {
  createInvite,
  formatApiError,
  getFirstRunSetup,
  getLibraryQuickPick,
  getPersonaPresets,
  getPlexSections,
  putPersona,
  saveFirstRunSetup,
  saveFirstRunSetupStep,
  testPlex,
  type FirstRunSetupState,
  type SetupLibraryRole,
} from "../api/client";
import BrandLamp from "./BrandLamp";
import InlineAlert from "./InlineAlert";
import SetupFlowBar from "./SetupFlowBar";
import { Skeleton } from "./states";
import { libraryWatchPath } from "../lib/theaterPlayer";
import { setSetupReminderFlag } from "../hooks/useSetupReminder";
import { clearAuthSnapshot } from "../lib/authGate.js";
import {
  buildLibrarySavePayload,
  curatorFirstLine,
  FIRST_RUN_STEPS,
  formatLibraryMeta,
  LIBRARY_ROLE_OPTIONS,
  mergePlexSectionsWithSelection,
  prevStep,
  SETUP_VOICES,
  stepIndex,
  stepRailStatus,
  uiStepFromServer,
  type RawPlexSection,
  type SetupLibraryRow,
  type SetupUiStep,
} from "../lib/firstRunSetup";

function extractPlexSections(payload: any): { sections: RawPlexSection[]; serverName: string } {
  const list = Array.isArray(payload)
    ? payload
    : Array.isArray(payload?.sections)
      ? payload.sections
      : Array.isArray(payload?.items)
        ? payload.items
        : [];
  const serverName = String(payload?.server_name || payload?.friendly_name || "").trim();
  return { sections: list, serverName };
}

/**
 * First-run owner setup wizard (11h, design/boards/auth/setup-libraries.html,
 * design/specs/auth.md §4).
 *
 * Uses the Admin frame without the sidebar: left step rail (.setup-rail) +
 * focused right column (.setup-main) with four steps:
 *   Connect Plex -> Choose libraries -> Invite people -> Done
 */
export default function FirstRunSetupView() {
  const navigate = useNavigate();
  const primaryActionRef = useRef<HTMLButtonElement | null>(null);

  const [loading, setLoading] = useState(true);
  const [setupState, setSetupState] = useState<FirstRunSetupState | null>(null);
  const [activeStep, setActiveStep] = useState<SetupUiStep>("plex");
  const [error, setError] = useState("");
  const [statusMessage, setStatusMessage] = useState("");
  const [busy, setBusy] = useState(false);

  // Step 1: Connect Plex
  const [plexUrl, setPlexUrl] = useState("");
  const [plexToken, setPlexToken] = useState("");
  const [showToken, setShowToken] = useState(false);
  const [plexTestState, setPlexTestState] = useState<{
    pending?: boolean;
    ok?: boolean;
    message?: string;
  } | null>(null);

  // Step 2: Choose libraries
  const [libraryRows, setLibraryRows] = useState<SetupLibraryRow[]>([]);
  const [librariesLoading, setLibrariesLoading] = useState(false);
  const [librariesError, setLibrariesError] = useState("");
  const [plexServerName, setPlexServerName] = useState("");
  const [manualTitle, setManualTitle] = useState("");
  const [manualRole, setManualRole] = useState<SetupLibraryRole>("movies");

  // Step 3: Invite people + optional extras
  const [inviteNote, setInviteNote] = useState("");
  const [inviteAudience, setInviteAudience] = useState<"adult" | "youth">("adult");
  const [inviteBusy, setInviteBusy] = useState(false);
  const [createdInviteUrl, setCreatedInviteUrl] = useState("");
  const [copiedInvite, setCopiedInvite] = useState(false);
  const [curatorName, setCuratorName] = useState("");
  const [curatorVoice, setCuratorVoice] = useState<(typeof SETUP_VOICES)[number]["id"]>("warm");
  const [curatorGreeting, setCuratorGreeting] = useState("");
  const [tonightPick, setTonightPick] = useState<{
    title: string;
    line: string;
    ratingKey: string;
  } | null>(null);
  const [tmdbKey, setTmdbKey] = useState("");

  const syncState = useCallback((next: FirstRunSetupState, { followStep = false } = {}) => {
    setSetupState(next);
    setSetupReminderFlag(Boolean(next.reminder));
    clearAuthSnapshot();
    if (next.steps.plex.server_url) {
      setPlexUrl((prev) => prev || next.steps.plex.server_url);
    }
    if (next.steps.curator.curator_name) {
      setCuratorName((prev) => prev || next.steps.curator.curator_name);
    }
    if (followStep) {
      setActiveStep(uiStepFromServer(next.step, Boolean(next.steps.curator.complete)));
    }
  }, []);

  const loadLibraries = useCallback(
    async (savedSelected: FirstRunSetupState["steps"]["libraries"]["selected"]) => {
      setLibrariesLoading(true);
      setLibrariesError("");
      try {
        const payload = await getPlexSections();
        const { sections, serverName } = extractPlexSections(payload);
        if (serverName) setPlexServerName(serverName);
        setLibraryRows(mergePlexSectionsWithSelection(sections, savedSelected));
      } catch {
        const fallback = mergePlexSectionsWithSelection([], savedSelected);
        setLibraryRows(fallback);
        setLibrariesError(
          fallback.length
            ? "Showing your saved libraries. You can reconnect Plex or add another below."
            : "Couldn't list libraries from Plex yet. Add a library name below or skip for now.",
        );
      } finally {
        setLibrariesLoading(false);
      }
    },
    [],
  );

  useEffect(() => {
    let cancelled = false;
    getFirstRunSetup()
      .then((data) => {
        if (cancelled) return;
        syncState(data, { followStep: true });
        if (data.steps.libraries.selected.length) {
          setLibraryRows(mergePlexSectionsWithSelection([], data.steps.libraries.selected));
        }
      })
      .catch((err) => {
        if (!cancelled) setError(formatApiError(err) || "Couldn't load setup state.");
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [syncState]);

  useEffect(() => {
    if (loading || activeStep !== "libraries" || !setupState) return;
    if (setupState.steps.plex.connected) {
      void loadLibraries(setupState.steps.libraries.selected);
    } else if (!libraryRows.length && setupState.steps.libraries.selected.length) {
      setLibraryRows(mergePlexSectionsWithSelection([], setupState.steps.libraries.selected));
    }
    // Intentionally load sections when entering step 2 or after Plex connects.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [activeStep, loading, setupState?.steps.plex.connected]);

  // auth.md Accessibility: focus lands on the primary button when a step loads.
  useEffect(() => {
    if (loading) return;
    primaryActionRef.current?.focus();
  }, [activeStep, loading]);

  useEffect(() => {
    if (activeStep !== "curator") return undefined;
    let cancelled = false;
    getPersonaPresets()
      .then((rows) => {
        if (cancelled || !Array.isArray(rows)) return;
        const voice = SETUP_VOICES.find((item) => item.id === curatorVoice) || SETUP_VOICES[0];
        const match = rows.find((row: { id?: string }) => row?.id === voice.preset);
        setCuratorGreeting(String(match?.welcome_greeting || ""));
      })
      .catch(() => {
        if (!cancelled) setCuratorGreeting("");
      });
    return () => {
      cancelled = true;
    };
  }, [activeStep, curatorVoice]);

  useEffect(() => {
    if (activeStep !== "done") return undefined;
    let cancelled = false;
    getLibraryQuickPick()
      .then((body: { item?: { title?: string; rating_key?: string } | null }) => {
        if (cancelled) return;
        const title = String(body?.item?.title || "").trim();
        const ratingKey = String(body?.item?.rating_key || "").trim();
        if (!title) {
          setTonightPick(null);
          return;
        }
        setTonightPick({
          title,
          ratingKey,
          line: curatorFirstLine(curatorName, curatorGreeting),
        });
      })
      .catch(() => {
        if (!cancelled) setTonightPick(null);
      });
    return () => {
      cancelled = true;
    };
  }, [activeStep, curatorGreeting, curatorName]);

  const currentStepNumber = Math.min(stepIndex(activeStep) + 1, 6);
  const plexConnected = Boolean(setupState?.steps.plex.connected);

  const selectedCount = useMemo(
    () => libraryRows.filter((row) => row.selected).length,
    [libraryRows],
  );

  const inviteQrSvg = useMemo(() => {
    if (!createdInviteUrl) return "";
    try {
      return renderSVG(createdInviteUrl, { ecc: "M", border: 2 });
    } catch {
      return "";
    }
  }, [createdInviteUrl]);

  async function handleTestPlex() {
    setError("");
    setPlexTestState({ pending: true });
    try {
      const body: Record<string, string> = {};
      if (plexUrl.trim()) body.plex_url = plexUrl.trim();
      if (plexToken.trim()) body.plex_token = plexToken.trim();
      const started = Date.now();
      const result = await testPlex(body);
      const ok = Boolean(result?.ok ?? true);
      const elapsed = Date.now() - started;
      const fallback = ok ? `Connected to Plex in ${elapsed} ms.` : "Couldn't reach Plex.";
      setPlexTestState({
        ok,
        message: String(result?.message || fallback),
      });
    } catch (err) {
      setPlexTestState({ ok: false, message: formatApiError(err) || "Couldn't reach Plex." });
    }
  }

  async function handleSavePlex(event: FormEvent) {
    event.preventDefault();
    setError("");
    setStatusMessage("");
    const url = plexUrl.trim();
    const token = plexToken.trim();
    if (!plexConnected && (!url || !token)) {
      setError("Enter both your Plex server URL and Plex token to continue.");
      return;
    }
    if (plexConnected && !token && url === (setupState?.steps.plex.server_url || "")) {
      setActiveStep("libraries");
      return;
    }
    setBusy(true);
    try {
      const updated = await saveFirstRunSetupStep("plex", {
        ...(url ? { plex_url: url } : {}),
        ...(token ? { plex_token: token } : {}),
      });
      setPlexToken("");
      syncState(updated);
      setStatusMessage("Plex server saved.");
      setActiveStep("libraries");
    } catch (err) {
      setError(formatApiError(err) || "Couldn't save Plex settings.");
    } finally {
      setBusy(false);
    }
  }

  function toggleLibrary(key: string) {
    setLibraryRows((rows) =>
      rows.map((row) => (row.key === key ? { ...row, selected: !row.selected } : row)),
    );
  }

  function changeLibraryRole(key: string, role: SetupLibraryRole) {
    setLibraryRows((rows) =>
      rows.map((row) =>
        row.key === key ? { ...row, role, youthSafe: role === "kids" ? true : row.youthSafe } : row,
      ),
    );
  }

  function toggleYouthSees(key: string) {
    setLibraryRows((rows) =>
      rows.map((row) => (row.key === key ? { ...row, youthSafe: !row.youthSafe } : row)),
    );
  }

  function handleAddManualLibrary() {
    const title = manualTitle.trim();
    if (!title) return;
    setLibraryRows((rows) => {
      if (rows.some((row) => row.title.toLowerCase() === title.toLowerCase())) return rows;
      return [
        ...rows,
        {
          key: `manual:${title.toLowerCase().replace(/\s+/g, "-")}`,
          title,
          role: manualRole,
          youthSafe: manualRole === "kids",
          selected: true,
          itemCount: null,
          path: "",
        },
      ];
    });
    setManualTitle("");
    setLibrariesError("");
  }

  async function handleSaveLibraries() {
    setError("");
    setStatusMessage("");
    const payload = buildLibrarySavePayload(libraryRows);
    if (!payload.selected_libraries.length) {
      setError("Pick at least one library, or choose Skip for now.");
      return;
    }
    setBusy(true);
    try {
      const updated = await saveFirstRunSetupStep("libraries", payload);
      syncState(updated);
      setStatusMessage("Library choices saved.");
      setActiveStep("curator");
    } catch (err) {
      setError(formatApiError(err) || "Couldn't save your library choices.");
    } finally {
      setBusy(false);
    }
  }

  async function handleSkipStep(step: "libraries" | "invite") {
    setError("");
    setStatusMessage("");
    setBusy(true);
    try {
      const updated = await saveFirstRunSetupStep(step, { skip: true });
      syncState(updated);
      setStatusMessage(
        step === "libraries"
          ? "Skipped libraries for now. Finish setting up on Admin Home whenever you like."
          : "Skipped invitations for now. Finish setting up on Admin Home whenever you like.",
      );
      setActiveStep(step === "libraries" ? "curator" : "done");
    } catch (err) {
      setError(formatApiError(err) || "Couldn't skip this step.");
    } finally {
      setBusy(false);
    }
  }

  async function handleSaveCurator() {
    setError("");
    setStatusMessage("");
    setBusy(true);
    try {
      const voice = SETUP_VOICES.find((item) => item.id === curatorVoice) || SETUP_VOICES[0];
      if (curatorName.trim()) {
        const updated = await saveFirstRunSetup({ curator_name: curatorName.trim() });
        syncState(updated);
      }
      await putPersona({ apply_preset: voice.preset }).catch(() => null);
      setStatusMessage("Curator saved.");
      setActiveStep("invite");
    } catch (err) {
      setError(formatApiError(err) || "Couldn't save the curator.");
    } finally {
      setBusy(false);
    }
  }

  async function handleCreateInvite() {
    setError("");
    setInviteBusy(true);
    setCopiedInvite(false);
    try {
      const created: any = await createInvite({
        role: "member",
        is_youth: inviteAudience === "youth",
        ...(inviteNote.trim() ? { note: inviteNote.trim() } : {}),
      });
      const rawUrl = String(created?.invite_url || created?.url || "").trim();
      const token = String(created?.token || "").trim();
      const fullUrl =
        rawUrl ||
        (token ? `${window.location.origin}/join?token=${encodeURIComponent(token)}` : "");
      setCreatedInviteUrl(fullUrl);
      setInviteNote("");
      setStatusMessage("Invite link created.");
    } catch (err) {
      setError(formatApiError(err) || "Couldn't create an invite link.");
    } finally {
      setInviteBusy(false);
    }
  }

  async function handleCopyInvite() {
    if (!createdInviteUrl) return;
    try {
      await navigator.clipboard.writeText(createdInviteUrl);
      setCopiedInvite(true);
      setStatusMessage("Invite link copied.");
    } catch {
      setStatusMessage("Select and copy the invite link above.");
    }
  }

  async function handleSaveInviteStep() {
    setError("");
    setStatusMessage("");
    setBusy(true);
    try {
      const updated = await saveFirstRunSetupStep("invite", {
        invite_reviewed: true,
        ...(curatorName.trim() ? { curator_name: curatorName.trim() } : {}),
        ...(tmdbKey.trim() ? { tmdb_api_key: tmdbKey.trim() } : {}),
      });
      setTmdbKey("");
      syncState(updated);
      setStatusMessage("Household preferences saved.");
      setActiveStep("done");
    } catch (err) {
      setError(formatApiError(err) || "Couldn't save this step.");
    } finally {
      setBusy(false);
    }
  }

  async function completeSetup(target: string) {
    setError("");
    setBusy(true);
    try {
      const updated = await saveFirstRunSetupStep("done", { complete: true });
      syncState(updated);
      navigate(target, { replace: true });
    } catch (err) {
      setError(formatApiError(err) || "Couldn't finish setup.");
    } finally {
      setBusy(false);
    }
  }

  async function handleFinishSetup() {
    const watch = tonightPick?.ratingKey ? libraryWatchPath(tonightPick.ratingKey) : "";
    await completeSetup(watch || "/explore");
  }

  function handleSelectRailStep(target: SetupUiStep) {
    if (target === "unlock" || target === "you") return;
    if (target !== "plex" && !plexConnected && !setupState?.completed) return;
    setError("");
    setActiveStep(target);
  }

  const serverLabel =
    plexServerName ||
    (setupState?.steps.plex.server_url ? setupState.steps.plex.server_url : "your Plex server");

  return (
    <div className="setup-shell" data-testid="first-run-setup">
      <aside className="setup-rail" aria-label="Setup progress">
        <div className="setup-brand">
          <span className="setup-brand-mark" aria-hidden="true">
            <BrandLamp pulse="idle" />
          </span>
          <span className="setup-brand-name">Projectionist</span>
        </div>

        <nav
          className="setup-steps"
          aria-label="First-run setup steps"
          data-testid="setup-step-rail"
        >
          {FIRST_RUN_STEPS.map((item) => {
            const status = stepRailStatus(item.id, activeStep, setupState);
            const disabled =
              item.id === "unlock" ||
              item.id === "you" ||
              (item.id !== "plex" && !plexConnected && !setupState?.completed);
            return (
              <button
                key={item.id}
                type="button"
                className={`setup-step is-${status}`}
                aria-current={activeStep === item.id ? "step" : undefined}
                disabled={disabled}
                data-testid={`setup-rail-${item.id}`}
                onClick={() => handleSelectRailStep(item.id)}
              >
                <span className="setup-step-badge" aria-hidden="true">
                  {status === "done" ? (
                    <span className="material-symbols-outlined">check</span>
                  ) : (
                    item.number
                  )}
                </span>
                <span className="setup-step-label">{item.label}</span>
                {status === "skipped" ? <span className="setup-step-tag">Skipped</span> : null}
              </button>
            );
          })}
        </nav>

        <div className="setup-rail-foot">
          <Link to="/explore" className="setup-rail-exit" data-testid="setup-exit-explore">
            Go to Explore
          </Link>
        </div>
      </aside>

      <main id="main" tabIndex={-1} className="setup-main">
        <div className="setup-live" role="status" aria-live="polite">
          {statusMessage}
        </div>

        {loading ? (
          <div className="setup-loading" data-testid="setup-loading">
            <Skeleton kind="hero" testId="setup-loading-skeleton" label="Loading setup" />
          </div>
        ) : (
          <div className="setup-content">
            <SetupFlowBar current={activeStep} />
            <p className="setup-eyebrow" data-testid="setup-step-eyebrow">
              {activeStep === "done" ? "Lights down." : `Step ${currentStepNumber} of 6`}
            </p>

            {error ? <InlineAlert type="error" message={error} /> : null}

            {activeStep === "plex" ? (
              <form className="setup-panel" onSubmit={handleSavePlex} data-testid="setup-step-plex">
                <h1 className="setup-h1">Plex server</h1>
                <p className="setup-sub">
                  {plexConnected
                    ? `${serverLabel} is connected. Use another server if this is the wrong one.`
                    : "Found automatically when Plex answers. Projectionist reads your library and never modifies your media files."}
                </p>

                <div className="setup-card">
                  <div className="setup-card-head">
                    <span className="setup-card-title">Plex Media Server</span>
                    <span
                      className={`setup-pill ${plexConnected ? "is-ok" : "is-mut"}`}
                      data-testid="setup-plex-pill"
                    >
                      <i aria-hidden="true" />
                      {plexConnected ? "Connected" : "Required"}
                    </span>
                  </div>

                  <div className="setup-fields">
                    <div className="setup-field">
                      <label htmlFor="setup-plex-url">Server URL</label>
                      <input
                        id="setup-plex-url"
                        type="url"
                        value={plexUrl}
                        onChange={(e) => setPlexUrl(e.target.value)}
                        placeholder="http://192.168.1.10:32400"
                        autoComplete="url"
                        data-testid="setup-plex-url"
                      />
                      <span className="setup-hint">
                        The local or container address where Projectionist can reach Plex.
                      </span>
                    </div>

                    <div className="setup-field">
                      <label htmlFor="setup-plex-token">Plex token</label>
                      <div className="setup-input-row">
                        <input
                          id="setup-plex-token"
                          type={showToken ? "text" : "password"}
                          value={plexToken}
                          onChange={(e) => setPlexToken(e.target.value)}
                          placeholder={
                            plexConnected
                              ? "Saved — enter a new token to replace"
                              : "Paste your X-Plex-Token"
                          }
                          autoComplete="off"
                          data-testid="setup-plex-token"
                        />
                        <button
                          type="button"
                          className="setup-btn-ghost"
                          onClick={() => setShowToken((v) => !v)}
                        >
                          {showToken ? "Hide" : "Show"}
                        </button>
                      </div>
                      <span className="setup-hint">
                        Stored on your server only and never returned to the browser.
                      </span>
                    </div>
                  </div>

                  <div className="setup-test-row">
                    <button
                      type="button"
                      className="setup-btn-ghost"
                      disabled={busy || Boolean(plexTestState?.pending)}
                      onClick={() => void handleTestPlex()}
                      data-testid="setup-plex-test"
                    >
                      {plexTestState?.pending ? "Testing…" : "Test connection"}
                    </button>
                    {plexTestState && !plexTestState.pending ? (
                      <span
                        className={`setup-pill ${plexTestState.ok ? "is-ok" : "is-err"}`}
                        data-testid="setup-plex-test-result"
                      >
                        <i aria-hidden="true" />
                        {plexTestState.message}
                      </span>
                    ) : null}
                  </div>
                </div>

                <div className="setup-actions">
                  <span className="setup-actions-hint">
                    Connect Plex is required before Projectionist can index your titles.
                  </span>
                  <div className="setup-actions-end">
                    <button
                      ref={primaryActionRef}
                      type="submit"
                      className="setup-btn-primary"
                      disabled={busy}
                      data-testid="setup-continue"
                    >
                      {busy ? "Saving…" : plexConnected ? "Continue" : "Save & continue"}
                    </button>
                  </div>
                </div>
              </form>
            ) : null}

            {activeStep === "libraries" ? (
              <section className="setup-panel" data-testid="setup-step-libraries">
                <h1 className="setup-h1">Libraries</h1>
                <p className="setup-sub">
                  Found on <b>{serverLabel}</b>. Switch each library on, and say whether Youth can
                  see it.
                </p>

                {librariesLoading ? (
                  <p className="setup-muted-note" data-testid="setup-libraries-loading">
                    Checking Plex libraries…
                  </p>
                ) : null}

                {librariesError ? (
                  <p className="setup-muted-note" role="status">
                    {librariesError}
                  </p>
                ) : null}

                <div className="setup-lib-list" data-testid="setup-library-list">
                  {libraryRows.map((row) => {
                    const meta = formatLibraryMeta(row);
                    return (
                      <div
                        key={row.key}
                        className={`setup-lib${row.selected ? " is-selected" : ""}`}
                        data-testid={`setup-lib-${row.key}`}
                      >
                        <button
                          type="button"
                          role="checkbox"
                          aria-checked={row.selected}
                          aria-label={`Include ${row.title}`}
                          className={`setup-cb${row.selected ? " is-on" : ""}`}
                          data-testid={`setup-lib-toggle-${row.key}`}
                          onClick={() => toggleLibrary(row.key)}
                        >
                          {row.selected ? (
                            <span className="material-symbols-outlined" aria-hidden="true">
                              check
                            </span>
                          ) : null}
                        </button>

                        <div className="setup-lib-body">
                          <div className="setup-lib-title-row">
                            <span className="setup-lib-title">{row.title}</span>
                            {row.youthSafe || row.role === "kids" ? (
                              <span
                                className="setup-pill is-mut"
                                data-testid={`setup-lib-youth-${row.key}`}
                              >
                                Youth too
                              </span>
                            ) : (
                              <span
                                className="setup-pill is-mut"
                                data-testid={`setup-lib-youth-${row.key}`}
                              >
                                All members
                              </span>
                            )}
                            <button
                              type="button"
                              className="setup-btn-ghost"
                              data-testid={`setup-lib-youth-toggle-${row.key}`}
                              onClick={() => toggleYouthSees(row.key)}
                            >
                              {row.youthSafe || row.role === "kids" ? "Youth too" : "All members"}
                            </button>
                          </div>
                          {meta ? <p className="setup-lib-meta">{meta}</p> : null}
                        </div>

                        <label className="setup-role-picker">
                          <span className="setup-sr-only">What {row.title} is for</span>
                          <select
                            aria-label={`What ${row.title} is for`}
                            value={row.role}
                            onChange={(e) =>
                              changeLibraryRole(row.key, e.target.value as SetupLibraryRole)
                            }
                            data-testid={`setup-lib-role-${row.key}`}
                          >
                            {LIBRARY_ROLE_OPTIONS.map((opt) => (
                              <option key={opt.value} value={opt.value}>
                                {opt.label}
                              </option>
                            ))}
                          </select>
                        </label>
                      </div>
                    );
                  })}
                </div>

                {!librariesLoading && libraryRows.length === 0 ? (
                  <div className="setup-card setup-manual-lib">
                    <p className="setup-card-title">Add a library manually</p>
                    <div className="setup-manual-row">
                      <input
                        type="text"
                        aria-label="Library name"
                        value={manualTitle}
                        onChange={(e) => setManualTitle(e.target.value)}
                        placeholder="e.g. Movies"
                        data-testid="setup-manual-lib-title"
                      />
                      <select
                        aria-label="Library category"
                        value={manualRole}
                        onChange={(e) => setManualRole(e.target.value as SetupLibraryRole)}
                        data-testid="setup-manual-lib-role"
                      >
                        {LIBRARY_ROLE_OPTIONS.map((opt) => (
                          <option key={opt.value} value={opt.value}>
                            {opt.label}
                          </option>
                        ))}
                      </select>
                      <button
                        type="button"
                        className="setup-btn-ghost"
                        onClick={handleAddManualLibrary}
                        data-testid="setup-manual-lib-add"
                      >
                        Add
                      </button>
                    </div>
                  </div>
                ) : null}

                <div className="setup-actions">
                  <button
                    type="button"
                    className="setup-btn-ghost"
                    disabled={busy}
                    onClick={() => setActiveStep(prevStep("libraries"))}
                    data-testid="setup-back"
                  >
                    Back
                  </button>
                  <div className="setup-actions-end">
                    <span className="setup-actions-hint">
                      You can change this later in Admin → Libraries
                    </span>
                    <button
                      type="button"
                      className="setup-btn-ghost"
                      disabled={busy}
                      onClick={() => void handleSkipStep("libraries")}
                      data-testid="setup-skip"
                    >
                      Skip for now
                    </button>
                    <button
                      ref={primaryActionRef}
                      type="button"
                      className="setup-btn-primary"
                      disabled={busy || selectedCount === 0}
                      onClick={() => void handleSaveLibraries()}
                      data-testid="setup-continue"
                    >
                      {busy ? "Saving…" : "Continue"}
                    </button>
                  </div>
                </div>
              </section>
            ) : null}

            {activeStep === "curator" ? (
              <section className="setup-panel" data-testid="setup-step-curator">
                <h1 className="setup-h1">Your curator</h1>
                <p className="setup-sub">
                  Name the voice of the house. It works without an AI key, and better with one.
                </p>
                <div className="setup-card">
                  <div className="setup-field">
                    <label htmlFor="setup-curator-name">Household curator name</label>
                    <input
                      id="setup-curator-name"
                      type="text"
                      value={curatorName}
                      onChange={(e) => setCuratorName(e.target.value)}
                      placeholder="e.g. Nora"
                      data-testid="setup-curator-name"
                    />
                  </div>
                  <div className="setup-voice-row" role="group" aria-label="Curator voice">
                    {SETUP_VOICES.map((voice) => (
                      <button
                        key={voice.id}
                        type="button"
                        className={`setup-voice-pill${curatorVoice === voice.id ? " is-on" : ""}`}
                        aria-pressed={curatorVoice === voice.id}
                        data-testid={`setup-voice-${voice.id}`}
                        onClick={() => setCuratorVoice(voice.id)}
                      >
                        {voice.label}
                      </button>
                    ))}
                  </div>
                  <p className="setup-curator-line" data-testid="setup-curator-line">
                    {curatorFirstLine(curatorName, curatorGreeting)}
                  </p>
                  <p className="setup-hint">
                    Add an AI key (optional): works without one, better with one.{" "}
                    <Link to="/admin/system/connections">System · Connections</Link>
                  </p>
                </div>
                <div className="setup-actions">
                  <button
                    type="button"
                    className="setup-btn-ghost"
                    disabled={busy}
                    onClick={() => setActiveStep(prevStep("curator"))}
                    data-testid="setup-back"
                  >
                    Back
                  </button>
                  <div className="setup-actions-end">
                    <button
                      type="button"
                      className="setup-btn-ghost"
                      disabled={busy}
                      onClick={() => setActiveStep("invite")}
                      data-testid="setup-skip"
                    >
                      Skip for now
                    </button>
                    <button
                      ref={primaryActionRef}
                      type="button"
                      className="setup-btn-primary"
                      disabled={busy}
                      onClick={() => void handleSaveCurator()}
                      data-testid="setup-continue"
                    >
                      {busy ? "Saving…" : "Continue"}
                    </button>
                  </div>
                </div>
              </section>
            ) : null}

            {activeStep === "invite" ? (
              <section className="setup-panel" data-testid="setup-step-invite">
                <h1 className="setup-h1">Household</h1>
                <p className="setup-sub">
                  Adults join straight away; Youth wait for your OK. Skip to do it later.
                </p>

                <div className="setup-card">
                  <div className="setup-card-head">
                    <span className="setup-card-title">Household invite link</span>
                    <span className="setup-pill is-mut">Optional</span>
                  </div>
                  <div className="setup-fields setup-fields--inline">
                    <div className="setup-field">
                      <label htmlFor="setup-invite-note">Who is this for? (optional)</label>
                      <input
                        id="setup-invite-note"
                        type="text"
                        value={inviteNote}
                        onChange={(e) => setInviteNote(e.target.value)}
                        placeholder="e.g. Sam"
                        data-testid="setup-invite-note"
                      />
                    </div>
                    <div className="setup-field">
                      <label htmlFor="setup-invite-audience">Account type</label>
                      <select
                        id="setup-invite-audience"
                        value={inviteAudience}
                        onChange={(e) => setInviteAudience(e.target.value as "adult" | "youth")}
                        data-testid="setup-invite-audience"
                      >
                        <option value="adult">Adult member</option>
                        <option value="youth">Youth-safe member</option>
                      </select>
                    </div>
                  </div>
                  <div className="setup-test-row">
                    <button
                      type="button"
                      className="setup-btn-ghost"
                      disabled={inviteBusy}
                      onClick={() => void handleCreateInvite()}
                      data-testid="setup-create-invite"
                    >
                      {inviteBusy ? "Creating…" : "Create invite link"}
                    </button>
                  </div>
                  {createdInviteUrl ? (
                    <div className="setup-invite-box" data-testid="setup-invite-result">
                      <code>{createdInviteUrl}</code>
                      {inviteQrSvg ? (
                        <div
                          className="setup-invite-qr"
                          data-testid="setup-invite-qr"
                          dangerouslySetInnerHTML={{ __html: inviteQrSvg }}
                          role="img"
                          aria-label="QR code for this invite"
                        />
                      ) : null}
                      <button
                        type="button"
                        className="setup-btn-ghost"
                        onClick={() => void handleCopyInvite()}
                      >
                        {copiedInvite ? "Copied" : "Copy link"}
                      </button>
                    </div>
                  ) : null}
                </div>

                <div className="setup-card">
                  <div className="setup-field">
                    <label htmlFor="setup-tmdb-key">TMDB API key (optional)</label>
                    <input
                      id="setup-tmdb-key"
                      type="password"
                      value={tmdbKey}
                      onChange={(e) => setTmdbKey(e.target.value)}
                      placeholder={
                        setupState?.steps.extras.tmdb_configured
                          ? "Saved — enter a new key to replace"
                          : "For posters, cast, and metadata"
                      }
                      autoComplete="off"
                      data-testid="setup-tmdb-key"
                    />
                  </div>
                </div>

                <div className="setup-actions">
                  <button
                    type="button"
                    className="setup-btn-ghost"
                    disabled={busy}
                    onClick={() => setActiveStep("curator")}
                    data-testid="setup-back"
                  >
                    Back
                  </button>
                  <div className="setup-actions-end">
                    <button
                      type="button"
                      className="setup-btn-ghost"
                      disabled={busy}
                      onClick={() => void handleSkipStep("invite")}
                      data-testid="setup-skip"
                    >
                      Skip for now
                    </button>
                    <button
                      ref={primaryActionRef}
                      type="button"
                      className="setup-btn-primary"
                      disabled={busy}
                      onClick={() => void handleSaveInviteStep()}
                      data-testid="setup-continue"
                    >
                      {busy ? "Saving…" : "Continue"}
                    </button>
                  </div>
                </div>
              </section>
            ) : null}

            {activeStep === "done" ? (
              <section className="setup-panel" data-testid="setup-step-done">
                <h1 className="setup-h1">Lights down.</h1>
                <p className="setup-sub">
                  {tonightPick
                    ? tonightPick.line
                    : "The first pick will be waiting on Explore. Anything you skipped stays on Admin Home."}
                </p>
                {tonightPick ? (
                  <p className="setup-curator-line" data-testid="setup-tonight-pick">
                    Tonight: {tonightPick.title}
                  </p>
                ) : null}

                <div className="setup-card setup-summary">
                  <div className="setup-summary-row">
                    <div>
                      <b>Connect Plex</b>
                      <p>{setupState?.steps.plex.server_url || "Media server connected"}</p>
                    </div>
                    <span
                      className={`setup-pill ${setupState?.steps.plex.complete ? "is-ok" : "is-warn"}`}
                    >
                      <i aria-hidden="true" />
                      {setupState?.steps.plex.complete ? "Ready" : "Needs Plex"}
                    </span>
                  </div>

                  <div className="setup-summary-row">
                    <div>
                      <b>Libraries</b>
                      <p>
                        {setupState?.steps.libraries.selected.length
                          ? setupState.steps.libraries.selected.map((l) => l.title).join(", ")
                          : setupState?.skipped.includes("libraries")
                            ? "Skipped for now"
                            : "Default Plex libraries"}
                      </p>
                    </div>
                    <div className="setup-summary-end">
                      <span
                        className={`setup-pill ${
                          setupState?.steps.libraries.complete
                            ? "is-ok"
                            : setupState?.skipped.includes("libraries")
                              ? "is-warn"
                              : "is-mut"
                        }`}
                      >
                        <i aria-hidden="true" />
                        {setupState?.steps.libraries.complete
                          ? "Ready"
                          : setupState?.skipped.includes("libraries")
                            ? "Skipped"
                            : "Optional"}
                      </span>
                      {!setupState?.steps.libraries.complete ? (
                        <button
                          type="button"
                          className="setup-link-btn"
                          onClick={() => setActiveStep("libraries")}
                        >
                          Set up
                        </button>
                      ) : null}
                    </div>
                  </div>

                  <div className="setup-summary-row">
                    <div>
                      <b>Household invites</b>
                      <p>
                        {setupState?.steps.invite.invite_count
                          ? `${setupState.steps.invite.invite_count} active invite${setupState.steps.invite.invite_count === 1 ? "" : "s"}`
                          : setupState?.skipped.includes("invite")
                            ? "Skipped for now"
                            : "Add members anytime from Admin → Members"}
                      </p>
                    </div>
                    <div className="setup-summary-end">
                      <span
                        className={`setup-pill ${
                          setupState?.steps.invite.complete
                            ? "is-ok"
                            : setupState?.skipped.includes("invite")
                              ? "is-warn"
                              : "is-mut"
                        }`}
                      >
                        <i aria-hidden="true" />
                        {setupState?.steps.invite.complete
                          ? "Ready"
                          : setupState?.skipped.includes("invite")
                            ? "Skipped"
                            : "Optional"}
                      </span>
                      {!setupState?.steps.invite.complete ? (
                        <button
                          type="button"
                          className="setup-link-btn"
                          onClick={() => setActiveStep("invite")}
                        >
                          Set up
                        </button>
                      ) : null}
                    </div>
                  </div>

                  <div className="setup-summary-row">
                    <div>
                      <b>Curator &amp; extras</b>
                      <p>
                        {setupState?.steps.curator.curator_name
                          ? `Curator: ${setupState.steps.curator.curator_name}`
                          : "Default curator"}
                        {setupState?.steps.extras.tmdb_configured ? " · TMDB connected" : ""}
                      </p>
                    </div>
                    <Link to="/admin/connections" className="setup-link-btn">
                      Connections
                    </Link>
                  </div>
                </div>

                <div className="setup-actions">
                  <button
                    type="button"
                    className="setup-btn-ghost"
                    disabled={busy}
                    onClick={() => setActiveStep(prevStep("done"))}
                    data-testid="setup-back"
                  >
                    Back
                  </button>
                  <div className="setup-actions-end">
                    <button
                      type="button"
                      className="setup-btn-ghost"
                      disabled={busy}
                      data-testid="setup-admin-home"
                      onClick={() => void completeSetup("/admin/home")}
                    >
                      Go to Admin Home
                    </button>
                    <button
                      ref={primaryActionRef}
                      type="button"
                      className="setup-btn-primary"
                      disabled={busy}
                      onClick={() => void handleFinishSetup()}
                      data-testid="setup-finish"
                    >
                      {busy ? "Finishing…" : "Play tonight's pick"}
                    </button>
                  </div>
                </div>
              </section>
            ) : null}
          </div>
        )}
      </main>
    </div>
  );
}
