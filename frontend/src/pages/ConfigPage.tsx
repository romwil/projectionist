import { useEffect, useMemo, useState } from "react";
import type { ChangeEvent } from "react";
import type { ApiError, JsonObject, JsParam } from "../api/types";
import { useConfirmModal } from "../hooks/useConfirmModal";
import { Link, Navigate, useNavigate, useOutletContext, useParams } from "react-router-dom";
import {
  AUTO_CERTIFY_SERVICES,
  ANTHROPIC_MODEL_OPTIONS,
  LLM_MODEL_DEFAULTS,
  LLM_PROVIDER_DEFAULTS,
  LLM_PROVIDER_OPTIONS,
  WIZARD_STEPS,
  api,
  clearMcpKey,
  getAuthMe,
  getFeatures,
  getHealth,
  getLlmModelCatalog,
  getPersona,
  getSettings,
  saveAskDeleteConfirmation,
  getWizardStatus,
  getPlexSections,
  deleteUser,
  listUsers,
  patchUserAutoconfirmAdds,
  patchUserDisabled,
  patchUserYouthMode,
  putPersona,
  putSystemConfig,
  registerRadarrExisting,
  getRadarrRegisterStatus,
  cancelRadarrRegister,
  listRadarrOwnedNotIndexed,
  startSonarrMissingScan,
  getSonarrMissingStatus,
  searchSonarrMissing,
  cancelSonarrMissing,
  resolveModelForProvider,
  resetUserPassword,
  revealSettingsSecret,
  rotateMcpKey,
  saveSettings,
  syncUserSeerr,
  testService,
  runOpenSubtitlesDiagnostics,
  updateUserRole,
} from "../api/client";
import AdvancedSettings from "../components/AdvancedSettings";
import PersonaSection from "../components/PersonaSection";
import LiveChannelsSection from "./admin/LiveChannelsSection";
import HouseholdSection from "./admin/HouseholdSection";
import CuratorChatTools from "../components/admin/CuratorChatTools";
import LibrariesSection from "./admin/LibrariesSection";
import OverviewSection from "./admin/OverviewSection";
import ConnectionsSection from "./admin/ConnectionsSection";
import SeerrSection from "./admin/SeerrSection";
import DashboardPage from "./DashboardPage";
import MediaIssuesPanel from "./MediaIssuesPanel";
import StagedAugmentationsPage from "./StagedAugmentationsPage";
import AdminStatusStrip from "../components/admin/AdminStatusStrip";
import { seerrSyncConfirmOptions } from "../lib/seerrHousehold.js";
import {
  canToggleSecretVisibility,
  isSecretConfigured,
  isSecretRevealable,
  secretPlaceholder,
  seerrSecretPlaceholder,
} from "../lib/secretField.js";
import { startVisibleBusyPoll } from "../lib/visibleBusyPoll.js";
import {
  cardSavePayload,
  clearDrafts,
  hasDrafts,
  markDraft,
  otherDraftValues,
  testFailureMessage,
} from "../lib/connectionDrafts.js";
import type { ConnectionDrafts } from "../lib/connectionDrafts.js";

const ADMIN_SECTIONS = new Set([
  "overview",
  "connections",
  "libraries",
  "persona",
  "household",
  "seerr",
  "live-channels",
  "advanced",
]);

const SECTION_TITLES: Record<string, string> = {
  overview: "Overview",
  connections: "Connections",
  libraries: "Libraries",
  persona: "Persona",
  household: "Members",
  seerr: "Seerr",
  "live-channels": "Live",
  advanced: "Advanced",
};

const SECTION_LEADS: Record<string, string> = {
  overview: "What needs you, and how the household is doing.",
  connections:
    "The services Projectionist talks to. Keys are stored encrypted and never shown again.",
  libraries: "Which Plex libraries Projectionist uses, and how to keep them tidy.",
  household: "Everyone in the household, their curator, and what they can see.",
  advanced: "Integrations & keys",
};

const SECRET_FIELDS = [
  "plex_token",
  "radarr_api_key",
  "sonarr_api_key",
  "tmdb_api_key",
  "tvdb_api_key",
  "fanart_api_key",
  "opensubtitles_api_key",
  "opensubtitles_password",
  "omdb_api_key",
  "tautulli_api_key",
  "llm_api_key",
  "seerr_api_key",
];

/** User-facing labels for settings keys (never show raw snake_case in the UI). */
const FIELD_LABELS: Record<string, string> = {
  plex_url: "Plex server URL",
  plex_token: "Plex server token",
  radarr_url: "Radarr URL",
  radarr_api_key: "API key",
  sonarr_url: "Sonarr URL",
  sonarr_api_key: "API key",
  tmdb_api_key: "API key",
  tvdb_api_key: "TVDB API key",
  fanart_api_key: "API key",
  opensubtitles_api_key: "API key",
  opensubtitles_username: "Account username",
  opensubtitles_password: "Account password",
  omdb_api_key: "OMDb API key",
  long_synopsis_source: "Long synopsis source",
  tautulli_url: "Tautulli URL",
  tautulli_api_key: "API key",
  movies_root: "Movie library path",
  tv_root: "TV library path",
  radarr_root_folder: "Radarr root folder",
  sonarr_root_folder: "Sonarr root folder",
  library_sync_interval_hours: "Auto-sync every (hours)",
  tv_page_size: "TV titles per sync page",
  library_enrich_workers: "Parallel enrich workers",
  library_sync_hour: "Preferred sync hour",
};

const FIELD_PLACEHOLDERS: Record<string, string> = {
  plex_url: "http://192.168.1.50:32400",
  plex_token: "Server token for library access",
  radarr_url: "http://192.168.1.50:7878",
  sonarr_url: "http://192.168.1.50:8989",
  tautulli_url: "http://192.168.1.50:8181",
};

const FIELD_HELP: Record<string, string> = {
  plex_token:
    "Lets Projectionist read your Plex libraries (sync, collections, ratings). This is a server token for the Media Server — not the same as household Sign in with Plex on the login page.",
  tmdb_api_key: "Powers posters, details, and discovery for titles not yet in your library.",
  tvdb_api_key: "Optional TV metadata research. A TVDB v4 API key/subscription is required.",
  fanart_api_key: "Optional richer backdrop art. Leave blank if you only need TMDB.",
  opensubtitles_api_key:
    "Optional. Downloads subtitles your Plex files don’t have, and helps Investigate match episodes. Uses opensubtitles.com (consumer API key).",
  opensubtitles_username:
    "Optional. Your OpenSubtitles username (not your email address). Sign in so downloads use your account’s daily allowance (VIP: 1,000 a day). If your API key has a paid API package instead, leave this blank: that quota applies without sign-in.",
  opensubtitles_password: "Stored encrypted. Leave blank to keep the saved password.",
  omdb_api_key:
    "Optional. Adds IMDb-aligned plot research when configured; also supports long synopsis enrichment.",
  long_synopsis_source:
    "Defaults to wikipedia (free, no key, deeper plot without LLM). Set to off to disable, or omdb / auto.",
  tautulli_url: "Optional: watch history for purge suggestions and “what we’ve been watching”.",
  movies_root:
    "Path this container uses for movies (usually /movies or the host folder bind-mounted read-write). PROJECTIONIST_MOVIE_MEDIA wins when set. Needed so Investigate can rename files.",
  tv_root:
    "Path this container uses for TV (usually /tv or the host folder bind-mounted read-write). PROJECTIONIST_TV_MEDIA wins when set. Investigate Apply renames episode files here — the bind must be rw, not :ro.",
  library_enrich_workers:
    "How many titles to enrich at once during sync. Lower if Unraid feels busy.",
};

function fieldLabel(field: string) {
  return FIELD_LABELS[field] || field.replace(/_/g, " ");
}

function settingsPayloadForTest(service: string, settings: JsParam) {
  if (service === "seerr") {
    return {
      ...settings,
      seerr_url: settings.seerr?.url || "",
      seerr_api_key: settings.seerr?.api_key || "",
    };
  }
  return settings;
}

function SecretInput({
  field,
  settings,
  value,
  onChange,
  disabled = false,
  placeholder = "",
  visible = false,
  revealing = false,
  onToggleVisible,
}: {
  field: string;
  settings: JsParam;
  value: JsParam;
  onChange: (event: ChangeEvent<HTMLInputElement>) => void;
  disabled?: boolean;
  placeholder?: string;
  visible?: boolean;
  revealing?: boolean;
  onToggleVisible: () => void;
}) {
  // Drafts reveal client-side; stored secrets load via owner-only reveal endpoint.
  // A write-only secret (the OpenSubtitles password) only toggles a typed draft.
  const configured = isSecretConfigured(settings, field) && isSecretRevealable(field);
  const canReveal = canToggleSecretVisibility(value, { configured });
  const revealed = canReveal && visible && String(value ?? "").length > 0;
  return (
    <div className="secret-field">
      <input
        type={revealed ? "text" : "password"}
        value={value ?? ""}
        disabled={disabled || revealing}
        placeholder={placeholder || secretPlaceholder(settings, field)}
        onChange={onChange}
        autoComplete="off"
        data-testid={`secret-input-${field}`}
      />
      {canReveal ? (
        <button
          type="button"
          className="secret-toggle"
          data-testid={`secret-toggle-${field}`}
          aria-label={visible ? "Hide secret" : "Show secret"}
          aria-pressed={visible}
          disabled={disabled || revealing}
          onClick={onToggleVisible}
        >
          {revealing ? "…" : visible ? "Hide" : "Show"}
        </button>
      ) : null}
    </div>
  );
}

function InlineAlert({
  type,
  message,
  details,
  testId,
}: {
  type?: string;
  message?: string;
  details?: JsParam;
  testId?: string;
}) {
  if (!message || (type !== "success" && type !== "error")) return null;
  const detailList = Array.isArray(details)
    ? details.map((item) => String(item || "").trim()).filter(Boolean)
    : [];
  return (
    <div
      className={`inline-alert inline-alert-${type}`}
      role="alert"
      data-testid={testId || `inline-alert-${type}`}
    >
      <div className="inline-alert-message">{message}</div>
      {detailList.length ? (
        <ul
          className="inline-alert-details"
          data-testid={`${testId || `inline-alert-${type}`}-details`}
        >
          {detailList.map((item) => (
            <li key={item}>{item}</li>
          ))}
        </ul>
      ) : null}
    </div>
  );
}

