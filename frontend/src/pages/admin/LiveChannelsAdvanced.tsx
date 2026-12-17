import MuzakFolderPanel from "../../components/admin/MuzakFolderPanel";
import WeatherNarrationPanel from "../../components/admin/WeatherNarrationPanel";
import SectionHelp from "../../components/SectionHelp";
import SettingsToggle from "../../components/settings/SettingsToggle";
import {
  deleteLiveChannelsChannel,
  getLiveChannelsCraftOptions,
  getLiveChannelsStatus,
  patchLiveChannelsEngineSettings,
  patchLiveChannelsStationSettings,
  postLiveChannelsPreflight,
} from "../../api/client";
import { useNavigate } from "react-router-dom";
import {
  buildCraftFiltersPayload,
  groupLiveCollections,
  liveCollectionOptionLabel,
  stationIdentityPatch,
} from "../../lib/liveChannelsCraft.js";
import QueuePadControl from "../../components/live/QueuePadControl";
import { queuePadPayload } from "../../lib/liveQueuePad.js";
import { liveSetupStepNumbers } from "../../lib/liveChannelsCopy.js";
import { isLiveMutatingDisabled } from "../../lib/liveChannelsJob.js";
import {
  buildLiveLlmFillSeed,
  channelIsDefinedForLlmFill,
  isHouseholdLlmConfigured,
  liveLlmFillChatHref,
  llmFillCoverageNudge,
  stashLiveLlmFillSeed,
} from "../../lib/liveLlmFill.js";
import { useConfirmModal } from "../../hooks/useConfirmModal";
import { LiveReadyBadge, LiveStatusCheck } from "./LiveChannelsParts";

/**
 * Behind-the-scenes panels for Live: ready check, between-show breaks,
 * household Plex note, and per-channel craft settings (panel="station").
 * The owner-facing flow lives in LiveChannelsStudio; this stays reachable but tucked away.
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


/** Props for LiveChannelsAdvanced. */
type LiveChannelsAdvancedProps = { [key: string]: any }; // Admin section bags until Wave 4

