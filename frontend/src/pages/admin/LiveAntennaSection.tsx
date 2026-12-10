import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  adoptAntennaTuner,
  checkAntennaTuner,
  getAntennaHealth,
  getAntennaChannels,
  getAntennaDiscovery,
  getAntennaScan,
  getAntennaSettings,
  getAntennaStreams,
  getAntennaTuners,
  patchAntennaChannels,
  patchAntennaSettings,
  patchAntennaTuner,
  removeAntennaTuner,
  startAntennaDiscovery,
  startAntennaScan,
} from "../../api/client";
import StatusPill from "../../components/kit/StatusPill";
import LiveAntennaLogo from "./LiveAntennaLogo";
import LiveAntennaStreams from "./LiveAntennaStreams";
import { useConfirmModal } from "../../hooks/useConfirmModal";
import {
  antennaFilterCounts,
  antennaFormat,
  antennaGuideLabel,
  antennaSignal,
  filterAntennaLineup,
  guideUntilLabel,
  hdChannelIds,
  subchannelIds,
  type AntennaChannel,
  type AntennaLineupFilter,
} from "../../lib/liveAntennaAdmin";

/**
 * Admin · Live · Antenna (design/specs/live-antenna.md, boards/live-antenna/admin-antenna*).
 * Lineup editor, tuner card and guide card; "Find a tuner" is setup step 1 of 5.
 */

type Tuner = {
  id: string;
  name: string;
  driver: string;
  model?: string;
  base_url?: string;
  tuner_count?: number;
  status?: string;
  enabled?: boolean;
  last_scan_at?: number | null;
  last_seen_at?: number | null;
  scan?: { running?: boolean; progress?: number; found?: number; error?: string } | null;
};

type TunerSlot = {
  resource: string;
  channel?: string;
  in_use?: boolean;
  signal_strength?: number | null;
  signal_quality?: number | null;
};

type TunerHealth = {
  online?: boolean;
  checked_at?: number;
  offline_since?: number | null;
  last_seen_at?: number | null;
  upgrade_available?: string;
  error?: string;
  slots?: TunerSlot[];
};

function clock(epoch?: number | null): string {
  if (!epoch) return "—";
  const d = new Date(epoch * 1000);
  const sameDay = d.toDateString() === new Date().toDateString();
  return sameDay
    ? d.toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit" })
    : d.toLocaleDateString(undefined, { month: "short", day: "numeric" });
}

type Stream = {
  id: string;
  channel_id: string;
  tuner_id: string;
  guide_number: string;
  qualities: string[];
  viewers: unknown[];
};

const QUALITY_LABEL: Record<string, string> = { high: "High", medium: "Medium", low: "Low" };
const SETUP_STEPS = ["Find a tuner", "Adopt", "Scan channels", "Choose channels", "Add a guide"];
const SCAN_WARNING = "Scanning uses every tuner on this device and stops anyone watching antenna TV on it.";

function errorText(err: unknown, fallback: string): string {
  const detail = (err as { body?: { detail?: unknown } })?.body?.detail;
  if (typeof detail === "string" && detail.trim()) return detail;
  return (err as Error)?.message || fallback;
}

function hostOf(url?: string): string {
  try {
    return new URL(String(url || "")).host;
  } catch {
    return String(url || "");
  }
}

function shortDate(epoch?: number | null): string {
  if (!epoch) return "Never";
  return new Date(epoch * 1000).toLocaleDateString(undefined, { month: "short", day: "numeric" });
}

function SignalMeter({ value }: { value: number | null }) {
  const bars = value == null ? 0 : value >= 85 ? 4 : value >= 60 ? 3 : value >= 35 ? 2 : value > 0 ? 1 : 0;
  return (
    <span
      className="ant-sig"
      role="img"
      aria-label={value == null ? "Signal not measured" : `Signal ${value}%`}
    >
      {[4, 7, 10, 13].map((height, i) => (
        <i key={height} className={i < bars ? "on" : ""} style={{ height }} />
      ))}
    </span>
  );
}

