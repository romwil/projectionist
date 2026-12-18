import { useCallback, useEffect, useRef, useState } from "react";
import {
  deleteStudioLogo,
  getStudioLookHealth,
  patchStudioChannel,
  removeStudioMissing,
  type StudioRules,
  requestStudioMissing,
  uploadStudioLogo,
  type StudioLookHealth,
} from "../../../api/liveStudio";
import {
  BREAK_COPY,
  SOURCE_COLOURS,
  breakStyle,
  channelColour,
  clockAmPm,
  healthCounts,
  fillerRule,
  hoursMinutes,
  logoText,
  missingLine,
  stationIdRule,
} from "../../../lib/liveStudio";
import { toast } from "../../../lib/toast";
import CuratorTuneup from "./CuratorTuneup";
import StudioAudience from "./StudioAudience";
import StudioLogo from "./StudioLogo";
import StudioViewing from "./StudioViewing";
import { useStudio } from "./studioContext";

/** Studio · Look & health (design/boards/live-studio/look-health.html). */

type Tone = "ok" | "warn" | "err";

function dot(tone: Tone): string {
  return tone === "err" ? "var(--pj-err)" : tone === "warn" ? "var(--pj-warn)" : "var(--pj-ok)";
}

export default function StudioLook() {
  const { channel, save } = useStudio();
  const [extra, setExtra] = useState<StudioLookHealth | null>(null);
  const [extraError, setExtraError] = useState<string | null>(null);
  const [number, setNumber] = useState(String(channel.number));
  const [name, setName] = useState(channel.name);
  const [logo, setLogo] = useState(String(channel.look?.logo_text || ""));
  const [mode, setMode] = useState<"auto" | "upload">(channel.icon_url ? "upload" : "auto");
  const file = useRef<HTMLInputElement | null>(null);

  useEffect(() => setNumber(String(channel.number)), [channel.number]);
  useEffect(() => setName(channel.name), [channel.name]);
  useEffect(() => setLogo(String(channel.look?.logo_text || "")), [channel.look?.logo_text]);

  const loadExtra = useCallback(async () => {
    try {
      setExtra(await getStudioLookHealth(channel.id));
      setExtraError(null);
    } catch (err) {
      setExtraError(err instanceof Error ? err.message : "Couldn’t check the library.");
    }
  }, [channel.id]);

  const builtTo = channel.programme_until_ms;
  useEffect(() => {
    void loadExtra();
  }, [loadExtra, builtTo]);

  const colour = channelColour(channel);
  const draftChannel = {
    ...channel,
    name: name.trim() || channel.name,
    look: { ...channel.look, logo_text: logo.trim() },
    icon_url: mode === "auto" ? "" : channel.icon_url,
  };
  const shownNumber = Number(number) || channel.number;

  function saveNumber() {
    const value = Number(number);
    if (!Number.isInteger(value) || value < 1 || value > 9999) {
      setNumber(String(channel.number));
      toast({ text: "Channel numbers run from 1 to 9999.", tone: "error" });
      return;
    }
    if (value !== channel.number)
      void save(() => patchStudioChannel(channel.id, { number: value }));
  }

  function saveName() {
    const value = name.trim();
    if (!value) {
      setName(channel.name);
      return;
    }
    if (value !== channel.name) void save(() => patchStudioChannel(channel.id, { name: value }));
  }

  function saveLogoText() {
    const value = logo.trim().toUpperCase();
    setLogo(value);
    if (value !== String(channel.look?.logo_text || ""))
      void save(() => patchStudioChannel(channel.id, { look: { logo_text: value } }));
  }

  async function pickMode(next: "auto" | "upload") {
    if (next === mode) return;
    if (next === "auto") {
      setMode("auto");
      if (channel.icon_url) await save(() => deleteStudioLogo(channel.id));
      return;
    }
    setMode("upload");
    file.current?.click();
  }

  async function upload(picked: File | undefined) {
    if (!picked) {
      if (!channel.icon_url) setMode("auto");
      return;
    }
    const result = await save(() => uploadStudioLogo(channel.id, picked));
    if (!result && !channel.icon_url) setMode("auto");
  }

  // Start on the quarter hour: padding to :00/:15/:30/:45 (pad_max_ms 0 turns it off).
  const quarterHour = channel.rules?.pad_max_ms !== 0;
  const stationIds = stationIdRule(channel.rules);
  const filler = fillerRule(channel.rules);
  const breaks = breakStyle(channel.rules);
  const upNext = channel.up_next;
  const identNext = upNext ? clockAmPm(upNext.starts_at_ms).replace(/\s?[ap]m$/i, "") : "";

  function saveRules(rules: StudioRules) {
    return save(() => patchStudioChannel(channel.id, { rules }));
  }

  function folderOn(name: string): boolean {
    return filler.folders == null || filler.folders.includes(name);
  }

  function toggleFolder(name: string, on: boolean) {
    const all = (extra?.filler.folders || []).map((f) => f.name);
    const current = filler.folders == null ? all : filler.folders;
    const next = on ? [...new Set([...current, name])] : current.filter((f) => f !== name);
    const everything = all.every((f) => next.includes(f));
    void saveRules({ filler: { ...filler, folders: everything ? null : next } });
  }

  const health = channel.health;
  const notes = health?.notes || [];
  const counts = healthCounts(notes);
  const missing = extra?.missing || [];
  const thin = health?.thinnest_day;
  const repeats = health?.repeats;
  const runtime = health?.runtime;
  const removable = missing.filter((m) => m.can_remove);

  async function requestMissing() {
    const result = await save(() =>
      requestStudioMissing(
        channel.id,
        missing.map((m) => m.item_id),
      ),
    );
    if (result) {
      const n = result.requested.length;
      toast({
        text: n
          ? `Asked Seerr for ${n === 1 ? "1 title" : `${n} titles`}.${result.failed.length ? ` ${result.failed.length} couldn’t be requested.` : ""}`
          : "Seerr couldn’t take these requests.",
        tone: n ? "success" : "error",
      });
    }
  }

  async function removeMissing() {
    const result = await save(() =>
      removeStudioMissing(
        channel.id,
        removable.map((m) => m.item_id),
      ),
    );
    if (result) await loadExtra();
  }

  return (
    <div className="lsl" data-testid="lst-look">
      <section className="lsl-card" aria-labelledby="lsl-identity-h">
        <div className="lsl-card-h">
          <h3 className="lst-h3" id="lsl-identity-h">
            Identity
          </h3>
          <span className="lst-mut">Shown in the guide, the player and the Lobby</span>
        </div>
        <div className="lsl-identity">
          <div className="lsl-logo-col">
            <div data-testid="lsl-logo">
              <StudioLogo channel={draftChannel} size="lg" numberOverride={shownNumber} />
            </div>
            <div className="lsp-seg" role="radiogroup" aria-label="Logo">
              {(
                [
                  ["auto", "Auto"],
                  ["upload", "Upload"],
                ] as const
              ).map(([id, label]) => (
                <button
                  key={id}
                  type="button"
                  role="radio"
                  aria-checked={mode === id}
                  className={mode === id ? "is-on" : ""}
                  data-testid={`lsl-logo-${id}`}
                  onClick={() => void pickMode(id)}
                >
                  {label}
                </button>
              ))}
            </div>
            <input
              ref={file}
              type="file"
              accept="image/png,image/jpeg,image/gif,image/webp"
              className="lsl-file"
              data-testid="lsl-file"
              aria-label="Upload a square logo"
              onChange={(e) => {
                void upload(e.target.files?.[0]);
                e.target.value = "";
              }}
            />
            {mode === "upload" && channel.icon_url ? (
              <button
                type="button"
                className="btn btn-ghost btn-sm"
                onClick={() => file.current?.click()}
              >
                Replace image
              </button>
            ) : null}
          </div>
          <div className="lsl-fields">
            <label className="lss-field">
              <span className="lst-mut">Number</span>
              <input
                className="lst-inp lst-inp--num"
                inputMode="numeric"
                value={number}
                data-testid="lsl-number"
                onChange={(e) => setNumber(e.target.value.replace(/[^0-9]/g, "").slice(0, 4))}
                onBlur={saveNumber}
                onKeyDown={(e) => e.key === "Enter" && (e.target as HTMLInputElement).blur()}
              />
            </label>
            <label className="lss-field">
              <span className="lst-mut">Name</span>
              <input
                className="lst-inp"
                value={name}
                maxLength={60}
                data-testid="lsl-name"
                onChange={(e) => setName(e.target.value)}
                onBlur={saveName}
                onKeyDown={(e) => e.key === "Enter" && (e.target as HTMLInputElement).blur()}
              />
            </label>
            <div className="lss-field">
              <span className="lst-mut" id="lsl-colour-l">
                Colour
              </span>
              <div className="lsl-swatches" role="radiogroup" aria-labelledby="lsl-colour-l">
                {Array.from({ length: SOURCE_COLOURS }, (_, i) => i + 1).map((c) => (
                  <button
                    key={c}
                    type="button"
                    role="radio"
                    aria-checked={colour === c}
                    aria-label={`Colour ${c}`}
                    className={`lsl-swatch${colour === c ? " is-on" : ""}`}
                    style={{ background: `var(--pj-src-${c})` }}
                    data-testid={`lsl-colour-${c}`}
                    onClick={() =>
                      colour !== c &&
                      void save(() => patchStudioChannel(channel.id, { look: { colour: c } }))
                    }
                  />
                ))}
              </div>
            </div>
            <label className="lss-field">
              <span className="lst-mut">Logo text</span>
              <input
                className="lst-inp lsl-logotext"
                value={logo}
                maxLength={4}
                placeholder={logoText({ ...channel, look: { ...channel.look, logo_text: "" } })}
                data-testid="lsl-logotext"
                onChange={(e) => setLogo(e.target.value)}
                onBlur={saveLogoText}
                onKeyDown={(e) => e.key === "Enter" && (e.target as HTMLInputElement).blur()}
              />
            </label>
            <div className="lss-field">
              <span className="lst-mut">In the guide</span>
              <div className="lsl-guide" data-testid="lsl-guide">
                <StudioLogo channel={draftChannel} size="sm" numberOverride={shownNumber} />
                <span className="lst-mono lst-mut">{shownNumber}</span>
                <b>{draftChannel.name}</b>
              </div>
            </div>
          </div>
        </div>
      </section>

      <StudioAudience />

      <section className="lsl-card" aria-labelledby="lsl-between-h">
        <div className="lsl-card-h">
          <h3 className="lst-h3" id="lsl-between-h">
            Between programmes
          </h3>
        </div>
        <div className="lsl-between lsl-between--3">
          <div className="lsl-opt">
            <div className="lsl-opt-h">
              <b id="lsl-ident-l">Station IDs</b>
              <label className="settings-switch" data-testid="lsl-ident">
                <input
                  type="checkbox"
                  role="switch"
                  aria-labelledby="lsl-ident-l"
                  checked={stationIds.enabled}
                  onChange={(e) =>
                    void saveRules({
                      station_ids: e.target.checked
                        ? { enabled: true, every: stationIds.every }
                        : null,
                    })
                  }
                />
                <span className="settings-switch-track" aria-hidden="true" />
              </label>
            </div>
            <p className="lst-mut">
              A 5-second card with the logo,{" "}
              {stationIds.every === "hour" ? "once an hour." : "before each programme."}
            </p>
            <div className="lsl-ident" data-testid="lsl-ident-card" aria-hidden="true">
              <StudioLogo channel={draftChannel} size="sm" numberOverride={shownNumber} />
              <div>
                <div className="lsl-ident-name">{draftChannel.name}</div>
                <div className="lst-mono lst-mut">
                  {shownNumber} · UP NEXT{identNext ? ` ${identNext}` : ""}
                </div>
              </div>
            </div>
            {stationIds.enabled ? (
              <div
                className="lsp-seg lsp-seg--inline lsl-seg"
                role="radiogroup"
                aria-label="How often"
              >
                {(
                  [
                    ["programme", "Each programme"],
                    ["hour", "Once an hour"],
                  ] as const
                ).map(([id, label]) => (
                  <button
                    key={id}
                    type="button"
                    role="radio"
                    aria-checked={stationIds.every === id}
                    className={stationIds.every === id ? "is-on" : ""}
                    data-testid={`lsl-ident-${id}`}
                    onClick={() =>
                      stationIds.every !== id &&
                      void saveRules({ station_ids: { enabled: true, every: id } })
                    }
                  >
                    {label}
                  </button>
                ))}
              </div>
            ) : null}
          </div>
          <div className="lsl-opt">
            <div className="lsl-opt-h">
              <b id="lsl-filler-l">Filler</b>
              <label className="settings-switch" data-testid="lsl-filler-on">
                <input
                  type="checkbox"
                  role="switch"
                  aria-labelledby="lsl-filler-l"
                  checked={filler.mode === "clips"}
                  onChange={(e) =>
                    void saveRules({
                      filler: { ...filler, mode: e.target.checked ? "clips" : "card" },
                    })
                  }
                />
                <span className="settings-switch-track" aria-hidden="true" />
              </label>
            </div>
            <p className="lst-mut">
              {filler.mode === "clips"
                ? "Fills the gap to the next start time."
                : "Up-next card only: gaps and breaks show the card, no clips."}
            </p>
            <ul className="lsl-folders" data-testid="lsl-filler">
              {extra == null ? (
                <li className="lst-mut">Checking the folders…</li>
              ) : extra.filler.folders.length === 0 && !extra.filler.trailers?.available ? (
                <li className="lst-mut">
                  No filler folder is set up, so gaps show the up-next card.
                </li>
              ) : (
                <>
                  {extra.filler.folders.map((f) => (
                    <li key={f.name}>
                      <label className="lsl-check">
                        <input
                          type="checkbox"
                          disabled={filler.mode !== "clips" || !f.mounted}
                          checked={folderOn(f.name)}
                          onChange={(e) => toggleFolder(f.name, e.target.checked)}
                          data-testid={`lsl-folder-${f.name}`}
                        />
                        {f.name}
                      </label>
                      <span className="lst-mono lst-mut3">
                        {f.mounted ? `${f.clips} clips · ${f.minutes} min` : "not mounted"}
                      </span>
                    </li>
                  ))}
                  {extra.filler.trailers?.available ? (
                    <li>
                      <label className="lsl-check">
                        <input
                          type="checkbox"
                          disabled={filler.mode !== "clips"}
                          checked={filler.trailers}
                          onChange={(e) =>
                            void saveRules({ filler: { ...filler, trailers: e.target.checked } })
                          }
                          data-testid="lsl-trailers"
                        />
                        Trailers
                      </label>
                      <span className="lst-mono lst-mut3">{extra.filler.trailers.clips} clips</span>
                    </li>
                  ) : null}
                </>
              )}
            </ul>
          </div>
          <div className="lsl-opt">
            <div className="lsl-opt-h">
              <b>Breaks</b>
            </div>
            <p className="lst-mut">
              Mid-programme breaks, at the end of the intro when a show has one.
            </p>
            <div className="lsp-seg lsp-seg--inline lsl-seg" role="radiogroup" aria-label="Breaks">
              {(
                [
                  ["none", "None"],
                  ["light", "Light"],
                  ["classic", "Classic TV"],
                ] as const
              ).map(([id, label]) => (
                <button
                  key={id}
                  type="button"
                  role="radio"
                  aria-checked={breaks === id}
                  className={breaks === id ? "is-on" : ""}
                  data-testid={`lsl-breaks-${id}`}
                  onClick={() =>
                    breaks !== id && void saveRules({ breaks: id === "none" ? null : id })
                  }
                >
                  {label}
                </button>
              ))}
            </div>
            <p className="lst-mut">{BREAK_COPY[breaks]}</p>
          </div>
        </div>
        <div className="lsl-between">
          <div className="lsl-opt">
            <div className="lsl-opt-h">
              <b id="lsl-quarter-l">Start on the quarter hour</b>
              <label className="settings-switch" data-testid="lsl-quarter">
                <input
                  type="checkbox"
                  role="switch"
                  aria-labelledby="lsl-quarter-l"
                  checked={quarterHour}
                  onChange={(e) =>
                    void save(() =>
                      patchStudioChannel(channel.id, {
                        rules: { pad_max_ms: e.target.checked ? null : 0 },
                      }),
                    )
                  }
                />
                <span className="settings-switch-track" aria-hidden="true" />
              </label>
            </div>
            <p className="lst-mut">
              {quarterHour
                ? "Programmes start at :00, :15, :30 or :45; filler fills the gap."
                : "Programmes run back to back, with no filler between them."}
            </p>
          </div>
        </div>
      </section>

      <section className="lsl-card" aria-labelledby="lsl-health-h" data-testid="lsl-health">
        <div className="lsl-card-h">
          <h3 className="lst-h3" id="lsl-health-h">
            Health
          </h3>
          {counts ? (
            <span className="kit-pill kit-pill--warn">{counts}</span>
          ) : health && health.state === "ok" ? (
            <span className="kit-pill kit-pill--ok">Healthy</span>
          ) : null}
          {health?.checked_at_ms ? (
            <span className="lst-mut lsl-checked">
              Checked after each rebuild · {clockAmPm(health.checked_at_ms)}
            </span>
          ) : null}
        </div>
        {!health || health.state === "empty" ? (
          <p className="lst-mut lsl-empty">Health shows once the programme is built.</p>
        ) : (
          <div className="lsl-health">
            <div className="lsl-hrow" data-testid="lsl-thin">
              <span className="lst-dot" style={{ background: dot(thin?.thin ? "warn" : "ok") }} />
              <b>Thinnest day</b>
              <span className="lst-mono">{thin?.day || "—"}</span>
              <span className="lst-mut">
                {thin
                  ? `${hoursMinutes(thin.new_ms)} of new-to-the-week airings`
                  : "Not enough programme to tell yet"}
              </span>
            </div>
            <div className="lsl-hrow" data-testid="lsl-repeats">
              <span
                className="lst-dot"
                style={{ background: dot((repeats?.repeat_rate || 0) >= 0.1 ? "warn" : "ok") }}
              />
              <b>Repeat rate</b>
              <span className="lst-mono">{Math.round((repeats?.repeat_rate || 0) * 100)}%</span>
              <span className="lst-mut">
                {repeats?.repeated_titles
                  ? `${repeats.repeated_titles} ${repeats.repeated_titles === 1 ? "title airs" : "titles air"} more than once in 14 days; add a source or raise ‘Don’t repeat’`
                  : "Nothing repeats in the next 14 days"}
              </span>
            </div>
            <div className="lsl-hrow" data-testid="lsl-missing">
              <span
                className="lst-dot"
                style={{ background: dot(missing.length ? "err" : "ok") }}
              />
              <b>Not in the library</b>
              <span className="lst-mono">
                {extra == null
                  ? "…"
                  : missing.length === 1
                    ? "1 title"
                    : `${missing.length} titles`}
              </span>
              <span className="lst-mut">
                {extraError ? extraError : extra == null ? "Checking…" : missingLine(missing)}
              </span>
              {missing.length && extra?.seerr ? (
                <button
                  type="button"
                  className="btn btn-secondary btn-sm"
                  data-testid="lsl-request"
                  onClick={() => void requestMissing()}
                >
                  Request missing
                </button>
              ) : removable.length ? (
                <button
                  type="button"
                  className="btn btn-secondary btn-sm"
                  data-testid="lsl-remove"
                  onClick={() => void removeMissing()}
                >
                  Remove from list
                </button>
              ) : null}
            </div>
            <div className="lsl-hrow" data-testid="lsl-runtime">
              <span
                className="lst-dot"
                style={{ background: dot((runtime?.fit ?? 1) < 0.9 ? "warn" : "ok") }}
              />
              <b>Runtime fit</b>
              <span className="lst-mono">{Math.round((runtime?.fit ?? 1) * 100)}%</span>
              <span className="lst-mut">
                Average {Math.round(runtime?.filler_min_per_hour || 0)} min of filler per hour
              </span>
            </div>
          </div>
        )}
      </section>

      <StudioViewing />
      <CuratorTuneup />
    </div>
  );
}
