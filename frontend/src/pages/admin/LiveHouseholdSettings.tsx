import { PrerollLiveCard } from "../../components/settings/PrerollAdminCards";
import SectionHelp from "../../components/SectionHelp";
import { patchLiveChannelsEngineSettings, postLiveChannelsPreflight } from "../../api/client";
import { liveSetupStepNumbers } from "../../lib/liveChannelsCopy.js";
import { isLiveMutatingDisabled } from "../../lib/liveChannelsJob.js";
import { useEffect, useState } from "react";
import { useConfirmModal } from "../../hooks/useConfirmModal";
import { LiveJobRail, LiveReadyBadge, LiveStatusCheck } from "./LiveChannelsParts";

/**
 * Filler & station IDs: ready check, filler folders and rescan, gap fill,
 * caption defaults, Before films on Live, and the Plex note.
 * Per-channel station IDs live in the Studio (liveStudio/).
 */

/** Props for LiveHouseholdSettings. */
type LiveHouseholdSettingsProps = { [key: string]: any }; // Admin section bags until Wave 4

export default function LiveHouseholdSettings({
  settings,
  persistSettings,
  updateTunarrSettings,
  updateLiveSettings,
  setActionFeedback,
  liveChannelsStatus,
  livePreflight,
  setLivePreflight,
  liveCraftOptions,
  fillerPathDraft,
  setFillerPathDraft,
  padFlexDraft,
  setPadFlexDraft,
  exclusionNameDraft,
  setExclusionNameDraft,
  liveBusy,
  setLiveBusy,
  fillerBinds,
  renderLiveBlockAlert,
  renderContinuityProgress,
  startBroadcastEngine,
  runContinuityJob,
}: LiveHouseholdSettingsProps) {
  void startBroadcastEngine;
  const { confirm, modal } = useConfirmModal();
  const liveLaunched = true;
  const effectiveLiveTab = "setup";
  const [autoRefresh, setAutoRefresh] = useState(
    settings?.tunarr?.auto_refresh_stations_after_sync !== false,
  );
  useEffect(() => {
    setAutoRefresh(settings?.tunarr?.auto_refresh_stations_after_sync !== false);
  }, [settings?.tunarr?.auto_refresh_stations_after_sync]);
  const setupSteps = liveSetupStepNumbers({
    dockerOrchestration: false,
  });
  const liveJob = liveChannelsStatus?.job;
  const liveLocked = isLiveMutatingDisabled(liveJob, liveBusy);
  const mappingOk = Boolean(liveChannelsStatus?.guide_index?.plex_livetv?.mapping_ok);

  return (
    <div className="live-studio-advanced-body" data-testid="live-household-settings">
      <PrerollLiveCard />
      <LiveJobRail job={liveJob} />
      {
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
                <h3>Ready check</h3>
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
                      setActionFeedback?.(
                        "live-channels",
                        result.ready ? "success" : "error",
                        result.summary || "Ready check finished.",
                        { block: "preflight", details: hardFails },
                      );
                    } catch (error: unknown) {
                      setActionFeedback?.(
                        "live-channels",
                        "error",
                        (error as { message?: string }).message,
                        { block: "preflight" },
                      );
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
              <p className="wizard-note">Looks for free disk and a reachable Plex library.</p>
            )}
          </div>

          <div
            className={`service-card${liveChannelsStatus?.continuity?.ok ? " service-ok" : ""}`}
            data-testid="live-channels-filler-paths"
          >
            <div className="service-card-header">
              <div className="service-card-title">
                {!liveLaunched ? (
                  <p className="live-channels-step-label">Step {(setupSteps as any).breaks}</p>
                ) : null}
                <h3>
                  Filler between shows{" "}
                  <SectionHelp glossaryKey="Filler programming paths" testId="live-breaks-help" />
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
                        body: "Rescan filler and repair continuity? This remounts filler paths if needed, force-scans the local filler library, attaches the shared list, and warms streams. Active Live TV sessions may briefly drop while the broadcast restarts.",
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
              Commercial-cut shows often need a few minutes of bumpers between episodes. Add the
              folders of trailers / shorts that Projectionist plays between programs; each folder
              must be mounted into the Projectionist container. Gap fill caps pads toward :00/:30 (0
              = back-to-back). Exclusion skips a named Plex collection (default NoLive) during
              channel fill.
            </p>
            {!liveLaunched || effectiveLiveTab === "setup" ? renderContinuityProgress() : null}
            {renderLiveBlockAlert("filler")}
            <ul className="live-channels-check-list" data-testid="live-channels-continuity-checks">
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
                        setActionFeedback?.(
                          "live-channels",
                          "error",
                          (error as { message?: string }).message,
                          { block: "filler" },
                        ),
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
                        setActionFeedback?.(
                          "live-channels",
                          "success",
                          "Filler path saved. Rescan filler so Live picks up the new folder.",
                          { block: "filler" },
                        ),
                      )
                      .catch((error: any) =>
                        setActionFeedback?.(
                          "live-channels",
                          "error",
                          (error as { message?: string }).message,
                          { block: "filler" },
                        ),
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
                Skip titles in this collection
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
              <label className="live-channels-checkbox">
                <input
                  type="checkbox"
                  data-testid="live-channels-auto-refresh"
                  checked={autoRefresh}
                  onChange={(event) => setAutoRefresh(event.target.checked)}
                />
                Rebuild channels after a library sync
              </label>
            </div>
            <p className="wizard-note">
              Language prefs guide “Ask Plex for subtitles” and the Live CC picker. Projectionist
              never pulls from an outside subtitle marketplace — only Plex’s own agents.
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
                      auto_refresh_stations_after_sync: autoRefresh,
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
                      auto_refresh_stations_after_sync: result.auto_refresh_stations_after_sync,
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
                    setActionFeedback?.(
                      "live-channels",
                      "error",
                      (error as { message?: string }).message,
                      {
                        block: "filler",
                      },
                    );
                  } finally {
                    setLiveBusy?.(null);
                  }
                }}
              >
                {liveBusy === "engine-settings" ? "Saving…" : "Save gap fill, skip list & captions"}
              </button>
            </div>
          </div>

          <div
            className={`service-card${mappingOk ? " service-ok" : ""}`}
            data-testid="live-channels-plex-attach"
          >
            <div className="service-card-header">
              <div className="service-card-title">
                {!liveLaunched ? (
                  <p className="live-channels-step-label">Step {(setupSteps as any).plex}</p>
                ) : null}
                <h3>Plex Live TV</h3>
              </div>
            </div>
            <p className="wizard-note" data-testid="live-channels-plex-writes">
              Household Live plays in Projectionist. If you already use Plex Live TV with your own
              tuner, that stays yours — Projectionist does not manage or attach it.
            </p>
          </div>
        </>
      }
      {modal}
    </div>
  );
}
