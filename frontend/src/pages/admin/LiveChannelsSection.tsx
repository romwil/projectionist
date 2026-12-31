import { useEffect, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import LiveAntennaSection from "./LiveAntennaSection";
import { useConfirmModal } from "../../hooks/useConfirmModal";
import useLiveChannelsAdmin, { type LiveChannelsAdminArgs } from "../../hooks/useLiveChannelsAdmin";
import { buildCraftFiltersPayload, craftDraftFromStation } from "../../lib/liveChannelsCraft.js";
import LiveHouseholdSettings from "./LiveHouseholdSettings";
import LiveStudioBoard from "./liveStudio/LiveStudioBoard";
import { importStudioChannels } from "../../api/liveStudio";
import AdminStatusStrip from "../../components/admin/AdminStatusStrip";
import SettingsPageHeader from "../../components/settings/SettingsPageHeader";
import SettingsToggle from "../../components/settings/SettingsToggle";
import MuzakFolderPanel from "../../components/admin/MuzakFolderPanel";
import WeatherNarrationPanel from "../../components/admin/WeatherNarrationPanel";
import {
  getAntennaSettings,
  getLiveWeatherAdmin,
  listScheduledTasks,
  patchAntennaSettings,
} from "../../api/client";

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
  part?: "channels" | "antenna" | "filler" | "weather";
} & Record<string, unknown>;

/**
 * Live & Lobby sub-pages. Channels, Antenna, Filler & station IDs, and Weather
 * Channel each have their own address. Old `?tab=antenna` still opens Antenna.
 */
export default function LiveChannelsSection({ part = "channels", ...shared }: LiveAdminShared) {
  const [searchParams] = useSearchParams();
  const navigate = useNavigate();
  useEffect(() => {
    if (part === "channels" && searchParams.get("tab") === "antenna") {
      navigate("/admin/live/antenna", { replace: true });
    }
  }, [part, searchParams, navigate]);

  if (part === "antenna") return <AntennaPart {...shared} />;
  if (part === "filler") return <FillerPart {...shared} />;
  if (part === "weather") return <WeatherPart {...shared} />;
  return <ChannelsPart {...shared} />;
}

function ChannelsPart(shared: LiveAdminShared) {
  const liveOn = Boolean(shared.settings?.features?.live_channels_enabled);
  const studioOn = Boolean(shared.settings?.features?.live_studio);
  const line = liveOn
    ? studioOn
      ? "Live is on. Channels are on the board below."
      : "Live is on. Turn on Live Studio to program each channel."
    : "Live is off. Channels stay saved.";
  return (
    <div className="settings-stack" data-testid="live-channels-page">
      <SettingsPageHeader title="Channels" testId="live-channels-header">
        The household channel list. Filler, weather, and the antenna each have their own page.
      </SettingsPageHeader>
      <AdminStatusStrip testId="live-channels-status">{line}</AdminStatusStrip>
      <LiveChannelsSwitch {...shared} />
      {studioOn ? <LiveStudioBoard /> : <StudioSwitch {...shared} />}
      <p className="wizard-note">
        Filler folders, the ready check, captions, and pre-rolls before films on Live live on{" "}
        <Link to="/admin/live/filler">Live &amp; Lobby → Filler &amp; station IDs</Link>. Weather
        narration, music, webcams, and headlines live on{" "}
        <Link to="/admin/live/weather">Live &amp; Lobby → Weather Channel</Link>. Antenna tuners
        live on <Link to="/admin/live/antenna">Live &amp; Lobby → Antenna</Link>.
      </p>
    </div>
  );
}

