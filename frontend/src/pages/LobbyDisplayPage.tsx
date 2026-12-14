import { useEffect, useMemo, useState } from "react";
import { getSettings, saveSettings } from "../api/client";
import InlineAlert from "../components/InlineAlert";
import SettingsToggle from "../components/settings/SettingsToggle";
import WeatherNarrationPanel from "../components/admin/WeatherNarrationPanel";

const EMPTY = {
  enabled: false,
  orientation: "landscape",
  audience: "everyone",
  idle_mode: "empty",
  multi_mode: "rotator",
  header_mode: "dynamic",
  static_label: "",
  rotate_seconds: 12,
  host_port: 8791,
};

const FEED_EXAMPLES = [
  { id: "recently_added", label: "Recently added" },
  { id: "recently_released", label: "Recently released" },
  { id: "trending", label: "Trending" },
];

function lobbyKioskUrl(host: string, port: number, feed?: string) {
  const base = `http://${host}:${port}/`;
  if (!feed || feed === "recently_added") return base;
  return `${base}?feed=${encodeURIComponent(feed)}`;
}

export default function LobbyDisplayPage() {
  const [theater, setTheater] = useState<any>(EMPTY);
  const [saveStatus, setSaveStatus] = useState<{ type: string; message: string } | null>(null);
  const [saving, setSaving] = useState(false);
  const [ready, setReady] = useState(false);
  const [copyStatus, setCopyStatus] = useState<string | null>(null);
  const [lanHost, setLanHost] = useState("<nas-ip>");

  useEffect(() => {
    if (typeof window !== "undefined" && window.location.hostname) {
      setLanHost(window.location.hostname);
    }
  }, []);

  useEffect(() => {
    getSettings()
      .then((data) => {
        setTheater((prev: any) => ({ ...prev, ...(data.theater || {}) }));
        setReady(true);
      })
      .catch((error: unknown) => {
        setSaveStatus({
          type: "error",
          message: (error as { message?: string }).message || "Could not load settings.",
        });
        setReady(true);
      });
  }, []);

  function patch(next: Record<string, unknown>) {
    setTheater((prev: any) => ({ ...prev, ...next }));
  }

  async function handleSave(event: React.FormEvent) {
    event.preventDefault();
    setSaving(true);
    setSaveStatus(null);
    try {
      const current = await getSettings();
      const payload = {
        ...current,
        theater: {
          enabled: Boolean(theater.enabled),
          orientation: theater.orientation === "portrait" ? "portrait" : "landscape",
          audience: theater.audience === "household" ? "household" : "everyone",
          idle_mode: theater.idle_mode === "now_available" ? "now_available" : "empty",
          multi_mode: theater.multi_mode === "panelled" ? "panelled" : "rotator",
          header_mode: theater.header_mode === "static" ? "static" : "dynamic",
          static_label: String(theater.static_label || "").slice(0, 24),
          rotate_seconds: Math.max(8, Math.min(60, Number(theater.rotate_seconds) || 12)),
        },
      };
      const saved = await saveSettings(payload);
      setTheater((prev: any) => ({ ...prev, ...(saved.theater || {}) }));
      setSaveStatus({ type: "success", message: "Lobby display settings saved." });
    } catch (error: unknown) {
      setSaveStatus({
        type: "error",
        message: (error as { message?: string }).message || "Save failed.",
      });
    } finally {
      setSaving(false);
    }
  }

  async function copyUrl(feed?: string) {
    const port = Number(theater.host_port) || 8791;
    const url = lobbyKioskUrl(lanHost, port, feed);
    try {
      await navigator.clipboard.writeText(url);
      setCopyStatus(`Copied ${feed ? `?feed=${feed}` : "kiosk URL"}`);
      window.setTimeout(() => setCopyStatus(null), 2400);
    } catch {
      setCopyStatus("Could not copy — select the URL manually.");
    }
  }

  const port = Number(theater.host_port) || 8791;
  const kioskUrl = useMemo(() => lobbyKioskUrl(lanHost, port), [lanHost, port]);
  const previewUrl = theater.enabled ? kioskUrl : null;

  if (!ready) {
    return (
      <div className="page-shell config-page" data-testid="lobby-display-page">
        <p className="editorial-meta">Loading lobby settings…</p>
      </div>
    );
  }

  return (
    <div className="page-shell config-page lobby-admin-page" data-testid="lobby-display-page">
      <header className="page-header">
        <div>
          <h1>Lobby &amp; Weather Channel</h1>
          <p className="page-lead">The shared screen and the Weather Channel.</p>
        </div>
      </header>

      {saveStatus ? (
        <InlineAlert type={saveStatus.type} message={saveStatus.message} />
      ) : null}
      {copyStatus ? <InlineAlert type="info" message={copyStatus} /> : null}

      <div className="lls-g2">
        <div className="lls-stack">
          <form onSubmit={handleSave}>
            <section className="lls-card" data-testid="lobby-theater-panel">
              <h2 className="lls-ch">Lobby</h2>

              <div className="lls-row">
                <div className="lls-row-copy">
                  <p className="lls-row-title">Enable lobby display</p>
                  <p className="lls-row-desc">
                    Serves the wall screen on LAN port <code>{port}</code>. Do not reverse-proxy to the
                    public internet.
                  </p>
                </div>
                <div className="lls-row-actions">
                  <SettingsToggle
                    checked={Boolean(theater.enabled)}
                    onChange={(enabled) => patch({ enabled })}
                    label="Enable lobby display"
                    hideLabel
                    testId="lobby-enabled-toggle"
                  />
                </div>
              </div>

              <div className="lls-row">
                <div className="lls-row-copy">
                  <p className="lls-row-title">Screen</p>
                  <p className="lls-row-desc">Orientation and poster framing on the wall display.</p>
                </div>
                <div className="lls-row-actions">
                  <select
                    className="lls-sel"
                    value={theater.orientation || "landscape"}
                    onChange={(e) => patch({ orientation: e.target.value })}
                    data-testid="lobby-orientation"
                  >
                    <option value="landscape">Landscape</option>
                    <option value="portrait">Portrait</option>
                  </select>
                </div>
              </div>

              <div className="lls-row">
                <div className="lls-row-copy">
                  <p className="lls-row-title">Audience</p>
                  <p className="lls-row-desc">Which sessions appear on the marquee.</p>
                </div>
                <div className="lls-row-actions">
                  <select
                    className="lls-sel"
                    value={theater.audience || "everyone"}
                    onChange={(e) => patch({ audience: e.target.value })}
                    data-testid="lobby-audience"
                  >
                    <option value="everyone">Everyone on the Plex server</option>
                    <option value="household">Household members only</option>
                  </select>
                </div>
              </div>

              <div className="lls-row">
                <div className="lls-row-copy">
                  <p className="lls-row-title">When idle</p>
                  <p className="lls-row-desc">Rotate recently added arrivals when nothing is playing.</p>
                </div>
                <div className="lls-row-actions">
                  <select
                    className="lls-sel"
                    value={theater.idle_mode || "empty"}
                    onChange={(e) => patch({ idle_mode: e.target.value })}
                    data-testid="lobby-idle-mode"
                  >
                    <option value="empty">Empty well</option>
                    <option value="now_available">Rotate recently added movies</option>
                  </select>
                </div>
              </div>

              <div className="lls-row">
                <div className="lls-row-copy">
                  <p className="lls-row-title">Multiple sessions</p>
                  <p className="lls-row-desc">How simultaneous streams appear on the screen.</p>
                </div>
                <div className="lls-row-actions">
                  <select
                    className="lls-sel"
                    value={theater.multi_mode || "rotator"}
                    onChange={(e) => patch({ multi_mode: e.target.value })}
                    data-testid="lobby-multi-mode"
                  >
                    <option value="rotator">One lightbox, rotate</option>
                    <option value="panelled">Hallway row of lightboxes</option>
                  </select>
                </div>
              </div>

              <div className="lls-row">
                <div className="lls-row-copy">
                  <p className="lls-row-title">Header plate</p>
                  <p className="lls-row-desc">Dynamic shows NOW PLAYING; Static keeps your fixed title.</p>
                </div>
                <div className="lls-row-actions">
                  <select
                    className="lls-sel"
                    value={theater.header_mode || "dynamic"}
                    onChange={(e) => patch({ header_mode: e.target.value })}
                    data-testid="lobby-header-mode"
                  >
                    <option value="dynamic">Dynamic</option>
                    <option value="static">Static label</option>
                  </select>
                </div>
              </div>

              {theater.header_mode === "static" ? (
                <div className="lls-row">
                  <div className="lls-row-copy">
                    <p className="lls-row-title">Static label</p>
                    <p className="lls-row-desc">Up to 24 characters shown on the marquee plate.</p>
                  </div>
                  <div className="lls-row-actions">
                    <input
                      type="text"
                      className="lls-inp"
                      maxLength={24}
                      value={theater.static_label || ""}
                      onChange={(e) => patch({ static_label: e.target.value })}
                      placeholder="NOW PLAYING"
                      data-testid="lobby-static-label"
                    />
                  </div>
                </div>
              ) : null}

              <div className="lls-row">
                <div className="lls-row-copy">
                  <p className="lls-row-title">Rotate interval (seconds)</p>
                  <p className="lls-row-desc">Seconds per poster when rotating.</p>
                </div>
                <div className="lls-row-actions">
                  <input
                    type="number"
                    className="lls-inp"
                    style={{ width: 96 }}
                    min={8}
                    max={60}
                    value={theater.rotate_seconds || 12}
                    onChange={(e) => patch({ rotate_seconds: Number(e.target.value) || 12 })}
                    data-testid="lobby-rotate-seconds"
                  />
                </div>
              </div>

              <div className="lls-row">
                <div className="lls-row-copy">
                  <p className="lls-row-title">Open the lobby</p>
                  <p className="lls-row-desc">
                    <code data-testid="lobby-kiosk-url">{kioskUrl}</code>
                  </p>
                </div>
                <div className="lls-row-actions">
                  <a
                    href={kioskUrl}
                    target="_blank"
                    rel="noreferrer"
                    className="btn-link"
                    data-testid="lobby-open-kiosk"
                  >
                    Open
                  </a>
                  <button
                    type="button"
                    className="ghost"
                    data-testid="lobby-copy-url"
                    onClick={() => copyUrl()}
                  >
                    Copy URL
                  </button>
                  <button type="submit" className="primary" disabled={saving} data-testid="lobby-save">
                    {saving ? "Saving…" : "Save"}
                  </button>
                </div>
              </div>
            </section>
          </form>

          <section className="lls-card" data-testid="lobby-music-card">
            <h2 className="lls-ch">Music</h2>
            <div className="lls-row">
              <div className="lls-row-copy">
                <p className="lls-row-title">Weather Channel music</p>
                <p className="lls-row-desc">Smooth jazz or ambient tracks behind the forecast.</p>
              </div>
              <div className="lls-row-actions">
                <input
                  type="text"
                  className="lls-inp lls-inp-mono"
                  value="/data/music/weather"
                  disabled
                  aria-label="Weather Channel music folder"
                />
                <span className="lls-coming-soon">Coming soon</span>
              </div>
            </div>
            <div className="lls-row">
              <div className="lls-row-copy">
                <p className="lls-row-title">Shuffle</p>
                <p className="lls-row-desc">Play tracks in random order.</p>
              </div>
              <div className="lls-row-actions">
                <span className="lls-coming-soon">Coming soon</span>
              </div>
            </div>
          </section>

          <aside className="lls-card" data-testid="lobby-setup-guide">
            <h2 className="lls-ch">Feed URLs &amp; preview</h2>
            <div className="lls-panel-pad">
              <ul className="lobby-feed-list">
                {FEED_EXAMPLES.map((feed) => {
                  const url = lobbyKioskUrl(lanHost, port, feed.id);
                  return (
                    <li key={feed.id}>
                      <span>
                        <strong>{feed.label}</strong> — <code>{url}</code>
                      </span>
                      <button
                        type="button"
                        className="ghost lobby-feed-copy"
                        data-testid={`lobby-copy-feed-${feed.id}`}
                        onClick={() => copyUrl(feed.id)}
                      >
                        Copy
                      </button>
                    </li>
                  );
                })}
              </ul>
              {previewUrl ? (
                <div style={{ marginTop: 14 }}>
                  <p className="editorial-meta">Scaled iframe — same URL your wall screen loads.</p>
                  <iframe
                    title="Lobby kiosk preview"
                    className="lobby-setup-preview"
                    src={previewUrl}
                    data-testid="lobby-preview-iframe"
                  />
                </div>
              ) : null}
            </div>
          </aside>
        </div>

        <div className="lls-stack">
          <section className="lls-card" data-testid="lobby-weather-card">
            <h2 className="lls-ch">Weather Channel narration</h2>
            <div className="lls-weather-wrap">
              <WeatherNarrationPanel embedded />
            </div>
          </section>
        </div>
      </div>
    </div>
  );
}
