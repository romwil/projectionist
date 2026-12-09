import { useCallback, useEffect, useState } from "react";
import { getLiveWeatherAdmin, saveLiveWeatherAdmin } from "../../api/client";

type Status = Record<string, any>;

function megabytes(bytes: unknown): string {
  const n = Number(bytes) || 0;
  return `${Math.max(1, Math.round(n / 1_000_000))} MB`;
}

/**
 * Owner controls for Weather Channel narration: local neural voice (downloaded
 * on enable, never baked into the image), voice and pace, optional Windy
 * webcams key, and a read-only preview of the scripts now on air.
 */
export default function WeatherNarrationPanel({ embedded = false }: { embedded?: boolean }) {
  const [status, setStatus] = useState<Status | null>(null);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [windyKey, setWindyKey] = useState("");

  const load = useCallback(async () => {
    try {
      setStatus((await getLiveWeatherAdmin()) as Status);
    } catch (error: unknown) {
      setMessage((error as any)?.message || "Could not load Weather narration settings.");
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  const narration = status?.narration || {};
  const downloading = !!narration.downloading;
  useEffect(() => {
    if (!downloading) return undefined;
    const id = window.setInterval(load, 2_000);
    return () => window.clearInterval(id);
  }, [downloading, load]);

  async function save(body: Record<string, unknown>, done: string) {
    setBusy(true);
    setMessage("");
    try {
      setStatus((await saveLiveWeatherAdmin(body)) as Status);
      setMessage(done);
    } catch (error: unknown) {
      setMessage((error as any)?.message || "Could not save Weather narration settings.");
    } finally {
      setBusy(false);
    }
  }

  const engines: Array<{
    id: string;
    label: string;
    voices: Array<{ id: string; label: string }>;
  }> = narration.engines || [];
  const engine = engines.find((e) => e.id === narration.engine) || engines[0];
  const total = Number(narration.download_total_bytes) || 0;
  const done = Number(narration.download_done_bytes) || 0;
  const previews: Array<{
    place: string;
    scripts: Record<string, Array<{ text: string; source: string }>>;
  }> = status?.previews || [];

  return (
    <div
      className={embedded ? "wx-panel wx-panel--embedded" : "service-card wx-panel"}
      data-testid="weather-narration-panel"
    >
      {!embedded ? <h3 className="wx-title">Weather Channel narration</h3> : null}
      <p className="wx-lead">
        A local voice on this server reads each forecast segment. The voice model downloads once
        when you turn narration on ({megabytes(narration.download_bytes)} for this voice). If the
        voice is off or fails, viewers see captions instead. Browsers never synthesize speech.
      </p>

      <div className="wx-row">
        <div className="wx-row-copy">
          <label className="wx-row-title" htmlFor="weather-narration-enabled">
            Narrate the forecast
          </label>
          <p className="wx-row-desc">
            {narration.enabled && narration.installed
              ? "Voice installed on this server."
              : "Read each forecast segment aloud with a local voice."}
          </p>
        </div>
        <label className="kit-switch">
          <input
            id="weather-narration-enabled"
            type="checkbox"
            role="switch"
            data-testid="weather-narration-enabled"
            checked={!!narration.enabled}
            disabled={busy || !status}
            aria-label="Narrate the forecast"
            onChange={(e) =>
              save(
                { narration_enabled: e.target.checked },
                e.target.checked
                  ? narration.installed
                    ? "Narration on."
                    : "Narration on. Downloading the voice model…"
                  : "Narration off. The forecast is captioned.",
              )
            }
          />
          <span className="kit-switch-track" aria-hidden="true" />
        </label>
      </div>

      {downloading ? (
        <div className="wx-progress" data-testid="weather-narration-progress">
          <progress max={total || 1} value={done} aria-label="Voice model download" />
          <span>
            {megabytes(done)} of {megabytes(total)}
          </span>
        </div>
      ) : null}
      {narration.download_error ? (
        <p className="wx-note" role="status">
          Voice download failed: {narration.download_error}
        </p>
      ) : null}
      {narration.enabled && narration.installed ? (
        <p className="wx-note" data-testid="weather-narration-ready">
          Voice installed.
        </p>
      ) : null}
      {narration.enabled && narration.engine_available === false ? (
        <p className="wx-note">
          The {engine?.label || narration.engine} engine is not installed in this image, so viewers
          get captions.
        </p>
      ) : null}

      <div className="wx-fields">
        <label className="wx-field">
          <span className="wx-field-label">Voice engine</span>
          <select
            className="lls-sel wx-control"
            data-testid="weather-tts-engine"
            value={narration.engine || ""}
            disabled={busy || !status}
            onChange={(e) =>
              save({ tts_engine: e.target.value, tts_voice: "" }, "Voice engine saved.")
            }
          >
            {engines.map((e) => (
              <option key={e.id} value={e.id}>
                {e.label}
              </option>
            ))}
          </select>
        </label>

        <div className="wx-field-split">
          <label className="wx-field">
            <span className="wx-field-label">Voice</span>
            <select
              className="lls-sel wx-control"
              data-testid="weather-tts-voice"
              value={narration.voice || ""}
              disabled={busy || !status}
              onChange={(e) => save({ tts_voice: e.target.value }, "Voice saved.")}
            >
              {(engine?.voices || []).map((v) => (
                <option key={v.id} value={v.id}>
                  {v.label}
                </option>
              ))}
            </select>
          </label>

          <label className="wx-field">
            <span className="wx-field-label">Pace</span>
            <select
              className="lls-sel wx-control"
              data-testid="weather-tts-rate"
              value={String(narration.rate ?? 1)}
              disabled={busy || !status}
              onChange={(e) => save({ tts_rate: Number(e.target.value) }, "Pace saved.")}
            >
              <option value="0.9">Relaxed</option>
              <option value="1">Normal</option>
              <option value="1.1">Brisk</option>
            </select>
          </label>
        </div>

        <div className="wx-field">
          <label className="wx-field-label" htmlFor="weather-windy-key-input">
            Windy webcams key (optional)
          </label>
          <div className="wx-key-row">
            <input
              id="weather-windy-key-input"
              className="lls-inp wx-control"
              type="password"
              autoComplete="off"
              data-testid="weather-windy-key"
              placeholder={
                status?.windy_api_key_set
                  ? "Saved — enter a new key to replace"
                  : "Not set — no webcams board"
              }
              value={windyKey}
              onChange={(e) => setWindyKey(e.target.value)}
            />
            <button
              type="button"
              className="ghost"
              disabled={busy || !windyKey.trim()}
              onClick={async () => {
                await save(
                  { windy_api_key: windyKey.trim() },
                  "Windy key saved. Webcams appear on the next refresh.",
                );
                setWindyKey("");
              }}
            >
              Save key
            </button>
            {status?.windy_api_key_set ? (
              <button
                type="button"
                className="ghost"
                disabled={busy}
                onClick={() =>
                  save({ clear_windy_api_key: true }, "Windy key removed. No webcams board.")
                }
              >
                Remove key
              </button>
            ) : null}
          </div>
        </div>
      </div>

      <div className="wx-section">
        <h3 className="wx-subhead">Headlines</h3>
        <p className="wx-lead">
          Local, national, and world headlines sit on the weather channel. Local headlines stay a
          news search for the place. Youth members do not see headlines unless you allow it. Turning
          headlines off also stops the news fetches.
        </p>

        <div className="wx-row">
          <div className="wx-row-copy">
            <label className="wx-row-title" htmlFor="weather-headlines-enabled">
              Show headlines
            </label>
            <p className="wx-row-desc">Include local, national, and world news cards on air.</p>
          </div>
          <label className="kit-switch">
            <input
              id="weather-headlines-enabled"
              type="checkbox"
              role="switch"
              data-testid="weather-headlines-enabled"
              checked={status?.headlines_enabled !== false}
              disabled={busy || !status}
              aria-label="Show headlines"
              onChange={(e) =>
                save(
                  { headlines_enabled: e.target.checked },
                  e.target.checked ? "Headlines on." : "Headlines off. The news feeds stop.",
                )
              }
            />
            <span className="kit-switch-track" aria-hidden="true" />
          </label>
        </div>

        <div className="wx-row">
          <div className="wx-row-copy">
            <label className="wx-row-title" htmlFor="weather-youth-headlines">
              Youth members can see headlines
            </label>
            <p className="wx-row-desc">
              Off by default so Youth accounts see weather without news headlines.
            </p>
          </div>
          <label className="kit-switch">
            <input
              id="weather-youth-headlines"
              type="checkbox"
              role="switch"
              data-testid="weather-youth-headlines"
              checked={!!status?.youth_headlines}
              disabled={busy || !status || status?.headlines_enabled === false}
              aria-label="Youth members can see headlines"
              onChange={(e) =>
                save(
                  { youth_headlines: e.target.checked },
                  e.target.checked
                    ? "Youth members can see headlines."
                    : "Youth members do not see headlines.",
                )
              }
            />
            <span className="kit-switch-track" aria-hidden="true" />
          </label>
        </div>
      </div>

      {status?.alerts_note ? <p className="wx-note">{status.alerts_note}</p> : null}
      <p className="wx-note">
        {status?.llm_configured
          ? "Scripts are written by your household AI from the forecast numbers, then checked against them."
          : "No household AI is set up, so scripts use built-in templates."}
      </p>

      {previews.length ? (
        <details className="weather-script-preview wx-preview" data-testid="weather-script-preview">
          <summary>Scripts on air now</summary>
          {previews.map((preview) => (
            <div key={preview.place}>
              <h4>{preview.place}</h4>
              <dl>
                {Object.entries(preview.scripts).map(([segment, rows]) => (
                  <div key={segment}>
                    <dt>{segment.replace(/_/g, " ")}</dt>
                    {rows.map((row, index) => (
                      <dd key={index}>
                        {row.text} <span className="muted">({row.source})</span>
                      </dd>
                    ))}
                  </div>
                ))}
              </dl>
            </div>
          ))}
        </details>
      ) : null}

      {message ? (
        <p className="wx-status" role="status" data-testid="weather-narration-status">
          {message}
        </p>
      ) : null}
    </div>
  );
}