export default function LiveChannelsAdvanced({
  panel = "setup",
  settings,
  persistSettings,
  updateTunarrSettings,
  updateLiveSettings,
  testing,
  testResults,
  certifications,
  runTest,
  actionAlert,
  setActionFeedback,
  clearActionFeedback,
  CertifiedBadge,
  liveChannelsStatus,
  setLiveChannelsStatus,
  livePreflight,
  setLivePreflight,
  liveCraftOptions,
  setLiveCraftOptions,
  fillerPathDraft,
  setFillerPathDraft,
  padFlexDraft,
  setPadFlexDraft,
  exclusionNameDraft,
  setExclusionNameDraft,
  liveAttach,
  liveBusy,
  setLiveBusy,
  liveEngineProgress,
  liveEngineError,
  stationSettingsOpen,
  setStationSettingsOpen,
  stationCraftDraft,
  setStationCraftDraft,
  refillStation,
  fillerBinds,
  renderLiveBlockAlert,
  renderContinuityProgress,
  startBroadcastEngine,
  runContinuityJob,
}: LiveChannelsAdvancedProps) {
  void startBroadcastEngine;
  const navigate = useNavigate();
  const { confirm, modal } = useConfirmModal();
  const liveLaunched = true;
  const householdLlmOn = isHouseholdLlmConfigured(settings, certifications);
  const effectiveLiveTab = "setup";
  const setupSteps = liveSetupStepNumbers({
    dockerOrchestration: false,
  });
  const liveJob = liveChannelsStatus?.job;
  const liveLocked = isLiveMutatingDisabled(liveJob, liveBusy);
  const mappingOk = Boolean(liveChannelsStatus?.guide_index?.plex_livetv?.mapping_ok);
  const settingsStationId = stationSettingsOpen;
  const settingsStation =
    (liveChannelsStatus?.channels || []).find(
      (c: any) => (c.id || c.channel_id) === settingsStationId,
    ) || null;

  return (
    <div className="live-studio-advanced-body" data-testid="live-channels-advanced-panels" data-panel={panel}>
      {panel === "setup" ? (
        <>
                  <div
                    className={`service-card${livePreflight?.ready ? " service-ok" : ""}`}
                    data-testid="live-channels-preflight"
                  >
                    <div className="service-card-header">
                      <div className="service-card-title">
                        {!liveLaunched ? (
                          <p className="live-channels-step-label">Step {setupSteps.ready}</p>
                        ) : null}
                        <h3>Check you're ready</h3>
                        <LiveReadyBadge
                          ready={Boolean(livePreflight?.ready)}
                          label="Ready"
                          testId="live-channels-preflight-ready"
                        />
                      </div>
                      <div className="service-card-actions">
                        <button
                          type="button"
                          className="primary"
                          data-testid="live-channels-run-preflight"
                          disabled={liveLocked || liveBusy === "preflight"}
                          onClick={async () => {
                          setLiveBusy?.("preflight");
                          try {
                            const result = await postLiveChannelsPreflight({});
                            setLivePreflight?.(result);
                            const hardFails = (result.checks || [])
                              .filter((check: any) => !check.ok && !check.soft)
                              .map((check: any) => `${check.label}: ${check.message}`);
                            setActionFeedback?.("live-channels",
                              result.ready ? "success" : "error",
                              result.summary || "Ready check finished.", { block: "preflight",  details: hardFails },
                            );
                          } catch (error: unknown) {
                            setActionFeedback?.("live-channels", "error", (error as { message?: string }).message, { block: "preflight" });
                          } finally {
                            setLiveBusy?.(null);
                          }
                        }}
                      >
                        {liveBusy === "preflight" ? "Checking…" : "Run ready check"}
                      </button>
                      </div>
                    </div>
                    {renderLiveBlockAlert("preflight")}
                    {livePreflight?.checks?.length ? (
                      <ul className="live-channels-check-list" data-testid="live-channels-preflight-list">
                        {livePreflight.checks.map((check: any) => (
                          <LiveStatusCheck key={check.id} ok={check.ok} soft={check.soft}>
                            {check.label}: {check.message}
                          </LiveStatusCheck>
                        ))}
                      </ul>
                    ) : (
                      <p className="wizard-note">
                        Looks for free disk and a reachable Plex library.
                      </p>
                    )}
                  </div>

                  <div
                    className={`service-card${
                      liveChannelsStatus?.continuity?.ok ? " service-ok" : ""
                    }`}
                    data-testid="live-channels-filler-paths"
                  >
                    <div className="service-card-header">
                      <div className="service-card-title">
                        {!liveLaunched ? (
                          <p className="live-channels-step-label">Step {(setupSteps as any).breaks}</p>
                        ) : null}
                        <h3>
                          Between-show breaks{" "}
                          <SectionHelp
                            glossaryKey="Filler programming paths"
                            testId="live-breaks-help"
                          />
                        </h3>
                        <LiveReadyBadge
                          ready={Boolean(liveChannelsStatus?.continuity?.ok)}
                          label="Breaks ready"
                          testId="live-channels-continuity-ready"
                        />
                      </div>
                      <div className="service-card-actions">
                        <button
                          type="button"
                          className="primary"
                          data-testid="live-channels-rescan-filler"
                          disabled={liveLocked || liveBusy === "continuity-repair"}
                          onClick={async () => {
                          if (
                            !(await confirm({
                              title: "Rescan filler",
                              body:
                                "Rescan filler and repair continuity? This remounts filler paths if needed, force-scans the local filler library, attaches the shared list, and warms streams. Active Live TV sessions may briefly drop while the broadcast restarts.",
                              confirmLabel: "Rescan",
                            }))
                          ) {
                            return;
                          }
                          try {
                            await runContinuityJob(
                              {
                                rescan: true,
                                repair: true,
                                refill_lineups: true,
                              },
                              { successFallback: "Filler rescan finished.", block: "filler" },
                            );
                          } catch {
                            /* feedback already set */
                          }
                        }}
                      >
                        {liveBusy === "continuity-repair" ? "Working…" : "Rescan filler"}
                      </button>
                      </div>
                    </div>
                    <p className="wizard-note">
                      Commercial-cut shows often need a few minutes of bumpers between episodes.
                      Add the folders of trailers / shorts that Projectionist plays between programs;
                      each folder must be mounted into the Projectionist container. Gap fill
                      caps pads toward :00/:30 (0 = back-to-back). Exclusion skips a named Plex
                      collection (default NoLive) during channel fill.
                    </p>
                    {!liveLaunched || effectiveLiveTab === "setup"
                      ? renderContinuityProgress()
                      : null}
                    {renderLiveBlockAlert("filler")}
                    <ul
                      className="live-channels-check-list"
                      data-testid="live-channels-continuity-checks"
                    >
                      {(liveChannelsStatus?.continuity?.checks || []).map((check: any) => (
                        <LiveStatusCheck
                          key={check.id}
                          ok={check.ok}
                          soft={check.soft}
                          testId={`live-channels-install-continuity-${check.id}`}
                        >
                          {check.label}: {check.message}
                        </LiveStatusCheck>
                      ))}
                    </ul>
                    <div className="service-fields" data-testid="live-channels-filler-editor">
                      {(fillerBinds || []).map((bind: any, index: any) => (
                        <div
                          key={`${bind}-${index}`}
                          className="live-channels-filler-row"
                          data-testid={`live-channels-filler-row-${index}`}
                        >
                          <code>{bind}</code>
                          <button
                            type="button"
                            className="ghost"
                            data-testid={`live-channels-filler-remove-${index}`}
                            onClick={() => {
                              const next = fillerBinds.filter((_: any, i: any) => i !== index);
                              updateLiveSettings({ filler_binds: next });
                              persistSettings({
                                live: { ...(settings.live || {}), filler_binds: next },
                              }).catch((error: any) =>
                                setActionFeedback?.("live-channels", "error", (error as { message?: string }).message, { block: "filler" }),
                              );
                            }}
                          >
                            Remove
                          </button>
                        </div>
                      ))}
                      <div className="live-channels-filler-add">
                      <label>
                        Add host folder
                        <input
                          type="text"
                          data-testid="live-channels-filler-path-input"
                          placeholder="/mnt/user/media/bumpers"
                          value={fillerPathDraft}
                          onChange={(event) => setFillerPathDraft?.(event.target.value)}
                        />
                      </label>
                      <button
                        type="button"
                        className="ghost"
                        data-testid="live-channels-filler-add"
                        disabled={!fillerPathDraft.trim()}
                        onClick={() => {
                          const path = fillerPathDraft.trim();
                          if (!path) return;
                          const next = [...fillerBinds, path];
                          updateLiveSettings({ filler_binds: next });
                          setFillerPathDraft?.("");
                          persistSettings({
                            live: { ...(settings.live || {}), filler_binds: next },
                          })
                            .then(() =>
                              setActionFeedback?.("live-channels",
                                "success",
                                "Filler path saved. Rescan filler so Live picks up the new folder.",
                              { block: "filler" },
                              ),
                            )
                            .catch((error: any) =>
                              setActionFeedback?.("live-channels", "error", (error as { message?: string }).message, { block: "filler" }),
                            );
                        }}
                      >
                        Add path
                      </button>
                      </div>
                    </div>
                    <div className="service-fields" data-testid="live-channels-schedule-settings">
                      <label>
                        Gap fill (minutes)
                        <input
                          type="number"
                          min={0}
                          max={30}
                          data-testid="live-channels-pad-flex"
                          value={padFlexDraft}
                          placeholder={String(
                            liveCraftOptions?.pad_flex_max_minutes ??
                              settings?.tunarr?.pad_flex_max_minutes ??
                              15,
                          )}
                          onChange={(event) => setPadFlexDraft?.(event.target.value)}
                        />
                      </label>
                      <label>
                        Exclusion collection name
                        <input
                          type="text"
                          data-testid="live-channels-exclusion-name"
                          value={exclusionNameDraft}
                          placeholder="NoLive"
                          onChange={(event) => setExclusionNameDraft?.(event.target.value)}
                        />
                      </label>
                      <label>
                        Preferred subtitle language
                        <input
                          type="text"
                          data-testid="live-channels-subtitle-lang-primary"
                          defaultValue={settings?.tunarr?.subtitle_language_primary || "en"}
                          placeholder="en"
                          maxLength={8}
                          name="subtitle_language_primary"
                        />
                      </label>
                      <label>
                        Fallback language (optional)
                        <input
                          type="text"
                          data-testid="live-channels-subtitle-lang-fallback"
                          defaultValue={settings?.tunarr?.subtitle_language_fallback || ""}
                          placeholder="es"
                          maxLength={8}
                          name="subtitle_language_fallback"
                        />
                      </label>
                      <label className="live-channels-checkbox">
                        <input
                          type="checkbox"
                          data-testid="live-channels-subtitles-default"
                          defaultChecked={Boolean(settings?.tunarr?.subtitles_enabled_default)}
                          name="subtitles_enabled_default"
                        />
                        New channels: show captions when available
                      </label>
                    </div>
                    <p className="wizard-note">
                      Language prefs guide “Ask Plex for subtitles” and the Live CC picker.
                      Projectionist never pulls from an outside subtitle marketplace — only Plex’s
                      own agents.
                    </p>
                    <div className="wizard-actions">
                      <button
                        type="button"
                        className="ghost"
                        data-testid="live-channels-save-schedule-settings"
                        disabled={liveLocked || liveBusy === "engine-settings"}
                        onClick={async () => {
                          setLiveBusy?.("engine-settings");
                          try {
                            const minutes = Number(padFlexDraft);
                            const root = document.querySelector(
                              '[data-testid="live-channels-schedule-settings"]',
                            );
                            const primary =
                              root?.querySelector('[name="subtitle_language_primary"]' as any)?.value ||
                              "en";
                            const fallback =
                              root?.querySelector('[name="subtitle_language_fallback"]' as any)?.value ||
                              "";
                            const captionsDefault = Boolean(
                              root?.querySelector('[name="subtitles_enabled_default"]' as any)?.checked,
                            );
                            const result = await patchLiveChannelsEngineSettings({
                              pad_flex_max_minutes: Number.isFinite(minutes) ? minutes : 15,
                              exclusion_collection_name: exclusionNameDraft || "NoLive",
                              auto_refresh_stations_after_sync: true,
                              subtitle_language_primary: primary,
                              subtitle_language_fallback: fallback,
                              subtitles_enabled_default: captionsDefault,
                            });
                            setPadFlexDraft?.(String(result.pad_flex_max_minutes ?? minutes));
                            setExclusionNameDraft?.(
                              result.exclusion_collection_name || exclusionNameDraft || "NoLive",
                            );
                            updateTunarrSettings({
                              pad_flex_max_minutes: result.pad_flex_max_minutes,
                              exclusion_collection_name: result.exclusion_collection_name,
                              auto_refresh_stations_after_sync:
                                result.auto_refresh_stations_after_sync,
                              subtitle_language_primary: result.subtitle_language_primary,
                              subtitle_language_fallback: result.subtitle_language_fallback,
                              subtitles_enabled_default: result.subtitles_enabled_default,
                            });
                            setActionFeedback?.(
                              "live-channels",
                              "success",
                              `Saved gap fill ${result.pad_flex_max_minutes}m · exclusion “${result.exclusion_collection_name}” · captions ${result.subtitle_language_primary || "en"}.`,
                              { block: "filler" },
                            );
                          } catch (error: unknown) {
                            setActionFeedback?.("live-channels", "error", (error as { message?: string }).message, {
                              block: "filler",
                            });
                          } finally {
                            setLiveBusy?.(null);
                          }
                        }}
                      >
                        {liveBusy === "engine-settings" ? "Saving…" : "Save gap fill, exclusion & captions"}
                      </button>
                    </div>
                  </div>

                  <MuzakFolderPanel
                    currentPath={settings?.tunarr?.muzak_folder || ""}
                    onSaved={(path) => updateTunarrSettings({ muzak_folder: path })}
                  />

                  <WeatherNarrationPanel />

                  <div
                    className={`service-card${
                      mappingOk ? " service-ok" : ""
                    }`}
                    data-testid="live-channels-plex-attach"
                  >
                    <div className="service-card-header">
                      <div className="service-card-title">
                        {!liveLaunched ? (
                          <p className="live-channels-step-label">
                            Step {(setupSteps as any).plex}
                          </p>
                        ) : null}
                        <h3>Plex Live TV</h3>
                      </div>
                    </div>
                    <p className="wizard-note" data-testid="live-channels-plex-writes">
                      Household Live plays in Projectionist. If you already use Plex Live TV with your
                      own tuner, that stays yours — Projectionist does not manage or attach it.
                    </p>
                  </div>

        </>
      ) : null}
      {panel === "station" ? (
        <>
                  {settingsStationId && stationCraftDraft ? (
                  <div
                    className="service-card live-station-settings-card"
                    data-testid="live-channels-station-settings-card"
                  >
                    <div className="service-card-header">
                      <div className="service-card-title">
                        <h3>
                          Channel settings
                          {settingsStation?.number != null ? ` · ${settingsStation.number}` : ""}
                          {settingsStation?.name ? ` · ${settingsStation.name}` : ""}
                        </h3>
                        {stationCraftDraft.collection_title ||
                        ["collection", "taste_cluster", "youth", "show"].includes(
                          String(stationCraftDraft.source || ""),
                        ) ? (
                          <p
                            className="live-station-source-meta"
                            data-testid={`live-channels-station-source-${settingsStationId}`}
                          >
                            {stationCraftDraft.source === "collection"
                              ? "Collection"
                              : stationCraftDraft.source === "taste_cluster"
                                ? "Taste"
                                : stationCraftDraft.source === "youth"
                                  ? "Youth safe"
                                  : stationCraftDraft.source === "show"
                                    ? "TV show"
                                    : "Collection"}
                            {stationCraftDraft.collection_title
                              ? ` · ${stationCraftDraft.collection_title}`
                              : ""}
                          </p>
                        ) : null}
                      </div>
                      <div className="service-card-actions">
                        <button
                          type="button"
                          className="ghost"
                          data-testid={`live-channels-delete-${settingsStationId}`}
                          disabled={liveLocked || !settingsStationId || liveBusy === `delete-${settingsStationId}`}
                          onClick={async () => {
                            if (!settingsStationId) return;
                            const label = `${settingsStation?.number != null ? `${settingsStation.number} · ` : ""}${settingsStation?.name || "station"}`;
                            if (
                              !(await confirm({
                                title: "Delete channel",
                                body: `Delete channel ${label}? This cannot be undone.`,
                                confirmLabel: "Delete",
                                danger: true,
                              }))
                            ) {
                              return;
                            }
                            setLiveBusy?.(`delete-${settingsStationId}`);
                            try {
                              await deleteLiveChannelsChannel(settingsStationId);
                              setActionFeedback?.("live-channels", "success", `Deleted ${settingsStation?.name || "station"}.`, { block: "stations" });
                              setStationSettingsOpen?.(null);
                              setStationCraftDraft?.(null);
                              setLiveChannelsStatus?.(await getLiveChannelsStatus());
                              setLiveCraftOptions?.(await getLiveChannelsCraftOptions());
                            } catch (error: unknown) {
                              setActionFeedback?.("live-channels", "error", (error as { message?: string }).message, { block: "stations" });
                            } finally {
                              setLiveBusy?.(null);
                            }
                          }}
                        >
                          {liveBusy === `delete-${settingsStationId}` ? "Deleting…" : "Delete"}
                        </button>
                        <button
                          type="button"
                          className="ghost"
                          data-testid="live-channels-settings-close"
                          onClick={() => {
                            setStationSettingsOpen?.(null);
                            setStationCraftDraft?.(null);
                          }}
                        >
                          Close
                        </button>
                      </div>
                    </div>
                    {renderLiveBlockAlert("stations")}
                    <div
                      className="live-channels-station-settings"
                      data-testid={`live-channels-station-settings-${settingsStationId}`}
                    >
                      <div className="live-station-primary-fields">
                        <label className="live-station-field">
                          <span className="live-station-field-label">Channel name</span>
                          <input
                            type="text"
                            maxLength={48}
                            data-testid={`live-channels-station-name-${settingsStationId}`}
                            value={stationCraftDraft.name || ""}
                            placeholder={settingsStation?.name || "Station"}
                            onChange={(event) =>
                              setStationCraftDraft?.((prev: any) => ({
                                ...prev,
                                name: event.target.value,
                              }))
                            }
                          />
                        </label>
                        <label className="live-station-field live-station-field-number">
                          <span className="live-station-field-label">Channel number</span>
                          <input
                            type="number"
                            min={1}
                            max={9999}
                            inputMode="numeric"
                            data-testid={`live-channels-station-number-${settingsStationId}`}
                            value={stationCraftDraft.number ?? ""}
                            onChange={(event) =>
                              setStationCraftDraft?.((prev: any) => ({ ...prev, number: event.target.value }))
                            }
                          />
                        </label>
                        {stationCraftDraft.source === "collection" || stationCraftDraft.collection_id ? (
                          <label className="live-station-field">
                            <span className="live-station-field-label">List or collection</span>
                            <select
                              data-testid={`live-channels-station-collection-${settingsStationId}`}
                              value={stationCraftDraft.collection_id || ""}
                              onChange={(event) => {
                                const match = (liveCraftOptions?.collections || []).find(
                                  (row: any) => row.id === event.target.value,
                                );
                                setStationCraftDraft?.((prev: any) => ({
                                  ...prev,
                                  collection_id: event.target.value,
                                  collection_title: match?.title || "",
                                }));
                              }}
                            >
                              {stationCraftDraft.collection_id &&
                              !(liveCraftOptions?.collections || []).some(
                                (row: any) => row.id === stationCraftDraft.collection_id,
                              ) ? (
                                <option value={stationCraftDraft.collection_id}>
                                  {stationCraftDraft.collection_title || "Current source"}
                                </option>
                              ) : null}
                              {groupLiveCollections(liveCraftOptions?.collections || []).map((group) => (
                                <optgroup key={group.id} label={group.label}>
                                  {group.rows.map((row: any) => (
                                    <option key={row.id} value={row.id}>
                                      {liveCollectionOptionLabel(row)}
                                    </option>
                                  ))}
                                </optgroup>
                              ))}
                            </select>
                          </label>
                        ) : null}
                        {stationCraftDraft.source === "collection" ||
                        stationCraftDraft.source === "show" ||
                        stationCraftDraft.collection_id ? (
                          <label className="live-station-field">
                            <span className="live-station-field-label">Plays</span>
                            <select
                              data-testid={`live-channels-station-mode-${settingsStationId}`}
                              value={stationCraftDraft.programming_mode || "sequential"}
                              onChange={(event) =>
                                setStationCraftDraft?.((prev: any) => ({
                                  ...prev,
                                  programming_mode: event.target.value,
                                }))
                              }
                            >
                              <option value="sequential">In order</option>
                              <option value="shuffle">Shuffled</option>
                            </select>
                          </label>
                        ) : null}
                        <div className="live-station-grid-2">
                          {stationCraftDraft.source === "motif" ||
                          stationCraftDraft.motif ||
                          (liveCraftOptions?.motifs || []).length ? (
                            <label className="live-station-field">
                              <span className="live-station-field-label">Motif</span>
                              <select
                                data-testid={`live-channels-station-motif-${settingsStationId}`}
                                value={stationCraftDraft.motif || ""}
                                onChange={(event) =>
                                  setStationCraftDraft?.((prev: any) => ({
                                    ...prev,
                                    motif: event.target.value,
                                  }))
                                }
                              >
                                <option value="">No motif</option>
                                {(liveCraftOptions?.motifs || []).map((motif: any) => (
                                  <option key={motif.value} value={motif.value}>
                                    {motif.label || motif.value}
                                  </option>
                                ))}
                                {stationCraftDraft.motif &&
                                !(liveCraftOptions?.motifs || []).some(
                                  (m: any) => m.value === stationCraftDraft.motif,
                                ) ? (
                                  <option value={stationCraftDraft.motif}>
                                    {stationCraftDraft.motif}
                                  </option>
                                ) : null}
                              </select>
                            </label>
                          ) : null}
                          <label className="live-station-field">
                            <span className="live-station-field-label">Media scope</span>
                            <select
                              data-testid={`live-channels-station-scope-${settingsStationId}`}
                              value={stationCraftDraft.media_scope || "both"}
                              onChange={(event) =>
                                setStationCraftDraft?.((prev: any) => ({
                                  ...prev,
                                  media_scope: event.target.value,
                                }))
                              }
                            >
                              <option value="tv">TV</option>
                              <option value="movies">Movies</option>
                              <option value="both">Both</option>
                            </select>
                          </label>
                        </div>
                      </div>

                      <div className="live-station-switch-block">
                        <SettingsToggle
                          testId={`live-channels-station-llm-fill-${settingsStationId}`}
                          id={`live-channels-station-llm-fill-input-${settingsStationId}`}
                          checked={Boolean(stationCraftDraft.llm_fill)}
                          disabled={
                            !householdLlmOn ||
                            !channelIsDefinedForLlmFill({
                              id: settingsStationId,
                              name: stationCraftDraft.name || settingsStation?.name,
                            })
                          }
                          label="Shape with the Curator"
                          help={
                            !householdLlmOn
                              ? "Turn on a household LLM first."
                              : "Opens Chat with this channel as context. The lineup still comes from the recipe above until the Curator programs channels."
                          }
                          onChange={(on) => {
                            setStationCraftDraft?.((prev: any) => ({
                              ...prev,
                              llm_fill: on,
                            }));
                          }}
                        />
                        {stationCraftDraft.llm_fill ? (
                          <div className="live-station-llm-actions">
                            <button
                              type="button"
                              className="ghost"
                              data-testid={`live-channels-station-llm-reopen-${settingsStationId}`}
                              onClick={async () => {
                                if (!settingsStationId) return;
                                const seed = buildLiveLlmFillSeed({
                                  id: settingsStationId,
                                  name: stationCraftDraft.name || settingsStation?.name,
                                  number: settingsStation?.number,
                                  motif: stationCraftDraft.motif,
                                  craft_filters: buildCraftFiltersPayload(stationCraftDraft),
                                  programming_mode: stationCraftDraft.programming_mode,
                                  media_scope: stationCraftDraft.media_scope,
                                  source: stationCraftDraft.source,
                                  programs: settingsStation?.programs,
                                  now: settingsStation?.now,
                                  next: settingsStation?.next,
                                  llm_fill_intent: stationCraftDraft.llm_fill_intent,
                                });
                                stashLiveLlmFillSeed(seed);
                                try {
                                  await patchLiveChannelsStationSettings(settingsStationId, {
                                    llm_fill: true,
                                    llm_fill_intent: stationCraftDraft.llm_fill_intent || "",
                                    media_scope: stationCraftDraft.media_scope || "both",
                                  });
                                } catch {
                                  // Still open Chat — owner can retry save.
                                }
                                navigate(liveLlmFillChatHref(settingsStationId));
                              }}
                            >
                              Set intent with curator
                            </button>
                            {llmFillCoverageNudge({
                              llm_fill: true,
                              llm_fill_intent: stationCraftDraft.llm_fill_intent,
                              programs: settingsStation?.programs,
                              now: settingsStation?.now,
                            }) ? (
                              <p
                                className="live-station-help"
                                data-testid={`live-channels-station-llm-coverage-${settingsStationId}`}
                              >
                                {llmFillCoverageNudge({
                                  llm_fill: true,
                                  llm_fill_intent: stationCraftDraft.llm_fill_intent,
                                  programs: settingsStation?.programs,
                                  now: settingsStation?.now,
                                })}
                              </p>
                            ) : null}
                          </div>
                        ) : null}
                      </div>

                      <details
                        className="live-channels-craft-filters"
                        data-testid={`live-channels-station-filters-${settingsStationId}`}
                        open={Boolean(
                          stationCraftDraft.genres?.[0] ||
                            stationCraftDraft.decade ||
                            stationCraftDraft.theme ||
                            stationCraftDraft.content_rating,
                        )}
                      >
                        <summary>Narrow the pool</summary>
                        <div className="live-channels-craft-filters-body">
                          <p className="live-station-help">
                            Additive filters (AND) saved on this channel — e.g. 1970s ∩ Horror.
                            Rebuild lineup applies them.
                          </p>
                          <div className="live-station-filters-grid">
                            <label className="live-station-field">
                              <span className="live-station-field-label">Genre</span>
                              <select
                                data-testid={`live-channels-station-genre-${settingsStationId}`}
                                value={stationCraftDraft.genres?.[0] || ""}
                                onChange={(event) =>
                                  setStationCraftDraft?.((prev: any) => ({
                                    ...prev,
                                    genres: event.target.value ? [event.target.value] : [],
                                  }))
                                }
                              >
                                <option value="">Any genre</option>
                                {(liveCraftOptions?.filter_options?.genres || []).map((row: any) => (
                                  <option key={row.value} value={row.value}>
                                    {row.label}
                                    {row.count ? ` (${row.count})` : ""}
                                  </option>
                                ))}
                              </select>
                            </label>
                            <label className="live-station-field">
                              <span className="live-station-field-label">Decade</span>
                              <select
                                data-testid={`live-channels-station-decade-${settingsStationId}`}
                                value={
                                  stationCraftDraft.decade === "" ||
                                  stationCraftDraft.decade == null
                                    ? ""
                                    : String(stationCraftDraft.decade)
                                }
                                onChange={(event) =>
                                  setStationCraftDraft?.((prev: any) => ({
                                    ...prev,
                                    decade: event.target.value,
                                  }))
                                }
                              >
                                <option value="">Any decade</option>
                                {(liveCraftOptions?.filter_options?.decades || []).map((row: any) => (
                                  <option key={row.value} value={String(row.value)}>
                                    {row.label}
                                    {row.count ? ` (${row.count})` : ""}
                                  </option>
                                ))}
                              </select>
                            </label>
                            <label className="live-station-field">
                              <span className="live-station-field-label">Theme</span>
                              <select
                                data-testid={`live-channels-station-theme-${settingsStationId}`}
                                value={stationCraftDraft.theme || ""}
                                onChange={(event) =>
                                  setStationCraftDraft?.((prev: any) => ({
                                    ...prev,
                                    theme: event.target.value,
                                  }))
                                }
                              >
                                <option value="">Any theme</option>
                                {(liveCraftOptions?.filter_options?.themes || []).map((row: any) => (
                                  <option key={row.value} value={row.value}>
                                    {row.label}
                                    {row.count ? ` (${row.count})` : ""}
                                  </option>
                                ))}
                              </select>
                            </label>
                            <label className="live-station-field">
                              <span className="live-station-field-label">Rating</span>
                              <select
                                data-testid={`live-channels-station-rating-${settingsStationId}`}
                                value={stationCraftDraft.content_rating || ""}
                                onChange={(event) =>
                                  setStationCraftDraft?.((prev: any) => ({
                                    ...prev,
                                    content_rating: event.target.value,
                                  }))
                                }
                              >
                                <option value="">Any rating</option>
                                {(liveCraftOptions?.filter_options?.content_ratings || []).map(
                                  (row: any) => (
                                    <option key={row.value} value={row.value}>
                                      {row.label}
                                      {row.count ? ` (${row.count})` : ""}
                                    </option>
                                  ),
                                )}
                              </select>
                            </label>
                          </div>
                        </div>
                      </details>

                      <QueuePadControl
                        value={stationCraftDraft}
                        onChange={(next) =>
                          setStationCraftDraft?.((prev: any) => ({ ...prev, ...next }))
                        }
                        testIdPrefix={`live-channels-station-queue-pad-${settingsStationId}`}
                      />

                      <div className="live-station-switch-block">
                        <SettingsToggle
                          testId={`live-channels-station-youth-${settingsStationId}`}
                          id={`live-channels-station-youth-input-${settingsStationId}`}
                          checked={Boolean(stationCraftDraft.youth_safe)}
                          label="Youth-safe channel"
                          help="Shown to youth accounts. Each programme still has to pass the household's youth rating limit."
                          onChange={(checked) =>
                            setStationCraftDraft?.((prev: any) => ({ ...prev, youth_safe: checked }))
                          }
                        />
                      </div>

                      <div className="live-station-switch-block">
                        <SettingsToggle
                          testId={`live-channels-station-captions-${settingsStationId}`}
                          id={`live-channels-station-captions-input-${settingsStationId}`}
                          checked={Boolean(stationCraftDraft.subtitles_enabled)}
                          label="Show captions when the channel has them"
                          help="Captions still depend on the Live encode or a Plex-backed track for the title on air."
                          onChange={(checked) =>
                            setStationCraftDraft?.((prev: any) => ({
                              ...prev,
                              subtitles_enabled: checked,
                            }))
                          }
                        />
                      </div>

                      <div className="live-station-footer">
                        <div className="live-station-actions">
                          <button
                            type="button"
                            className="ghost"
                            data-testid={`live-channels-station-save-${settingsStationId}`}
                            disabled={liveLocked || !settingsStationId || liveBusy === `settings-${settingsStationId}`}
                            onClick={async () => {
                              if (!settingsStationId || !stationCraftDraft) return;
                              setLiveBusy?.(`settings-${settingsStationId}`);
                              try {
                                const nextName = String(stationCraftDraft.name || "").trim();
                                if (!nextName) {
                                  setActionFeedback?.(
                                    "live-channels",
                                    "error",
                                    "Station name cannot be empty.",
                                    { block: "stations" },
                                  );
                                  return;
                                }
                                const result = await patchLiveChannelsStationSettings(settingsStationId, {
                                  name: nextName,
                                  media_scope: stationCraftDraft.media_scope || "both",
                                  subtitles_enabled: Boolean(stationCraftDraft.subtitles_enabled),
                                  motif: stationCraftDraft.motif || "",
                                  cluster_tag: stationCraftDraft.cluster_tag || "",
                                  craft_filters: buildCraftFiltersPayload(stationCraftDraft),
                                  queue_pad: queuePadPayload(stationCraftDraft),
                                  llm_fill: Boolean(stationCraftDraft.llm_fill),
                                  llm_fill_intent: stationCraftDraft.llm_fill_intent || "",
                                  ...stationIdentityPatch(stationCraftDraft, settingsStation),
                                });
                                setActionFeedback?.(
                                  "live-channels",
                                  "success",
                                  result.message || "Station craft saved. Refill to apply the lineup.",
                                  { block: "stations" },
                                );
                                setLiveChannelsStatus?.(await getLiveChannelsStatus());
                              } catch (error: unknown) {
                                setActionFeedback?.("live-channels", "error", (error as { message?: string }).message, {
                                  block: "stations",
                                });
                              } finally {
                                setLiveBusy?.(null);
                              }
                            }}
                          >
                            {liveBusy === `settings-${settingsStationId}` ? "Saving…" : "Save changes"}
                          </button>
                          <button
                            type="button"
                            className="primary"
                            data-testid={`live-channels-station-refill-cta-${settingsStationId}`}
                            disabled={liveLocked || !settingsStationId || liveBusy === `refill-${settingsStationId}`}
                            onClick={() => refillStation(settingsStationId, settingsStation?.name)}
                          >
                            {liveBusy === `refill-${settingsStationId}` ? "Rebuilding…" : "Rebuild lineup"}
                          </button>
                        </div>
                        <p className="live-station-help">
                          Save updates the channel recipe only. Rebuild lineup applies those filters
                          — empty when nothing matches, never the whole library.
                        </p>
                      </div>
                    </div>
                  </div>
                  ) : null}
        </>
      ) : null}
      {modal}
    </div>
  );
}