function LiveChannelsSwitch(shared: LiveAdminShared) {
  const { confirm, modal } = useConfirmModal();
  const settings = (shared.settings || {}) as { features?: Record<string, unknown> };
  const on = Boolean(settings.features?.live_channels_enabled);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function toggle(next: boolean) {
    if (
      !next &&
      !(await confirm({
        title: "Turn off Live",
        body: "Turn off Live? On now hides for the household. Saved channels stay.",
        confirmLabel: "Turn off",
        danger: true,
      }))
    ) {
      return;
    }
    setBusy(true);
    setError("");
    shared.updateFeatureFlags?.({ live_channels_enabled: next });
    try {
      await shared.persistSettings?.({
        features: { ...(settings.features || {}), live_channels_enabled: next },
      });
    } catch (err) {
      shared.updateFeatureFlags?.({ live_channels_enabled: !next });
      setError((err as { message?: string }).message || "Couldn't save.");
    } finally {
      setBusy(false);
    }
  }
  return (
    <div className="lls-card lls-card-mb" data-testid="live-channels-switch">
      <div className="lls-row">
        <div className="lls-row-copy">
          <div className="lls-row-title">Live channels</div>
          <div className="lls-row-desc">
            {on
              ? "Household members can open Live and watch the channels."
              : "Turn Live on so the household can watch these channels."}
          </div>
          {error ? (
            <div className="lls-row-desc" role="alert">
              {error}
            </div>
          ) : null}
        </div>
        <SettingsToggle
          checked={on}
          disabled={busy}
          label="Live channels"
          hideLabel
          testId="live-channels-enabled-toggle"
          onChange={(next) => void toggle(next)}
        />
      </div>
      {modal}
    </div>
  );
}

/** The owner's switch for `features.live_ota_enabled`: off hides every antenna row. */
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

function relativeHours(from: number, now: number, future: boolean) {
  const seconds = Math.abs(now - from);
  if (seconds < 3600) {
    const mins = Math.max(1, Math.round(seconds / 60));
    return future ? `in ${mins} min` : `${mins} min ago`;
  }
  const hours = Math.max(1, Math.round(seconds / 3600));
  return future ? `in ${hours} h` : `${hours} h ago`;
}

function guideRefreshLine(task: Record<string, unknown> | null, now = Date.now() / 1000) {
  if (!task) return "Guide refresh status isn’t available.";
  if (task.running) return "Guide is refreshing now.";
  const last = Number(task.last_run_at);
  const next = Number(task.next_run_at);
  const lastBit =
    Number.isFinite(last) && last > 0
      ? `Guide refreshed ${relativeHours(last, now, false)}`
      : "Guide hasn’t refreshed yet";
  if (Number.isFinite(next) && next > 0) {
    return `${lastBit} · next ${relativeHours(next, now, true)}`;
  }
  return `${lastBit} · every 6 h`;
}

function AntennaPart(shared: LiveAdminShared) {
  const on = Boolean(shared.settings?.features?.live_ota_enabled);
  const [guideLine, setGuideLine] = useState("");
  const line = on
    ? "Antenna channels are in the Live guide."
    : "Antenna is off. Turn it on to put over-the-air channels in the Live guide.";
  useEffect(() => {
    if (!on) return;
    let live = true;
    listScheduledTasks()
      .then((payload) => {
        if (!live) return;
        const items = Array.isArray((payload as { items?: unknown[] })?.items)
          ? (payload as { items: Record<string, unknown>[] }).items
          : [];
        const task = items.find((row) => row?.name === "live_ota_guide_refresh") || null;
        setGuideLine(guideRefreshLine(task));
      })
      .catch(() => {
        if (live) setGuideLine("Guide refresh status isn’t available.");
      });
    return () => {
      live = false;
    };
  }, [on]);
  return (
    <div className="settings-stack" data-testid="live-antenna-page">
      <SettingsPageHeader title="Antenna" testId="live-antenna-header">
        Tuners, the lineup, and the guide for over-the-air channels.
      </SettingsPageHeader>
      <AdminStatusStrip testId="live-antenna-status">{line}</AdminStatusStrip>
      {on && guideLine ? (
        <p className="wizard-note" data-testid="antenna-guide-refresh-status">
          {guideLine}
        </p>
      ) : null}
      <AntennaSwitch {...shared} />
      <p className="wizard-note">
        Unrated antenna programmes for Youth live on{" "}
        <Link to="/admin/people/youth">People → Youth</Link>.
      </p>
      {on ? (
        <>
          <LiveAntennaSection />
          <AntennaMoreSettings />
        </>
      ) : null}
    </div>
  );
}