export default function LiveAntennaSection() {
  const [tuners, setTuners] = useState<Tuner[] | null>(null);
  const [channels, setChannels] = useState<AntennaChannel[]>([]);
  const [streams, setStreams] = useState<Stream[]>([]);
  const [health, setHealth] = useState<Record<string, TunerHealth>>({});
  const [sweep, setSweep] = useState<{ enabled?: boolean; running?: boolean } | null>(null);
  const [filter, setFilter] = useState<AntennaLineupFilter>("all");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState("");
  const [finding, setFinding] = useState(false);
  const [setupStep, setSetupStep] = useState(0);
  const [editing, setEditing] = useState<{ id: string; name: string } | null>(null);
  const [menuFor, setMenuFor] = useState("");
  const { confirm, modal } = useConfirmModal();

  const load = useCallback(async () => {
    try {
      const [t, c, s] = await Promise.all([getAntennaTuners(), getAntennaChannels(), getAntennaStreams()]);
      const list = (t as { tuners?: Tuner[] })?.tuners || [];
      setTuners(list);
      setChannels(((c as { channels?: AntennaChannel[] })?.channels || []) as AntennaChannel[]);
      setStreams(((s as { streams?: Stream[] })?.streams || []) as Stream[]);
      setSweep(((s as { psip_sweep?: { enabled?: boolean } })?.psip_sweep || null) as { enabled?: boolean } | null);
      setError("");
      return list;
    } catch (err) {
      setError(errorText(err, "Antenna settings didn't load."));
      setTuners((current) => current || []);
      return [];
    }
  }, []);

  useEffect(() => {
    load().then((list) => {
      if (!list.length) setFinding(true);
    });
  }, [load]);

  // Tuner card health: live slots and signal, refreshed every 10 s while the page is open.
  const hasTuners = Boolean(tuners?.length);
  useEffect(() => {
    if (!hasTuners) return undefined;
    let alive = true;
    const read = () => {
      if (typeof document !== "undefined" && document.hidden) return;
      getAntennaHealth()
        .then((data) => {
          if (alive) setHealth(((data as { tuners?: Record<string, TunerHealth> })?.tuners || {}) as Record<string, TunerHealth>);
        })
        .catch(() => null);
    };
    read();
    const timer = window.setInterval(read, 10_000);
    return () => {
      alive = false;
      window.clearInterval(timer);
    };
  }, [hasTuners]);

  async function checkNow(tuner: Tuner) {
    setMenuFor("");
    setBusy(`check:${tuner.id}`);
    try {
      const result = (await checkAntennaTuner(tuner.id)) as { online?: boolean; error?: string };
      setNotice(result?.online ? `${tuner.name} answered.` : `${tuner.name} didn't answer${result?.error ? `: ${result.error}` : "."}`);
      await load();
      const data = (await getAntennaHealth()) as { tuners?: Record<string, TunerHealth> };
      setHealth(data?.tuners || {});
    } catch (err) {
      setError(errorText(err, "The check didn't run."));
    } finally {
      setBusy("");
    }
  }

  const counts = useMemo(() => antennaFilterCounts(channels), [channels]);
  const shown = useMemo(() => filterAntennaLineup(channels, filter), [channels, filter]);

  async function saveEdits(edits: { id: string; enabled?: boolean; name?: string }[], done?: string) {
    if (!edits.length) return;
    setBusy("lineup");
    try {
      await patchAntennaChannels(edits);
      await load();
      if (done) setNotice(done);
    } catch (err) {
      setError(errorText(err, "That change didn't save."));
    } finally {
      setBusy("");
    }
  }

  async function runScan(tunerId: string) {
    if (!(await confirm({ title: "Scan for channels?", body: SCAN_WARNING, confirmLabel: "Scan channels" }))) return;
    setBusy(`scan:${tunerId}`);
    setNotice("");
    try {
      await startAntennaScan(tunerId);
      for (let i = 0; i < 600; i += 1) {
        await new Promise((resolve) => setTimeout(resolve, 1000));
        const scan = (await getAntennaScan(tunerId)) as { running?: boolean; found?: number; error?: string };
        if (!scan?.running) {
          if (scan?.error) setError(scan.error);
          else setNotice(`Scan finished: ${scan?.found ?? 0} channels found.`);
          break;
        }
      }
      await load();
      if (setupStep === 2) setSetupStep(3);
    } catch (err) {
      setError(errorText(err, "The scan didn't start."));
    } finally {
      setBusy("");
    }
  }

  async function renameTuner(tuner: Tuner) {
    setMenuFor("");
    const name = await confirm({
      title: "Rename tuner",
      confirmLabel: "Rename",
      prompt: { label: "Tuner name", defaultValue: tuner.name },
    });
    if (typeof name !== "string" || !name.trim() || name.trim() === tuner.name) return;
    try {
      await patchAntennaTuner(tuner.id, { name: name.trim() });
      await load();
    } catch (err) {
      setError(errorText(err, "The tuner wasn't renamed."));
    }
  }

  async function removeTuner(tuner: Tuner) {
    setMenuFor("");
    if (
      !(await confirm({
        title: `Remove ${tuner.name}?`,
        body: "Its channels leave Live until you add it again.",
        confirmLabel: "Remove",
        danger: true,
      }))
    )
      return;
    try {
      await removeAntennaTuner(tuner.id);
      const list = await load();
      if (!list.length) setFinding(true);
    } catch (err) {
      setError(errorText(err, "The tuner wasn't removed."));
    }
  }

  const psipUntil = useMemo(() => {
    const untils = channels.filter((c) => c.guide?.via === "psip").map((c) => Number(c.guide?.until) || 0);
    return untils.length ? Math.max(...untils) : 0;
  }, [channels]);

  if (tuners === null) {
    return (
      <p className="lls-muted" data-testid="admin-antenna-loading">
        Loading antenna settings…
      </p>
    );
  }

  if (finding) {
    return (
      <FindTuner
        step={setupStep}
        hasTuners={tuners.length > 0}
        onCancel={() => setFinding(false)}
        onAdopted={async () => {
          const list = await load();
          setFinding(false);
          setSetupStep(2);
          const fresh = list[list.length - 1];
          if (fresh) setNotice(`${fresh.name} adopted. Scan for channels next.`);
        }}
      />
    );
  }

  return (
    <div className="ant-grid" data-testid="admin-antenna">
      {modal}
      {setupStep > 0 ? <SetupSteps step={setupStep} /> : null}
      {error ? (
        <p className="ant-msg ant-msg--err" role="alert">
          {error}
        </p>
      ) : null}
      {notice ? (
        <p className="ant-msg" role="status">
          {notice}
        </p>
      ) : null}

      <section className="lls-card ant-lineup" data-testid="admin-antenna-lineup">
        <div className="ant-fb">
          {(
            [
              ["all", "All", counts.all],
              ["on", "On", counts.on],
              ["off", "Off", counts.off],
              ["missing", "Missing", counts.missing],
              ["no_guide", "No guide", counts.noGuide],
            ] as [AntennaLineupFilter, string, number][]
          ).map(([value, label, count]) => (
            <button
              key={value}
              type="button"
              className="kit-chip"
              aria-pressed={filter === value}
              onClick={() => setFilter(value)}
            >
              {label} {count}
            </button>
          ))}
          <span className="ant-bulk">
            <button
              type="button"
              className="kit-btn--ghost ant-sm"
              disabled={busy === "lineup"}
              onClick={() =>
                saveEdits(hdChannelIds(channels).map((id) => ({ id, enabled: true })), "Every HD channel is on.")
              }
            >
              Turn on all HD
            </button>
            <button
              type="button"
              className="kit-btn--ghost ant-sm"
              disabled={busy === "lineup"}
              onClick={() =>
                saveEdits(subchannelIds(channels).map((id) => ({ id, enabled: false })), "Subchannels are off.")
              }
            >
              Turn off subchannels
            </button>
          </span>
        </div>
        <div className="lls-tbl-wrap">
          <table className="lls-tbl ant-tbl">
            <thead>
              <tr>
                <th>On</th>
                <th>#</th>
                <th>Channel</th>
                <th>Guide</th>
                <th>Signal</th>
                <th>Format</th>
                <th aria-label="Test" />
              </tr>
            </thead>
            <tbody>
              {shown.length === 0 ? (
                <tr>
                  <td colSpan={7} className="lls-muted">
                    {channels.length ? "No channels match this filter." : "No channels yet. Scan a tuner to find them."}
                  </td>
                </tr>
              ) : (
                shown.map((channel) => {
                  const guide = antennaGuideLabel(channel);
                  return (
                    <tr key={channel.id} className={channel.enabled ? "" : "off"} data-testid="admin-antenna-row">
                      <td>
                        <label className="settings-switch ant-switch">
                          <input
                            type="checkbox"
                            role="switch"
                            checked={channel.enabled}
                            disabled={busy === "lineup" || channel.state !== "ok"}
                            aria-label={`${channel.display_number} ${channel.name} on Live`}
                            onChange={(event) => saveEdits([{ id: channel.id, enabled: event.target.checked }])}
                          />
                          <span className="settings-switch-track" aria-hidden="true" />
                        </label>
                      </td>
                      <td>
                        <span className="ant-num">{channel.display_number}</span>
                      </td>
                      <td className="ant-ch-cell">
                        <LiveAntennaLogo channel={channel} onSaved={load} onError={setError} />
                        {editing?.id === channel.id ? (
                          <input
                            className="lls-inp ant-name-inp"
                            autoFocus
                            value={editing.name}
                            aria-label={`Name for ${channel.display_number}`}
                            maxLength={80}
                            onChange={(event) => setEditing({ id: channel.id, name: event.target.value })}
                            onKeyDown={(event) => {
                              if (event.key === "Enter") {
                                const name = editing.name.trim();
                                setEditing(null);
                                if (name && name !== channel.name) saveEdits([{ id: channel.id, name }]);
                              } else if (event.key === "Escape") {
                                setEditing(null);
                              }
                            }}
                            onBlur={() => setEditing(null)}
                          />
                        ) : (
                          <button
                            type="button"
                            className="ant-name"
                            title="Rename"
                            onClick={() => setEditing({ id: channel.id, name: channel.name })}
                          >
                            {channel.name}
                          </button>
                        )}
                        {channel.state !== "ok" ? (
                          <span className="ant-state">{channel.state === "missing" ? " · missing" : " · unavailable"}</span>
                        ) : null}
                      </td>
                      <td className="ant-gm">
                        {guide ? (
                          <>
                            {guide.provider}
                            <em>{guide.how}</em>
                          </>
                        ) : (
                          <StatusPill tone="warn">No guide</StatusPill>
                        )}
                      </td>
                      <td>
                        <SignalMeter value={antennaSignal(channel)} />
                      </td>
                      <td className="ant-dim">{antennaFormat(channel)}</td>
                      <td>
                        <a
                          className="kit-btn--ghost ant-sm"
                          href={`/live?channel=${encodeURIComponent(channel.id)}&mode=watch`}
                          target="_blank"
                          rel="noreferrer"
                        >
                          <span className="material-symbols-outlined" aria-hidden="true">
                            play_arrow
                          </span>
                          Test
                        </a>
                      </td>
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        </div>
        <div className="ant-meth">
          <span>
            Showing {shown.length} of {channels.length} · sorted by number
          </span>
          <span>Your names, numbers and logos are never changed by a scan.</span>
        </div>
        {setupStep === 3 ? (
          <div className="ant-setup-next">
            <button type="button" className="kit-btn--primary" onClick={() => setSetupStep(4)}>
              Next: add a guide
            </button>
          </div>
        ) : null}
      </section>

      <div className="lls-stack">
        <section className="lls-card" data-testid="admin-antenna-tuner-card">
          <h2 className="lls-ch">Tuners</h2>
          {tuners.map((tuner) => {
            const own = streams.filter((s) => s.tuner_id === tuner.id);
            const qualities = Array.from(new Set(own.flatMap((s) => s.qualities))).map((q) => QUALITY_LABEL[q] || q);
            const busyChannel = own[0] ? channels.find((c) => c.id === own[0].channel_id) : undefined;
            const h = health[tuner.id] || {};
            const online = tuner.status !== "offline" && tuner.enabled !== false && h.online !== false;
            const busySlots = (h.slots || []).filter((slot) => slot.in_use);
            return (
              <div className="ant-tuner" key={tuner.id}>
                <div className="ant-tuner-h">
                  <span className="material-symbols-outlined" aria-hidden="true">
                    {tuner.driver === "hdhomerun" ? "settings_input_antenna" : "dns"}
                  </span>
                  <b>{tuner.name}</b>
                  <StatusPill tone={online ? "ok" : "err"}>
                    {tuner.status === "scanning" ? "Scanning" : online ? "Online" : "Offline"}
                  </StatusPill>
                </div>
                {!online && tuner.enabled !== false ? (
                  <p className="ant-msg ant-msg--err ant-health-note" role="status" data-testid="admin-antenna-offline">
                    Not answering since {clock(h.offline_since || null)}. Last seen {clock(h.last_seen_at ?? tuner.last_seen_at)}.
                    Antenna channels on it use another tuner when one carries them.
                  </p>
                ) : null}
                <div className="ant-k">
                  <span>Address</span>
                  <span>{hostOf(tuner.base_url) || "—"}</span>
                </div>
                <div className="ant-k">
                  <span>In use</span>
                  <span>
                    {own.length} of {tuner.tuner_count || "?"}
                    {own.length ? ` · ${own.map((s) => s.guide_number).join(", ")}` : ""}
                    {qualities.length ? ` · ${qualities.join(" + ")}` : ""}
                  </span>
                </div>
                {busySlots.length
                  ? busySlots.map((slot) => (
                      <div className="ant-k" key={slot.resource} data-testid="admin-antenna-slot">
                        <span>Signal{slot.channel ? ` on ${slot.channel}` : ""}</span>
                        <span>
                          <SignalMeter value={slot.signal_strength ?? null} />
                          {slot.signal_strength != null ? `${slot.signal_strength}%` : "—"}
                          {slot.signal_quality != null ? ` · quality ${slot.signal_quality}%` : ""}
                        </span>
                      </div>
                    ))
                  : null}
                {!busySlots.length && busyChannel ? (
                  <div className="ant-k">
                    <span>Signal on {busyChannel.display_number}</span>
                    <span>
                      <SignalMeter value={antennaSignal(busyChannel)} />
                      {antennaSignal(busyChannel) != null ? `${antennaSignal(busyChannel)}%` : "—"}
                    </span>
                  </div>
                ) : null}
                {h.upgrade_available ? (
                  <div className="ant-k">
                    <span>Firmware</span>
                    <span>
                      <StatusPill tone="warn">Update {h.upgrade_available}</StatusPill>
                    </span>
                  </div>
                ) : null}
                <div className="ant-k">
                  <span>Last scan</span>
                  <span>
                    {shortDate(tuner.last_scan_at)}
                    {tuner.last_scan_at ? ` · ${channels.filter((c) => c.sources?.some((s) => s.tuner_id === tuner.id)).length} channels` : ""}
                  </span>
                </div>
                {tuner.scan?.running || busy === `scan:${tuner.id}` ? (
                  <p className="ant-scan" role="status">
                    Scanning… {tuner.scan?.found ? `${tuner.scan.found} found` : ""}
                  </p>
                ) : null}
                <div className="ant-tuner-actions">
                  {tuner.driver === "hdhomerun" || tuner.driver === "tvheadend" ? (
                    <button
                      type="button"
                      className="kit-btn--ghost ant-sm"
                      disabled={Boolean(busy)}
                      onClick={() => runScan(tuner.id)}
                      data-testid="admin-antenna-scan"
                    >
                      Scan channels
                    </button>
                  ) : null}
                  <span className="ant-more">
                    <button
                      type="button"
                      className="kit-btn--ghost ant-sm"
                      aria-haspopup="menu"
                      aria-expanded={menuFor === tuner.id}
                      onClick={() => setMenuFor(menuFor === tuner.id ? "" : tuner.id)}
                    >
                      More
                    </button>
                    {menuFor === tuner.id ? (
                      <span className="ant-menu" role="menu">
                        <button type="button" role="menuitem" onClick={() => checkNow(tuner)}>
                          Check now
                        </button>
                        <button type="button" role="menuitem" onClick={() => renameTuner(tuner)}>
                          Rename
                        </button>
                        <button type="button" role="menuitem" onClick={() => removeTuner(tuner)}>
                          Remove
                        </button>
                      </span>
                    ) : null}
                  </span>
                </div>
              </div>
            );
          })}
          <div className="ant-tuner-add">
            <button type="button" className="kit-btn--primary ant-sm" onClick={() => setFinding(true)}>
              <span className="material-symbols-outlined" aria-hidden="true">
                add
              </span>
              Add a tuner
            </button>
          </div>
        </section>

        <section className="lls-card" data-testid="admin-antenna-guide-card">
          <h2 className="lls-ch">Guide</h2>
          <div className="lls-row">
            <div className="lls-row-copy">
              <div className="lls-row-title">Broadcast guide (PSIP)</div>
              <div className="lls-row-desc">
                From the signal{psipUntil ? ` · ${guideUntilLabel(psipUntil)}` : " · read while the tuners are idle"}
              </div>
            </div>
            <StatusPill tone={sweep?.enabled === false ? "mut" : "ok"}>
              {sweep?.running ? "Reading" : sweep?.enabled === false ? "Off" : "On"}
            </StatusPill>
          </div>
          {[
            ["Schedules Direct", "14 days of guide, with a subscription"],
            ["HDHomeRun guide", "Needs a DVR subscription"],
            ["XMLTV URL or file", "A grabber you run yourself"],
          ].map(([title, desc]) => (
            <div className="lls-row" key={title}>
              <div className="lls-row-copy">
                <div className="lls-row-title">{title}</div>
                <div className="lls-row-desc">{desc}</div>
              </div>
              <StatusPill tone="mut">Coming soon</StatusPill>
            </div>
          ))}
          {setupStep === 4 ? (
            <div className="ant-setup-next">
              <p className="ant-msg" role="status">
                Antenna is on Live. {counts.on} channels
                {psipUntil ? `, guide ${guideUntilLabel(psipUntil)}` : ""}.
              </p>
              <button type="button" className="kit-btn--primary" onClick={() => setSetupStep(0)}>
                Done
              </button>
            </div>
          ) : null}
        </section>
      </div>
      <LiveAntennaStreams />
    </div>
  );
}

function SetupSteps({ step }: { step: number }) {
  return (
    <ol className="ant-steps" aria-label="Antenna setup">
      {SETUP_STEPS.map((label, i) => (
        <li key={label} className={i === step ? "is-on" : i < step ? "is-done" : ""} aria-current={i === step ? "step" : undefined}>
          <b>{i + 1}</b>
          {label}
        </li>
      ))}
    </ol>
  );
}

type FoundDevice = {
  ip: string;
  device_id?: string;
  model?: string;
  name?: string;
  firmware?: string;
  tuner_count?: number;
  kind?: string;
  adopted?: boolean;
};

function FindTuner({
  step,
  hasTuners,
  onCancel,
  onAdopted,
}: {
  step: number;
  hasTuners: boolean;
  onCancel: () => void;
  onAdopted: () => void;
}) {
  const [job, setJob] = useState<{
    running?: boolean;
    devices?: FoundDevice[];
    notes?: string[];
    methods?: string[];
    cidrs?: string[];
    error?: string;
  } | null>(null);
  const [cloud, setCloud] = useState<boolean | null>(null);
  const [address, setAddress] = useState("");
  const [lineupUrl, setLineupUrl] = useState("");
  const [epgUrl, setEpgUrl] = useState("");
  const [tvh, setTvh] = useState({ address: "", username: "", password: "" });
  const [error, setError] = useState("");
  const [working, setWorking] = useState("");
  const alive = useRef(true);

  const search = useCallback(async () => {
    setError("");
    setJob({ running: true, devices: [] });
    try {
      const started = (await startAntennaDiscovery({})) as { job_id: string };
      for (let i = 0; i < 120 && alive.current; i += 1) {
        const status = (await getAntennaDiscovery(started.job_id)) as typeof job;
        if (!alive.current) return;
        setJob(status);
        if (!status?.running) break;
        await new Promise((resolve) => setTimeout(resolve, 1000));
      }
    } catch (err) {
      setError(errorText(err, "The search didn't run."));
      setJob(null);
    }
  }, []);

  useEffect(() => {
    alive.current = true;
    getAntennaSettings()
      .then((data) => setCloud(Boolean((data as { live_ota?: { cloud_discovery?: boolean } })?.live_ota?.cloud_discovery)))
      .catch(() => setCloud(null));
    search();
    return () => {
      alive.current = false;
    };
  }, [search]);

  async function adopt(body: Parameters<typeof adoptAntennaTuner>[0], key: string) {
    setWorking(key);
    setError("");
    try {
      await adoptAntennaTuner(body);
      onAdopted();
    } catch (err) {
      setError(errorText(err, "That tuner couldn't be added."));
    } finally {
      setWorking("");
    }
  }

  const devices = job?.devices || [];
  return (
    <div className="ant-find" data-testid="admin-antenna-find">
      <SetupSteps step={step} />
      {error ? (
        <p className="ant-msg ant-msg--err" role="alert">
          {error}
        </p>
      ) : null}
      <div className="ant-grid">
        <section className="lls-card">
          <h2 className="lls-ch">Found on your network</h2>
          {devices.length === 0 ? (
            <p className="lls-muted ant-pad">
              {job?.running ? "Looking for tuners…" : "No tuners answered. Add one by address, or add an M3U source."}
            </p>
          ) : (
            devices.map((device) => {
              const compatible = device.kind === "hdhr_compatible";
              return (
                <div className="lls-row" key={device.ip}>
                  <span className="material-symbols-outlined ant-dev-icon" aria-hidden="true">
                    {compatible ? "dns" : "settings_input_antenna"}
                  </span>
                  <div className="lls-row-copy">
                    <div className="lls-row-title">
                      {device.name || (compatible ? "HDHomeRun-compatible server" : "HDHomeRun")}
                      {device.model && !compatible ? ` · ${device.model}` : ""}
                    </div>
                    <div className="lls-row-desc">
                      {[
                        device.ip,
                        device.tuner_count ? `${device.tuner_count} ${compatible ? "streams" : "tuners"}` : "",
                        compatible ? "no scan or signal" : "antenna",
                        device.firmware ? `firmware ${device.firmware}` : "",
                      ]
                        .filter(Boolean)
                        .join(" · ")}
                    </div>
                  </div>
                  <StatusPill tone={device.adopted ? "mut" : compatible ? "warn" : "ok"}>
                    {device.adopted ? "Adopted" : compatible ? "Compatible" : "New"}
                  </StatusPill>
                  <button
                    type="button"
                    className="kit-btn--primary ant-sm"
                    disabled={Boolean(device.adopted) || Boolean(working)}
                    data-testid="admin-antenna-adopt"
                    onClick={() => adopt({ address: device.ip }, device.ip)}
                  >
                    {working === device.ip ? "Adopting…" : "Adopt"}
                  </button>
                </div>
              );
            })
          )}
          <div className="ant-methods">
            {(job?.methods || []).map((method) => (
              <span key={method}>
                <span className="material-symbols-outlined" aria-hidden="true">
                  check_circle
                </span>
                {method === "sweep" && job?.cidrs?.length ? `Network sweep ${job.cidrs.join(", ")}` : method[0].toUpperCase() + method.slice(1)}
              </span>
            ))}
            {cloud === false ? (
              <span>
                <span className="material-symbols-outlined" aria-hidden="true">
                  cloud_off
                </span>
                SiliconDust lookup is off ·{" "}
                <button
                  type="button"
                  className="ant-link"
                  onClick={async () => {
                    await patchAntennaSettings({ cloud_discovery: true }).catch(() => null);
                    setCloud(true);
                    search();
                  }}
                >
                  Turn on
                </button>
              </span>
            ) : null}
            {(job?.notes || []).map((note) => (
              <span key={note} className="ant-note">
                {note}
              </span>
            ))}
            <button type="button" className="kit-btn--ghost ant-sm" disabled={Boolean(job?.running)} onClick={search}>
              Search again
            </button>
          </div>
        </section>

        <div className="lls-stack">
          <section className="lls-card ant-pad-card">
            <h2 className="lls-ch">Add by address</h2>
            <form
              className="ant-form"
              onSubmit={(event) => {
                event.preventDefault();
                if (address.trim()) adopt({ address: address.trim() }, "address");
              }}
            >
              <label>
                Tuner address
                <input
                  className="lls-inp"
                  value={address}
                  placeholder="192.168.1.40 or hdhomerun.local"
                  onChange={(event) => setAddress(event.target.value)}
                />
              </label>
              <p className="lls-muted">Private network addresses only.</p>
              <button type="submit" className="kit-btn--ghost ant-sm" disabled={!address.trim() || Boolean(working)}>
                Check address
              </button>
            </form>
          </section>
          <section className="lls-card ant-pad-card">
            <h2 className="lls-ch">Add an M3U source</h2>
            <form
              className="ant-form"
              onSubmit={(event) => {
                event.preventDefault();
                if (lineupUrl.trim())
                  adopt({ driver: "m3u", lineup_url: lineupUrl.trim(), epg_url: epgUrl.trim() }, "m3u");
              }}
            >
              <label>
                Playlist URL
                <input
                  className="lls-inp"
                  value={lineupUrl}
                  placeholder="http://your-server:9981/playlist"
                  onChange={(event) => setLineupUrl(event.target.value)}
                />
              </label>
              <label>
                Guide URL (XMLTV)
                <input
                  className="lls-inp"
                  value={epgUrl}
                  placeholder="Optional when the playlist names one"
                  onChange={(event) => setEpgUrl(event.target.value)}
                />
              </label>
              <p className="lls-muted">Channels DVR, Dispatcharr, Jellyfin and others.</p>
              <button type="submit" className="kit-btn--ghost ant-sm" disabled={!lineupUrl.trim() || Boolean(working)}>
                Add source
              </button>
            </form>
          </section>
          <section className="lls-card ant-pad-card" data-testid="admin-antenna-tvheadend">
            <h2 className="lls-ch">Add Tvheadend</h2>
            <form
              className="ant-form"
              onSubmit={(event) => {
                event.preventDefault();
                if (tvh.address.trim())
                  adopt(
                    {
                      driver: "tvheadend",
                      address: tvh.address.trim(),
                      username: tvh.username.trim(),
                      password: tvh.password,
                    },
                    "tvheadend",
                  );
              }}
            >
              <label>
                Server address
                <input
                  className="lls-inp"
                  value={tvh.address}
                  placeholder="192.168.1.30:9981"
                  onChange={(event) => setTvh({ ...tvh, address: event.target.value })}
                />
              </label>
              <div className="ant-form-pair">
                <label>
                  User name
                  <input
                    className="lls-inp"
                    value={tvh.username}
                    autoComplete="off"
                    onChange={(event) => setTvh({ ...tvh, username: event.target.value })}
                  />
                </label>
                <label>
                  Password
                  <input
                    className="lls-inp"
                    type="password"
                    value={tvh.password}
                    autoComplete="new-password"
                    onChange={(event) => setTvh({ ...tvh, password: event.target.value })}
                  />
                </label>
              </div>
              <p className="lls-muted">
                For USB, PCIe and DVB tuners Tvheadend runs. Scans and signal come from Tvheadend; the login is stored
                encrypted.
              </p>
              <button
                type="submit"
                className="kit-btn--ghost ant-sm"
                disabled={!tvh.address.trim() || Boolean(working)}
                data-testid="admin-antenna-tvheadend-add"
              >
                {working === "tvheadend" ? "Connecting…" : "Connect"}
              </button>
            </form>
          </section>
          {hasTuners ? (
            <button type="button" className="kit-btn--ghost ant-sm ant-back" onClick={onCancel}>
              Back to the lineup
            </button>
          ) : null}
        </div>
      </div>
      <p className="lls-muted ant-foot">
        Discovery runs every method that can work and merges by device id. In Docker bridge mode broadcast finds
        nothing, so the sweep and manual address carry it.
      </p>
    </div>
  );
}
