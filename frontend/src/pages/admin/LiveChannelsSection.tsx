import { useState } from "react";
import { useSearchParams } from "react-router-dom";
import LiveAntennaSection from "./LiveAntennaSection";
import StatusPill from "../../components/kit/StatusPill";
import SettingsToggle from "../../components/settings/SettingsToggle";
import { useConfirmModal } from "../../hooks/useConfirmModal";
import useLiveChannelsAdmin, { type LiveChannelsAdminArgs } from "../../hooks/useLiveChannelsAdmin";
import { getLiveChannelsStatus, refillAllLiveChannels, refillLiveChannelsChannel } from "../../api/client";
import { buildCraftFiltersPayload, craftDraftFromStation } from "../../lib/liveChannelsCraft.js";
import { ownerLiveText } from "../../lib/liveChannelsOwnerCopy.js";
import LiveChannelsAdvanced from "./LiveChannelsAdvanced";
import LiveChannelsStudio from "./LiveChannelsStudio";
import LiveStudioBoard from "./liveStudio/LiveStudioBoard";

export { buildCraftFiltersPayload, craftDraftFromStation };
export { LiveJobRail, LiveReadyBadge, LiveStatusCheck, isLiveChannelsLaunched } from "./LiveChannelsParts";

type SettingsBag = {
  tunarr?: Record<string, unknown>;
  live?: Record<string, unknown>;
  features?: Record<string, unknown>;
  [key: string]: unknown;
};

type PersistSettings = (patch: Record<string, unknown>) => Promise<unknown> | unknown;

type LiveAdminShared = {
  settings?: SettingsBag;
  persistSettings?: PersistSettings;
  updateTunarrSettings?: (patch: Record<string, unknown>) => void;
  updateLiveSettings?: (patch: Record<string, unknown>) => void;
  updateFeatureFlags?: (patch: Record<string, unknown>) => void;
  setSettings?: (next: unknown) => void;
} & Record<string, unknown>;

function builtFromLabel(ch: Record<string, unknown>): string {
  const kind = String(ch.kind || ch.source_kind || ch.craft_kind || "").toLowerCase();
  if (ch.collection_title) return `Collection · ${String(ch.collection_title)}`;
  if (ch.show_title) return `Show · ${String(ch.show_title)}`;
  if (ch.motif) return `Mood · ${String(ch.motif)}`;
  if (ch.source_summary) return String(ch.source_summary);
  if (kind) return kind.charAt(0).toUpperCase() + kind.slice(1);
  return "Curated lineup";
}

function nowPlayingLabel(ch: Record<string, unknown>): string {
  const np = ch.now_playing as Record<string, unknown> | undefined;
  if (np?.title) return String(np.title);
  if (ch.current_title) return String(ch.current_title);
  if (ch.next_title) return `Up next: ${String(ch.next_title)}`;
  return "On air";
}

function channelHealth(ch: Record<string, unknown>): { tone: "ok" | "warn"; label: string } {
  const state = String(ch.health || ch.state || "").toLowerCase();
  const count = Number(ch.program_count ?? ch.item_count ?? 1);
  if (state === "thin" || state === "empty" || state === "error" || (Number.isFinite(count) && count <= 0)) {
    return { tone: "warn", label: "Thin" };
  }
  return { tone: "ok", label: "On air" };
}

/**
 * Admin → Live Channels. Board summary (channels table + Filler/Schedule cards)
 * above the full LiveChannelsStudio; "New channel" and "Edit" jump straight
 * into the studio workspace.
 */
type LiveAdminTab = "channels" | "antenna";

/**
 * Admin · Live. With Live Antenna on (`features.live_ota_enabled`), an Antenna tab sits
 * beside Channels (design/specs/live-antenna.md); otherwise the page is unchanged.
 */
export default function LiveChannelsSection(shared: LiveAdminShared) {
  const antennaOn = Boolean((shared.settings as any)?.features?.live_ota_enabled);
  const [searchParams, setSearchParams] = useSearchParams();
  const tab: LiveAdminTab = antennaOn && searchParams.get("tab") === "antenna" ? "antenna" : "channels";
  if (!antennaOn)
    return (
      <>
        <AntennaSwitch {...shared} />
        <LiveChannelsTab {...shared} />
      </>
    );
  const pick = (next: LiveAdminTab) =>
    setSearchParams(
      (prev) => {
        const params = new URLSearchParams(prev);
        if (next === "antenna") params.set("tab", "antenna");
        else params.delete("tab");
        return params;
      },
      { replace: true },
    );
  return (
    <>
      <div className="lls-ptabs ant-tabs" role="tablist" aria-label="Live">
        <button
          type="button"
          role="tab"
          aria-selected={tab === "channels"}
          className={`lls-ptab${tab === "channels" ? " is-on" : ""}`}
          data-testid="admin-live-tab-channels"
          onClick={() => pick("channels")}
        >
          Channels
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={tab === "antenna"}
          className={`lls-ptab${tab === "antenna" ? " is-on" : ""}`}
          data-testid="admin-live-tab-antenna"
          onClick={() => pick("antenna")}
        >
          Antenna
        </button>
      </div>
      {tab === "antenna" ? (
        <>
          <AntennaSwitch {...shared} />
          <LiveAntennaSection />
        </>
      ) : (
        <LiveChannelsTab {...shared} />
      )}
    </>
  );
}

