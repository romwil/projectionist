import { useEffect, useMemo, useState } from "react";
import { useLocation } from "react-router-dom";
import { useConfirmModal } from "../../hooks/useConfirmModal";
import useLibraryJobs from "../../hooks/useLibraryJobs.js";
import Button from "../../components/Button";
import InlineAlert from "../../components/InlineAlert";
import KitIcon from "../../components/kit/KitIcon";
import KitRow from "../../components/kit/KitRow";
import StatusPill from "../../components/kit/StatusPill";
import SettingsToggle from "../../components/settings/SettingsToggle";
import AdminExecutionCard from "../../components/AdminExecutionCard";
import {
  arrivalsHealthLine,
  formatRelativeMinutes,
  type ArrivalsHealthSummary,
} from "../../lib/healthSummary";
import {
  PATH_CONFLICT_HINT,
  USE_PLEX_CONFIRM,
  USE_RADARR_CONFIRM,
  collectRepairItems,
  pathConflictItemIds,
  radarrRegisterHasPathConflicts,
} from "../../lib/rematchStudio.js";
import {
  LIBRARIES_HUB_TABS,
  buildLibrariesAttention,
  countPathConflicts,
  resolveLibrariesHubTab,
  type LibrariesHubTabId,
} from "../../lib/librariesHub.js";
import InvestigateShowCombobox from "../../components/InvestigateShowCombobox";
import {
  api,
  deletePlexWebhook,
  getAdminHealthSummary,
  getPlexWebhookStatus,
  registerPlexWebhook,
  type PlexWebhookStatus,
} from "../../api/client";
import { describePlexWebhookRow, formatManualWebhookExample } from "../../lib/plexWebhookAdmin";
import LibrariesHubChrome from "./LibrariesHubChrome";
import RematchStudio from "./RematchStudio";
import RepairMiss from "./RepairMiss";
import PlexCollectionsChatRow from "../../components/admin/PlexCollectionsChatRow";
import StillUnmatchedList from "../../components/admin/StillUnmatchedList";
import { formatLastSyncRelative, formatSyncJobDetails } from "../../lib/jobProgress.js";
import {
  FFMPEG_MISSING,
  IDENTIFY_LEAVES_LAN,
  IDENTIFY_TEST_NO_RENAME,
  OPEN_STILLS_LABEL,
  REVIEW_GUIDANCE_APPLY,
  REVIEW_GUIDANCE_CERTAIN,
  REVIEW_GUIDANCE_INTRO,
  REVIEW_GUIDANCE_LIKELY,
  REVIEW_GUIDANCE_UNCERTAIN,
  RUNTIME_ONLY_LIKELY_BANNER,
  SCENE_NAMES_NOT_EVIDENCE,
  STILLS_LEAVE_LAN,
  VISION_CATALOG_TRUNCATED,
  VISION_SERIES_ONLY_TIP,
  applyButtonClass,
  confidenceLabel,
  hasRuntimeOnlyLikelyRows,
  identifyTestHonestyLine,
  investigateSeasonOptions,
  isRuntimeOnlyLikely,
  isVisionSeriesOnly,
  reviewEvidenceSummary,
  rowHasReviewStills,
  selectedFileIds,
  selectionMap,
} from "../../lib/episodeInvestigate.js";
import { startVisibleBusyPoll } from "../../lib/visibleBusyPoll.js";
import {
  sonarrFindMissingButtonClass,
  sonarrMissingBySeries,
  sonarrMissingCanCancel,
  sonarrMissingDisplayPercent,
  sonarrMissingPhaseLabel,
  sonarrMissingProgressLine,
  sonarrMissingScanReady,
  sonarrMissingSecondsAgo,
  sonarrPruneSelection,
  sonarrSearchSelectedLabel,
  sonarrSearchSelectedPayload,
  sonarrSelectAllSeries,
  sonarrSelectedEpisodeIds,
  sonarrToggleSeries,
  sonarrWantedDeltaCopy,
} from "../../lib/sonarrMissing.js";

/**
 * Admin Libraries section — sync, Radarr register, Sonarr missing, Plex mapping.
 * Extracted from ConfigPage (H1 incremental carve after LiveChannelsSection);
 * Wave 0 unblocks episode investigation without two agents editing ConfigPage.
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

/** Props for LibrariesSection. */
type LibrariesSectionProps = { [key: string]: any }; // Admin section bags until Wave 4