function CertifiedBadge({
  certified,
  testing,
  serviceId,
}: {
  certified?: boolean;
  testing?: boolean;
  serviceId: string;
}) {
  if (testing) {
    return (
      <span
        className="certified-badge certified-badge-testing"
        data-testid={`certified-badge-${serviceId}`}
      >
        Testing…
      </span>
    );
  }
  if (certified) {
    return (
      <span
        className="certified-badge certified-badge-ok"
        data-testid={`certified-badge-${serviceId}`}
      >
        Connected ✓
      </span>
    );
  }
  return (
    <span
      className="certified-badge certified-badge-pending"
      data-testid={`certified-badge-${serviceId}`}
    >
      Not connected
    </span>
  );
}

/** Prefer the Connected pill; only surface InlineAlert for errors or non-Connected feedback. */
function connectionStatusAlert(
  actionAlert: JsParam,
  area: string,
  result: JsParam,
  certified: boolean,
) {
  if (actionAlert?.area === area) {
    return { type: actionAlert.type, message: actionAlert.message };
  }
  if (!result?.message) return { type: null, message: null };
  if (result.state === "success" && certified) return { type: null, message: null };
  return { type: result.state, message: result.message };
}

function serviceCredentialsPresent(service: string, settings: JsParam) {
  if (!settings) return false;
  switch (service) {
    case "llm":
      return Boolean(
        settings.llm_model && (settings.llm_provider === "ollama" || settings.llm_api_key_set),
      );
    case "plex":
      return Boolean(settings.plex_url && settings.plex_token_set);
    case "radarr":
      return Boolean(settings.radarr_url && settings.radarr_api_key_set);
    case "sonarr":
      return Boolean(settings.sonarr_url && settings.sonarr_api_key_set);
    case "tmdb":
      return Boolean(settings.tmdb_api_key_set);
    case "fanart":
      return Boolean(settings.fanart_api_key_set);
    case "opensubtitles":
      return Boolean(settings.opensubtitles_api_key_set);
    case "tautulli":
      return Boolean(settings.tautulli_url && settings.tautulli_api_key_set);
    case "seerr":
      return Boolean(settings.seerr?.url && settings.seerr?.api_key_set);
    default:
      return false;
  }
}

function ProviderSelect({
  value,
  onChange,
}: {
  value?: string;
  onChange: (event: ChangeEvent<HTMLSelectElement>) => void;
}) {
  return (
    <select value={value || "openai"} onChange={onChange}>
      {LLM_PROVIDER_OPTIONS.map(({ value: providerValue, label }) => (
        <option key={providerValue} value={providerValue}>
          {label}
        </option>
      ))}
    </select>
  );
}

const STEP_LABELS: Record<string, string> = {
  identity_seed: "Name",
  infrastructure: "Connections",
  dropdown_mapping: "Libraries",
};

const INFRASTRUCTURE_SERVICES = [
  { id: "llm", label: "Language model", kind: "llm" },
  { id: "plex", label: "Plex", kind: "plex", fields: ["plex_url", "plex_token"] },
  { id: "radarr", label: "Radarr", kind: "service", fields: ["radarr_url", "radarr_api_key"] },
  { id: "sonarr", label: "Sonarr", kind: "service", fields: ["sonarr_url", "sonarr_api_key"] },
];

const OPTIONAL_SERVICES = [
  { id: "tmdb", label: "TMDB", fields: ["tmdb_api_key"] },
  { id: "fanart", label: "Fanart.tv", fields: ["fanart_api_key"] },
  {
    id: "opensubtitles",
    label: "OpenSubtitles",
    fields: ["opensubtitles_api_key", "opensubtitles_username", "opensubtitles_password"],
  },
  { id: "tautulli", label: "Tautulli", fields: ["tautulli_url", "tautulli_api_key"] },
];

/** Fields each Connections block saves (its Save button, or a passing Test). */
const CONNECTION_FIELDS: Record<string, string[]> = {
  llm: ["llm_base_url", "llm_api_key", "llm_model"],
  plex: ["plex_url", "plex_token"],
  radarr: ["radarr_url", "radarr_api_key"],
  sonarr: ["sonarr_url", "sonarr_api_key"],
  folders: ["tv_root", "movies_root"],
  research: ["omdb_api_key", "tvdb_api_key"],
  ...Object.fromEntries(OPTIONAL_SERVICES.map(({ id, fields }) => [id, fields])),
};

function wizardPersonaPreview(persona: JsParam) {
  if (!persona) return "";
  const name = String(persona.curator_name || "Curator").trim() || "Curator";
  return `Hello, I'm ${name}. I'll curate your library with a balanced voice.`;
}

function stepUnlocked(stepIndex: number, verification: JsParam) {
  if (stepIndex === 0) return true;
  if (stepIndex === 1) return verification.identity;
  if (stepIndex === 2) return verification.identity && verification.plex;
  return false;
}

// Plex is the only required connection to finish first-run (UX-009,
// UX-013). LLM, Radarr, and Sonarr are shown on the Connections step for
// the owner to wire up, but a Plex-only household can advance and finish —
// those services stay available to connect later from Admin.
function canAdvance(stepIndex: number, verification: JsParam) {
  if (stepIndex === 0) return verification.identity;
  if (stepIndex === 1) {
    return verification.plex;
  }
  if (stepIndex === 2) return verification.sections;
  return false;
}

function onboardingReady(verification: JsParam) {
  return verification.identity && verification.plex && verification.sections;
}

function firstIncompleteWizardStep(wizardData: JsParam) {
  const steps = wizardData?.steps;
  if (!steps) return 0;
  if (!steps.identity_seed?.complete) return 0;
  if (!steps.infrastructure?.complete) return 1;
  return 2;
}

type LibraryPart = "all" | "plex" | "arrivals" | "fix-ups" | "requests" | "knowledge" | "cleanup";

const LIBRARY_PART_COPY: Record<
  Exclude<LibraryPart, "all">,
  { title: string; lead: string; status: string }
> = {
  plex: {
    title: "Plex libraries & sync",
    lead: "Which Plex libraries Projectionist uses, and when it refreshes them.",
    status: "Mapping, Sync library, and the automatic refresh live here.",
  },
  arrivals: {
    title: "Arrivals",
    lead: "How Projectionist hears about new episodes and films.",
    status: "Sources and the poll interval live here. More than one source is fine.",
  },
  "fix-ups": {
    title: "Fix-ups",
    lead: "Identify, Investigate episodes, Rematch, and Repair, in one list.",
    status: "Each tool opens below. Member reports of playback problems sit here too.",
  },
  requests: {
    title: "Requests",
    lead: "Sonarr and Radarr jobs, and Seerr requests from the household.",
    status: "Register films already on disk, find missing episodes, and set Seerr.",
  },
  knowledge: {
    title: "Collections & knowledge",
    lead: "Collections, moods and tags, name review, and scrubber thumbnails.",
    status: "The curator’s shelves and the names it uses to understand the collection.",
  },
  cleanup: {
    title: "Clean-up",
    lead: "Ratings and removals, titles nobody watches, and purge candidates.",
    status: "A second check before a title leaves, and the titles that look stale.",
  },
};