/** The owner's switch for `features.live_ota_enabled`: off hides every antenna row, the filter and this tab. */
function AntennaSwitch(shared: LiveAdminShared) {
  const { confirm, modal } = useConfirmModal();
  const settings = (shared.settings || {}) as { features?: Record<string, unknown> };
  const on = Boolean(settings.features?.live_ota_enabled);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function toggle(next: boolean) {
    if (
      !next &&
      !(await confirm({
        title: "Turn off Antenna",
        body: "Antenna channels leave the Live guide for everyone and anyone watching one is stopped. Your tuners, lineup and names are kept.",
        confirmLabel: "Turn off",
        danger: true,
      }))
    ) {
      return;
    }
    setBusy(true);
    setError("");
    shared.updateFeatureFlags?.({ live_ota_enabled: next });
    try {
      await shared.persistSettings?.({ features: { ...(settings.features || {}), live_ota_enabled: next } });
    } catch (err) {
      shared.updateFeatureFlags?.({ live_ota_enabled: !next });
      setError((err as { message?: string }).message || "Couldn't save.");
    } finally {
      setBusy(false);
    }
  }
  return (
    <div className="lls-card ant-switch-card" data-testid="admin-antenna-switch">
      <div className="lls-row">
        <div className="lls-row-copy">
          <div className="lls-row-title">Antenna channels</div>
          <div className="lls-row-desc">
            {on
              ? "Over-the-air channels from your tuner are in the Live guide."
              : "Put over-the-air channels from an HDHomeRun tuner in the Live guide, beside your Projectionist channels."}
          </div>
          {error ? (
            <div className="lls-row-desc" role="alert">
              {error}
            </div>
          ) : null}
        </div>
        <label className="settings-switch">
          <input
            type="checkbox"
            role="switch"
            checked={on}
            disabled={busy}
            aria-label="Antenna channels in Live"
            data-testid="admin-antenna-switch-input"
            onChange={(event) => void toggle(event.target.checked)}
          />
          <span className="settings-switch-track" aria-hidden="true" />
        </label>
      </div>
      {modal}
    </div>
  );
}

/** With Live Studio on (`features.live_studio`), the Board replaces the channel table. */
function LiveChannelsTab(shared: LiveAdminShared) {
  if (shared.settings?.features?.live_studio) return <LiveStudioBoard />;
  return <ClassicLiveChannelsTab {...shared} />;
}

