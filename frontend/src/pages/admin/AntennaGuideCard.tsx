import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import {
  addAntennaGuideProvider,
  findSchedulesDirectLineups,
  getAntennaGuideMatches,
  getAntennaGuideProviders,
  refreshAntennaGuide,
  removeAntennaGuideProvider,
  setAntennaGuideMatch,
  uploadAntennaGuideFile,
} from "../../api/client";
import StatusPill from "../../components/kit/StatusPill";
import { useConfirmModal } from "../../hooks/useConfirmModal";
import {
  antennaGuideLabel,
  guideProviderStatus,
  guideSuggestionLabel,
  guideUntilLabel,
  type AntennaChannel,
  type AntennaGuideProvider,
} from "../../lib/liveAntennaAdmin";

/**
 * Admin · Live · Antenna · Guide card (boards/live-antenna/admin-antenna.html, "Guide").
 * One row per source with its state pill: Broadcast (PSIP), Schedules Direct (recommended),
 * HDHomeRun guide (when the tuner is entitled), XMLTV URL or file.
 */

type Coverage = { enabled_channels: number; full_week: number; short: string[]; shortest_until: number | null };
type RefreshJob = { id: string; running: boolean; results?: { id: string; status: string; error?: string }[]; error?: string };
type GuideData = {
  providers: AntennaGuideProvider[];
  hdhomerun_available: boolean;
  coverage: Coverage;
  refresh: RefreshJob | null;
};
type Lineup = { lineup: string; name: string; location: string };

function errorText(err: unknown, fallback: string): string {
  const detail = (err as { body?: { detail?: unknown } })?.body?.detail;
  if (typeof detail === "string" && detail.trim()) return detail;
  return (err as Error)?.message || fallback;
}

const XMLTV_KINDS = new Set(["xmltv_url", "xmltv_file", "m3u_epg"]);