type LiveOtaSettings = {
  max_concurrent_streams?: number;
  remote_default_quality?: string;
  remote_upload_budget_mbps?: number;
  remote_streams_per_member?: number;
  idle_stop_seconds?: number;
  guide_order?: string;
  psip_sweep?: boolean;
  discovery_cidrs?: string[];
};

function AntennaMoreSettings() {
  const [ota, setOta] = useState<LiveOtaSettings | null>(null);
  const [cidrsDraft, setCidrsDraft] = useState("");
  const [error, setError] = useState("");
  const [saved, setSaved] = useState("");

  useEffect(() => {
    let live = true;
    getAntennaSettings()
      .then((payload) => {
        if (!live) return;
        const next = ((payload as { live_ota?: LiveOtaSettings })?.live_ota ||
          {}) as LiveOtaSettings;
        setOta(next);
        setCidrsDraft(Array.isArray(next.discovery_cidrs) ? next.discovery_cidrs.join(", ") : "");
      })
      .catch((err: { message?: string }) => {
        if (live) setError(err?.message || "Couldn’t load antenna settings.");
      });
    return () => {
      live = false;
    };
  }, []);

  async function save(patch: Record<string, unknown>) {
    setError("");
    setSaved("");
    try {
      const payload = (await patchAntennaSettings(patch)) as { live_ota?: LiveOtaSettings };
      const next = payload.live_ota || { ...(ota || {}), ...patch };
      setOta(next);
      if (Array.isArray(next.discovery_cidrs)) setCidrsDraft(next.discovery_cidrs.join(", "));
      setSaved("Saved antenna settings.");
    } catch (err) {
      setError((err as { message?: string })?.message || "Couldn’t save antenna settings.");
    }
  }

  if (!ota && !error) {
    return (
      <p className="wizard-note" data-testid="admin-antenna-more">
        Loading more antenna settings…
      </p>
    );
  }

  return (
    <details className="lls-card live-more" data-testid="admin-antenna-more">
      <summary>More antenna settings</summary>
      <div className="lls-row">
        <div className="lls-row-copy">
          <label className="lls-row-title" htmlFor="antenna-max-streams">
            How many streams at once
          </label>
          <p className="lls-row-desc">Cap on antenna streams playing at the same time.</p>
        </div>
        <input
          id="antenna-max-streams"
          className="lls-inp"
          type="number"
          min={1}
          max={16}
          data-testid="antenna-max-streams"
          value={Number(ota?.max_concurrent_streams) || 2}
          onChange={(event) =>
            void save({ max_concurrent_streams: Number(event.target.value) || 2 })
          }
        />
      </div>
      <div className="lls-row">
        <div className="lls-row-copy">
          <label className="lls-row-title" htmlFor="antenna-remote-quality">
            Quality when watching from away
          </label>
          <p className="lls-row-desc">
            Used when someone watches an antenna channel outside the house.
          </p>
        </div>
        <select
          id="antenna-remote-quality"
          className="lls-sel"
          data-testid="antenna-remote-quality"
          value={String(ota?.remote_default_quality || "medium")}
          onChange={(event) => void save({ remote_default_quality: event.target.value })}
        >
          <option value="high">High</option>
          <option value="medium">Medium</option>
          <option value="low">Low</option>
        </select>
      </div>
      <div className="lls-row">
        <div className="lls-row-copy">
          <label className="lls-row-title" htmlFor="antenna-upload-budget">
            Away upload budget (Mbps)
          </label>
          <p className="lls-row-desc">
            How much upload antenna streams may use when people watch from away.
          </p>
        </div>
        <input
          id="antenna-upload-budget"
          className="lls-inp"
          type="number"
          min={1}
          max={1000}
          data-testid="antenna-upload-budget"
          value={Number(ota?.remote_upload_budget_mbps) || 10}
          onChange={(event) =>
            void save({ remote_upload_budget_mbps: Number(event.target.value) || 10 })
          }
        />
      </div>
      <div className="lls-row">
        <div className="lls-row-copy">
          <label className="lls-row-title" htmlFor="antenna-remote-streams">
            Away streams per member
          </label>
          <p className="lls-row-desc">0 means no extra cap beyond the household limit.</p>
        </div>
        <input
          id="antenna-remote-streams"
          className="lls-inp"
          type="number"
          min={0}
          max={8}
          data-testid="antenna-remote-streams"
          value={ota?.remote_streams_per_member == null ? 2 : Number(ota.remote_streams_per_member)}
          onChange={(event) =>
            void save({ remote_streams_per_member: Number(event.target.value) || 0 })
          }
        />
      </div>
      <div className="lls-row">
        <div className="lls-row-copy">
          <label className="lls-row-title" htmlFor="antenna-idle-stop">
            Stop an idle stream after (seconds)
          </label>
          <p className="lls-row-desc">A tuner is freed when nobody is watching.</p>
        </div>
        <input
          id="antenna-idle-stop"
          className="lls-inp"
          type="number"
          min={10}
          max={600}
          data-testid="antenna-idle-stop"
          value={Number(ota?.idle_stop_seconds) || 30}
          onChange={(event) => void save({ idle_stop_seconds: Number(event.target.value) || 30 })}
        />
      </div>
      <div className="lls-row">
        <div className="lls-row-copy">
          <label className="lls-row-title" htmlFor="antenna-guide-order">
            Guide order
          </label>
          <p className="lls-row-desc">How antenna and household channels sit in the Live guide.</p>
        </div>
        <select
          id="antenna-guide-order"
          className="lls-sel"
          data-testid="antenna-guide-order"
          value={String(ota?.guide_order || "by_number")}
          onChange={(event) => void save({ guide_order: event.target.value })}
        >
          <option value="by_number">By channel number</option>
          <option value="antenna_first">Antenna first</option>
          <option value="projectionist_first">Household channels first</option>
        </select>
      </div>
      <div className="lls-row">
        <div className="lls-row-copy">
          <p className="lls-row-title">Read the broadcast guide while idle</p>
          <p className="lls-row-desc">Uses a free tuner to keep programme titles current.</p>
        </div>
        <SettingsToggle
          checked={ota?.psip_sweep !== false}
          label="Read the broadcast guide while idle"
          hideLabel
          testId="antenna-psip-sweep"
          onChange={(checked) => void save({ psip_sweep: checked })}
        />
      </div>
      <div className="lls-row">
        <div className="lls-row-copy">
          <label className="lls-row-title" htmlFor="antenna-discovery-cidrs">
            Networks to search for a tuner
          </label>
          <p className="lls-row-desc">Comma-separated ranges, such as 192.168.1.0/24.</p>
        </div>
        <input
          id="antenna-discovery-cidrs"
          className="lls-inp lls-inp-mono"
          data-testid="antenna-discovery-cidrs"
          value={cidrsDraft}
          onChange={(event) => setCidrsDraft(event.target.value)}
          onBlur={() => {
            const next = cidrsDraft
              .split(/[,\s]+/)
              .map((part) => part.trim())
              .filter(Boolean);
            void save({ discovery_cidrs: next });
          }}
        />
      </div>
      <p className="wizard-note">
        Home-network addresses live on <Link to="/admin/system/network">System → Network</Link>.
        Episode Identify keys stay with <Link to="/admin/library/fix-ups">Library → Fix-ups</Link>.
      </p>
      {saved ? (
        <p className="status" data-testid="admin-antenna-more-saved">
          {saved}
        </p>
      ) : null}
      {error ? (
        <p className="status status-error" data-testid="admin-antenna-more-error">
          {error}
        </p>
      ) : null}
    </details>
  );
}