export default function ConfigPage({
  section: forcedSection,
  householdPart = "all",
  libraryPart = "all",
  livePart = "channels",
}: {
  section?: string;
  householdPart?: "all" | "members" | "sign-in";
  libraryPart?: LibraryPart;
  livePart?: "channels" | "antenna" | "filler" | "weather";
} = {}) {
  const navigate = useNavigate();
  const { section: sectionParam } = useParams();
  const outletContext = useOutletContext<{ setWizardMode?: (value: boolean) => void }>() || {};
  const setWizardMode = outletContext.setWizardMode;
  const section = forcedSection
    ? forcedSection
    : ADMIN_SECTIONS.has(sectionParam || "")
      ? sectionParam
      : "overview";
  const showSection = (id: string) => section === id;
  const [settings, setSettings] = useState<JsParam>(null);
  const [persona, setPersona] = useState<JsParam>(null);
  const [wizard, setWizard] = useState<JsParam>(null);
  const [status, setStatus] = useState("");
  const [actionAlert, setActionAlert] = useState<JsParam>(null);
  const [footerAlert, setFooterAlert] = useState<JsParam>(null);
  const [sections, setSections] = useState<JsParam[]>([]);
  const [testing, setTesting] = useState<JsParam>(null);
  const [testResults, setTestResults] = useState<Record<string, JsParam>>({});
  const [certifications, setCertifications] = useState<Record<string, JsParam>>({});
  const [autoCertifying, setAutoCertifying] = useState(false);
  const [autoCertifyDone, setAutoCertifyDone] = useState(false);
  const [verification, setVerification] = useState({
    identity: false,
    llm: false,
    plex: false,
    sections: false,
    radarr: false,
    sonarr: false,
  });
  const [stepIndex, setStepIndex] = useState(0);
  const [showWizard, setShowWizard] = useState(true);
  const [onboardingHints, setOnboardingHints] = useState<JsParam[]>([]);
  const [savingPersona, setSavingPersona] = useState(false);
  const [plexCollapsed, setPlexCollapsed] = useState(false);
  const [visibleSecrets, setVisibleSecrets] = useState<Record<string, boolean>>({});
  const [revealingSecret, setRevealingSecret] = useState<string | null>(null);
  const [libraryStats, setLibraryStats] = useState<JsParam>(null);
  const [libraryHealth, setLibraryHealth] = useState<JsParam>(null);
  const [exportingTaste, setExportingTaste] = useState(false);
  const [exportingSnapshot, setExportingSnapshot] = useState(false);
  const [registeringRadarr, setRegisteringRadarr] = useState(false);
  const [radarrGapStats, setRadarrGapStats] = useState<JsParam>(null);
  const [radarrRegister, setRadarrRegister] = useState<JsParam>(null);
  const [sonarrMissing, setSonarrMissing] = useState<JsParam>(null);
  const [sonarrIncludeSpecials, setSonarrIncludeSpecials] = useState(false);
  const [featureFlags, setFeatureFlags] = useState<JsParam>(null);
  const [appVersion, setAppVersion] = useState("");
  const [managedUsers, setManagedUsers] = useState<JsParam[]>([]);
  const [usersLoading, setUsersLoading] = useState(false);
  const [mcpRevealedKeys, setMcpRevealedKeys] = useState<Record<string, string>>({});
  const [mcpKeyBusy, setMcpKeyBusy] = useState<JsParam>(null);
  const [modelCatalog, setModelCatalog] = useState<JsParam>(null);
  const [modelCatalogLoading, setModelCatalogLoading] = useState(false);
  const [connectionDrafts, setConnectionDrafts] = useState<ConnectionDrafts>({});
  const [savingConnection, setSavingConnection] = useState<string | null>(null);
  const [osDiagnostics, setOsDiagnostics] = useState<JsParam>(null);
  const { confirm, modal } = useConfirmModal();

  const hasUnsavedConnections = hasDrafts(connectionDrafts);
  useEffect(() => {
    if (!hasUnsavedConnections) return undefined;
    const warn = (event: BeforeUnloadEvent) => {
      event.preventDefault();
      event.returnValue = "";
    };
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [hasUnsavedConnections]);

  useEffect(() => {
    if (typeof setWizardMode === "function") {
      setWizardMode(showWizard);
    }
    return () => {
      if (typeof setWizardMode === "function") {
        setWizardMode(false);
      }
    };
  }, [setWizardMode, showWizard]);

  const preview = useMemo(() => wizardPersonaPreview(persona), [persona]);
  const movieSections = useMemo(() => sections.filter((s) => s.type === "movie"), [sections]);
  const tvSections = useMemo(() => sections.filter((s) => s.type === "show"), [sections]);
  function applyCertifications(certMap: JsParam) {
    setCertifications(certMap || {});
    const initialResults: Record<string, JsParam> = {};
    for (const [service, cert] of Object.entries(certMap || {})) {
      if ((cert as JsParam)?.certified) {
        initialResults[service] = { state: "success", message: "Connected" };
      }
    }
    if (Object.keys(initialResults).length) {
      setTestResults((prev: JsParam) => ({ ...initialResults, ...prev }));
    }
    setVerification((prev: JsParam) => ({
      ...prev,
      llm: certMap?.llm?.certified || prev.llm,
      plex: certMap?.plex?.certified || prev.plex,
      radarr: certMap?.radarr?.certified || prev.radarr,
      sonarr: certMap?.sonarr?.certified || prev.sonarr,
    }));
  }

  async function refreshWizard() {
    const wizardData = await getWizardStatus();
    setWizard(wizardData);
    if (wizardData.certifications) {
      applyCertifications(wizardData.certifications);
    }
    if (wizardData.onboarding_complete) {
      setShowWizard(false);
    }
    setVerification((prev: JsParam) => ({
      ...prev,
      identity: wizardData.steps.identity_seed.curator_name_set || prev.identity,
      llm: wizardData.steps.infrastructure.llm_verified || prev.llm,
      plex: wizardData.steps.infrastructure.plex_verified || prev.plex,
      sections: wizardData.steps.dropdown_mapping.sections_set || prev.sections,
      radarr: wizardData.steps.infrastructure.radarr_verified || prev.radarr,
      sonarr: wizardData.steps.infrastructure.sonarr_verified || prev.sonarr,
    }));
    if (!wizardData.onboarding_complete) {
      setStepIndex(firstIncompleteWizardStep(wizardData));
    }
  }

  useEffect(() => {
    Promise.all([getSettings(), getPersona(), getWizardStatus()])
      .then(([settingsData, personaData, wizardData]) => {
        const normalizedModel = resolveModelForProvider(
          settingsData.llm_provider,
          settingsData.llm_model,
        );
        setSettings(
          normalizedModel === settingsData.llm_model
            ? settingsData
            : { ...settingsData, llm_model: normalizedModel },
        );
        setPersona(personaData);
        setWizard(wizardData);
        setShowWizard(!wizardData.onboarding_complete);
        if (wizardData.certifications) {
          applyCertifications(wizardData.certifications);
        }
        setVerification({
          identity: wizardData.steps.identity_seed.curator_name_set,
          llm:
            wizardData.certifications?.llm?.certified ||
            wizardData.steps.infrastructure.llm_verified,
          plex:
            wizardData.certifications?.plex?.certified ||
            wizardData.steps.infrastructure.plex_verified,
          sections: wizardData.steps.dropdown_mapping.sections_set,
          radarr:
            wizardData.certifications?.radarr?.certified ||
            wizardData.steps.infrastructure.radarr_verified,
          sonarr:
            wizardData.certifications?.sonarr?.certified ||
            wizardData.steps.infrastructure.sonarr_verified,
        });
        if (
          wizardData.steps.infrastructure.plex_verified ||
          wizardData.certifications?.plex?.certified
        ) {
          setPlexCollapsed(true);
        }
        if (!wizardData.onboarding_complete) {
          setStepIndex(firstIncompleteWizardStep(wizardData));
        }
      })
      .catch(console.error);
    getFeatures()
      .then((data) => setFeatureFlags(data))
      .catch(() => setFeatureFlags(null));
    getHealth()
      .then((data) => setAppVersion(data?.version || ""))
      .catch(() => setAppVersion(""));
  }, []);

  useEffect(() => {
    if (!settings) return;
    refreshManagedUsers().catch(() => {});
  }, [settings?.features?.multi_user_enabled]);

  useEffect(() => {
    if (!settings || autoCertifyDone || autoCertifying) return;

    const pending = AUTO_CERTIFY_SERVICES.filter(
      (service) =>
        !certifications[service]?.certified && serviceCredentialsPresent(service, settings),
    );
    if (!pending.length) {
      setAutoCertifyDone(true);
      return;
    }

    let cancelled = false;

    async function autoCertify() {
      setAutoCertifying(true);
      for (const service of pending) {
        if (cancelled) break;
        await runTest(service, { silent: true });
        await new Promise((resolve) => setTimeout(resolve, 300));
      }
      if (!cancelled) {
        setAutoCertifyDone(true);
        setAutoCertifying(false);
      }
    }

    autoCertify();
    return () => {
      cancelled = true;
    };
  }, [settings, certifications, autoCertifyDone, autoCertifying]);

  useEffect(() => {
    if (!settings) return;
    const sectionsSet = Boolean(settings.plex_movie_section && settings.plex_tv_section);
    setVerification((prev: JsParam) => ({ ...prev, sections: sectionsSet || prev.sections }));
  }, [settings?.plex_movie_section, settings?.plex_tv_section]);

  useEffect(() => {
    if (!persona) return;
    setVerification((prev: JsParam) => ({
      ...prev,
      identity: Boolean(String(persona.curator_name || "").trim()) || prev.identity,
    }));
  }, [persona?.curator_name]);

  useEffect(() => {
    if (!settings || sections.length) return;
    if (!serviceCredentialsPresent("plex", settings) && !verification.plex) return;
    getPlexSections()
      .then((loaded) => setSections(Array.isArray(loaded) ? loaded : []))
      .catch(() => {});
  }, [settings, verification.plex, sections.length]);

  useEffect(() => {
    if (showWizard) return;
    api("/library/stats")
      .then(setLibraryStats)
      .catch(() => setLibraryStats(null));
    api("/library/health")
      .then(setLibraryHealth)
      .catch(() => setLibraryHealth(null));
    listRadarrOwnedNotIndexed(5)
      .then(setRadarrGapStats)
      .catch(() => setRadarrGapStats(null));
  }, [showWizard]);

  useEffect(() => {
    if (showWizard || section !== "libraries") return undefined;
    let cancelled = false;
    let sonarrBusy = Boolean(sonarrMissing?.busy);

    async function pollSonarrMissing() {
      try {
        const status = await getSonarrMissingStatus();
        if (cancelled) return;
        setSonarrMissing(status);
        sonarrBusy = Boolean(status?.busy);
      } catch {
        /* keep last snapshot */
      }
    }

    const stop = startVisibleBusyPoll(pollSonarrMissing, {
      isBusy: () => sonarrBusy,
      isEnabled: () => !cancelled,
    });
    return () => {
      cancelled = true;
      stop();
    };
  }, [showWizard, section, sonarrMissing?.busy]);

  useEffect(() => {
    if (showWizard || section !== "libraries") return undefined;
    let cancelled = false;
    let wasBusy = Boolean(radarrRegister?.busy);

    async function pollRadarrRegister() {
      try {
        const status = await getRadarrRegisterStatus();
        if (cancelled) return;
        setRadarrRegister(status);
        const busy = Boolean(status?.busy);
        setRegisteringRadarr(busy);
        if (wasBusy && !busy) {
          listRadarrOwnedNotIndexed(5)
            .then(setRadarrGapStats)
            .catch(() => {});
        }
        wasBusy = busy;
      } catch {
        /* keep last snapshot */
      }
    }

    const stop = startVisibleBusyPoll(pollRadarrRegister, {
      isBusy: () => wasBusy,
      isEnabled: () => !cancelled,
    });
    return () => {
      cancelled = true;
      stop();
    };
  }, [showWizard, section, registeringRadarr, radarrRegister?.busy]);

  function updateSettings(patch: JsParam) {
    setSettings((prev: JsParam) => ({ ...prev, ...patch }));
  }

  /** A typed edit on Admin → Connections: kept on screen and marked unsaved. */
  function editConnectionField(field: string, value: unknown) {
    setConnectionDrafts((prev) => markDraft(prev, field, settings?.[field] ?? ""));
    updateSettings({ [field]: value });
  }

  async function runOsDiagnostics() {
    setOsDiagnostics({ loading: true });
    try {
      const result = await runOpenSubtitlesDiagnostics(settings);
      setOsDiagnostics({ loading: false, result });
    } catch (error) {
      setOsDiagnostics({ loading: false, error: (error as ApiError).message });
    }
  }

  async function saveConnection(area: string) {
    const fields = CONNECTION_FIELDS[area] || [];
    setSavingConnection(area);
    clearActionFeedback(area);
    try {
      const payload = cardSavePayload(settings, connectionDrafts, fields);
      const saved = await saveSettings(payload);
      const others = otherDraftValues(settings, connectionDrafts, fields);
      setSettings((prev: JsParam) => ({ ...prev, ...payload, ...saved, ...others }));
      setConnectionDrafts((prev) => clearDrafts(prev, fields));
      setVisibleSecrets((prev) => {
        const next = { ...prev };
        for (const field of fields) delete next[field];
        return next;
      });
      setActionFeedback(
        area,
        "success",
        area === "folders" || area === "research"
          ? "Saved."
          : "Saved. Test to check the connection.",
        { skipStatus: true },
      );
      try {
        await refreshWizard();
      } catch {
        // Certifications refresh on the next load; the save itself succeeded.
      }
    } catch (error) {
      setActionFeedback(area, "error", `Not saved: ${(error as ApiError).message}`, {
        skipStatus: true,
      });
    } finally {
      setSavingConnection(null);
    }
  }

  function updateFeatureFlags(patch: JsParam) {
    setSettings((prev: JsParam) => ({
      ...prev,
      features: { ...(prev?.features || {}), ...patch },
    }));
  }

  function updateAuthSettings(patch: JsParam) {
    setSettings((prev: JsParam) => ({
      ...prev,
      auth: { ...(prev?.auth || {}), ...patch },
    }));
  }

  function updateSeerrSettings(patch: JsParam) {
    setSettings((prev: JsParam) => ({
      ...prev,
      seerr: { ...(prev?.seerr || {}), ...patch },
    }));
  }

  function updateTunarrSettings(patch: JsParam) {
    setSettings((prev: JsParam) => ({
      ...prev,
      tunarr: { ...(prev?.tunarr || {}), ...patch },
    }));
  }

  function updateLiveSettings(patch: JsParam) {
    setSettings((prev: JsParam) => ({
      ...prev,
      live: { ...(prev?.live || {}), ...patch },
    }));
  }

  function updateYouthSettings(patch: JsParam) {
    setSettings((prev: JsParam) => ({
      ...prev,
      youth: { ...(prev?.youth || {}), ...patch },
    }));
  }

  async function refreshManagedUsers() {
    if (!settings?.features?.multi_user_enabled) {
      setManagedUsers([]);
      return;
    }
    try {
      const me = await getAuthMe();
      if (me?.user?.role !== "owner") {
        setManagedUsers([]);
        return;
      }
      setUsersLoading(true);
      const data = await listUsers();
      setManagedUsers(data.items || []);
    } catch {
      setManagedUsers([]);
    } finally {
      setUsersLoading(false);
    }
  }

  async function handleUserRoleChange(userId: string, role: string) {
    const entry = managedUsers.find((item: JsParam) => item?.id === userId);
    const label = entry?.display_name || entry?.email || userId;
    const roleLabel = role === "owner" ? "Owner" : "Member";
    const ok = await confirm({
      title: "Change role",
      body: `Change ${label}'s role to ${roleLabel}? ${
        role === "owner"
          ? "Owners can manage every member, integration, and secret."
          : "They will lose owner-only access immediately."
      }`,
      confirmLabel: "Change role",
      danger: role === "owner",
    });
    if (!ok) return;
    try {
      await updateUserRole(userId, role);
      await refreshManagedUsers();
      setActionFeedback("users", "success", "User role updated.");
    } catch (error) {
      setActionFeedback("users", "error", (error as ApiError).message);
    }
  }

  async function handleUserResetPassword(entry: JsParam) {
    const label = entry?.display_name || entry?.email || entry?.id;
    const entered = await confirm({
      title: "Reset password",
      body: `Set a new password for ${label}. This signs them out everywhere until they sign in again with it.`,
      confirmLabel: "Reset password",
      danger: true,
      prompt: {
        label: "New password",
        placeholder: "At least 8 characters",
        type: "password",
      },
    });
    if (!entered || typeof entered !== "string") return;
    const newPassword = entered.trim();
    if (newPassword.length < 8) {
      setActionFeedback("users", "error", "New password must be at least 8 characters.");
      return;
    }
    try {
      await resetUserPassword(entry.id, newPassword);
      setActionFeedback("users", "success", `Password reset for ${label}.`);
    } catch (error) {
      setActionFeedback("users", "error", (error as ApiError).message);
    }
  }

  async function handleUserDisableToggle(entry: JsParam) {
    const nextDisabled = !entry.disabled;
    const label = entry.display_name || entry.email || entry.id;
    if (
      nextDisabled &&
      !(await confirm({
        title: "Disable member",
        body: `Disable ${label}? They will not be able to sign in until re-enabled.`,
        confirmLabel: "Disable",
        danger: true,
      }))
    ) {
      return;
    }
    try {
      await patchUserDisabled(entry.id, nextDisabled);
      await refreshManagedUsers();
      setActionFeedback("users", "success", nextDisabled ? "User disabled." : "User re-enabled.");
    } catch (error) {
      setActionFeedback("users", "error", (error as ApiError).message);
    }
  }

  async function handleYouthModeToggle(entry: JsParam) {
    const turningOn = !entry.is_youth;
    const label = entry.display_name || entry.email || entry.id;
    const rating = settings?.youth?.max_content_rating || "PG-13";
    if (turningOn) {
      const confirmed = await confirm({
        title: "Turn on Youth mode",
        body: `Turn on Youth mode for ${label}? They will only see titles rated ${rating} or lower, and unrated titles are hidden. ${label} gets an inbox notice, and the change is recorded in the security log. What the curator already remembers about ${label} stays private — memory review opens only after Youth has been on for 7 days.${entry.autoconfirm_adds ? ` ${label} also stops adding to Radarr or Sonarr without your confirm.` : ""}`,
        confirmLabel: "Turn on Youth mode",
      });
      if (!confirmed) return;
    } else {
      // OPS-008: Youth off needs an explicit confirm naming the rating ceiling.
      const confirmed = await confirm({
        title: "Remove Youth mode",
        body: `Remove Youth mode for ${label}? They'll see titles above ${rating} and unrated titles immediately.`,
        confirmLabel: "Remove Youth mode",
      });
      if (!confirmed) return;
    }
    try {
      await patchUserYouthMode(entry.id, turningOn, turningOn);
      await refreshManagedUsers();
      setActionFeedback(
        "users",
        "success",
        entry.is_youth ? "Youth mode removed." : "Youth mode enabled. They have been notified.",
      );
    } catch (error) {
      setActionFeedback("users", "error", (error as ApiError).message);
    }
  }

  async function handleAutoconfirmAddsToggle(entry: JsParam) {
    const turningOn = !entry.autoconfirm_adds;
    const label = entry.display_name || entry.email || entry.id;
    if (
      turningOn &&
      !(await confirm({
        title: "Add without your confirm",
        body: `Let ${label} add movies to Radarr and shows to Sonarr without your confirm? Their adds start right away, and each one is recorded in the security log. Removing titles stays yours.`,
        confirmLabel: "Turn on",
      }))
    ) {
      return;
    }
    try {
      await patchUserAutoconfirmAdds(entry.id, turningOn);
      await refreshManagedUsers();
      setActionFeedback(
        "users",
        "success",
        turningOn
          ? `${label} can now add to Radarr and Sonarr without your confirm.`
          : `${label}'s adds need your confirm again.`,
      );
    } catch (error) {
      setActionFeedback("users", "error", (error as ApiError).message);
    }
  }

  async function handleUserRemove(entry: JsParam) {
    const label = entry.display_name || entry.email || entry.id;
    if (
      !(await confirm({
        title: "Remove from household",
        body: `Remove ${label} from this household? This cannot be undone.`,
        confirmLabel: "Remove",
        danger: true,
      }))
    ) {
      return;
    }
    try {
      await deleteUser(entry.id);
      await refreshManagedUsers();
      setActionFeedback("users", "success", "User removed.");
    } catch (error) {
      setActionFeedback("users", "error", (error as ApiError).message);
    }
  }

  async function handleUserSyncSeerr(entry: JsParam) {
    const authToken = await confirm(
      seerrSyncConfirmOptions(entry.display_name || entry.email || entry.id),
    );
    if (!authToken || !String(authToken).trim()) return;
    try {
      await syncUserSeerr(entry.id, String(authToken).trim());
      await refreshManagedUsers();
      setActionFeedback("users", "success", "Seerr account linked.");
    } catch (error) {
      setActionFeedback("users", "error", (error as ApiError).message);
    }
  }

  function renderSeerrSecretInput(options: JsParam = {}) {
    const field = "seerr.api_key";
    const value = settings?.seerr?.api_key ?? "";
    return (
      <SecretInput
        field={field}
        settings={settings}
        value={value}
        disabled={options.disabled}
        placeholder={seerrSecretPlaceholder(settings)}
        visible={Boolean(visibleSecrets[field])}
        revealing={revealingSecret === field}
        onToggleVisible={() => toggleSecretVisibility(field)}
        onChange={(event) => updateSeerrSettings({ api_key: event.target.value })}
      />
    );
  }

  async function toggleSecretVisibility(field: string) {
    const currentlyVisible = Boolean(visibleSecrets[field]);
    if (currentlyVisible) {
      setVisibleSecrets((prev: JsParam) => ({ ...prev, [field]: false }));
      return;
    }

    const currentValue =
      field === "seerr.api_key" ? (settings?.seerr?.api_key ?? "") : (settings?.[field] ?? "");
    if (String(currentValue).length > 0) {
      setVisibleSecrets((prev: JsParam) => ({ ...prev, [field]: true }));
      return;
    }

    if (!isSecretConfigured(settings, field)) {
      return;
    }

    setRevealingSecret(field);
    try {
      const result = await revealSettingsSecret(field);
      const secret = String(result?.value ?? "");
      if (!secret) {
        throw new Error("Secret is not configured");
      }
      if (field === "seerr.api_key") {
        updateSeerrSettings({ api_key: secret });
      } else {
        updateSettings({ [field]: secret });
      }
      setVisibleSecrets((prev: JsParam) => ({ ...prev, [field]: true }));
    } catch (error) {
      const alertArea =
        field === "seerr.api_key"
          ? "seerr"
          : field === "plex_token"
            ? "plex"
            : field.endsWith("_api_key")
              ? field.replace(/_api_key$/, "")
              : "llm";
      setActionFeedback(
        alertArea,
        "error",
        (error as ApiError).message || "Could not reveal secret",
      );
    } finally {
      setRevealingSecret(null);
    }
  }

  function renderSecretInput(field: string, options: JsParam = {}) {
    return (
      <SecretInput
        field={field}
        settings={settings}
        value={settings[field] ?? ""}
        disabled={options.disabled}
        placeholder={options.placeholder}
        visible={Boolean(visibleSecrets[field])}
        revealing={revealingSecret === field}
        onToggleVisible={() => toggleSecretVisibility(field)}
        onChange={(event) =>
          options.onEdit
            ? options.onEdit(field, event.target.value)
            : updateSettings({ [field]: event.target.value })
        }
      />
    );
  }

  function setActionFeedback(
    area: string,
    type: JsParam = null,
    message: JsParam = null,
    options: JsParam = {},
  ) {
    const details = Array.isArray(options.details) ? options.details : null;
    setActionAlert({ area, type, message, details });
    // Areas that render their own InlineAlert should not also fill the page footer
    // status line (that produced duplicate red bar + plain text).
    if (area === "tunarr" || options.skipStatus) {
      setStatus("");
    } else {
      setStatus(message);
    }
  }

  function clearActionFeedback(area?: string) {
    setActionAlert((prev: JsParam) => (prev?.area === area ? null : prev));
  }

  function llmSettingsPatch(overrides: JsParam = {}) {
    const patch: JsParam = {
      llm_provider: overrides.llm_provider ?? settings.llm_provider,
      llm_base_url: overrides.llm_base_url ?? settings.llm_base_url,
      llm_model: overrides.llm_model ?? settings.llm_model,
    };
    const apiKey = overrides.llm_api_key ?? settings.llm_api_key;
    if (String(apiKey || "").trim()) {
      patch.llm_api_key = apiKey;
    }
    return patch;
  }

  async function persistLlmSettings(overrides: JsParam = {}, options: JsParam = {}) {
    return persistSettings(llmSettingsPatch(overrides), options);
  }

  async function refreshModelCatalog() {
    setModelCatalogLoading(true);
    try {
      const catalog = await getLlmModelCatalog();
      setModelCatalog(catalog);
    } catch {
      setModelCatalog(null);
    } finally {
      setModelCatalogLoading(false);
    }
  }

  useEffect(() => {
    if (!settings) return;
    if (showWizard || section === "connections") {
      refreshModelCatalog().catch(() => {});
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps -- refresh on provider/base URL changes
  }, [settings?.llm_provider, settings?.llm_base_url, showWizard, section]);

  function modelPickerOptions() {
    const rows = modelCatalog?.models || [];
    if (rows.length) return rows;
    if (settings?.llm_provider === "anthropic") {
      return ANTHROPIC_MODEL_OPTIONS.map((id) => ({
        id,
        hint: id.includes("haiku") ? "cheaper-tier" : "standard-tier",
      }));
    }
    const fallback = LLM_MODEL_DEFAULTS[settings?.llm_provider] || "";
    return fallback ? [{ id: fallback, hint: null }] : [];
  }

  function renderModelPicker({ listId }: { listId: string }) {
    const options = modelPickerOptions();
    const cheaper = options.filter((row: JsParam) => row.hint === "cheaper-tier").slice(0, 4);
    return (
      <>
        <input
          type="text"
          list={listId}
          value={settings.llm_model ?? ""}
          onChange={(event) => updateSettings({ llm_model: event.target.value })}
          placeholder={LLM_MODEL_DEFAULTS[settings.llm_provider] || "gpt-4o-mini"}
          data-testid={`llm-model-input-${listId}`}
        />
        <datalist id={listId}>
          {options.map((row: JsParam) => (
            <option key={row.id} value={row.id}>
              {row.hint === "cheaper-tier"
                ? "cheaper tier"
                : row.hint === "standard-tier"
                  ? "standard"
                  : ""}
            </option>
          ))}
        </datalist>
        {cheaper.length ? (
          <div className="llm-cheaper-picks" data-testid={`llm-cheaper-picks-${listId}`}>
            {cheaper.map((row: JsParam) => (
              <button
                key={row.id}
                type="button"
                className="ghost"
                onClick={() => updateSettings({ llm_model: row.id })}
              >
                {row.id}
                <span className="llm-model-hint">cheaper</span>
              </button>
            ))}
          </div>
        ) : null}
        <p className="llm-model-catalog-note">
          {modelCatalogLoading
            ? "Loading provider model list…"
            : modelCatalog?.source === "pinned"
              ? modelCatalog?.note || modelCatalog?.error || "Showing pinned model options."
              : `Loaded ${options.length} models from ${modelCatalog?.source || "provider"}.`}{" "}
          <button
            type="button"
            className="ghost"
            onClick={() => refreshModelCatalog()}
            disabled={modelCatalogLoading}
          >
            Refresh models
          </button>
        </p>
      </>
    );
  }

  function handleProviderChange(provider: string) {
    const defaultUrl = (LLM_PROVIDER_DEFAULTS as Record<string, string>)[provider] ?? "";
    const nextModel = resolveModelForProvider(provider, settings.llm_model);
    updateSettings({
      llm_provider: provider,
      llm_base_url: defaultUrl,
      llm_model: nextModel,
    });
    clearActionFeedback("llm");
    setCertifications((prev: JsParam) => ({
      ...prev,
      llm: { ...(prev.llm || {}), certified: false, connection_status: "unverified" },
    }));
    persistLlmSettings({
      llm_provider: provider,
      llm_base_url: defaultUrl,
      llm_model: nextModel,
    }).catch((error) => {
      setActionFeedback("llm", "error", (error as ApiError).message);
    });
  }

  async function persistSettings(patch: JsParam = {}, options: JsParam = {}) {
    const payload = { ...settings, ...patch };
    const saved = await saveSettings(payload);
    setSettings({ ...payload, ...saved });
    if (options.refreshWizard) await refreshWizard();
    return saved;
  }

  async function savePersonaField(field: string, value: JsParam) {
    setSavingPersona(true);
    try {
      const updated = await putPersona({ [field]: value });
      setPersona(updated);
      if (field === "curator_name") {
        await putSystemConfig({ curator_name: String(value) });
        setVerification((prev: JsParam) => ({
          ...prev,
          identity: Boolean(String(value || "").trim()),
        }));
      }
      setActionFeedback("persona", "success", "Persona updated.");
    } catch (error) {
      setActionFeedback("persona", "error", (error as ApiError).message);
    } finally {
      setSavingPersona(false);
    }
  }

  async function handleAskDeleteConfirmationToggle(enabled: boolean) {
    const previous = settings?.ask_delete_confirmation !== false;
    updateSettings({ ask_delete_confirmation: enabled });
    try {
      const saved = await saveAskDeleteConfirmation(enabled);
      updateSettings({ ask_delete_confirmation: saved?.ask_delete_confirmation !== false });
      setActionFeedback(
        "plex-sections",
        "success",
        enabled
          ? "Removing titles will ask you to type DELETE."
          : "Removing titles no longer asks you to type DELETE.",
      );
    } catch (error) {
      updateSettings({ ask_delete_confirmation: previous });
      setActionFeedback("plex-sections", "error", (error as ApiError).message);
    }
  }

  async function handleSyncReviewsToggle(enabled: boolean) {
    updateSettings({ sync_reviews_to_plex: enabled });
    try {
      await persistSettings({ sync_reviews_to_plex: enabled });
      setActionFeedback(
        "plex-sections",
        "success",
        enabled ? "Plex rating sync enabled." : "Plex rating sync disabled.",
      );
    } catch (error) {
      setActionFeedback("plex-sections", "error", (error as ApiError).message);
    }
  }

  async function handlePlexCollectionsToggle(enabled: boolean) {
    updateFeatureFlags({ plex_collections_enabled: enabled });
    try {
      await persistSettings({
        features: { ...(settings.features || {}), plex_collections_enabled: enabled },
      });
      setActionFeedback(
        "plex-sections",
        "success",
        enabled ? "Plex collection management enabled." : "Plex collection management disabled.",
      );
    } catch (error) {
      setActionFeedback("plex-sections", "error", (error as ApiError).message);
    }
  }

  async function handleEphemeralCollectionGcToggle(enabled: boolean) {
    updateFeatureFlags({ ephemeral_collection_gc_enabled: enabled });
    try {
      await persistSettings({
        features: { ...(settings.features || {}), ephemeral_collection_gc_enabled: enabled },
      });
      setActionFeedback(
        "plex-sections",
        "success",
        enabled
          ? "Ephemeral collection cleanup is on — expired [Projectionist] movie-night shelves will be pruned."
          : "Ephemeral collection cleanup is off — expired agent shelves stay on Plex until you delete them.",
      );
    } catch (error) {
      setActionFeedback("plex-sections", "error", (error as ApiError).message);
    }
  }

  async function handleEphemeralCollectionGcDryRunToggle(enabled: boolean) {
    updateFeatureFlags({ ephemeral_collection_gc_dry_run: enabled });
    try {
      await persistSettings({
        features: { ...(settings.features || {}), ephemeral_collection_gc_dry_run: enabled },
      });
      setActionFeedback(
        "plex-sections",
        "success",
        enabled
          ? "Collection GC dry-run is on — the idle task logs what it would delete without removing anything."
          : "Collection GC dry-run is off — expired ephemeral collections will be deleted from Plex.",
      );
    } catch (error) {
      setActionFeedback("plex-sections", "error", (error as ApiError).message);
    }
  }

  async function handleSectionChange(field: string, value: JsParam) {
    const nextMovie = field === "plex_movie_section" ? value : settings.plex_movie_section;
    const nextTv = field === "plex_tv_section" ? value : settings.plex_tv_section;
    updateSettings({ [field]: value });
    try {
      await persistSettings({ [field]: value });
      setVerification((prev: JsParam) => ({
        ...prev,
        sections: Boolean(nextMovie && nextTv),
      }));
    } catch (error) {
      setActionFeedback("plex-sections", "error", (error as ApiError).message);
    }
  }

  async function runTest(service: string, options: JsParam = {}) {
    const { silent = false } = options;
    setTesting(service);
    setTestResults((prev: JsParam) => ({ ...prev, [service]: { state: "loading" } }));
    if (!silent) clearActionFeedback(service);
    try {
      const result = await testService(service, settingsPayloadForTest(service, settings));
      const serviceFields = CONNECTION_FIELDS[service] || [];
      const message = result.ok
        ? result.message
        : testFailureMessage(result.message, hasDrafts(connectionDrafts, serviceFields));
      setTestResults((prev: JsParam) => ({
        ...prev,
        [service]: {
          state: result.ok ? "success" : "error",
          message,
          version: result.version,
          movie_count: result.movie_count,
          series_count: result.series_count,
        },
      }));
      if (!silent) {
        setActionFeedback(service, result.ok ? "success" : "error", message);
      }
      if (result.ok) {
        // A passing Test stores this service's fields on the server.
        setConnectionDrafts((prev) => clearDrafts(prev, serviceFields));
      }
      if (result.sections) {
        setSections(result.sections);
        setPlexCollapsed(true);
      }
      if (result.hints) setOnboardingHints(result.hints);
      else if (result.hint) setOnboardingHints([result.hint]);

      let nextSettings = settings;
      if (result.ok) {
        try {
          const saved = await getSettings();
          nextSettings = {
            ...settings,
            ...saved,
            ...otherDraftValues(settings, connectionDrafts, serviceFields),
          };
          setSettings(nextSettings);
        } catch (error) {
          if (!silent) {
            setActionFeedback(
              service,
              "error",
              `Verified, but failed to reload settings: ${(error as ApiError).message}`,
            );
          }
        }
      }
      const connected = Boolean(result.ok) && serviceCredentialsPresent(service, nextSettings);
      setCertifications((prev: JsParam) => ({
        ...prev,
        [service]: {
          ...(prev[service] || {}),
          certified: connected,
          connection_status: connected ? "verified" : "failed",
        },
      }));

      if (result.ok) {
        const keyMap: Record<string, string> = {
          llm: "llm",
          plex: "plex",
          radarr: "radarr",
          sonarr: "sonarr",
        };
        if (keyMap[service]) {
          setVerification((prev: JsParam) => ({ ...prev, [keyMap[service]]: true }));
        }
        if (service === "llm") {
          try {
            const saved = await persistLlmSettings({}, { refreshWizard: false });
            setSettings((prev: JsParam) => ({ ...prev, ...saved }));
          } catch (error) {
            if (!silent) {
              setActionFeedback(
                "llm",
                "error",
                `Verified, but failed to save settings: ${(error as ApiError).message}`,
              );
            }
          }
        }
        await refreshWizard();
      }
    } catch (error) {
      const message = testFailureMessage(
        (error as ApiError).message,
        hasDrafts(connectionDrafts, CONNECTION_FIELDS[service] || []),
      );
      setTestResults((prev: JsParam) => ({
        ...prev,
        [service]: { state: "error", message },
      }));
      if (!silent) {
        setActionFeedback(service, "error", message);
      }
      setCertifications((prev: JsParam) => ({
        ...prev,
        [service]: {
          ...(prev[service] || {}),
          certified: false,
          connection_status: "failed",
        },
      }));
    } finally {
      setTesting(null);
    }
  }

  async function handleNext() {
    setFooterAlert(null);
    try {
      await persistSettings({}, { refreshWizard: true });
      if (stepIndex < WIZARD_STEPS.length - 1) {
        setStepIndex((prev: JsParam) => prev + 1);
      }
      setFooterAlert({ type: "success", message: "Step saved." });
      setStatus("Step saved.");
    } catch (error) {
      setFooterAlert({ type: "error", message: (error as ApiError).message });
      setStatus((error as ApiError).message);
    }
  }

  async function handleFinishOnboarding() {
    setFooterAlert(null);
    if (!onboardingReady(verification)) {
      setFooterAlert({
        type: "error",
        message:
          "Connect your language model, Plex, Radarr, and Sonarr, and choose movie and TV libraries before finishing.",
      });
      return;
    }
    try {
      await persistSettings({ onboarding_complete: true });
      setShowWizard(false);
      const message = "Setup complete. Welcome to Projectionist.";
      setFooterAlert({ type: "success", message });
      setStatus(message);
      navigate("/");
    } catch (error) {
      setFooterAlert({ type: "error", message: (error as ApiError).message });
      setStatus((error as ApiError).message);
    }
  }

  async function handleSaveSettings() {
    clearActionFeedback("save");
    try {
      await persistSettings();
      setActionFeedback("save", "success", "Settings saved.");
    } catch (error) {
      setActionFeedback("save", "error", (error as ApiError).message);
    }
  }

  async function handleRotateMcpKey(which: string) {
    const label = which === "privacy" ? "privacy" : "full";
    if (
      !(await confirm({
        title: "Regenerate MCP key",
        body: `Regenerate the ${label} MCP API key? Clients using the old key will stop working until you update them.`,
        confirmLabel: "Regenerate",
        danger: true,
      }))
    ) {
      return;
    }
    clearActionFeedback("mcp");
    setMcpKeyBusy(`rotate-${which}`);
    try {
      const result = await rotateMcpKey(which);
      if (result.settings) {
        setSettings((prev: JsParam) => ({ ...prev, ...result.settings }));
      }
      setMcpRevealedKeys((prev: JsParam) => ({ ...prev, [which]: result.key }));
      setActionFeedback(
        "mcp",
        "success",
        `${label.charAt(0).toUpperCase() + label.slice(1)} MCP key regenerated. Copy it now — it won’t be shown again.`,
      );
    } catch (error) {
      setActionFeedback("mcp", "error", (error as ApiError).message);
    } finally {
      setMcpKeyBusy(null);
    }
  }

  async function handleClearMcpKey(which: string) {
    const label = which === "privacy" ? "privacy" : "full";
    if (
      !(await confirm({
        title: "Clear MCP key",
        body: `Clear the ${label} MCP API key from settings?`,
        confirmLabel: "Clear key",
        danger: true,
      }))
    ) {
      return;
    }
    clearActionFeedback("mcp");
    setMcpKeyBusy(`clear-${which}`);
    try {
      const result = await clearMcpKey(which);
      if (result.settings) {
        setSettings((prev: JsParam) => ({ ...prev, ...result.settings }));
      }
      setMcpRevealedKeys((prev: JsParam) => {
        const next = { ...prev };
        delete next[which];
        return next;
      });
      setActionFeedback(
        "mcp",
        "success",
        `${label.charAt(0).toUpperCase() + label.slice(1)} MCP key cleared.`,
      );
    } catch (error) {
      setActionFeedback("mcp", "error", (error as ApiError).message);
    } finally {
      setMcpKeyBusy(null);
    }
  }

  async function copyMcpKey(which: string) {
    const value = mcpRevealedKeys[which];
    if (!value) return;
    try {
      await navigator.clipboard.writeText(value);
      setActionFeedback("mcp", "success", "MCP key copied to clipboard.");
    } catch {
      setActionFeedback("mcp", "error", "Could not copy — select the key and copy manually.");
    }
  }

  if (!forcedSection && sectionParam && !ADMIN_SECTIONS.has(sectionParam)) {
    return <Navigate to="/admin/home" replace />;
  }

  if (!settings || !persona || !wizard) {
    return (
      <div className="config-page admin-config-page" data-testid="config-loading">
        <p className="status status-secondary">Loading configuration…</p>
      </div>
    );
  }

  const currentStep = WIZARD_STEPS[stepIndex];

  function renderWizardStep() {
    if (currentStep === "identity_seed") {
      return (
        <section className="wizard-panel wizard-card">
          <h2>Step 1 — Name your curator</h2>
          <p className="wizard-note">
            Pick a name for the voice in chat. You can refine personality later under Settings.
          </p>
          <label className="identity-field">
            <span>Curator name</span>
            <input
              type="text"
              data-testid="curator-name-input"
              value={persona.curator_name}
              disabled={savingPersona}
              onChange={(event) => setPersona({ ...persona, curator_name: event.target.value })}
              onBlur={(event) => savePersonaField("curator_name", event.target.value)}
            />
          </label>
          <p className="persona-preview">{preview}</p>
          <InlineAlert
            type={actionAlert?.area === "persona" ? actionAlert.type : null}
            message={actionAlert?.area === "persona" ? actionAlert.message : null}
          />
        </section>
      );
    }

    if (currentStep === "infrastructure") {
      return (
        <section className="wizard-panel wizard-card">
          <h2>Step 2 — Connect your stack</h2>
          <p className="wizard-note">
            Plex is required — Projectionist reads your library from it. A language model, Radarr,
            and Sonarr are optional here; connect them now or finish setup with Plex only and add
            them later from Admin → Connections.
          </p>

          <div className="service-cards">
            {INFRASTRUCTURE_SERVICES.map((service) => {
              const { id, label, kind } = service;
              const result = testResults[id];
              const cardClass = [
                "service-card",
                result?.state === "success" ? "service-ok" : "",
                result?.state === "error" ? "service-error" : "",
                testing === id ? "service-loading" : "",
              ]
                .filter(Boolean)
                .join(" ");

              if (kind === "llm") {
                return (
                  <div key={id} className={cardClass}>
                    <div className="service-card-header">
                      <div className="service-card-title">
                        <h3>{label}</h3>
                        <span className="service-optional-badge" data-testid="llm-optional-badge">
                          Optional
                        </span>
                        <CertifiedBadge
                          certified={
                            Boolean(certifications.llm?.certified) &&
                            serviceCredentialsPresent("llm", settings)
                          }
                          testing={testing === "llm"}
                          serviceId="llm"
                        />
                      </div>
                      <div className="service-card-actions">
                        <button
                          type="button"
                          className="primary"
                          data-testid="verify-llm"
                          onClick={() => runTest("llm")}
                          disabled={testing === "llm"}
                        >
                          {testing === "llm" ? "Verifying…" : "Verify"}
                        </button>
                      </div>
                    </div>
                    <div className="wizard-fields">
                      <label>
                        <span>Provider</span>
                        <ProviderSelect
                          value={settings.llm_provider}
                          onChange={(event) => handleProviderChange(event.target.value)}
                        />
                      </label>
                      <label>
                        <span>API base URL</span>
                        <input
                          type="text"
                          value={settings.llm_base_url ?? ""}
                          onChange={(event) => updateSettings({ llm_base_url: event.target.value })}
                          placeholder={
                            (LLM_PROVIDER_DEFAULTS as Record<string, string>)[
                              settings.llm_provider
                            ] || "https://api.openai.com/v1"
                          }
                        />
                        <span className="wizard-note field-help">
                          Where your model lives (OpenAI, Anthropic, Ollama, or another
                          OpenAI-compatible endpoint).
                        </span>
                      </label>
                      <label>
                        <span>API key</span>
                        {renderSecretInput("llm_api_key", {
                          placeholder: secretPlaceholder(
                            settings,
                            "llm_api_key",
                            "Required except for Ollama",
                          ),
                        })}
                      </label>
                      <label>
                        <span>Model name</span>
                        {renderModelPicker({ listId: "llm-model-options-wizard" })}
                      </label>
                    </div>
                    <InlineAlert
                      type={actionAlert?.area === "llm" ? actionAlert.type : result?.state}
                      message={actionAlert?.area === "llm" ? actionAlert.message : result?.message}
                    />
                  </div>
                );
              }

              const fields = service.fields || [];
              const showPlexCredentials = id === "plex" && !plexCollapsed;
              return (
                <div key={id} className={cardClass}>
                  <div className="service-card-header">
                    <div className="service-card-title">
                      <h3>{label}</h3>
                      {id !== "plex" ? (
                        <span
                          className="service-optional-badge"
                          data-testid={`${id}-optional-badge`}
                        >
                          Optional
                        </span>
                      ) : null}
                      <CertifiedBadge
                        certified={
                          Boolean(certifications[id]?.certified) &&
                          serviceCredentialsPresent(id, settings)
                        }
                        testing={testing === id}
                        serviceId={id}
                      />
                    </div>
                    <div className="service-card-actions">
                      <button
                        type="button"
                        className="primary"
                        data-testid={`verify-${id}`}
                        onClick={() => runTest(id)}
                        disabled={testing === id}
                      >
                        {testing === id ? "Verifying…" : "Verify"}
                      </button>
                    </div>
                  </div>
                  {id === "plex" && plexCollapsed ? (
                    <button type="button" className="ghost" onClick={() => setPlexCollapsed(false)}>
                      Edit Plex credentials
                    </button>
                  ) : null}
                  {showPlexCredentials || id !== "plex" ? (
                    <div className="service-fields">
                      {fields.map((field) => (
                        <label key={field}>
                          <span>{fieldLabel(field)}</span>
                          {SECRET_FIELDS.includes(field) ? (
                            renderSecretInput(field, {
                              disabled: testing === id,
                              placeholder: FIELD_PLACEHOLDERS[field],
                            })
                          ) : (
                            <input
                              type="text"
                              value={settings[field] ?? ""}
                              disabled={testing === id}
                              placeholder={FIELD_PLACEHOLDERS[field] || ""}
                              onChange={(event) => updateSettings({ [field]: event.target.value })}
                            />
                          )}
                          {FIELD_HELP[field] ? (
                            <span className="wizard-note field-help">{FIELD_HELP[field]}</span>
                          ) : null}
                        </label>
                      ))}
                    </div>
                  ) : null}
                  {result?.message ? (
                    <InlineAlert
                      type={actionAlert?.area === id ? actionAlert.type : result.state}
                      message={actionAlert?.area === id ? actionAlert.message : result.message}
                    />
                  ) : null}
                </div>
              );
            })}
          </div>

          {onboardingHints.length ? (
            <div className="onboarding-assistant">
              <h3>Setup tips</h3>
              <div className="onboarding-hints">
                {onboardingHints.map((hint) => (
                  <p key={hint}>{hint}</p>
                ))}
              </div>
            </div>
          ) : null}
        </section>
      );
    }

    return (
      <section className="wizard-panel wizard-card">
        <h2>Step 3 — Choose your libraries</h2>
        <p className="wizard-note">
          Plex is connected. Select which movie and TV libraries Projectionist should index. You can
          change these later under Settings.
        </p>
        <div className="wizard-actions">
          <CertifiedBadge
            certified={certifications.plex?.certified}
            testing={testing === "plex"}
            serviceId="plex"
          />
          {!sections.length ? (
            <button
              type="button"
              className="ghost"
              onClick={() => runTest("plex")}
              disabled={testing === "plex"}
            >
              {testing === "plex" ? "Loading libraries…" : "Reload Plex libraries"}
            </button>
          ) : null}
        </div>
        <div className="section-dropdowns">
          <label>
            <span>Movie library</span>
            <select
              data-testid="plex-movie-section"
              value={settings.plex_movie_section ?? ""}
              onChange={(event) => handleSectionChange("plex_movie_section", event.target.value)}
              disabled={!sections.length}
            >
              <option value="">Select a movie library</option>
              {movieSections.map((section) => (
                <option key={section.key} value={section.key}>
                  {section.title}
                </option>
              ))}
            </select>
          </label>
          <label>
            <span>TV library</span>
            <select
              data-testid="plex-tv-section"
              value={settings.plex_tv_section ?? ""}
              onChange={(event) => handleSectionChange("plex_tv_section", event.target.value)}
              disabled={!sections.length}
            >
              <option value="">Select a TV library</option>
              {tvSections.map((section) => (
                <option key={section.key} value={section.key}>
                  {section.title}
                </option>
              ))}
            </select>
          </label>
        </div>
        <label className="config-toggle" data-testid="sync-reviews-to-plex">
          <input
            type="checkbox"
            checked={Boolean(settings.sync_reviews_to_plex)}
            onChange={(event) => handleSyncReviewsToggle(event.target.checked)}
          />
          <span>Copy star ratings to Plex when you review a title</span>
        </label>
        <label className="config-toggle" data-testid="plex-collections-enabled">
          <input
            type="checkbox"
            checked={Boolean(settings?.features?.plex_collections_enabled)}
            onChange={(event) => handlePlexCollectionsToggle(event.target.checked)}
          />
          <span>Let the curator propose Plex collections</span>
        </label>
        <InlineAlert
          type={actionAlert?.area === "plex-sections" ? actionAlert.type : null}
          message={actionAlert?.area === "plex-sections" ? actionAlert.message : null}
        />
      </section>
    );
  }

  async function handleRegisterRadarrExisting() {
    setActionFeedback("radarr-register", null);
    try {
      const snap = await registerRadarrExisting({ limit: 25, dry_run: false });
      setRadarrRegister(snap);
      setRegisteringRadarr(Boolean(snap?.busy));
    } catch (error) {
      setActionFeedback("radarr-register", {
        type: "error",
        message: (error as ApiError).message || "Could not register titles in Radarr.",
      });
    }
  }

  async function handleRadarrRegisterCancel() {
    setActionFeedback("radarr-register", null);
    try {
      const snap = await cancelRadarrRegister();
      setRadarrRegister(snap);
    } catch (error) {
      setActionFeedback("radarr-register", {
        type: "error",
        message: (error as ApiError).message || "Could not cancel remaining Radarr registrations.",
      });
    }
  }

  async function handleSonarrMissingScan() {
    setActionFeedback("sonarr-missing", null);
    try {
      const snap = await startSonarrMissingScan({ include_specials: sonarrIncludeSpecials });
      setSonarrMissing(snap);
    } catch (error) {
      setActionFeedback("sonarr-missing", {
        type: "error",
        message: (error as ApiError).message || "Could not start the Sonarr missing scan.",
      });
    }
  }

  /**
   * Queue EpisodeSearch. Pass `{ episode_ids }` for a checked subset; `{ search_all: true }`
   * only from an explicit "Search all" confirm (or the Repair retry). No payload sends nothing.
   */
  async function handleSonarrMissingSearch(payload: JsParam) {
    if (!payload || (!payload.search_all && !(payload.episode_ids || []).length)) {
      setActionFeedback("sonarr-missing", {
        type: "error",
        message: "Select at least one show to search.",
      });
      return;
    }
    setActionFeedback("sonarr-missing", null);
    try {
      const snap = await searchSonarrMissing(payload);
      setSonarrMissing(snap);
    } catch (error) {
      setActionFeedback("sonarr-missing", {
        type: "error",
        message: (error as ApiError).message || "Could not queue EpisodeSearch.",
      });
    }
  }

  async function handleSonarrMissingCancel() {
    setActionFeedback("sonarr-missing", null);
    try {
      const snap = await cancelSonarrMissing();
      setSonarrMissing(snap);
    } catch (error) {
      setActionFeedback("sonarr-missing", {
        type: "error",
        message:
          (error as ApiError).message || "Could not cancel remaining EpisodeSearch commands.",
      });
    }
  }

  async function handleExportMyTaste() {
    setExportingTaste(true);
    try {
      const response = await fetch("/api/me/taste-export", { credentials: "include" });
      if (!response.ok) {
        throw new Error(`Export failed (${response.status})`);
      }
      const blob = await response.blob();
      const disposition = response.headers.get("Content-Disposition") || "";
      const match = disposition.match(/filename="([^"]+)"/);
      const filename = match?.[1] || "projectionist-my-taste.json";
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = filename;
      link.click();
      URL.revokeObjectURL(url);
      setActionFeedback("taste-export", {
        type: "success",
        message: "Taste data downloaded.",
      });
    } catch (error) {
      setActionFeedback("taste-export", {
        type: "error",
        message: (error as ApiError).message || "Taste data export failed.",
      });
    } finally {
      setExportingTaste(false);
    }
  }

  async function handleDownloadAdminSnapshot() {
    setExportingSnapshot(true);
    try {
      const { downloadAdminBackupSnapshot } = await import("../api/client");
      const { blob, filename } = await downloadAdminBackupSnapshot();
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = filename;
      link.click();
      URL.revokeObjectURL(url);
      setActionFeedback("admin-snapshot", {
        type: "success",
        message: "Household backup downloaded.",
      });
    } catch (error) {
      setActionFeedback("admin-snapshot", {
        type: "error",
        message: (error as ApiError).message || "Snapshot download failed.",
      });
    } finally {
      setExportingSnapshot(false);
    }
  }

  function renderMaintenanceDashboard() {
    return (
      <>
        {showSection("overview") ? (
          <OverviewSection
            libraryHealth={libraryHealth}
            libraryStats={libraryStats}
            verification={verification}
            settings={settings}
            sections={sections}
            featureFlags={featureFlags}
            appVersion={appVersion}
            setShowWizard={setShowWizard}
            handleExportMyTaste={handleExportMyTaste}
            exportingTaste={exportingTaste}
            handleDownloadAdminSnapshot={handleDownloadAdminSnapshot}
            exportingSnapshot={exportingSnapshot}
            actionAlert={actionAlert}
          />
        ) : null}

        {showSection("persona") ? (
          <>
            <PersonaSection
              persona={persona}
              setPersona={setPersona}
              savingPersona={savingPersona}
              setSavingPersona={setSavingPersona}
              actionAlert={actionAlert}
              setActionFeedback={setActionFeedback}
              showCuratorName
              onCuratorNameBlur={async (name) => {
                await putSystemConfig({ curator_name: String(name) });
                setVerification((prev: JsParam) => ({
                  ...prev,
                  identity: Boolean(String(name || "").trim()),
                }));
              }}
            />
            <CuratorChatTools />
          </>
        ) : null}

        {showSection("connections") ? (
          <ConnectionsSection
            settings={settings}
            updateSettings={updateSettings}
            handleProviderChange={handleProviderChange}
            renderSecretInput={renderSecretInput}
            modelPickerOptions={modelPickerOptions}
            modelCatalog={modelCatalog}
            modelCatalogLoading={modelCatalogLoading}
            refreshModelCatalog={refreshModelCatalog}
            runTest={runTest}
            testing={testing}
            editField={editConnectionField}
            saveConnection={saveConnection}
            savingConnection={savingConnection}
            osDiagnostics={osDiagnostics}
            runOsDiagnostics={runOsDiagnostics}
            unsavedConnection={(area: string) =>
              hasDrafts(connectionDrafts, CONNECTION_FIELDS[area] || [])
            }
            certifications={certifications}
            testResults={testResults}
            actionAlert={actionAlert}
            CertifiedBadge={CertifiedBadge}
            ProviderSelect={ProviderSelect}
            connectionStatusAlert={connectionStatusAlert}
            OPTIONAL_SERVICES={OPTIONAL_SERVICES}
            SECRET_FIELDS={SECRET_FIELDS}
            FIELD_PLACEHOLDERS={FIELD_PLACEHOLDERS}
            FIELD_HELP={FIELD_HELP}
            fieldLabel={fieldLabel}
          />
        ) : null}

        {!showWizard && showSection("household") ? (
          <HouseholdSection
            part={householdPart}
            settings={settings}
            featureFlags={featureFlags}
            persistSettings={persistSettings}
            updateFeatureFlags={updateFeatureFlags}
            updateAuthSettings={updateAuthSettings}
            updateYouthSettings={updateYouthSettings}
            managedUsers={managedUsers}
            usersLoading={usersLoading}
            actionAlert={actionAlert}
            setActionFeedback={setActionFeedback}
            handleUserRoleChange={handleUserRoleChange}
            handleUserDisableToggle={handleUserDisableToggle}
            handleYouthModeToggle={handleYouthModeToggle}
            handleAutoconfirmAddsToggle={handleAutoconfirmAddsToggle}
            handleUserRemove={handleUserRemove}
            handleUserSyncSeerr={handleUserSyncSeerr}
            handleUserResetPassword={handleUserResetPassword}
          />
        ) : null}

        {!showWizard && showSection("seerr") ? (
          <SeerrSection
            settings={settings}
            persistSettings={persistSettings}
            updateFeatureFlags={updateFeatureFlags}
            updateSeerrSettings={updateSeerrSettings}
            testing={testing}
            testResults={testResults}
            certifications={certifications}
            runTest={runTest}
            actionAlert={actionAlert}
            setActionFeedback={setActionFeedback}
            CertifiedBadge={CertifiedBadge}
            renderSeerrSecretInput={renderSeerrSecretInput}
          />
        ) : null}

        {!showWizard && showSection("live-channels") ? (
          <LiveChannelsSection
            part={livePart}
            settings={settings}
            persistSettings={persistSettings}
            updateTunarrSettings={updateTunarrSettings}
            updateLiveSettings={updateLiveSettings}
            updateFeatureFlags={updateFeatureFlags}
            setSettings={setSettings}
            testing={testing}
            testResults={testResults}
            certifications={certifications}
            runTest={runTest}
            actionAlert={actionAlert}
            CertifiedBadge={CertifiedBadge}
          />
        ) : null}

        {showSection("libraries") ? (
          <>
            {libraryPart !== "all" ? (
              <AdminStatusStrip testId={`library-${libraryPart}-status`}>
                {LIBRARY_PART_COPY[libraryPart].status}
              </AdminStatusStrip>
            ) : null}
            <LibrariesSection
              part={libraryPart}
              onSaveSyncSchedule={handleSaveSettings}
              libraryStats={libraryStats}
              setLibraryStats={setLibraryStats}
              setLibraryHealth={setLibraryHealth}
              actionAlert={actionAlert}
              radarrGapStats={radarrGapStats}
              registeringRadarr={registeringRadarr}
              radarrRegister={radarrRegister}
              handleRegisterRadarrExisting={handleRegisterRadarrExisting}
              handleRadarrRegisterCancel={handleRadarrRegisterCancel}
              sonarrIncludeSpecials={sonarrIncludeSpecials}
              setSonarrIncludeSpecials={setSonarrIncludeSpecials}
              sonarrMissing={sonarrMissing}
              handleSonarrMissingScan={handleSonarrMissingScan}
              handleSonarrMissingSearch={handleSonarrMissingSearch}
              handleSonarrMissingCancel={handleSonarrMissingCancel}
              certifications={certifications}
              testing={testing}
              runTest={runTest}
              sections={sections}
              settings={settings}
              handleSectionChange={handleSectionChange}
              movieSections={movieSections}
              tvSections={tvSections}
              handleSyncReviewsToggle={handleSyncReviewsToggle}
              handleAskDeleteConfirmationToggle={handleAskDeleteConfirmationToggle}
              handlePlexCollectionsToggle={handlePlexCollectionsToggle}
              handleEphemeralCollectionGcToggle={handleEphemeralCollectionGcToggle}
              handleEphemeralCollectionGcDryRunToggle={handleEphemeralCollectionGcDryRunToggle}
              updateSettings={updateSettings}
              persistSettings={persistSettings}
              setActionFeedback={setActionFeedback}
              CertifiedBadge={CertifiedBadge}
            />
            {libraryPart === "requests" ? (
              <SeerrSection
                settings={settings}
                persistSettings={persistSettings}
                updateFeatureFlags={updateFeatureFlags}
                updateSeerrSettings={updateSeerrSettings}
                testing={testing}
                testResults={testResults}
                certifications={certifications}
                runTest={runTest}
                actionAlert={actionAlert}
                setActionFeedback={setActionFeedback}
                CertifiedBadge={CertifiedBadge}
                renderSeerrSecretInput={renderSeerrSecretInput}
              />
            ) : null}
            {libraryPart === "fix-ups" ? <MediaIssuesPanel /> : null}
            {libraryPart === "knowledge" ? (
              <>
                <DashboardPage embedded slice="charts" />
                <StagedAugmentationsPage embedded />
              </>
            ) : null}
            {libraryPart === "cleanup" ? <DashboardPage embedded slice="cleanup" /> : null}
          </>
        ) : null}

        {showSection("advanced") ? (
          <AdvancedSettings
            settings={settings}
            updateSettings={updateSettings}
            onSavePathsAndSync={handleSaveSettings}
            onRotateMcpKey={handleRotateMcpKey}
            onClearMcpKey={handleClearMcpKey}
            onCopyMcpKey={copyMcpKey}
            onRemoteMcp={(enabled) => {
              updateSettings({ mcp_remote_enabled: enabled });
              persistSettings({ mcp_remote_enabled: enabled })
                .then(() =>
                  setActionFeedback(
                    "mcp",
                    "success",
                    enabled
                      ? "MCP can be reached from the public address."
                      : "MCP stays on the home network.",
                  ),
                )
                .catch((error) => setActionFeedback("mcp", "error", (error as ApiError).message));
            }}
            mcpRevealedKeys={mcpRevealedKeys}
            mcpKeyBusy={mcpKeyBusy}
            saveAlert={
              actionAlert?.area === "save"
                ? { type: actionAlert.type, message: actionAlert.message }
                : null
            }
            mcpAlert={
              actionAlert?.area === "mcp"
                ? { type: actionAlert.type, message: actionAlert.message }
                : null
            }
          />
        ) : null}

        {appVersion && showSection("overview") ? (
          <p className="status status-secondary" data-testid="app-version">
            Projectionist {appVersion}
          </p>
        ) : null}
      </>
    );
  }

  return (
    <div className={`config-page admin-config-page ${showWizard ? "config-wizard-mode" : ""}`}>
      {showSection("live-channels") ? null : (
      <header className="topbar admin-section-topbar">
        <div>
          {showWizard ? <p className="eyebrow">Configuration</p> : null}
          <h1>
            {showWizard
              ? "First-run setup"
              : libraryPart !== "all"
                ? LIBRARY_PART_COPY[libraryPart].title
                : SECTION_TITLES[section || "overview"] || "Admin"}
          </h1>
          {!showWizard && libraryPart !== "all" ? (
            <p className="muted admin-section-lead">{LIBRARY_PART_COPY[libraryPart].lead}</p>
          ) : !showWizard && SECTION_LEADS[section || ""] ? (
            <p className="muted admin-section-lead">{SECTION_LEADS[section || ""]}</p>
          ) : null}
        </div>
        {showWizard ? (
          <Link to="/" className="btn-link">
            Back to chat
          </Link>
        ) : null}
      </header>
      )}

      {showWizard ? (
        <>
          <nav className="wizard-nav" aria-label="Onboarding steps" data-testid="wizard-nav">
            {WIZARD_STEPS.map((step, index) => {
              const unlocked = stepUnlocked(index, verification);
              const active = index === stepIndex;
              const complete =
                (wizard.steps[step]?.complete ?? false) ||
                (index === 0 && verification.identity) ||
                (index === 1 && verification.plex) ||
                (index === 2 && verification.sections);
              return (
                <button
                  key={step}
                  type="button"
                  data-testid={`wizard-step-${step}`}
                  className={[
                    "wizard-step",
                    active ? "wizard-step-active" : "",
                    complete ? "wizard-step-complete" : "",
                    !unlocked ? "wizard-step-locked" : "",
                  ]
                    .filter(Boolean)
                    .join(" ")}
                  disabled={!unlocked}
                  onClick={() => unlocked && setStepIndex(index)}
                >
                  <span className="wizard-step-num">{index + 1}</span>
                  {STEP_LABELS[step]}
                </button>
              );
            })}
          </nav>

          {renderWizardStep()}

          <div className="wizard-footer">
            {stepIndex > 0 ? (
              <button
                type="button"
                className="ghost"
                data-testid="wizard-back"
                onClick={() => setStepIndex((prev: JsParam) => prev - 1)}
              >
                Back
              </button>
            ) : (
              <span />
            )}
            <div className="wizard-footer-actions">
              {stepIndex < WIZARD_STEPS.length - 1 ? (
                <button
                  type="button"
                  data-testid="wizard-next"
                  onClick={handleNext}
                  disabled={!canAdvance(stepIndex, verification)}
                >
                  Next
                </button>
              ) : (
                <button
                  type="button"
                  data-testid="wizard-finish"
                  onClick={handleFinishOnboarding}
                  disabled={!onboardingReady(verification)}
                >
                  Finish setup
                </button>
              )}
              <InlineAlert
                type={footerAlert?.type}
                message={footerAlert?.message}
                testId="wizard-footer-alert"
              />
            </div>
          </div>
        </>
      ) : (
        renderMaintenanceDashboard()
      )}

      {showWizard && appVersion ? (
        <p className="status status-secondary" data-testid="app-version">
          Projectionist {appVersion}
        </p>
      ) : null}

      {status ? <p className="status status-secondary">{status}</p> : null}
      {modal}
    </div>
  );
}