export default function AntennaGuideCard({
  psipUntil,
  sweep,
  onChanged,
  onProviders,
  footer,
}: {
  psipUntil: number;
  sweep: { enabled?: boolean; running?: boolean } | null;
  onChanged: () => void;
  onProviders?: (list: { id: string; name: string }[]) => void;
  footer?: ReactNode;
}) {
  const [data, setData] = useState<GuideData | null>(null);
  const [form, setForm] = useState<"" | "sd" | "xmltv">("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState("");
  const { confirm, modal } = useConfirmModal();

  const load = useCallback(async () => {
    try {
      setData((await getAntennaGuideProviders()) as unknown as GuideData);
    } catch (err) {
      setError(errorText(err, "Guide sources didn't load."));
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  const running = Boolean(data?.refresh?.running);
  useEffect(() => {
    if (!running) return undefined;
    const timer = setInterval(async () => {
      await load();
    }, 2000);
    return () => clearInterval(timer);
  }, [running, load]);

  const wasRunning = useRef(false);
  useEffect(() => {
    if (wasRunning.current && !running) onChanged();
    wasRunning.current = running;
  }, [running, onChanged]);

  useEffect(() => {
    if (data && onProviders) onProviders(data.providers.map((p) => ({ id: p.id, name: p.name })));
  }, [data, onProviders]);

  const providers = data?.providers || [];
  const sd = providers.find((p) => p.kind === "schedules_direct");
  const hd = providers.find((p) => p.kind === "hdhomerun");
  const xmltv = providers.filter((p) => XMLTV_KINDS.has(p.kind));

  async function act(key: string, run: () => Promise<unknown>, done: string, fallback: string) {
    setBusy(key);
    setError("");
    setNotice("");
    try {
      await run();
      setNotice(done);
      await load();
      onChanged();
      return true;
    } catch (err) {
      setError(errorText(err, fallback));
      return false;
    } finally {
      setBusy("");
    }
  }

  async function remove(provider: AntennaGuideProvider) {
    const ok = await confirm({
      title: `Remove ${provider.name}?`,
      body: "Its programmes leave the guide. Channels fall back to the next source, then the broadcast guide.",
      confirmLabel: "Remove",
      danger: true,
    });
    if (!ok) return;
    await act(`rm:${provider.id}`, () => removeAntennaGuideProvider(provider.id), `${provider.name} removed.`, "It wasn't removed.");
  }

  function providerRow(provider: AntennaGuideProvider, title = provider.name) {
    const status = guideProviderStatus(provider);
    return (
      <div className="lls-row" key={provider.id} data-testid="admin-antenna-guide-source">
        <div className="lls-row-copy">
          <div className="lls-row-title">{title}</div>
          <div className="lls-row-desc">{status.detail}</div>
          {provider.outside_host ? <div className="agd-host">Calls {provider.outside_host}</div> : null}
          <div className="agd-links">
            <button
              type="button"
              className="agd-change"
              aria-label={`Refresh ${provider.name}`}
              disabled={running || Boolean(busy)}
              onClick={() =>
                act(`r:${provider.id}`, () => refreshAntennaGuide(provider.id), "Refreshing…", "The refresh didn't start.")
              }
            >
              {provider.last_status === "not_entitled" ? "Check again" : "Refresh"}
            </button>
            {provider.kind !== "m3u_epg" ? (
              <button
                type="button"
                className="agd-change"
                aria-label={`Remove ${provider.name}`}
                disabled={Boolean(busy)}
                onClick={() => remove(provider)}
              >
                Remove
              </button>
            ) : null}
          </div>
        </div>
        <StatusPill tone={status.tone}>{status.pill}</StatusPill>
      </div>
    );
  }

  const coverage = data?.coverage;
  return (
    <section className="lls-card" data-testid="admin-antenna-guide-card">
      {modal}
      <h2 className="lls-ch">Guide</h2>
      {error ? (
        <p className="ant-msg ant-msg--err agd-msg" role="alert">
          {error}
        </p>
      ) : null}
      {notice && !error ? (
        <p className="ant-msg agd-msg" role="status">
          {notice}
        </p>
      ) : null}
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

      {sd ? (
        providerRow(sd, "Schedules Direct")
      ) : (
        <div className="lls-row">
          <div className="lls-row-copy">
            <div className="lls-row-title">Schedules Direct</div>
            <div className="lls-row-desc">Recommended · 14 days with ratings and art, by subscription</div>
          </div>
          <button
            type="button"
            className="kit-btn--ghost ant-sm"
            aria-expanded={form === "sd"}
            onClick={() => setForm(form === "sd" ? "" : "sd")}
          >
            Set up
          </button>
        </div>
      )}
      {form === "sd" && !sd ? (
        <SchedulesDirectForm
          busy={busy === "sd"}
          onCancel={() => setForm("")}
          onSave={async (body) => {
            const ok = await act(
              "sd",
              () => addAntennaGuideProvider({ kind: "schedules_direct", ...body }),
              "Schedules Direct added. The first refresh is running.",
              "Schedules Direct wasn't added.",
            );
            if (ok) setForm("");
          }}
        />
      ) : null}

      {hd ? (
        providerRow(hd, "HDHomeRun guide")
      ) : (
        <div className="lls-row">
          <div className="lls-row-copy">
            <div className="lls-row-title">HDHomeRun guide</div>
            <div className="lls-row-desc">
              {data?.hdhomerun_available
                ? "From your HDHomeRun · needs a DVR subscription"
                : "Needs an HDHomeRun tuner with a DVR subscription"}
            </div>
            {data?.hdhomerun_available ? <div className="agd-host">Calls api.hdhomerun.com</div> : null}
          </div>
          {data?.hdhomerun_available ? (
            <button
              type="button"
              className="kit-btn--ghost ant-sm"
              disabled={Boolean(busy)}
              onClick={() =>
                act(
                  "hd",
                  () => addAntennaGuideProvider({ kind: "hdhomerun" }),
                  "Checking the HDHomeRun guide…",
                  "The HDHomeRun guide wasn't turned on.",
                )
              }
            >
              Turn on
            </button>
          ) : (
            <StatusPill tone="mut">Not available</StatusPill>
          )}
        </div>
      )}

      {xmltv.map((p) => providerRow(p))}
      <div className="lls-row">
        <div className="lls-row-copy">
          <div className="lls-row-title">XMLTV URL or file</div>
          <div className="lls-row-desc">A grabber you run yourself</div>
        </div>
        <button
          type="button"
          className="kit-btn--ghost ant-sm"
          aria-expanded={form === "xmltv"}
          onClick={() => setForm(form === "xmltv" ? "" : "xmltv")}
        >
          Add
        </button>
      </div>
      {form === "xmltv" ? (
        <XmltvForm
          busy={busy === "xmltv"}
          onCancel={() => setForm("")}
          onSave={async (body) => {
            const ok = await act(
              "xmltv",
              () =>
                body.file
                  ? uploadAntennaGuideFile(body.file, body.name)
                  : addAntennaGuideProvider({
                      kind: "xmltv_url",
                      name: body.name,
                      url: body.url,
                      username: body.username,
                      password: body.password,
                    }),
              "Guide source added. The first refresh is running.",
              "The guide source wasn't added.",
            );
            if (ok) setForm("");
          }}
        />
      ) : null}

      {providers.some((p) => p.kind !== "psip") || (coverage && coverage.enabled_channels) ? (
        <div className="agd-cover">
          {coverage && coverage.enabled_channels ? (
            <span data-testid="admin-antenna-guide-coverage">
              A week of guide on {coverage.full_week} of {coverage.enabled_channels} channels
              {coverage.short.length ? ` · short: ${coverage.short.slice(0, 6).join(", ")}` : ""}
            </span>
          ) : (
            <span />
          )}
          {providers.some((p) => p.kind !== "psip") ? (
            <button
              type="button"
              className="agd-change"
              disabled={running || Boolean(busy)}
              onClick={() =>
                act("refresh", () => refreshAntennaGuide(), "Refreshing every source…", "The refresh didn't start.")
              }
            >
              {running ? "Refreshing…" : "Refresh now"}
            </button>
          ) : null}
        </div>
      ) : null}
      {footer}
    </section>
  );
}

function SchedulesDirectForm({
  busy,
  onCancel,
  onSave,
}: {
  busy: boolean;
  onCancel: () => void;
  onSave: (body: {
    username: string;
    password: string;
    postal_code: string;
    lineup: string;
    lineup_name: string;
  }) => void;
}) {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [postal, setPostal] = useState("");
  const [lineups, setLineups] = useState<Lineup[] | null>(null);
  const [lineup, setLineup] = useState("");
  const [finding, setFinding] = useState(false);
  const [error, setError] = useState("");

  async function find() {
    setFinding(true);
    setError("");
    try {
      const res = (await findSchedulesDirectLineups({ username, password, postal_code: postal.trim() })) as {
        lineups?: Lineup[];
      };
      const list = res?.lineups || [];
      setLineups(list);
      setLineup(list[0]?.lineup || "");
      if (!list.length) setError("No antenna lineups for that postal code.");
    } catch (err) {
      setError(errorText(err, "Schedules Direct didn't answer."));
    } finally {
      setFinding(false);
    }
  }

  const chosen = lineups?.find((l) => l.lineup === lineup);
  return (
    <form
      className="ant-form agd-form"
      data-testid="admin-antenna-guide-sd-form"
      onSubmit={(event) => {
        event.preventDefault();
        if (!lineups) {
          if (username && password && postal.trim()) find();
          return;
        }
        if (chosen) {
          onSave({ username, password, postal_code: postal.trim(), lineup: chosen.lineup, lineup_name: chosen.name });
          setPassword("");
        }
      }}
    >
      <label>
        Username
        <input className="lls-inp" value={username} autoComplete="off" onChange={(e) => setUsername(e.target.value)} />
      </label>
      <label>
        Password
        <input
          className="lls-inp"
          type="password"
          value={password}
          autoComplete="new-password"
          onChange={(e) => setPassword(e.target.value)}
        />
      </label>
      <label>
        Postal code
        <input className="lls-inp" value={postal} inputMode="numeric" maxLength={12} onChange={(e) => setPostal(e.target.value)} />
      </label>
      {lineups && lineups.length ? (
        <fieldset className="agd-lineups">
          <legend>Antenna lineup</legend>
          {lineups.map((l) => (
            <label key={l.lineup} className="agd-radio">
              <input
                type="radio"
                name="sd-lineup"
                value={l.lineup}
                checked={lineup === l.lineup}
                onChange={() => setLineup(l.lineup)}
              />
              {l.name}
              {l.location ? <span className="lls-muted"> · {l.location}</span> : null}
            </label>
          ))}
        </fieldset>
      ) : null}
      {error ? (
        <p className="ant-msg ant-msg--err" role="alert">
          {error}
        </p>
      ) : null}
      <p className="lls-muted">
        Calls json.schedulesdirect.org. The password is stored encrypted and never shown again.
      </p>
      <div className="agd-form-actions">
        <button type="button" className="kit-btn--ghost ant-sm" onClick={onCancel}>
          Cancel
        </button>
        {lineups && lineups.length ? (
          <button type="submit" className="kit-btn--primary ant-sm" disabled={busy || !chosen}>
            Save
          </button>
        ) : (
          <button
            type="submit"
            className="kit-btn--primary ant-sm"
            disabled={finding || !username || !password || !postal.trim()}
          >
            {finding ? "Looking…" : "Find lineups"}
          </button>
        )}
      </div>
    </form>
  );
}

function XmltvForm({
  busy,
  onCancel,
  onSave,
}: {
  busy: boolean;
  onCancel: () => void;
  onSave: (body: { name: string; url?: string; username?: string; password?: string; file?: File }) => void;
}) {
  const [mode, setMode] = useState<"url" | "file">("url");
  const [name, setName] = useState("");
  const [url, setUrl] = useState("");
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const ready = mode === "url" ? /^https?:\/\//i.test(url.trim()) : Boolean(file);
  return (
    <form
      className="ant-form agd-form"
      data-testid="admin-antenna-guide-xmltv-form"
      onSubmit={(event) => {
        event.preventDefault();
        if (!ready) return;
        if (mode === "url") onSave({ name, url: url.trim(), username, password });
        else if (file) onSave({ name, file });
      }}
    >
      <div className="agd-seg" role="group" aria-label="Guide from">
        <button type="button" className="kit-chip" aria-pressed={mode === "url"} onClick={() => setMode("url")}>
          Address
        </button>
        <button type="button" className="kit-chip" aria-pressed={mode === "file"} onClick={() => setMode("file")}>
          File
        </button>
      </div>
      <label>
        Name
        <input className="lls-inp" value={name} maxLength={80} placeholder="XMLTV" onChange={(e) => setName(e.target.value)} />
      </label>
      {mode === "url" ? (
        <>
          <label>
            Guide address
            <input
              className="lls-inp"
              value={url}
              placeholder="http://your-grabber:3000/guide.xml"
              onChange={(e) => setUrl(e.target.value)}
            />
          </label>
          <label>
            Username (optional)
            <input className="lls-inp" value={username} autoComplete="off" onChange={(e) => setUsername(e.target.value)} />
          </label>
          <label>
            Password (optional)
            <input
              className="lls-inp"
              type="password"
              value={password}
              autoComplete="new-password"
              onChange={(e) => setPassword(e.target.value)}
            />
          </label>
          <p className="lls-muted">.xml or .xml.gz. Read again on every refresh.</p>
        </>
      ) : (
        <>
          <label>
            XMLTV file
            <input
              className="lls-inp"
              type="file"
              accept=".xml,.gz,.xmltv,application/xml,application/gzip"
              onChange={(e) => setFile(e.target.files?.[0] || null)}
            />
          </label>
          <p className="lls-muted">Up to 200 MB. Upload again to update it.</p>
        </>
      )}
      <div className="agd-form-actions">
        <button type="button" className="kit-btn--ghost ant-sm" onClick={onCancel}>
          Cancel
        </button>
        <button type="submit" className="kit-btn--primary ant-sm" disabled={busy || !ready}>
          {busy ? "Adding…" : "Add"}
        </button>
      </div>
    </form>
  );
}

type GuideOption = { guide_channel_id: string; number?: string | null; callsign?: string | null; label: string };
type MatchesData = {
  guide_channels: Record<string, GuideOption[]>;
  providerNames: Record<string, string>;
};

/** The lineup's Guide column: provider and how it matched; suggestions get Accept and Change. */
export function AntennaGuideCell({
  channel,
  providers,
  onChanged,
}: {
  channel: AntennaChannel;
  providers: { id: string; name: string }[];
  onChanged: () => void;
}) {
  const [picking, setPicking] = useState(false);
  const [options, setOptions] = useState<MatchesData | null>(null);
  const [choice, setChoice] = useState("");
  const [error, setError] = useState("");
  const guide = antennaGuideLabel(channel);
  const suggestion = guideSuggestionLabel(channel);
  const pickable = providers.filter((p) => p.id !== "psip");

  async function openPicker() {
    setPicking(true);
    setError("");
    try {
      const res = (await getAntennaGuideMatches()) as { guide_channels?: Record<string, GuideOption[]> };
      setOptions({
        guide_channels: res?.guide_channels || {},
        providerNames: Object.fromEntries(pickable.map((p) => [p.id, p.name])),
      });
    } catch (err) {
      setError(errorText(err, "Guide channels didn't load."));
    }
  }

  async function save(providerId: string, guideChannelId: string | null) {
    setError("");
    try {
      await setAntennaGuideMatch({ channel_id: channel.id, provider_id: providerId, guide_channel_id: guideChannelId });
      setPicking(false);
      onChanged();
    } catch (err) {
      setError(errorText(err, "The guide match wasn't saved."));
    }
  }

  if (picking) {
    const groups = Object.entries(options?.guide_channels || {}).filter(([pid]) => pid !== "psip");
    return (
      <div className="agd-pick">
        <select
          className="lls-inp"
          aria-label={`Guide channel for ${channel.display_number}`}
          value={choice}
          onChange={(e) => setChoice(e.target.value)}
        >
          <option value="">Choose a guide channel…</option>
          {groups.map(([pid, list]) => (
            <optgroup key={pid} label={options?.providerNames[pid] || pid}>
              {list.map((g) => (
                <option key={`${pid}|${g.guide_channel_id}`} value={`${pid}|${g.guide_channel_id}`}>
                  {g.label}
                </option>
              ))}
              <option value={`${pid}|`}>No guide from this source</option>
            </optgroup>
          ))}
        </select>
        <button
          type="button"
          className="kit-btn--primary ant-sm"
          disabled={!choice}
          onClick={() => {
            const [pid, gid] = choice.split("|");
            save(pid, gid || null);
          }}
        >
          Save
        </button>
        <button type="button" className="kit-btn--ghost ant-sm" onClick={() => setPicking(false)}>
          Cancel
        </button>
        {error ? (
          <span className="agd-err" role="alert">
            {error}
          </span>
        ) : null}
      </div>
    );
  }

  return (
    <>
      {suggestion ? (
        <span className="agd-suggest">
          {suggestion.provider}
          <em>{suggestion.how}</em>
          <span className="agd-links">
            <button
              type="button"
              className="agd-change"
              aria-label={`Accept the suggested guide for ${channel.display_number}`}
              onClick={() =>
                channel.guide_suggestion &&
                save(channel.guide_suggestion.provider_id, channel.guide_suggestion.guide_channel_id)
              }
            >
              Accept
            </button>
            <button
              type="button"
              className="agd-change"
              aria-label={`Change the guide for ${channel.display_number}`}
              onClick={openPicker}
            >
              Change
            </button>
          </span>
        </span>
      ) : guide ? (
        <>
          {guide.provider}
          <em>
            {guide.how}
            {pickable.length ? (
              <button
                type="button"
                className="agd-change agd-change--inline"
                aria-label={`Change the guide for ${channel.display_number}`}
                onClick={openPicker}
              >
                Change
              </button>
            ) : null}
          </em>
        </>
      ) : (
        <>
          <StatusPill tone="warn">No guide</StatusPill>
          {pickable.length ? (
            <button
              type="button"
              className="agd-change"
              aria-label={`Pick a guide for ${channel.display_number}`}
              onClick={openPicker}
            >
              Pick
            </button>
          ) : null}
        </>
      )}
      {error ? (
        <span className="agd-err" role="alert">
          {error}
        </span>
      ) : null}
    </>
  );
}