function FillerPart(shared: LiveAdminShared) {
  const { confirm, modal } = useConfirmModal();
  const live = useLiveChannelsAdmin({
    settings: shared.settings,
    persistSettings: shared.persistSettings,
    updateTunarrSettings: shared.updateTunarrSettings,
    updateFeatureFlags: shared.updateFeatureFlags,
    setSettings: shared.setSettings as LiveChannelsAdminArgs["setSettings"],
    confirm,
  });
  const ready = Boolean(live.livePreflight?.ready);
  const folders = Array.isArray(shared.settings?.live?.filler_binds)
    ? (shared.settings?.live?.filler_binds as unknown[]).length
    : 0;
  const line = ready
    ? `Ready check passed. ${folders} filler ${folders === 1 ? "folder" : "folders"} listed.`
    : folders
      ? `${folders} filler ${folders === 1 ? "folder" : "folders"} listed. Run the ready check.`
      : "No filler folder is listed yet. Add one, then run the ready check.";
  return (
    <div className="settings-stack" data-testid="live-filler-page">
      <SettingsPageHeader title="Filler & station IDs" testId="live-filler-header">
        What plays between programmes, captions for new channels, and pre-rolls before films on
        Live.
      </SettingsPageHeader>
      <AdminStatusStrip testId="live-filler-status">{line}</AdminStatusStrip>
      <p className="wizard-note">
        Station IDs, per-channel filler, and breaks live on each channel’s Look &amp; health page.
        Open a channel from <Link to="/admin/live/channels">Live &amp; Lobby → Channels</Link>.
      </p>
      <LiveHouseholdSettings {...shared} {...live} />
      {modal}
    </div>
  );
}