function ClassicLiveChannelsTab(shared: LiveAdminShared) {
  const { confirm, modal } = useConfirmModal();
  const live = useLiveChannelsAdmin({
    settings: shared.settings,
    persistSettings: shared.persistSettings,
    updateTunarrSettings: shared.updateTunarrSettings,
    updateFeatureFlags: shared.updateFeatureFlags,
    setSettings: shared.setSettings as LiveChannelsAdminArgs["setSettings"],
    confirm,
  });
  const props = {
    ...shared,
    ...live,
    setActionFeedback: live.setActionFeedback,
    clearActionFeedback: live.clearActionFeedback,
  };
  const {
    liveChannelsStatus,
    setLiveChannelsStatus,
    stationSettingsOpen,
    setStationSettingsOpen,
    setLiveChannelsTab,
    liveBusy,
    setLiveBusy,
    setActionFeedback,
  } = props;
  const [stationCraftDraft, setStationCraftDraft] = useState<any | null>(null);

  const channels: Array<Record<string, unknown>> = Array.isArray(liveChannelsStatus?.channels)
    ? liveChannelsStatus.channels
    : [];
  const fillerFolders = fillerFolderNames(shared.settings?.live?.filler_binds);
  const padMinutes = Math.max(0, Number(shared.settings?.tunarr?.pad_flex_max_minutes ?? 0) || 0);
  const refreshAfterSync = shared.settings?.tunarr?.auto_refresh_stations_after_sync !== false;
  const youthSafeCount = channels.filter((c) => Boolean(c.youth_safe)).length;
  const youthMax = String(props.liveCraftOptions?.youth_max_rating || "PG-13");

  function scrollToStudio() {
    const el = document.getElementById("live-studio-workspace");
    if (el && typeof el.scrollIntoView === "function") {
      el.scrollIntoView({ behavior: "smooth", block: "start" });
    }
  }

  function openStationSettings(channelId: any) {
    if (stationSettingsOpen === channelId) {
      setStationSettingsOpen(null);
      setStationCraftDraft(null);
      return;
    }
    const row =
      (liveChannelsStatus?.channels || []).find((c: any) => (c.id || c.channel_id) === channelId) || {
        id: channelId,
      };
    setStationCraftDraft(craftDraftFromStation(row));
    setStationSettingsOpen(channelId);
    setLiveChannelsTab("stations");
  }

  async function refillStation(channelId: any, name: any) {
    if (!channelId) return;
    if (
      !(await confirm({
        title: "Rebuild lineup",
        body: `Rebuild the lineup for ${name || "this channel"}?`,
        confirmLabel: "Rebuild",
      }))
    ) {
      return;
    }
    const block = stationSettingsOpen === channelId ? "stations" : "board";
    setLiveBusy(`refill-${channelId}`);
    try {
      const result = await refillLiveChannelsChannel(channelId);
      setActionFeedback(
        "live-channels",
        result.ok ? "success" : "error",
        ownerLiveText(result.note) || "Lineup rebuilt.",
        { block },
      );
      setLiveChannelsStatus(await getLiveChannelsStatus());
    } catch (error: unknown) {
      setActionFeedback("live-channels", "error", ownerLiveText((error as { message?: string }).message), {
        block,
      });
    } finally {
      setLiveBusy(null);
    }
  }

  async function handleRebuildAll() {
    if (channels.length === 0) {
      setLiveChannelsTab("create");
      scrollToStudio();
      return;
    }
    const count = channels.length;
    if (
      !(await confirm({
        title: "Rebuild all channels",
        body: `Rebuild the lineup for all ${count} ${count === 1 ? "channel" : "channels"}? Anyone watching keeps watching; new picks start at the next programme.`,
        confirmLabel: "Rebuild all",
      }))
    ) {
      return;
    }
    setLiveBusy("refill-all");
    try {
      const result = await refillAllLiveChannels();
      const failed = (result.errors || []).length;
      setActionFeedback(
        "live-channels",
        failed ? "error" : "success",
        failed
          ? `${result.message} ${failed} couldn't rebuild; open each one to see why.`
          : result.message || "Every channel rebuilt.",
        { block: "board" },
      );
      setLiveChannelsStatus(await getLiveChannelsStatus());
    } catch (error: unknown) {
      setActionFeedback("live-channels", "error", ownerLiveText((error as { message?: string }).message), {
        block: "board",
      });
    } finally {
      setLiveBusy(null);
    }
  }

  async function setRefreshAfterSync(on: boolean) {
    const tunarr = { ...(shared.settings?.tunarr || {}), auto_refresh_stations_after_sync: on };
    shared.updateTunarrSettings?.({ auto_refresh_stations_after_sync: on });
    try {
      await shared.persistSettings?.({ tunarr });
    } catch (error: unknown) {
      shared.updateTunarrSettings?.({ auto_refresh_stations_after_sync: !on });
      setActionFeedback("live-channels", "error", ownerLiveText((error as { message?: string }).message), {
        block: "board",
      });
    }
  }

  function handleOpenNewChannel() {
    setLiveChannelsTab("create");
    scrollToStudio();
  }

  function handleEditFromTable(channelId: unknown) {
    openStationSettings(channelId);
    scrollToStudio();
  }

  function handleOpenSetup() {
    setLiveChannelsTab("setup");
    scrollToStudio();
  }

  const advancedProps = { ...props, stationCraftDraft, setStationCraftDraft, refillStation };
  const liveEnabled = Boolean(shared.settings?.features?.live_channels_enabled ?? liveChannelsStatus?.enabled);

  return (
    <>
      {liveEnabled ? (
        <div className="lls-board-summary" data-testid="live-board-summary">
          <div className="lls-top-bar">
            <button
              type="button"
              className="ghost"
              data-testid="live-board-rebuild"
              disabled={Boolean(liveBusy)}
              onClick={handleRebuildAll}
            >
              {liveBusy === "refill-all" ? "Rebuilding…" : "Rebuild all"}
            </button>
            <button
              type="button"
              className="primary"
              data-testid="live-board-new-channel"
              onClick={handleOpenNewChannel}
            >
              New channel
            </button>
          </div>
          {props.renderLiveBlockAlert?.("board")}

          <section className="lls-card lls-card-mb" data-testid="live-channels-board-table">
            <div className="lls-tbl-wrap">
              <table className="lls-tbl">
                <thead>
                  <tr>
                    <th style={{ width: 64 }} aria-label="Channel number" />
                    <th>Channel</th>
                    <th>Built from</th>
                    <th>Now</th>
                    <th>Health</th>
                    <th aria-label="Actions" />
                  </tr>
                </thead>
                <tbody>
                  {channels.length === 0 ? (
                    <tr>
                      <td colSpan={6} className="lls-muted">
                        No channels on air yet. Select &ldquo;New channel&rdquo; to build the first one.
                      </td>
                    </tr>
                  ) : (
                    channels.map((ch, idx) => {
                      const id = String(ch.id || ch.channel_id || idx);
                      const num = ch.number != null ? String(ch.number) : String(idx + 1);
                      const name = String(ch.name || ch.title || `Channel ${num}`);
                      const health = channelHealth(ch);
                      return (
                        <tr key={id} data-testid={`live-board-row-${id}`}>
                          <td>
                            <span className="lls-chn">{num}</span>
                          </td>
                          <td>
                            <strong>{name}</strong>
                          </td>
                          <td className="lls-muted">{builtFromLabel(ch)}</td>
                          <td className="lls-muted">{nowPlayingLabel(ch)}</td>
                          <td>
                            <StatusPill tone={health.tone}>{health.label}</StatusPill>
                          </td>
                          <td>
                            <button
                              type="button"
                              className="ghost"
                              data-testid={`live-board-edit-${id}`}
                              onClick={() => handleEditFromTable(id)}
                            >
                              Edit
                            </button>
                          </td>
                        </tr>
                      );
                    })
                  )}
                </tbody>
              </table>
            </div>
          </section>

          <div className="lls-g2 lls-card-mb" data-testid="live-board-cards">
            <section className="lls-card">
              <h3 className="lls-ch">Filler</h3>
              <div className="lls-row">
                <div className="lls-row-copy">
                  <p className="lls-row-title">Filler between programmes</p>
                  <p className="lls-row-desc" data-testid="live-board-filler-folders">
                    {fillerFolders.length > 0
                      ? fillerFolders.join(", ")
                      : "No filler folders yet. Add a folder of short clips, trailers and bumpers."}
                  </p>
                </div>
                <div className="lls-row-actions">
                  <button
                    type="button"
                    className="ghost"
                    data-testid="live-board-filler-open"
                    onClick={handleOpenSetup}
                  >
                    {fillerFolders.length > 0 ? "Change" : "Add folder"}
                  </button>
                </div>
              </div>
              <div className="lls-row">
                <div className="lls-row-copy">
                  <p className="lls-row-title">Breaks between programmes</p>
                  <p className="lls-row-desc" data-testid="live-board-padding">
                    {padMinutes > 0
                      ? `Programmes start on the clock; filler covers gaps of up to ${padMinutes} min.`
                      : "Programmes run back to back."}
                  </p>
                </div>
                <div className="lls-row-actions">
                  <StatusPill tone={padMinutes > 0 ? "ok" : "mut"}>{padMinutes > 0 ? "On" : "Off"}</StatusPill>
                </div>
              </div>
            </section>

            <section className="lls-card">
              <h3 className="lls-ch">Schedule</h3>
              <div className="lls-row" data-testid="live-board-refresh-after-sync">
                <SettingsToggle
                  testId="live-board-refresh-after-sync-toggle"
                  id="live-board-refresh-after-sync-input"
                  checked={refreshAfterSync}
                  label="Restock after each library sync"
                  help="New arrivals join their channels after every sync, and the guide is kept a week ahead."
                  onChange={(on) => void setRefreshAfterSync(on)}
                />
              </div>
              <div className="lls-row">
                <div className="lls-row-copy">
                  <p className="lls-row-title">Youth-safe channels</p>
                  <p className="lls-row-desc" data-testid="live-board-youth">
                    {`Youth accounts only see programmes rated ${youthMax} or lower. `}
                    {youthSafeCount > 0
                      ? `${youthSafeCount} ${youthSafeCount === 1 ? "channel is" : "channels are"} marked youth-safe.`
                      : "Mark a channel youth-safe in its settings."}
                  </p>
                </div>
              </div>
            </section>
          </div>
        </div>
      ) : null}

      <div id="live-studio-workspace">
        <LiveChannelsStudio
          {...props}
          openStationSettings={openStationSettings}
          refillStation={refillStation}
          stationSettings={<LiveChannelsAdvanced {...advancedProps} panel="station" />}
          advancedSetup={<LiveChannelsAdvanced {...advancedProps} panel="setup" />}
        />
      </div>
      {modal}
    </>
  );
}


/** Folder names from ``live.filler_binds`` entries (``host:container[:ro]`` or a bare host path). */
export function fillerFolderNames(binds: unknown): string[] {
  if (!Array.isArray(binds)) return [];
  return binds
    .map((raw) => {
      const host = String(raw || "").split(":")[0].replace(/\/+$/, "");
      return host.split("/").filter(Boolean).pop() || "";
    })
    .filter(Boolean);
}