export default function LibrariesSection({
  libraryStats,
  setLibraryStats,
  setLibraryHealth,
  actionAlert,
  radarrGapStats,
  registeringRadarr,
  radarrRegister,
  handleRegisterRadarrExisting,
  handleRadarrRegisterCancel,
  sonarrIncludeSpecials,
  setSonarrIncludeSpecials,
  sonarrMissing,
  handleSonarrMissingScan,
  handleSonarrMissingSearch,
  handleSonarrMissingCancel,
  certifications,
  testing,
  runTest,
  sections,
  settings,
  handleSectionChange,
  movieSections,
  tvSections,
  handleSyncReviewsToggle,
  handleAskDeleteConfirmationToggle,
  handlePlexCollectionsToggle,
  handleEphemeralCollectionGcToggle,
  handleEphemeralCollectionGcDryRunToggle,
  updateSettings,
  persistSettings,
  setActionFeedback,
  CertifiedBadge,
  part = "all",
  onSaveSyncSchedule,
}: LibrariesSectionProps) {
  const showPlex = part === "all" || part === "plex";
  const showArrivals = part === "all" || part === "arrivals";
  const showRequests = part === "all" || part === "requests";
  const showFixUps = part === "all" || part === "fix-ups";
  const showKnowledge = part === "all" || part === "knowledge";
  const showCleanup = part === "all" || part === "cleanup";
  const { syncingLibrary, handleLibrarySync, activeSyncJob, trackedSyncJobId } = useLibraryJobs({
    setLibraryStats,
    setLibraryHealth,
    setActionFeedback,
  });
  const { hash } = useLocation();
  const [investigateHint, setInvestigateHint] = useState<any | null>(null);
  const [repairRetryingId, setRepairRetryingId] = useState("");
  const [repairSkippingId, setRepairSkippingId] = useState("");
  const [repairActingId, setRepairActingId] = useState("");
  const [repairRechecking, setRepairRechecking] = useState(false);
  const [hiddenRepairs, setHiddenRepairs] = useState<Set<string>>(() => new Set());
  const [sonarrPicked, setSonarrPicked] = useState<Set<string>>(() => new Set());
  const [activeTab, setActiveTab] = useState<LibrariesHubTabId>(() => resolveLibrariesHubTab(hash));
  const [arrivalsHealth, setArrivalsHealth] = useState<ArrivalsHealthSummary | null>(null);
  const [arrivalsNow, setArrivalsNow] = useState<number>(() => Date.now() / 1000);
  const [showWebhookHowto, setShowWebhookHowto] = useState(false);
  const [webhookStatus, setWebhookStatus] = useState<PlexWebhookStatus | null>(null);
  const [webhookBaseUrl, setWebhookBaseUrl] = useState("");
  const [webhookBusy, setWebhookBusy] = useState<"" | "register" | "disconnect">("");
  const [webhookNotice, setWebhookNotice] = useState<{
    type: "ok" | "error";
    message: string;
  } | null>(null);
  const { confirm, modal } = useConfirmModal();

  async function refreshArrivalsHealth() {
    try {
      const body = await getAdminHealthSummary();
      if (!body) return;
      const summary = body as unknown as {
        arrivals?: ArrivalsHealthSummary | null;
        generated_at?: number;
      };
      if (summary.arrivals) setArrivalsHealth(summary.arrivals);
      if (typeof summary.generated_at === "number") setArrivalsNow(summary.generated_at);
    } catch {
      /* best-effort health snapshot for the Arrivals card */
    }
  }

  useEffect(() => {
    let alive = true;
    getAdminHealthSummary()
      .then((body) => {
        if (!alive || !body) return;
        const summary = body as unknown as {
          arrivals?: ArrivalsHealthSummary | null;
          generated_at?: number;
        };
        if (summary.arrivals) setArrivalsHealth(summary.arrivals);
        if (typeof summary.generated_at === "number") setArrivalsNow(summary.generated_at);
      })
      .catch(() => {
        /* best-effort health snapshot for the Arrivals card */
      });
    getPlexWebhookStatus()
      .then((status) => {
        if (!alive || !status) return;
        setWebhookStatus(status);
        setWebhookBaseUrl((current) =>
          current.trim() ? current : status.registered_origin || status.suggested_base_url || "",
        );
      })
      .catch(() => {
        /* best-effort Plex webhook status snapshot */
      });
    return () => {
      alive = false;
    };
  }, []);

  async function handleRegisterPlexWebhook() {
    setWebhookBusy("register");
    setWebhookNotice(null);
    try {
      const next = await registerPlexWebhook(webhookBaseUrl);
      setWebhookStatus(next);
      if (next.registered_origin || next.suggested_base_url) {
        setWebhookBaseUrl(next.registered_origin || next.suggested_base_url);
      }
      setWebhookNotice({
        type: "ok",
        message: next.registered_origin
          ? `Webhook registered on Plex for ${next.registered_origin}.`
          : "Webhook registered on Plex.",
      });
      void refreshArrivalsHealth();
    } catch (error) {
      setWebhookNotice({
        type: "error",
        message: (error as Error)?.message || "Could not register the Plex webhook.",
      });
    } finally {
      setWebhookBusy("");
    }
  }

  async function handleDisconnectPlexWebhook() {
    setWebhookBusy("disconnect");
    setWebhookNotice(null);
    try {
      const next = await deletePlexWebhook();
      setWebhookStatus(next);
      setWebhookNotice({
        type: "ok",
        message:
          "Removed Projectionist's webhook from Plex. Existing third-party webhooks were preserved.",
      });
      void refreshArrivalsHealth();
    } catch (error) {
      setWebhookNotice({
        type: "error",
        message: (error as Error)?.message || "Could not remove the Plex webhook.",
      });
    } finally {
      setWebhookBusy("");
    }
  }

  async function updateArrivalsSetting(patch: Record<string, unknown>) {
    updateSettings?.(patch);
    try {
      await persistSettings?.(patch);
    } catch (error) {
      setActionFeedback?.(
        "arrivals",
        "error",
        (error as Error)?.message || "Could not save arrivals setting.",
      );
    }
  }

  function formatLastSync(lastSync: any) {
    return formatLastSyncRelative(lastSync);
  }

  function scrollToId(id: any) {
    if (typeof document === "undefined") return;
    document.getElementById(id)?.scrollIntoView({ behavior: "smooth", block: "start" });
  }

  function selectHubTab(tabId: LibrariesHubTabId) {
    setActiveTab(tabId);
    const panelId = LIBRARIES_HUB_TABS.find((tab) => tab.id === tabId)?.panelId;
    if (panelId) scrollToId(panelId);
  }

  useEffect(() => {
    const tab = resolveLibrariesHubTab(hash);
    setActiveTab(tab);
    const panelId = LIBRARIES_HUB_TABS.find((item) => item.id === tab)?.panelId;
    if (!panelId || typeof document === "undefined") return;
    // Hash deep-links (rematch-studio, episode-investigate) still honor their anchors.
    const hashId = String(hash || "").replace(/^#/, "");
    const target = hashId && document.getElementById(hashId) ? hashId : panelId;
    requestAnimationFrame(() => scrollToId(target));
  }, [hash]);

  function handleRepairRematch() {
    setActiveTab("rematch");
    scrollToId("rematch-studio");
  }

  function handleRepairInvestigate(item: any) {
    setInvestigateHint({ title: item?.title || "", source: item?.source || "" });
    setActiveTab("identify");
    scrollToId("episode-investigate");
  }

  async function saveSyncSchedule() {
    if (onSaveSyncSchedule) {
      await onSaveSyncSchedule();
      return;
    }
    try {
      await persistSettings?.({
        library_sync_interval_hours: Number(settings?.library_sync_interval_hours) || 0,
        tv_page_size: Number(settings?.tv_page_size) || 0,
        library_enrich_workers: Number(settings?.library_enrich_workers) || 0,
        library_sync_hour: settings?.library_sync_hour ?? null,
      });
      setActionFeedback?.("plex-sections", "success", "Sync schedule saved.");
    } catch (error) {
      setActionFeedback?.(
        "plex-sections",
        "error",
        (error as { message?: string }).message || "Could not save the sync schedule.",
      );
    }
  }

  async function handleRepairRetry(item: any) {
    if (item?.source === "sonarr_missing") {
      // Repair retry re-submits the whole last scan — explicit, not an implicit default.
      handleSonarrMissingSearch?.({ search_all: true });
      return;
    }
    if (item?.id == null) return;
    setRepairRetryingId(String(item.id));
    try {
      const result = await api("/admin/rematch/retry", {
        method: "POST",
        body: JSON.stringify({ item_id: Number(item.id) }),
      });
      if (result?.ok) {
        setHiddenRepairs((prev) => new Set(prev).add(`radarr_register-${item.id}`));
      }
    } catch {
      /* job card + repair copy stay visible */
    } finally {
      setRepairRetryingId("");
    }
  }

  async function handleRepairSkip(item: any) {
    setRepairSkippingId(String(item.id));
    try {
      if (item?.id != null) {
        await api("/admin/rematch/skip", {
          method: "POST",
          body: JSON.stringify({ item_id: Number(item.id), skipped: true }),
        });
      }
      setHiddenRepairs((prev) =>
        new Set(prev).add(`${item.source || "radarr_register"}-${item.id}`),
      );
    } catch {
      /* keep the row */
    } finally {
      setRepairSkippingId("");
    }
  }

  async function handleRepairUseRadarr(item: any) {
    if (item?.id == null) return;
    if (
      !(await confirm({
        title: "Use Radarr’s identity",
        body: USE_RADARR_CONFIRM,
        confirmLabel: "Use Radarr’s identity",
      }))
    ) {
      return;
    }
    setRepairActingId(`use-radarr-${item.id}`);
    try {
      const result = await api("/admin/rematch/adopt-radarr", {
        method: "POST",
        body: JSON.stringify({ item_id: Number(item.id), confirm: true }),
      });
      if (result?.ok) {
        setHiddenRepairs((prev) => new Set(prev).add(`radarr_register-${item.id}`));
      }
    } catch {
      /* keep the row */
    } finally {
      setRepairActingId("");
    }
  }

  async function handleRepairUsePlex(item: any) {
    if (item?.id == null) return;
    if (
      !(await confirm({
        title: "Use Plex’s identity",
        body: USE_PLEX_CONFIRM,
        confirmLabel: "Use Plex’s identity",
      }))
    ) {
      return;
    }
    setRepairActingId(`use-plex-${item.id}`);
    try {
      const result = await api("/admin/rematch/adopt-plex", {
        method: "POST",
        body: JSON.stringify({ item_id: Number(item.id), confirm: true }),
      });
      if (result?.ok) {
        setHiddenRepairs((prev) => new Set(prev).add(`radarr_register-${item.id}`));
      }
    } catch {
      /* keep the row */
    } finally {
      setRepairActingId("");
    }
  }

  const repairRegister = useMemo(() => {
    const items = (radarrRegister?.items || []).filter(
      (row: any) => !hiddenRepairs.has(`radarr_register-${row.id}`),
    );
    return { ...radarrRegister, items };
  }, [radarrRegister, hiddenRepairs]);

  async function handleRecheckAllPathConflicts() {
    const ids = pathConflictItemIds(repairRegister);
    setRepairRechecking(true);
    try {
      const result = await api("/admin/rematch/recheck", {
        method: "POST",
        body: JSON.stringify({ item_ids: ids.length ? ids : null }),
      });
      const cleared = Array.isArray(result?.results)
        ? result.results.filter((row: any) => row?.ok).map((row: any) => row?.item?.id ?? row?.id)
        : [];
      if (cleared.length) {
        setHiddenRepairs((prev) => {
          const next = new Set(prev);
          for (const id of cleared) {
            if (id != null) next.add(`radarr_register-${id}`);
          }
          return next;
        });
      }
    } catch {
      /* keep conflicts visible */
    } finally {
      setRepairRechecking(false);
    }
  }

  const sonarrGroups = useMemo(
    () => sonarrMissingBySeries(sonarrMissing?.result),
    [sonarrMissing?.result],
  );
  // Selection is intersected with the current scan so a rescan can never leave ghost picks.
  const sonarrSelected = useMemo(
    () => sonarrPruneSelection(sonarrGroups, sonarrPicked),
    [sonarrGroups, sonarrPicked],
  );
  const sonarrSelectedEpisodes = useMemo(
    () => sonarrSelectedEpisodeIds(sonarrGroups, sonarrSelected).length,
    [sonarrGroups, sonarrSelected],
  );
  const sonarrBusy = Boolean(sonarrMissing?.busy);
  const sonarrScanReady = sonarrMissingScanReady(sonarrMissing);
  const sonarrCanSearch = sonarrScanReady && !sonarrBusy;

  function handleSonarrScanClick() {
    setSonarrPicked(new Set());
    handleSonarrMissingScan?.();
  }

  function handleSonarrSearchSelected() {
    const payload = sonarrSearchSelectedPayload(sonarrGroups, sonarrSelected);
    if (!payload) return;
    handleSonarrMissingSearch?.(payload);
  }

  async function handleSonarrSearchAll() {
    const total =
      Number(sonarrMissing?.result?.scan_count) ||
      sonarrGroups.reduce((n: any, g: any) => n + g.count, 0);
    if (
      !(await confirm({
        title: "Search all missing episodes",
        body:
          `Queue EpisodeSearch for all ${total} missing episodes across ${sonarrGroups.length} shows? ` +
          "Sonarr will work through them for a long time. To search only some shows, cancel and check them instead.",
        confirmLabel: "Search all",
      }))
    ) {
      return;
    }
    handleSonarrMissingSearch?.({ search_all: true });
  }

  const repairSonarr = hiddenRepairs.has("sonarr_missing-sonarr-miss")
    ? {
        ...sonarrMissing,
        execution: { ...(sonarrMissing?.execution || {}), failed: 0, last_error: "" },
        error: "",
      }
    : sonarrMissing;
  const repairItemCount = collectRepairItems(repairRegister, repairSonarr).length;

  const attention = useMemo(
    () =>
      buildLibrariesAttention({
        libraryStats,
        radarrRegister: repairRegister,
        sonarrMissing: repairSonarr,
        activeSyncJob,
      }),
    [libraryStats, repairRegister, repairSonarr, activeSyncJob],
  );

  const hubBadges = useMemo(() => {
    const pathCount = countPathConflicts(repairRegister);
    const arrBusy = (radarrRegister?.busy ? 1 : 0) + (sonarrMissing?.busy ? 1 : 0);
    return {
      arr: arrBusy || undefined,
      repair: pathCount || undefined,
    } as Partial<Record<LibrariesHubTabId, number>>;
  }, [repairRegister, radarrRegister?.busy, sonarrMissing?.busy]);

  const lastSyncLabel = libraryStats?.last_sync
    ? formatLastSyncRelative(libraryStats.last_sync) || "Synced"
    : "—";

  function libraryRoleForSection(section: any): "movie" | "show" | "none" {
    const key = String(section?.key ?? "");
    if (key && key === String(settings?.plex_movie_section ?? "")) return "movie";
    if (key && key === String(settings?.plex_tv_section ?? "")) return "show";
    return "none";
  }

  function handleTableRoleChange(section: any, nextRole: string) {
    const key = String(section?.key ?? "");
    if (!key || !handleSectionChange) return;
    const prevRole = libraryRoleForSection(section);
    if (nextRole === "movie") {
      handleSectionChange("plex_movie_section", key);
      if (prevRole === "show") handleSectionChange("plex_tv_section", "");
    } else if (nextRole === "show") {
      handleSectionChange("plex_tv_section", key);
      if (prevRole === "movie") handleSectionChange("plex_movie_section", "");
    } else if (nextRole === "none") {
      if (prevRole === "movie") handleSectionChange("plex_movie_section", "");
      if (prevRole === "show") handleSectionChange("plex_tv_section", "");
    }
  }

  return (
    <div className="libraries-hub library-admin-page" data-testid="libraries-hub">
      {showPlex ? (
        <div className="olp-top-bar">
          <Button
            variant="primary"
            size="sm"
            data-testid="libraries-header-sync-button"
            onClick={handleLibrarySync}
            disabled={syncingLibrary}
          >
            {syncingLibrary ? "Syncing…" : "Sync library"}
          </Button>
        </div>
      ) : null}

      {part === "all" ? (
        <LibrariesHubChrome
          activeTab={activeTab}
          attention={attention}
          badges={hubBadges}
          onSelectTab={selectHubTab}
        />
      ) : null}

      {showPlex || showArrivals ? (
        <div
          className="libraries-hub-panel is-active-panel"
          id="libraries-panel-sync"
          data-testid="libraries-panel-sync"
        >
          {showPlex ? (
            <section
              className="olp-card"
              data-testid="libraries-plex-table-card"
              style={{ marginBottom: 18 }}
            >
              <p className="olp-ch">Plex libraries</p>
              {sections.length > 0 ? (
                <div className="olp-tbl-wrap">
                  <table className="olp-tbl" data-testid="libraries-plex-table">
                    <thead>
                      <tr>
                        <th>Plex library</th>
                        <th>Used for</th>
                        <th>Titles</th>
                        <th>Last sync</th>
                        <th>Active</th>
                      </tr>
                    </thead>
                    <tbody>
                      {sections.map((section: any) => {
                        const role = libraryRoleForSection(section);
                        const isActive = role !== "none";
                        const titleCount =
                          role === "movie"
                            ? (libraryStats?.movies ?? "—")
                            : role === "show"
                              ? (libraryStats?.shows ?? "—")
                              : "—";
                        return (
                          <tr
                            key={String(section.key)}
                            data-testid={`libraries-plex-row-${section.key}`}
                          >
                            <td>
                              <strong>{section.title}</strong>
                            </td>
                            <td>
                              <select
                                className="olp-sel"
                                aria-label={`Used for ${section.title}`}
                                data-testid={`libraries-plex-role-${section.key}`}
                                value={role}
                                onChange={(event) =>
                                  handleTableRoleChange(section, event.target.value)
                                }
                              >
                                <option value="movie">Movies</option>
                                <option value="show">TV</option>
                                <option value="none">Not used</option>
                              </select>
                            </td>
                            <td>
                              {typeof titleCount === "number"
                                ? titleCount.toLocaleString()
                                : titleCount}
                            </td>
                            <td className="olp-tbl-muted">{isActive ? lastSyncLabel : "—"}</td>
                            <td>
                              <StatusPill tone={isActive ? "ok" : "mut"}>
                                {isActive ? "On" : "Off"}
                              </StatusPill>
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              ) : (
                <div className="olp-row">
                  <div className="olp-row-copy">
                    <p className="olp-row-title">No Plex libraries loaded yet</p>
                    <p className="olp-row-desc">
                      Connect Plex or reload libraries to map Movies and TV.
                    </p>
                  </div>
                  <div className="olp-row-actions">
                    <Button
                      variant="secondary"
                      size="sm"
                      data-testid="libraries-reload-plex-button"
                      onClick={() => runTest?.("plex")}
                      disabled={testing === "plex"}
                    >
                      {testing === "plex" ? "Loading…" : "Reload libraries"}
                    </Button>
                  </div>
                </div>
              )}
            </section>
          ) : null}

          {part === "all" ? (
            <div className="olp-g2 olp-board-grid" data-testid="libraries-board-cards">
              <section className="olp-card">
                <p className="olp-ch">Sonarr and Radarr</p>
                <div className="olp-row">
                  <div className="olp-row-copy">
                    <p className="olp-row-title">Find everything missing</p>
                    <p className="olp-row-desc">
                      Ask Sonarr for every missing episode from the last scan. Asks before it
                      queues.
                    </p>
                  </div>
                  <div className="olp-row-actions">
                    <Button
                      variant="secondary"
                      size="sm"
                      data-testid="libraries-card-find-missing"
                      onClick={() => selectHubTab("arr")}
                    >
                      Find missing
                    </Button>
                  </div>
                </div>
                <div className="olp-row">
                  <div className="olp-row-copy">
                    <p className="olp-row-title">Register what&apos;s on disk</p>
                    <p className="olp-row-desc">Tell Radarr about films already in Plex.</p>
                  </div>
                  <div className="olp-row-actions">
                    <Button
                      variant="secondary"
                      size="sm"
                      data-testid="libraries-card-register"
                      onClick={() => selectHubTab("arr")}
                    >
                      Register
                    </Button>
                  </div>
                </div>
              </section>

              <section className="olp-card">
                <p className="olp-ch">Ratings and removals</p>
                <div className="olp-row">
                  <div className="olp-row-copy">
                    <p className="olp-row-title">Type DELETE before removing titles</p>
                    <p className="olp-row-desc">
                      A second check before anything leaves the library.
                    </p>
                  </div>
                  <div className="olp-row-actions">
                    <button
                      type="button"
                      role="switch"
                      aria-checked={settings?.ask_delete_confirmation !== false}
                      aria-label="Type DELETE before removing titles"
                      className={`kit-switch ${settings?.ask_delete_confirmation !== false ? "is-on" : ""}`}
                      data-testid="libraries-card-delete-confirm"
                      onClick={() =>
                        handleAskDeleteConfirmationToggle?.(
                          settings?.ask_delete_confirmation === false,
                        )
                      }
                    />
                  </div>
                </div>
              </section>

              <section className="olp-card">
                <p className="olp-ch">Fix-ups</p>
                <div className="olp-row">
                  <div className="olp-row-copy">
                    <p className="olp-row-title">Identify</p>
                    <p className="olp-row-desc">Fix titles Plex matched wrongly.</p>
                  </div>
                  <div className="olp-row-actions">
                    <Button
                      variant="secondary"
                      size="sm"
                      data-testid="libraries-card-identify"
                      onClick={() => selectHubTab("rematch")}
                    >
                      Open
                    </Button>
                  </div>
                </div>
                <div className="olp-row">
                  <div className="olp-row-copy">
                    <p className="olp-row-title">Investigate episodes</p>
                    <p className="olp-row-desc">Missing, doubled or out-of-order episodes.</p>
                  </div>
                  <div className="olp-row-actions">
                    <Button
                      variant="secondary"
                      size="sm"
                      data-testid="libraries-card-investigate"
                      onClick={() => selectHubTab("repair")}
                    >
                      Open
                    </Button>
                  </div>
                </div>
              </section>

              <section className="olp-card">
                <p className="olp-ch">Collections and arrivals</p>
                <div className="olp-row">
                  <div className="olp-row-copy">
                    <p className="olp-row-title">Collections</p>
                    <p className="olp-row-desc">
                      {settings?.features?.plex_collections_enabled
                        ? "Curator Plex collections are enabled."
                        : "Choose how Plex collections appear and clean up."}
                    </p>
                  </div>
                  <div className="olp-row-actions">
                    <Button
                      variant="secondary"
                      size="sm"
                      data-testid="libraries-card-collections"
                      onClick={() => selectHubTab("plex")}
                    >
                      Choose
                    </Button>
                  </div>
                </div>
                <div className="olp-row">
                  <div className="olp-row-copy">
                    <p className="olp-row-title">Arrivals</p>
                    <p className="olp-row-desc">
                      How new episodes are noticed · configure sources below.
                    </p>
                  </div>
                  <div className="olp-row-actions">
                    <a
                      href="#library-arrivals"
                      className="btn-link ghost"
                      data-testid="libraries-card-arrivals"
                    >
                      Open
                    </a>
                  </div>
                </div>
              </section>
            </div>
          ) : null}

          {showArrivals
            ? (() => {
                const pollMinutes = Number(settings?.arrivals_poll_minutes) || 15;
                const pollEnabled = settings?.arrivals_poll_enabled !== false;
                const eventsEnabled = settings?.arrivals_event_stream !== false;
                const arrEnabled = settings?.arrivals_arr_poll_enabled !== false;
                const cardsEnabled = settings?.arrivals_new_episode_cards !== false;
                const sources = arrivalsHealth?.sources || {};
                const pollStat = sources["plex-poll"];
                const eventsStat = sources["plex-events"];
                const webhookStat = sources["plex-webhook"];
                const arrStat = sources["arr-imports"];
                const arrConfigured =
                  arrStat?.configured ?? Boolean(settings?.sonarr_url || settings?.radarr_url);
                const webhookRow = describePlexWebhookRow(webhookStatus, webhookStat, arrivalsNow);
                const manualWebhookUrl = formatManualWebhookExample(
                  webhookBaseUrl || webhookStatus?.suggested_base_url || "",
                );

                return (
                  <>
                    <section
                      className="kit-card kit-card--rows arrivals-card"
                      data-testid="arrivals-card"
                      id="library-arrivals"
                    >
                      <KitRow
                        title="Arrivals"
                        description="How Projectionist hears about new episodes and films. More than one source is fine; duplicates are merged."
                      >
                        <select
                          className="arrivals-card-select"
                          aria-label="Arrival poll interval"
                          data-testid="arrivals-poll-interval"
                          value={pollMinutes}
                          onChange={(event) =>
                            void updateArrivalsSetting({
                              arrivals_poll_minutes: Number(event.target.value),
                            })
                          }
                        >
                          {[5, 10, 15, 30, 60].map((minutes) => (
                            <option key={minutes} value={minutes}>
                              Poll every {minutes} min
                            </option>
                          ))}
                        </select>
                      </KitRow>

                      <div className="arrivals-source-row" data-testid="arrivals-source-plex-poll">
                        <span className="arrivals-source-icon" aria-hidden="true">
                          <KitIcon name="play_circle" size={18} />
                        </span>
                        <div className="arrivals-source-copy">
                          <p className="arrivals-source-title">Plex · polling</p>
                          <p className="arrivals-source-meta">
                            Every {pollMinutes} min ·{" "}
                            {pollStat?.last_at != null
                              ? `last ${formatRelativeMinutes(pollStat.last_at, arrivalsNow)}`
                              : "no arrivals yet"}
                            {pollStat?.count_24h ? ` · ${pollStat.count_24h} new` : ""}
                          </p>
                        </div>
                        <div className="arrivals-source-controls">
                          <StatusPill tone={pollEnabled ? "ok" : "mut"}>
                            {pollEnabled ? "On" : "Off"}
                          </StatusPill>
                          <SettingsToggle
                            checked={pollEnabled}
                            onChange={(checked) =>
                              void updateArrivalsSetting({ arrivals_poll_enabled: checked })
                            }
                            label="Enable Plex polling"
                            hideLabel
                            testId="arrivals-toggle-poll"
                            id="arrivals-toggle-poll-input"
                          />
                        </div>
                      </div>

                      <div
                        className="arrivals-source-row"
                        data-testid="arrivals-source-plex-events"
                      >
                        <span className="arrivals-source-icon" aria-hidden="true">
                          <KitIcon name="bolt" size={18} />
                        </span>
                        <div className="arrivals-source-copy">
                          <p className="arrivals-source-title">Plex · event stream</p>
                          <p className="arrivals-source-meta">
                            {eventsEnabled
                              ? eventsStat?.last_at != null
                                ? `Connected · last event ${formatRelativeMinutes(eventsStat.last_at, arrivalsNow)}`
                                : "Connected · no events yet"
                              : "Paused"}
                          </p>
                        </div>
                        <div className="arrivals-source-controls">
                          <StatusPill tone={eventsEnabled ? "ok" : "mut"}>
                            {eventsEnabled ? "Live" : "Off"}
                          </StatusPill>
                          <SettingsToggle
                            checked={eventsEnabled}
                            onChange={(checked) =>
                              void updateArrivalsSetting({ arrivals_event_stream: checked })
                            }
                            label="Enable Plex event stream"
                            hideLabel
                            testId="arrivals-toggle-events"
                            id="arrivals-toggle-events-input"
                          />
                        </div>
                      </div>

                      <div
                        className="arrivals-source-row"
                        data-testid="arrivals-source-plex-webhook"
                      >
                        <span className="arrivals-source-icon" aria-hidden="true">
                          <KitIcon name="webhook" size={18} />
                        </span>
                        <div className="arrivals-source-copy">
                          <p className="arrivals-source-title">Plex · webhook</p>
                          <p className="arrivals-source-meta">{webhookRow.metaLine}</p>
                        </div>
                        <div className="arrivals-source-controls">
                          <StatusPill tone={webhookRow.pillTone}>{webhookRow.pillLabel}</StatusPill>
                          <Button
                            variant="ghost"
                            size="sm"
                            data-testid="arrivals-webhook-howto-btn"
                            onClick={() => setShowWebhookHowto((prev) => !prev)}
                          >
                            How to
                          </Button>
                        </div>
                      </div>
                      {webhookRow.canAutoConfigure || webhookRow.isRegistered ? (
                        <div
                          className="arrivals-webhook-setup"
                          data-testid="arrivals-webhook-setup-panel"
                        >
                          <div className="arrivals-webhook-setup-row">
                            <label
                              className="arrivals-webhook-url-field"
                              htmlFor="arrivals-webhook-base-url-input"
                            >
                              <span className="arrivals-webhook-url-label">
                                Projectionist LAN address
                              </span>
                              <input
                                id="arrivals-webhook-base-url-input"
                                className="arrivals-webhook-url-input"
                                type="url"
                                value={webhookBaseUrl}
                                onChange={(event) => setWebhookBaseUrl(event.target.value)}
                                placeholder="http://192.0.2.10:8788"
                                disabled={webhookBusy !== ""}
                                data-testid="arrivals-webhook-base-url"
                              />
                            </label>
                            <div className="arrivals-webhook-actions">
                              <Button
                                variant={webhookRow.isRegistered ? "secondary" : "primary"}
                                size="sm"
                                disabled={webhookBusy !== ""}
                                onClick={() => void handleRegisterPlexWebhook()}
                                data-testid="arrivals-webhook-register-btn"
                              >
                                {webhookBusy === "register"
                                  ? "Saving…"
                                  : webhookRow.primaryActionLabel}
                              </Button>
                              {webhookRow.isRegistered ? (
                                <Button
                                  variant="ghost"
                                  size="sm"
                                  disabled={webhookBusy !== ""}
                                  onClick={() => void handleDisconnectPlexWebhook()}
                                  data-testid="arrivals-webhook-disconnect-btn"
                                >
                                  {webhookBusy === "disconnect" ? "Disconnecting…" : "Disconnect"}
                                </Button>
                              ) : null}
                            </div>
                          </div>
                          {webhookNotice ? (
                            <p
                              className={`arrivals-webhook-feedback arrivals-webhook-feedback--${webhookNotice.type}`}
                              role={webhookNotice.type === "error" ? "alert" : "status"}
                              data-testid="arrivals-webhook-feedback"
                            >
                              {webhookNotice.message}
                            </p>
                          ) : null}
                        </div>
                      ) : null}
                      {showWebhookHowto ? (
                        <div
                          className="arrivals-webhook-howto"
                          data-testid="arrivals-webhook-howto"
                        >
                          In Plex Settings → Webhooks (requires Plex Pass), add{" "}
                          <code>{manualWebhookUrl}</code> where <code>&lt;secret&gt;</code> is your
                          Projectionist webhook secret. Automatic setup creates this secret for you
                          and preserves any existing third-party webhooks. Projectionist ingests{" "}
                          <code>library.new</code> events and merges duplicates with the event
                          stream and poll.
                        </div>
                      ) : null}

                      <div
                        className="arrivals-source-row"
                        data-testid="arrivals-source-arr-imports"
                      >
                        <span className="arrivals-source-icon" aria-hidden="true">
                          <KitIcon name="download" size={18} />
                        </span>
                        <div className="arrivals-source-copy">
                          <p className="arrivals-source-title">Sonarr / Radarr · imports</p>
                          <p className="arrivals-source-meta">
                            {arrConfigured
                              ? `Every ${pollMinutes} min · ${
                                  arrStat?.last_at != null
                                    ? `last ${formatRelativeMinutes(arrStat.last_at, arrivalsNow)}`
                                    : "no imports yet"
                                }`
                              : "Connect Sonarr or Radarr to poll imports"}
                          </p>
                        </div>
                        <div className="arrivals-source-controls">
                          <StatusPill tone={arrConfigured && arrEnabled ? "ok" : "mut"}>
                            {!arrConfigured ? "Not set up" : arrEnabled ? "On" : "Off"}
                          </StatusPill>
                          <SettingsToggle
                            checked={arrEnabled}
                            onChange={(checked) =>
                              void updateArrivalsSetting({ arrivals_arr_poll_enabled: checked })
                            }
                            label="Enable Sonarr and Radarr imports"
                            hideLabel
                            testId="arrivals-toggle-arr"
                            id="arrivals-toggle-arr-input"
                          />
                        </div>
                      </div>
                    </section>

                    <section
                      className="kit-card kit-card--rows arrivals-card"
                      data-testid="arrivals-cards-settings"
                    >
                      <KitRow
                        title="New episode cards"
                        description="Only for members who are caught up, and only for episodes that aired after they finished the last one. Bell only; the weekly letter covers email."
                      >
                        <SettingsToggle
                          checked={cardsEnabled}
                          onChange={(checked) =>
                            void updateArrivalsSetting({ arrivals_new_episode_cards: checked })
                          }
                          label="Enable new episode cards"
                          hideLabel
                          testId="arrivals-toggle-cards"
                          id="arrivals-toggle-cards-input"
                        />
                      </KitRow>
                      <KitRow
                        title="Health"
                        description={`${arrivalsHealthLine(arrivalsHealth, arrivalsNow)}. A source quiet for two poll intervals shows a warning here and in Admin → Health.`}
                        testId="arrivals-health-row"
                      >
                        <StatusPill tone={arrivalsHealth?.stale ? "warn" : "ok"}>
                          {arrivalsHealth?.stale ? "Quiet" : "Healthy"}
                        </StatusPill>
                      </KitRow>
                    </section>
                  </>
                );
              })()
            : null}
          {showPlex ? (
            <>
              <section className="config-section" data-testid="library-sync-card" id="library-sync">
                <h2>Sync library</h2>
                <p className="wizard-note">
                  Refresh Projectionist from your Plex libraries. The first sync can take a few
                  minutes while titles are indexed and enriched.
                </p>
                <div className="config-actions">
                  <Button
                    variant="primary"
                    data-testid="library-sync-button"
                    onClick={handleLibrarySync}
                    disabled={syncingLibrary}
                  >
                    {syncingLibrary ? "Syncing…" : "Sync library"}
                  </Button>
                </div>
                {(() => {
                  const details = formatSyncJobDetails(activeSyncJob, libraryStats);
                  if (!details) return null;
                  if (details.state === "running" || syncingLibrary) {
                    const live =
                      details.state === "running"
                        ? details
                        : formatSyncJobDetails(
                            {
                              ...(activeSyncJob || {}),
                              status: "running",
                              progress: (activeSyncJob as any)?.progress || {
                                phase: "preparing",
                                message: "Starting…",
                              },
                            },
                            libraryStats,
                          );
                    return (
                      <div className="library-sync-progress" data-testid="library-sync-job-status">
                        <p className="library-sync-progress-headline">
                          <strong>{live!.headline}</strong>
                          {typeof live!.percent === "number" ? ` · ${live!.percent}%` : ""}
                        </p>
                        <p className="library-sync-progress-detail status status-secondary">
                          {live!.detail}
                          {live!.countHint &&
                          !String(live!.detail || "").includes(
                            String((activeSyncJob as any)?.progress?.current ?? ""),
                          )
                            ? ` · ${live!.countHint}`
                            : ""}
                        </p>
                        {typeof live!.percent === "number" ? (
                          <div
                            className="library-sync-progress-bar"
                            role="progressbar"
                            aria-valuenow={live!.percent}
                            aria-valuemin={0}
                            aria-valuemax={100}
                          >
                            <span
                              className="library-sync-progress-fill"
                              style={{ width: `${live!.percent}%` }}
                            />
                          </div>
                        ) : null}
                      </div>
                    );
                  }
                  if (details.state === "failed") {
                    return (
                      <p className="status status-error" data-testid="library-sync-job-status">
                        Sync failed: {details.detail}
                      </p>
                    );
                  }
                  if (
                    details.state === "completed" &&
                    trackedSyncJobId === (activeSyncJob as any)?.id
                  ) {
                    return (
                      <p className="status" data-testid="library-sync-job-status">
                        {details.headline}
                      </p>
                    );
                  }
                  return null;
                })()}
                {libraryStats ? (
                  <p className="status status-secondary" data-testid="library-sync-stats">
                    {libraryStats.movies} movies · {libraryStats.shows} shows
                    {libraryStats.last_sync
                      ? ` · Last synced ${formatLastSync(libraryStats.last_sync)}`
                      : syncingLibrary
                        ? " · Syncing…"
                        : " · Never synced"}
                  </p>
                ) : (
                  <p className="status status-secondary" data-testid="library-sync-stats">
                    No library indexed yet — run Sync library after Plex is connected.
                  </p>
                )}
                <InlineAlert
                  type={actionAlert?.area === "library-sync" ? actionAlert.type : null}
                  message={actionAlert?.area === "library-sync" ? actionAlert.message : null}
                />
              </section>
              <section className="config-section" data-testid="library-sync-schedule">
                <h2>Sync schedule and performance</h2>
                <p className="wizard-note">
                  How often the library refreshes, and how hard that run works the host.
                </p>
                <div className="config-grid config-grid-2col">
                  <label className="config-form-field">
                    <span>Auto-sync every (hours)</span>
                    <input
                      type="text"
                      data-testid="library-sync-interval-hours"
                      value={settings?.library_sync_interval_hours ?? ""}
                      onChange={(event) =>
                        updateSettings?.({
                          library_sync_interval_hours: Number(event.target.value || 0),
                        })
                      }
                    />
                  </label>
                  <label className="config-form-field">
                    <span>TV titles per sync page</span>
                    <input
                      type="text"
                      data-testid="tv-page-size"
                      value={settings?.tv_page_size ?? ""}
                      onChange={(event) =>
                        updateSettings?.({ tv_page_size: Number(event.target.value || 0) })
                      }
                    />
                  </label>
                  <label className="config-form-field">
                    <span>Parallel enrich workers</span>
                    <input
                      type="text"
                      data-testid="library-enrich-workers"
                      value={settings?.library_enrich_workers ?? ""}
                      onChange={(event) =>
                        updateSettings?.({
                          library_enrich_workers: Number(event.target.value || 0),
                        })
                      }
                    />
                    <span className="field-help">
                      Titles enriched in parallel during sync. Lower if the host feels busy.
                    </span>
                  </label>
                  <label className="config-form-field">
                    <span>Preferred sync hour</span>
                    <select
                      data-testid="library-sync-hour"
                      value={
                        settings?.library_sync_hour === null ||
                        settings?.library_sync_hour === undefined
                          ? ""
                          : String(settings.library_sync_hour)
                      }
                      onChange={(event) => {
                        const raw = event.target.value;
                        updateSettings?.({ library_sync_hour: raw === "" ? null : Number(raw) });
                      }}
                    >
                      <option value="">Any time (interval only)</option>
                      {Array.from({ length: 24 }, (_, hour) => (
                        <option key={hour} value={hour}>
                          {String(hour).padStart(2, "0")}:00 (local)
                        </option>
                      ))}
                    </select>
                    <span className="field-help">
                      Uses the container clock. Set TZ on the host if the hour looks wrong.
                    </span>
                  </label>
                </div>
                <div className="config-actions">
                  <button
                    type="button"
                    className="primary"
                    data-testid="library-sync-schedule-save"
                    onClick={() => void saveSyncSchedule()}
                  >
                    Save sync schedule
                  </button>
                </div>
              </section>
            </>
          ) : null}
        </div>
      ) : null}

      {showRequests ? (
        <div
          className="libraries-hub-panel is-active-panel"
          id="libraries-panel-arr"
          data-testid="libraries-panel-arr"
        >
          <section className="config-section" data-testid="radarr-register-existing-card">
            <h2>Radarr — register on disk</h2>
            <p className="wizard-note">
              Movies already in Plex but missing from Radarr by TMDB id can be registered without
              starting a download search. A path conflict means Radarr already owns that folder
              under a different identity — rematch, don’t ignore. Titles without a TMDB id need a
              Plex rematch first.
            </p>
            <p className="status status-secondary" data-testid="radarr-owned-not-indexed-stats">
              {radarrGapStats
                ? `${radarrGapStats.total} ready to register${
                    radarrGapStats.needs_rematch
                      ? ` · ${radarrGapStats.needs_rematch} need rematch`
                      : ""
                  }`
                : "Checking Radarr gaps…"}
            </p>
            <div className="config-actions">
              <button
                type="button"
                className="primary"
                data-testid="radarr-register-existing-button"
                onClick={handleRegisterRadarrExisting}
                disabled={
                  registeringRadarr || Boolean(radarrRegister?.busy) || !radarrGapStats?.total
                }
              >
                {radarrRegister?.busy ? "Registering…" : "Register up to 25 in Radarr"}
              </button>
            </div>
            <AdminExecutionCard
              job={repairRegister}
              testId="radarr-register-progress"
              phaseLabels={{ registering: "Registering in Radarr", done: "Registration finished" }}
              onCancel={handleRadarrRegisterCancel}
              itemActions={{
                onRematch: handleRepairRematch,
                onRetry: handleRepairRetry,
                onSkip: handleRepairSkip,
                onUseRadarr: handleRepairUseRadarr,
                onUsePlex: handleRepairUsePlex,
                retryingId: repairRetryingId,
                skippingId: repairSkippingId,
                actingId: repairActingId,
              }}
            />
            {!radarrRegister?.busy && radarrRegisterHasPathConflicts(repairRegister) ? (
              <p className="wizard-note" data-testid="radarr-register-path-conflict-hint">
                {PATH_CONFLICT_HINT}
              </p>
            ) : null}
            <InlineAlert
              type={actionAlert?.area === "radarr-register" ? actionAlert.type : null}
              message={actionAlert?.area === "radarr-register" ? actionAlert.message : null}
            />
          </section>

          <section className="config-section" data-testid="sonarr-find-missing-card">
            <h2>Sonarr — find all missing</h2>
            <p className="wizard-note">
              Re-derives gaps from each series’ episode records (aired, monitored, no file) instead
              of trusting Sonarr’s Wanted list. After the scan, confirm to submit EpisodeSearch in
              batches. Sonarr then runs those commands on its own queue — often a few at a time — so
              watch queued / running / completed here. That is not the same as a download-client
              grab.
            </p>
            <label className="config-toggle" data-testid="sonarr-include-specials">
              <input
                type="checkbox"
                checked={sonarrIncludeSpecials}
                onChange={(event) => setSonarrIncludeSpecials?.(event.target.checked)}
                disabled={Boolean(sonarrMissing?.busy)}
              />
              <span>Include specials</span>
            </label>
            <div className="config-actions">
              <button
                type="button"
                className={sonarrFindMissingButtonClass(sonarrMissing)}
                data-testid="sonarr-find-missing-button"
                onClick={handleSonarrScanClick}
                disabled={Boolean(sonarrMissing?.busy)}
              >
                {sonarrMissing?.busy &&
                !["searching", "executing"].includes(String(sonarrMissing?.phase || ""))
                  ? "Scanning…"
                  : "Find all missing"}
              </button>
              <button
                type="button"
                className="ghost"
                data-testid="sonarr-search-all-button"
                onClick={handleSonarrSearchAll}
                disabled={!sonarrCanSearch}
                title="Queue every missing episode from the last scan — asks for confirmation"
              >
                {sonarrMissing?.phase === "searching"
                  ? "Submitting…"
                  : sonarrMissing?.phase === "executing"
                    ? "Sonarr searching…"
                    : "Search all missing…"}
              </button>
              {sonarrMissingCanCancel(sonarrMissing) ? (
                <button
                  type="button"
                  className="ghost"
                  data-testid="sonarr-cancel-missing-button"
                  onClick={handleSonarrMissingCancel}
                >
                  Cancel remaining
                </button>
              ) : null}
            </div>
            {sonarrMissingProgressLine(sonarrMissing) ? (
              <div className="library-sync-progress" data-testid="sonarr-missing-progress">
                <p className="library-sync-progress-headline">
                  <strong>{sonarrMissingPhaseLabel(sonarrMissing?.phase)}</strong>
                  {typeof sonarrMissingDisplayPercent(sonarrMissing) === "number"
                    ? ` · ${sonarrMissingDisplayPercent(sonarrMissing)}%`
                    : ""}
                </p>
                <p className="library-sync-progress-detail status status-secondary">
                  {sonarrMissingProgressLine(sonarrMissing)}
                </p>
                {sonarrMissing?.execution && Number(sonarrMissing.execution.total) > 0 ? (
                  <div className="sonarr-missing-counts" data-testid="sonarr-missing-execution">
                    <span>{Number(sonarrMissing.execution.queued) || 0} queued</span>
                    <span>{Number(sonarrMissing.execution.running) || 0} running</span>
                    <span>{Number(sonarrMissing.execution.completed) || 0} completed</span>
                    <span data-tone={Number(sonarrMissing.execution.failed) ? "failed" : undefined}>
                      {Number(sonarrMissing.execution.failed) || 0} failed
                    </span>
                    {Number(sonarrMissing.execution.cancelled) ? (
                      <span>{Number(sonarrMissing.execution.cancelled)} cancelled</span>
                    ) : null}
                  </div>
                ) : null}
                {sonarrMissing?.execution?.current ? (
                  <p className="wizard-note" data-testid="sonarr-missing-current">
                    Current:{" "}
                    {sonarrMissing.execution.current.message ||
                      sonarrMissing.execution.current.name}{" "}
                    ({sonarrMissing.execution.current.status})
                  </p>
                ) : null}
                {sonarrMissingSecondsAgo(
                  sonarrMissing?.execution?.seconds_since_last_completion,
                ) ? (
                  <p className="wizard-note">
                    {sonarrMissingSecondsAgo(sonarrMissing.execution.seconds_since_last_completion)}
                  </p>
                ) : null}
                {sonarrMissing?.execution?.last_error ? (
                  <p className="status status-error" data-testid="sonarr-missing-last-error">
                    Last command error: {sonarrMissing.execution.last_error}
                  </p>
                ) : null}
                {sonarrMissing?.execution?.throttle_note &&
                ["searching", "executing"].includes(String(sonarrMissing?.phase || "")) ? (
                  <p className="wizard-note" data-testid="sonarr-missing-throttle-note">
                    {sonarrMissing.execution.throttle_note}
                  </p>
                ) : null}
                {typeof sonarrMissingDisplayPercent(sonarrMissing) === "number" &&
                sonarrMissing?.busy ? (
                  <div
                    className="library-sync-progress-bar"
                    role="progressbar"
                    aria-valuenow={sonarrMissingDisplayPercent(sonarrMissing)}
                    aria-valuemin={0}
                    aria-valuemax={100}
                  >
                    <span
                      className="library-sync-progress-fill"
                      style={{ width: `${sonarrMissingDisplayPercent(sonarrMissing)}%` }}
                    />
                  </div>
                ) : null}
              </div>
            ) : null}
            {sonarrMissing?.result ? (
              <p className="status status-secondary" data-testid="sonarr-missing-wanted-delta">
                {sonarrWantedDeltaCopy(sonarrMissing.result)}
              </p>
            ) : null}
            {sonarrGroups.length ? (
              <div data-testid="sonarr-missing-by-series">
                <div className="sonarr-missing-select-bar" data-testid="sonarr-missing-select-bar">
                  <button
                    type="button"
                    className="ghost"
                    data-testid="sonarr-select-all-button"
                    onClick={() => setSonarrPicked(sonarrSelectAllSeries(sonarrGroups))}
                    disabled={sonarrBusy || sonarrSelected.size === sonarrGroups.length}
                  >
                    Select all
                  </button>
                  <button
                    type="button"
                    className="ghost"
                    data-testid="sonarr-deselect-all-button"
                    onClick={() => setSonarrPicked(new Set())}
                    disabled={sonarrBusy || sonarrSelected.size === 0}
                  >
                    Deselect all
                  </button>
                  <span
                    className="wizard-note"
                    data-testid="sonarr-selected-summary"
                    aria-live="polite"
                  >
                    {sonarrSelected.size
                      ? `${sonarrSelected.size} of ${sonarrGroups.length} shows · ${sonarrSelectedEpisodes} episodes`
                      : `Nothing selected — check shows to search`}
                  </span>
                </div>
                {sonarrGroups.map((group: any) => (
                  <div
                    key={group.seriesId}
                    className="sonarr-missing-row"
                    data-testid="sonarr-missing-row"
                  >
                    <input
                      type="checkbox"
                      className="sonarr-missing-check"
                      data-testid={`sonarr-select-${group.seriesId}`}
                      aria-label={`Select ${group.seriesTitle} (${group.count} missing)`}
                      checked={sonarrSelected.has(group.seriesId)}
                      disabled={sonarrBusy}
                      onChange={() =>
                        setSonarrPicked(sonarrToggleSeries(sonarrSelected, group.seriesId))
                      }
                    />
                    <details className="config-advanced-details">
                      <summary>
                        {group.seriesTitle} · {group.count} missing
                      </summary>
                      <ul>
                        {group.episodes.map((episode: any) => (
                          <li key={episode.episodeId}>
                            {`S${String(episode.season ?? 0).padStart(2, "0")}E${String(episode.episode ?? 0).padStart(2, "0")}`}
                            {episode.title ? ` ${episode.title}` : ""}
                          </li>
                        ))}
                      </ul>
                    </details>
                  </div>
                ))}
                <div
                  className="sonarr-missing-search-footer"
                  data-testid="sonarr-missing-search-footer"
                >
                  <button
                    type="button"
                    className={sonarrSelected.size && sonarrCanSearch ? "primary" : "ghost"}
                    data-testid="sonarr-search-selected-button"
                    onClick={handleSonarrSearchSelected}
                    disabled={!sonarrCanSearch || sonarrSelected.size === 0}
                  >
                    {sonarrMissing?.phase === "searching"
                      ? "Submitting…"
                      : sonarrMissing?.phase === "executing"
                        ? "Sonarr searching…"
                        : sonarrSearchSelectedLabel(sonarrSelected.size)}
                  </button>
                </div>
              </div>
            ) : null}
            <InlineAlert
              type={actionAlert?.area === "sonarr-missing" ? actionAlert.type : null}
              message={actionAlert?.area === "sonarr-missing" ? actionAlert.message : null}
            />
          </section>
        </div>
      ) : null}

      {showFixUps ? (
        <div className="library-fixups-list">
          <div
            className="libraries-hub-panel is-active-panel"
            id="libraries-panel-identify"
            data-testid="libraries-panel-identify"
          >
            <IdentifySettingsPanel />

            <InvestigatePanel focusHint={investigateHint} />
          </div>

          <div
            className="libraries-hub-panel is-active-panel"
            id="libraries-panel-rematch"
            data-testid="libraries-panel-rematch"
          >
            <RematchStudio
              onInvestigate={handleRepairInvestigate}
              onHighlight={handleRepairRematch}
            />
          </div>

          <div
            className="libraries-hub-panel is-active-panel"
            id="libraries-panel-repair"
            data-testid="libraries-panel-repair"
          >
            {repairItemCount ? (
              <>
                <RepairMiss
                  radarrRegister={repairRegister}
                  onRematch={handleRepairRematch}
                  onRetry={handleRepairRetry}
                  onSkip={handleRepairSkip}
                  onInvestigate={handleRepairInvestigate}
                  onUseRadarr={handleRepairUseRadarr}
                  onUsePlex={handleRepairUsePlex}
                  onRecheckAll={handleRecheckAllPathConflicts}
                  retryingId={repairRetryingId}
                  skippingId={repairSkippingId}
                  actingId={repairActingId}
                  rechecking={repairRechecking}
                />
                <RepairMiss
                  sonarrMissing={repairSonarr}
                  onRematch={handleRepairRematch}
                  onRetry={handleRepairRetry}
                  onSkip={handleRepairSkip}
                  onInvestigate={handleRepairInvestigate}
                  onUseRadarr={handleRepairUseRadarr}
                  onUsePlex={handleRepairUsePlex}
                  retryingId={repairRetryingId}
                  skippingId={repairSkippingId}
                  actingId={repairActingId}
                />
              </>
            ) : (
              <section className="config-section" data-testid="repair-miss-empty">
                <h2>Repair</h2>
                <p className="wizard-note">No failed searches or register misses right now.</p>
              </section>
            )}
          </div>

          <StillUnmatchedList
            onRematch={handleRepairRematch}
            onRetry={handleRepairRetry}
            onSkip={handleRepairSkip}
            onInvestigate={handleRepairInvestigate}
            onUseRadarr={handleRepairUseRadarr}
            onUsePlex={handleRepairUsePlex}
            retryingId={repairRetryingId}
            skippingId={repairSkippingId}
            actingId={repairActingId}
          />
        </div>
      ) : null}

      {showPlex || showKnowledge || showCleanup ? (
        <div
          className="libraries-hub-panel is-active-panel"
          id="libraries-panel-plex"
          data-testid="libraries-panel-plex"
        >
          <section
            className="config-section"
            data-testid={showPlex ? "plex-library-mapping" : "library-plex-extras"}
          >
            {showPlex ? (
              <PlexCollectionsChatRow
                enabled={Boolean(settings?.features?.plex_collections_enabled)}
              />
            ) : null}
            {showPlex ? (
              <>
                <h2>Plex libraries</h2>
                <p className="wizard-note">
                  Choose which movie and TV libraries Projectionist indexes. Update these if you
                  rename or add libraries in Plex.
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
                <div className="config-subsection">
                  <h3 className="config-subsection-title">Library mapping</h3>
                  <div className="section-dropdowns">
                    <label>
                      <span>Movie library</span>
                      <select
                        data-testid="plex-movie-section"
                        value={settings.plex_movie_section ?? ""}
                        onChange={(event) =>
                          handleSectionChange?.("plex_movie_section", event.target.value)
                        }
                        disabled={!sections.length}
                      >
                        <option value="">Select a movie library</option>
                        {movieSections.map((section: any) => (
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
                        onChange={(event) =>
                          handleSectionChange?.("plex_tv_section", event.target.value)
                        }
                        disabled={!sections.length}
                      >
                        <option value="">Select a TV library</option>
                        {tvSections.map((section: any) => (
                          <option key={section.key} value={section.key}>
                            {section.title}
                          </option>
                        ))}
                      </select>
                    </label>
                  </div>
                </div>
              </>
            ) : null}
            {showPlex || showCleanup ? (
              <div className="config-subsection">
                <h3 className="config-subsection-title">Ratings &amp; removals</h3>
                {showPlex ? (
                  <>
                    <label className="config-toggle" data-testid="sync-reviews-to-plex">
                      <input
                        type="checkbox"
                        checked={Boolean(settings.sync_reviews_to_plex)}
                        onChange={(event) => handleSyncReviewsToggle?.(event.target.checked)}
                      />
                      <span>Copy star ratings to Plex when you review a title</span>
                    </label>
                    <p className="wizard-note">
                      A 1–5 star review in Projectionist becomes the matching Plex rating (2, 4, 6,
                      8, or 10).
                    </p>
                  </>
                ) : null}
                {showCleanup ? (
                  <SettingsToggle
                    id="ask-delete-confirmation"
                    testId="ask-delete-confirmation-toggle"
                    checked={settings?.ask_delete_confirmation !== false}
                    onChange={handleAskDeleteConfirmationToggle}
                    label="Ask me to type DELETE before removing titles"
                    help="Checked means removal still asks you to type DELETE. Uncheck it to skip that step. You still choose index only or full remove in the dialog."
                  />
                ) : null}
              </div>
            ) : null}
            {showKnowledge ? (
              <div className="config-subsection">
                <h3 className="config-subsection-title">Collections</h3>
                <label className="config-toggle" data-testid="plex-collections-enabled">
                  <input
                    type="checkbox"
                    checked={Boolean(settings?.features?.plex_collections_enabled)}
                    onChange={(event) => handlePlexCollectionsToggle?.(event.target.checked)}
                  />
                  <span>Let the curator propose Plex collections</span>
                </label>
                <p className="wizard-note">
                  The curator can suggest creating a collection or adding titles you already own —
                  you always confirm first. Agent / movie-night shelves are tagged with a{" "}
                  <code>[Projectionist]</code> prefix and expire after the TTL below.
                </p>
                <div className="config-nested-controls">
                  <label className="config-toggle" data-testid="ephemeral-collection-gc-toggle">
                    <input
                      type="checkbox"
                      checked={settings?.features?.ephemeral_collection_gc_enabled !== false}
                      onChange={(event) =>
                        handleEphemeralCollectionGcToggle?.(event.target.checked)
                      }
                      disabled={!settings?.features?.plex_collections_enabled}
                    />
                    <span>Auto-clean expired Projectionist movie-night collections</span>
                  </label>
                  <label
                    className="config-toggle"
                    data-testid="ephemeral-collection-gc-dry-run-toggle"
                  >
                    <input
                      type="checkbox"
                      checked={Boolean(settings?.features?.ephemeral_collection_gc_dry_run)}
                      onChange={(event) =>
                        handleEphemeralCollectionGcDryRunToggle?.(event.target.checked)
                      }
                      disabled={
                        !settings?.features?.plex_collections_enabled ||
                        settings?.features?.ephemeral_collection_gc_enabled === false
                      }
                    />
                    <span>Dry-run only (log what would be deleted)</span>
                  </label>
                  <label className="config-field">
                    <span>Ephemeral collection TTL (hours)</span>
                    <input
                      type="number"
                      min={1}
                      data-testid="ephemeral-collection-ttl-hours"
                      value={settings?.ephemeral_collection_ttl_hours ?? 168}
                      onChange={(event) => {
                        const next = Math.max(1, Number(event.target.value) || 168);
                        updateSettings({ ephemeral_collection_ttl_hours: next });
                      }}
                      onBlur={() =>
                        persistSettings({
                          ephemeral_collection_ttl_hours: Math.max(
                            1,
                            Number(settings?.ephemeral_collection_ttl_hours) || 168,
                          ),
                        }).catch((error: any) =>
                          setActionFeedback?.(
                            "plex-sections",
                            "error",
                            (error as { message?: string }).message,
                          ),
                        )
                      }
                      disabled={!settings?.features?.plex_collections_enabled}
                    />
                  </label>
                </div>
              </div>
            ) : null}
            <InlineAlert
              type={actionAlert?.area === "plex-sections" ? actionAlert.type : null}
              message={actionAlert?.area === "plex-sections" ? actionAlert.message : null}
            />
          </section>
        </div>
      ) : null}
      {modal}
    </div>
  );
}

function IdentifySettingsPanel() {
  const [host, setHost] = useState("");
  const [accessKey, setAccessKey] = useState("");
  const [accessSecret, setAccessSecret] = useState("");
  const [defaultHost, setDefaultHost] = useState("identify-us-west-2.acrcloud.com");
  const [keySet, setKeySet] = useState(false);
  const [secretSet, setSecretSet] = useState(false);
  const [available, setAvailable] = useState(false);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [testResult, setTestResult] = useState<any | null>(null);

  useEffect(() => {
    let cancelled = false;
    api("/admin/investigate/identify/settings")
      .then((next) => {
        if (cancelled) return;
        setHost(String(next?.host || ""));
        setDefaultHost(String(next?.default_host || "identify-us-west-2.acrcloud.com"));
        setKeySet(Boolean(next?.access_key_set));
        setSecretSet(Boolean(next?.access_secret_set));
        setAvailable(Boolean(next?.available));
      })
      .catch((err) => {
        if (!cancelled)
          setError((err as { message?: string }).message || "Could not load Identify settings.");
      });
    return () => {
      cancelled = true;
    };
  }, []);

  async function handleSave() {
    setError("");
    setBusy("save");
    try {
      const next = await api("/admin/investigate/identify/settings", {
        method: "PUT",
        body: JSON.stringify({
          host,
          access_key: accessKey,
          access_secret: accessSecret,
        }),
      });
      setHost(String(next?.host || host));
      setKeySet(Boolean(next?.access_key_set || keySet));
      setSecretSet(Boolean(next?.access_secret_set || secretSet));
      setAvailable(Boolean(next?.available));
      setAccessKey("");
      setAccessSecret("");
    } catch (err: any) {
      setError((err as { message?: string }).message || "Could not save Identify settings.");
    } finally {
      setBusy("");
    }
  }

  async function handleTest() {
    setError("");
    setBusy("test");
    try {
      const result = await api("/admin/investigate/identify/test", {
        method: "POST",
        body: JSON.stringify({}),
      });
      setTestResult(result && typeof result === "object" ? result : {});
    } catch (err: any) {
      setError((err as { message?: string }).message || "Identify test failed.");
      setTestResult(null);
    } finally {
      setBusy("");
    }
  }

  const testMessage = testResult
    ? [testResult.message, testResult.title, identifyTestHonestyLine(testResult)]
        .filter(Boolean)
        .join(" ")
    : "";

  return (
    <section className="config-section" aria-labelledby="identify-settings-heading">
      <h2 id="identify-settings-heading">Identify</h2>
      <p className="wizard-note">{IDENTIFY_LEAVES_LAN}</p>
      <p className="wizard-note">{IDENTIFY_TEST_NO_RENAME}</p>
      {available ? (
        <p className="status status-secondary">Identify keys are configured.</p>
      ) : (
        <p className="status status-secondary">
          Identify is off until you save an ACRCloud access key and secret.
        </p>
      )}
      <div className="section-dropdowns">
        <label>
          <span>Identify host</span>
          <input
            type="text"
            value={host}
            onChange={(event) => setHost(event.target.value)}
            placeholder={defaultHost}
            autoComplete="off"
          />
        </label>
        <label>
          <span>Access key</span>
          <input
            type="password"
            value={accessKey}
            onChange={(event) => setAccessKey(event.target.value)}
            placeholder={keySet ? "Configured (leave blank to keep)" : ""}
            autoComplete="off"
          />
        </label>
        <label>
          <span>Access secret</span>
          <input
            type="password"
            value={accessSecret}
            onChange={(event) => setAccessSecret(event.target.value)}
            placeholder={secretSet ? "Configured (leave blank to keep)" : ""}
            autoComplete="off"
          />
        </label>
      </div>
      <div className="config-actions">
        <button type="button" className="primary" onClick={handleSave} disabled={Boolean(busy)}>
          {busy === "save" ? "Saving…" : "Save Identify settings"}
        </button>
        <button type="button" className="ghost" onClick={handleTest} disabled={Boolean(busy)}>
          {busy === "test" ? "Testing…" : "Test Identify"}
        </button>
      </div>
      {testResult ? (
        <p className="status status-secondary" role="status">
          {testMessage}
        </p>
      ) : null}
      {error ? <p className="status status-error">{error}</p> : null}
    </section>
  );
}

/** Props for InvestigatePanel. */
type InvestigatePanelProps = {
  focusHint?: unknown;
};

function InvestigatePanel({ focusHint }: InvestigatePanelProps) {
  const [health, setHealth] = useState<any | null>(null);
  const [shows, setShows] = useState<any[]>([]);
  const [showId, setShowId] = useState("");
  const [season, setSeason] = useState("");
  const [seasonsWithFiles, setSeasonsWithFiles] = useState<any | null>(null);
  const [useVision, setUseVision] = useState(true);
  const [job, setJob] = useState<any | null>(null);
  const [applyJob, setApplyJob] = useState<any | null>(null);
  const [selected, setSelected] = useState<any>({});
  const [reviewOpen, setReviewOpen] = useState(false);
  const [error, setError] = useState("");
  const [busyStart, setBusyStart] = useState(false);

  const rows = useMemo(() => {
    const result = job?.result;
    return Array.isArray(result?.rows) ? result.rows : [];
  }, [job]);

  useEffect(() => {
    let cancelled = false;
    async function load() {
      try {
        const [nextHealth, nextShows] = await Promise.all([
          api("/admin/investigate/health"),
          api("/admin/investigate/shows"),
        ]);
        if (cancelled) return;
        setHealth(nextHealth);
        setShows(Array.isArray(nextShows?.items) ? nextShows.items : []);
        if (nextHealth?.vision?.default_on === false) setUseVision(false);
      } catch (err: any) {
        if (!cancelled)
          setError((err as { message?: string }).message || "Could not load Investigate.");
      }
    }
    load();
    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    let cancelled = false;
    let busy = Boolean(job?.busy || applyJob?.busy || busyStart);
    async function poll() {
      try {
        const [status, applyStatus] = await Promise.all([
          api("/admin/investigate/status"),
          api("/admin/investigate/apply/status"),
        ]);
        if (cancelled) return;
        setJob(status);
        setApplyJob(applyStatus);
        busy = Boolean(status?.busy || applyStatus?.busy);
        if (status?.phase === "done" && Array.isArray(status?.result?.rows)) {
          setReviewOpen(true);
        }
      } catch {
        /* keep last snapshot */
      }
    }
    const stop = startVisibleBusyPoll(poll, {
      isBusy: () => busy,
      isEnabled: () => !cancelled,
    });
    return () => {
      cancelled = true;
      stop();
    };
  }, [job?.busy, applyJob?.busy, busyStart]);

  useEffect(() => {
    if (!(focusHint as any)?.title || !shows.length) return;
    const needle = String((focusHint as any).title).toLowerCase();
    const match = shows.find((item) =>
      String(item.title || "")
        .toLowerCase()
        .includes(needle),
    );
    if (match) setShowId(String(match.id));
  }, [focusHint, shows]);

  useEffect(() => {
    if (!showId) {
      setSeasonsWithFiles(null);
      return undefined;
    }
    let cancelled = false;
    setSeasonsWithFiles(null);
    async function loadSeasons() {
      try {
        const body = await api(`/admin/investigate/seasons?show_id=${encodeURIComponent(showId)}`);
        if (cancelled) return;
        const list = Array.isArray(body?.seasons_with_files)
          ? body.seasons_with_files
          : Array.isArray(body?.seasons)
            ? body.seasons
            : [];
        setSeasonsWithFiles(list);
        setSeason((prev) => {
          if (prev === "") return prev;
          const n = Number(prev);
          return list.map(Number).includes(n) ? prev : "";
        });
      } catch {
        if (!cancelled) setSeasonsWithFiles([]);
      }
    }
    loadSeasons();
    return () => {
      cancelled = true;
    };
  }, [showId]);

  useEffect(() => {
    if (!reviewOpen || !rows.length) return;
    setSelected((prev: any) => {
      if (Object.keys(prev).length) return prev;
      return selectionMap(rows);
    });
  }, [reviewOpen, rows]);

  const selectedIds = selectedFileIds(rows, selected);
  const investigating = Boolean(job?.busy);
  const applying = Boolean(applyJob?.busy);
  const visionAvailable = Boolean(health?.vision?.available);
  const ffmpegReady = health?.ffmpeg?.available !== false;
  const evidenceSummary = reviewEvidenceSummary(rows, {
    ffmpegReady,
    visionOn: visionAvailable && useVision,
    identifyConfigured: health?.acrcloud?.available !== false,
    opensubtitlesConfigured: health?.opensubtitles?.available !== false,
  });
  const runtimeOnlyBanner = hasRuntimeOnlyLikelyRows(rows);

  async function handleStart() {
    setError("");
    setBusyStart(true);
    setReviewOpen(false);
    setSelected({});
    try {
      const snap = await api("/admin/investigate/start", {
        method: "POST",
        body: JSON.stringify({
          show_id: Number(showId),
          season: season === "" ? null : Number(season),
          use_vision: visionAvailable ? useVision : false,
        }),
      });
      setJob(snap);
    } catch (err: any) {
      setError((err as { message?: string }).message || "Investigate failed to start.");
    } finally {
      setBusyStart(false);
    }
  }

  async function handleCancelJob() {
    try {
      const snap = await api("/admin/investigate/cancel", { method: "POST" });
      setJob(snap);
    } catch (err: any) {
      setError((err as { message?: string }).message || "Could not cancel.");
    }
  }

  async function handleCancelApply() {
    try {
      const snap = await api("/admin/investigate/apply/cancel", { method: "POST" });
      setApplyJob(snap);
    } catch (err: any) {
      setError((err as { message?: string }).message || "Could not cancel apply.");
    }
  }

  async function handleApply() {
    setError("");
    try {
      const snap = await api("/admin/investigate/apply", {
        method: "POST",
        body: JSON.stringify({ file_ids: selectedIds }),
      });
      setApplyJob(snap);
    } catch (err: any) {
      setError((err as { message?: string }).message || "Apply failed to start.");
    }
  }

  async function handleUndo() {
    const applyId = applyJob?.result?.apply_id || applyJob?.apply_id;
    if (!applyId) return;
    try {
      const snap = await api("/admin/investigate/undo", {
        method: "POST",
        body: JSON.stringify({ apply_id: applyId }),
      });
      setApplyJob(snap);
    } catch (err: any) {
      setError((err as { message?: string }).message || "Undo failed.");
    }
  }

  function toggleRow(id: any) {
    setSelected((prev: any) => ({ ...prev, [id]: !prev[id] }));
  }

  const currentShow = shows.find((item) => String(item.id) === String(showId));
  const seasonOptions = investigateSeasonOptions(seasonsWithFiles, currentShow?.season_count);

  return (
    <section
      className="config-section"
      data-testid="episode-investigate-card"
      id="episode-investigate"
    >
      <h2>Investigate episodes</h2>
      <p className="wizard-note">{SCENE_NAMES_NOT_EVIDENCE}</p>
      <p className="wizard-note" data-testid="investigate-stills-leave-lan">
        {STILLS_LEAVE_LAN}
      </p>
      <p className="wizard-note">{IDENTIFY_LEAVES_LAN}</p>
      {!health?.sonarr?.configured ? (
        <p className="status status-secondary">
          Sonarr is required so Investigate can see episode files.
        </p>
      ) : null}
      {!ffmpegReady ? (
        <p className="status status-error" data-testid="investigate-ffmpeg-note">
          {FFMPEG_MISSING}
        </p>
      ) : null}
      <div className="section-dropdowns investigate-scope-fields">
        <div className="investigate-show-field">
          <label htmlFor="investigate-show-input">Show</label>
          <InvestigateShowCombobox
            shows={shows}
            value={showId}
            disabled={investigating || applying}
            onChange={(nextId) => {
              setShowId(nextId);
              setSeason("");
            }}
          />
        </div>
        <label>
          <span>Season (optional)</span>
          <select
            data-testid="investigate-season"
            value={season}
            onChange={(event) => setSeason(event.target.value)}
            disabled={investigating || applying || !showId}
          >
            <option value="">All seasons</option>
            {seasonOptions.map((n) => (
              <option key={n} value={n}>
                {n === 0 ? "Specials" : `Season ${n}`}
              </option>
            ))}
          </select>
        </label>
      </div>
      <label className="config-toggle" data-testid="investigate-vision-toggle">
        <input
          type="checkbox"
          checked={visionAvailable && useVision}
          onChange={(event) => setUseVision(event.target.checked)}
          disabled={!visionAvailable || investigating || applying}
        />
        <span>Include vision (default when the chat LLM accepts images)</span>
      </label>
      <div className="config-actions">
        <button
          type="button"
          className="primary"
          data-testid="investigate-start"
          onClick={handleStart}
          disabled={
            !showId || investigating || applying || busyStart || !health?.sonarr?.configured
          }
        >
          {investigating || busyStart ? "Investigating…" : "Investigate"}
        </button>
      </div>
      <AdminExecutionCard
        job={job}
        testId="investigate-progress"
        phaseLabels={{ running: "Investigating", queued: "Queued" }}
        onCancel={handleCancelJob}
      />
      <AdminExecutionCard
        job={applyJob}
        testId="investigate-apply-progress"
        phaseLabels={{ running: "Applying", queued: "Queued" }}
        onCancel={handleCancelApply}
      />
      {applyJob?.result?.apply_id && !applyJob?.busy && !applyJob?.result?.undo ? (
        <div className="config-actions">
          <button
            type="button"
            className="ghost"
            data-testid="investigate-undo"
            onClick={handleUndo}
          >
            Undo last apply
          </button>
        </div>
      ) : null}
      {reviewOpen && rows.length && !investigating ? (
        <div className="investigate-review" data-testid="investigate-review">
          <div className="investigate-review-guidance" data-testid="investigate-review-guidance">
            <p className="wizard-note">{REVIEW_GUIDANCE_INTRO}</p>
            <ul className="investigate-review-legend wizard-note">
              <li>{REVIEW_GUIDANCE_CERTAIN}</li>
              <li>{REVIEW_GUIDANCE_LIKELY}</li>
              <li>{REVIEW_GUIDANCE_UNCERTAIN}</li>
            </ul>
            <p className="wizard-note">{REVIEW_GUIDANCE_APPLY}</p>
          </div>
          {job?.result?.vision_catalog_truncated ||
          rows.some((row: any) => row?.vision?.vision_catalog_truncated) ? (
            <p
              className="status status-secondary"
              data-testid="investigate-vision-catalog-truncated"
            >
              {VISION_CATALOG_TRUNCATED}
            </p>
          ) : null}
          {runtimeOnlyBanner ? (
            <p className="status status-error" data-testid="investigate-runtime-only-banner">
              {RUNTIME_ONLY_LIKELY_BANNER}
            </p>
          ) : null}
          {evidenceSummary ? (
            <p className="status status-secondary" data-testid="investigate-evidence-summary">
              {evidenceSummary}
            </p>
          ) : null}
          <div className="investigate-review-table-wrap">
            <table className="investigate-review-table">
              <thead>
                <tr>
                  <th scope="col">Apply</th>
                  <th scope="col">Filename claim</th>
                  <th scope="col">File / Sonarr</th>
                  <th scope="col">Evidence</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((row: any) => (
                  <InvestigateReviewRow
                    key={row.id}
                    row={row}
                    checked={Boolean(selected[row.id])}
                    onToggle={toggleRow}
                  />
                ))}
              </tbody>
            </table>
          </div>
          <div className="investigate-review-actions">
            <button
              type="button"
              className={applyButtonClass(selectedIds.length)}
              data-testid="investigate-apply"
              onClick={handleApply}
              disabled={!selectedIds.length || applying}
            >
              {applying ? "Applying…" : "Apply selected"}
            </button>
            <button
              type="button"
              className="ghost"
              data-testid="investigate-cancel-review"
              onClick={() => setReviewOpen(false)}
            >
              Cancel
            </button>
          </div>
        </div>
      ) : null}
      {error ? (
        <p className="status status-error" data-testid="investigate-error">
          {error}
        </p>
      ) : null}
    </section>
  );
}

/** Props for InvestigateReviewRow. */
type InvestigateReviewRowProps = {
  row?: unknown;
  checked?: boolean;
  onToggle?: (...args: unknown[]) => void;
};

function InvestigateReviewRow({ row, checked, onToggle }: InvestigateReviewRowProps) {
  const reasons = Array.isArray((row as any).reasons) ? (row as any).reasons : [];
  const proposed =
    (row as any).proposed?.scope === "this_series" && (row as any).proposed?.season != null
      ? `S${String((row as any).proposed.season).padStart(2, "0")}E${String((row as any).proposed.episode).padStart(2, "0")}${
          (row as any).proposed?.title ? ` ${(row as any).proposed.title}` : ""
        }`
      : "";
  const stills = ((row as any).stills || []).slice(0, 5);
  const publishedStills = ((row as any).reference_stills || []).slice(0, 5);
  const hasStills = rowHasReviewStills(row);
  const runtimeOnly = isRuntimeOnlyLikely(row);
  const seriesOnlyVision = isVisionSeriesOnly(row);
  return (
    <tr data-testid={`investigate-row-${(row as any).id}`}>
      <td>
        <label className="config-toggle investigate-review-select">
          <input
            type="checkbox"
            data-testid={`investigate-select-${(row as any).id}`}
            checked={checked}
            onChange={() => onToggle?.((row as any).id)}
            disabled={(row as any).same_show === false}
          />
          <span className="sr-only">Select {(row as any).filename || (row as any).id}</span>
        </label>
      </td>
      <td data-testid={`investigate-claimed-${(row as any).id}`}>
        <p className="investigate-filename" title={(row as any).filename || ""}>
          {(row as any).filename}
        </p>
      </td>
      <td className="status status-secondary">
        File {(row as any).claimed?.label || "unparsed"}
        {(row as any).sonarr?.label ? ` · Sonarr ${(row as any).sonarr.label}` : ""}
        {(row as any).sonarr?.title ? ` ${(row as any).sonarr.title}` : ""}
      </td>
      <td>
        <details className="investigate-review-evidence">
          <summary>
            {confidenceLabel((row as any).confidence)}
            {proposed ? ` · ${proposed}` : ""}
            {(row as any).proposed?.scope === "household" ||
            (row as any).proposed?.scope === "new_show"
              ? " · other show (not this sprint)"
              : ""}
            {reasons.length ? ` · ${reasons[0]}` : ""}
            {runtimeOnly ? " · runtime-only — verify stills" : ""}
            {seriesOnlyVision ? " · show only, not episode" : ""}
            {hasStills ? ` · ${OPEN_STILLS_LABEL}` : ""}
            {publishedStills.length ? " · compare TVmaze" : ""}
          </summary>
          {reasons.length > 1 ? <p className="wizard-note">{reasons.join(" · ")}</p> : null}
          {seriesOnlyVision ? (
            <p
              className="status status-secondary"
              data-testid={`investigate-series-only-${(row as any).id}`}
            >
              {VISION_SERIES_ONLY_TIP}
            </p>
          ) : null}
          {runtimeOnly ? (
            <p
              className="status status-secondary"
              data-testid={`investigate-runtime-only-${(row as any).id}`}
            >
              Runtime is the only vote. Docu series often share runtimes — check stills before
              Apply.
            </p>
          ) : null}
          <div
            className="investigate-review-stills"
            data-testid={`investigate-stills-${(row as any).id}`}
          >
            {stills.map((src: any, index: any) => (
              <img key={`file-${index}`} src={src} alt={`File still ${index + 1}`} />
            ))}
            {publishedStills.map((src: any, index: any) => (
              <img key={`published-${index}`} src={src} alt={`TVmaze still ${index + 1}`} />
            ))}
            {!hasStills ? (
              <p className="status status-secondary">No stills for this row.</p>
            ) : null}
          </div>
        </details>
      </td>
    </tr>
  );
}
