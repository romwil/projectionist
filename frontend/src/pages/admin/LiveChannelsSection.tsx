import { useState } from "react";
import { useSearchParams } from "react-router-dom";
import LiveAntennaSection from "./LiveAntennaSection";
import { useConfirmModal } from "../../hooks/useConfirmModal";
import useLiveChannelsAdmin, { type LiveChannelsAdminArgs } from "../../hooks/useLiveChannelsAdmin";
import { buildCraftFiltersPayload, craftDraftFromStation } from "../../lib/liveChannelsCraft.js";
import LiveHouseholdSettings from "./LiveHouseholdSettings";
import LiveStudioBoard from "./liveStudio/LiveStudioBoard";
import { importStudioChannels } from "../../api/liveStudio";

export { buildCraftFiltersPayload, craftDraftFromStation };
export {
  LiveJobRail,
  LiveReadyBadge,
  LiveStatusCheck,
  isLiveChannelsLaunched,
} from "./LiveChannelsParts";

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

type LiveAdminTab = "channels" | "antenna";

/**
 * Admin · Live. With Live Antenna on (`features.live_ota_enabled`), an Antenna tab sits
 * beside Channels (design/specs/live-antenna.md); otherwise the page is unchanged.
 */
export default function LiveChannelsSection(shared: LiveAdminShared) {
  const antennaOn = Boolean((shared.settings as any)?.features?.live_ota_enabled);
  const [searchParams, setSearchParams] = useSearchParams();
  const tab: LiveAdminTab =
    antennaOn && searchParams.get("tab") === "antenna" ? "antenna" : "channels";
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
      await shared.persistSettings?.({
        features: { ...(settings.features || {}), live_ota_enabled: next },
      });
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

/**
 * Live → Channels. With Live Studio on (`features.live_studio`) the Board is the channel list and
 * each channel opens in the Studio; household settings sit below it. Off, one switch turns it on
 * (today's lineup is imported, same numbers and names; turning it off again is the rollback).
 */
function LiveChannelsTab(shared: LiveAdminShared) {
  const on = Boolean(shared.settings?.features?.live_studio);
  return (
    <>
      {on ? <LiveStudioBoard /> : <StudioSwitch {...shared} />}
      <HouseholdLiveSettings {...shared} />
    </>
  );
}

function StudioSwitch(shared: LiveAdminShared) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const features = (shared.settings?.features || {}) as Record<string, unknown>;
  async function turnOn() {
    setBusy(true);
    setError("");
    shared.updateFeatureFlags?.({ live_studio: true });
    try {
      await shared.persistSettings?.({ features: { ...features, live_studio: true } });
      await importStudioChannels();
    } catch (err) {
      shared.updateFeatureFlags?.({ live_studio: false });
      setError((err as { message?: string }).message || "Couldn't turn on Live Studio.");
    } finally {
      setBusy(false);
    }
  }
  return (
    <div className="lls-card lls-card-mb" data-testid="live-studio-switch">
      <div className="lls-row">
        <div className="lls-row-copy">
          <div className="lls-row-title">Live Studio</div>
          <div className="lls-row-desc">
            Program each channel with sources, a weekly schedule and a programme you can edit. Your
            channels come across with the same numbers and names.
          </div>
          {error ? (
            <div className="lls-row-desc" role="alert">
              {error}
            </div>
          ) : null}
        </div>
        <button
          type="button"
          className="btn btn-primary"
          disabled={busy}
          data-testid="live-studio-switch-on"
          onClick={() => void turnOn()}
        >
          {busy ? "Turning on…" : "Turn on Live Studio"}
        </button>
      </div>
    </div>
  );
}

function HouseholdLiveSettings(shared: LiveAdminShared) {
  const { confirm, modal } = useConfirmModal();
  const [open, setOpen] = useState(false);
  const live = useLiveChannelsAdmin({
    settings: shared.settings,
    persistSettings: shared.persistSettings,
    updateTunarrSettings: shared.updateTunarrSettings,
    updateFeatureFlags: shared.updateFeatureFlags,
    setSettings: shared.setSettings as LiveChannelsAdminArgs["setSettings"],
    confirm,
  });
  return (
    <section className="lls-card lls-card-mb" data-testid="live-household">
      <button
        type="button"
        className="lls-row live-household-toggle"
        aria-expanded={open}
        data-testid="live-household-toggle"
        onClick={() => setOpen((v) => !v)}
      >
        <span className="lls-row-copy">
          <span className="lls-row-title">Household Live settings</span>
          <span className="lls-row-desc">
            Filler folders, the ready check, captions, and the Weather channel’s voice and music.
          </span>
        </span>
        <span className="material-symbols-outlined" aria-hidden="true">
          {open ? "expand_less" : "expand_more"}
        </span>
      </button>
      {open ? <LiveHouseholdSettings {...shared} {...live} /> : null}
      {modal}
    </section>
  );
}

/** Folder names from ``live.filler_binds`` entries (``host:container[:ro]`` or a bare host path). */
export function fillerFolderNames(binds: unknown): string[] {
  if (!Array.isArray(binds)) return [];
  return binds
    .map((raw) => {
      const host = String(raw || "")
        .split(":")[0]
        .replace(/\/+$/, "");
      return host.split("/").filter(Boolean).pop() || "";
    })
    .filter(Boolean);
}