function WeatherPart(shared: LiveAdminShared) {
  const [line, setLine] = useState("Checking Weather Channel settings.");
  const [muzakNote, setMuzakNote] = useState("");
  const [muzakPath, setMuzakPath] = useState(
    (shared.settings?.tunarr?.muzak_folder as string) || "",
  );

  function loadWeather() {
    return getLiveWeatherAdmin().then((payload) => {
      const body = payload as {
        narration?: { enabled?: boolean; installed?: boolean };
        headlines_enabled?: boolean;
        muzak_folder?: string;
        muzak_note?: string;
      };
      const narrating = Boolean(body.narration?.enabled);
      const headlines = body.headlines_enabled !== false;
      setLine(
        `${narrating ? "Narration is on" : "Narration is off"}. Headlines are ${headlines ? "on" : "off"}.`,
      );
      setMuzakNote(String(body.muzak_note || ""));
      if (typeof body.muzak_folder === "string") setMuzakPath(body.muzak_folder);
    });
  }

  useEffect(() => {
    let live = true;
    loadWeather().catch(() => {
      if (live) setLine("Couldn’t read Weather Channel settings.");
    });
    return () => {
      live = false;
    };
  }, []);

  return (
    <div className="settings-stack" data-testid="live-weather-page">
      <SettingsPageHeader title="Weather Channel" testId="live-weather-header">
        Narration, music, webcams, and headlines, in one place.
      </SettingsPageHeader>
      <AdminStatusStrip testId="live-weather-status">{line}</AdminStatusStrip>
      <WeatherNarrationPanel />
      <MuzakFolderPanel
        key={muzakPath || (shared.settings?.tunarr?.muzak_folder as string) || "none"}
        currentPath={muzakPath || (shared.settings?.tunarr?.muzak_folder as string) || ""}
        serverNote={muzakNote}
        onSaved={(path: string) => {
          setMuzakPath(path);
          shared.updateTunarrSettings?.({ muzak_folder: path });
          void loadWeather().catch(() => undefined);
        }}
      />
    </div>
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
