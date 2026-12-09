import { useState } from "react";
import { Link } from "react-router-dom";
import { useConfirmModal } from "../hooks/useConfirmModal";

const FIELD_LABELS = {
  movies_root: "Movie library path",
  tv_root: "TV library path",
  radarr_root_folder: "Radarr root folder",
  sonarr_root_folder: "Sonarr root folder",
  library_sync_interval_hours: "Auto-sync every (hours)",
  tv_page_size: "TV titles per sync page",
  library_enrich_workers: "Parallel enrich workers",
  library_sync_hour: "Preferred sync hour",
};

const FIELD_HELP = {
  movies_root:
    "Container path for movies (usually /movies). Bind-mount the host library read-write. PROJECTIONIST_MOVIE_MEDIA wins when set.",
  tv_root:
    "Container path for TV (usually /tv). Bind-mount the host library read-write so Investigate can rename files. PROJECTIONIST_TV_MEDIA wins when set.",
  library_enrich_workers: "Titles enriched in parallel during sync. Lower if the host feels busy.",
};

const DISK_PATH_FIELDS = ["movies_root", "tv_root", "radarr_root_folder", "sonarr_root_folder"];
const SYNC_FIELDS = ["library_sync_interval_hours", "tv_page_size", "library_enrich_workers"];

function fieldLabel(key: string) {
  return (FIELD_LABELS as Record<string, string>)[key] || key.replace(/_/g, " ");
}

type InlineAlertProps = {
  type?: any;
  message?: React.ReactNode;
};

function InlineAlert({ type, message }: InlineAlertProps) {
  if (!message || (type !== "success" && type !== "error")) return null;
  return (
    <div className={`inline-alert inline-alert-${type}`} role="alert">
      {message}
    </div>
  );
}

function parseNumericSetting(key: string, raw: string) {
  if (key.endsWith("_hours") || key === "tv_page_size" || key === "library_enrich_workers") {
    return Number(raw || 0);
  }
  return raw;
}

type McpKeyRowProps = {
  which?: string;
  settings?: any;
  revealed?: any;
  busy?: boolean;
  onRotate?: (...args: any[]) => void;
  onClear?: (...args: any[]) => void;
  onCopy?: (...args: any[]) => void;
};

function McpKeyRow({ which, settings, revealed, busy, onRotate, onClear, onCopy }: McpKeyRowProps) {
  const field = which === "privacy" ? "mcp_api_key" : "mcp_full_api_key";
  const envName =
    which === "privacy" ? "PROJECTIONIST_MCP_API_KEY" : "PROJECTIONIST_MCP_FULL_API_KEY";
  const title = which === "privacy" ? "Privacy MCP key" : "Full MCP key";
  const description =
    which === "privacy"
      ? "Limited apps — public schema, read-only tools."
      : "Trusted in-stack — internal fields + confirm-gated *arr tools.";
  const configured = Boolean(settings?.[`${field}_set`]);
  const hint = settings?.[`${field}_hint`] || "";
  const source = settings?.[`${field}_source`] || "";
  const rotating = (busy as any) === `rotate-${which}`;
  const clearing = (busy as any) === `clear-${which}`;

  return (
    <article className="mcp-key-row" data-testid={`mcp-key-${which}`}>
      <div className="mcp-key-row-body">
        <div className="mcp-key-row-title">
          <h3>{title}</h3>
          <span
            className={`config-badge ${configured ? "config-badge-ok" : "config-badge-muted"}`}
            data-testid={`mcp-key-${which}-status`}
          >
            {configured ? "Set" : "Not set"}
          </span>
        </div>
        <p className="mcp-key-desc">{description}</p>
        {configured ? (
          <p className="mcp-key-meta">
            {hint ? (
              <>
                Key ends with <code>{hint}</code>
              </>
            ) : (
              "Key configured."
            )}
            {source === "env"
              ? " · Set by the host environment"
              : source
                ? ` · Source: ${source}`
                : null}
          </p>
        ) : (
          <p className="mcp-key-meta">HTTP MCP stays disabled for this mode until a key is set.</p>
        )}
        <details className="config-advanced-details" data-testid={`mcp-key-${which}-env`}>
          <summary>Advanced</summary>
          <p className="wizard-note">
            Env override: <code className="mcp-key-env-chip">{envName}</code>
          </p>
        </details>
        {revealed ? (
          <label className="mcp-key-reveal">
            <span>New key (copy now)</span>
            <div className="mcp-key-reveal-row">
              <input
                type="text"
                readOnly
                value={revealed}
                data-testid={`mcp-key-${which}-revealed`}
              />
              <button type="button" className="ghost" onClick={onCopy}>
                Copy
              </button>
            </div>
          </label>
        ) : null}
      </div>
      <div className="mcp-key-row-actions">
        <button
          type="button"
          className="ghost"
          data-testid={`mcp-key-${which}-rotate`}
          disabled={Boolean(busy)}
          onClick={onRotate}
        >
          {rotating ? "Regenerating…" : configured ? "Regenerate" : "Generate"}
        </button>
        {configured && source !== "env" ? (
          <button
            type="button"
            className="ghost"
            data-testid={`mcp-key-${which}-clear`}
            disabled={Boolean(busy)}
            onClick={onClear}
          >
            {clearing ? "Clearing…" : "Clear"}
          </button>
        ) : null}
      </div>
    </article>
  );
}

type AdvancedSettingsProps = {
  settings?: any;
  updateSettings?: any;
  onSavePathsAndSync?: (...args: any[]) => void;
  onRotateMcpKey?: (...args: any[]) => void;
  onClearMcpKey?: (...args: any[]) => void;
  onCopyMcpKey?: (...args: any[]) => void;
  onRemoteMcp?: (enabled: boolean) => void;
  mcpRevealedKeys?: any;
  mcpKeyBusy?: any;
  saveAlert?: any;
  mcpAlert?: any;
};

export default function AdvancedSettings({
  settings,
  updateSettings,
  onSavePathsAndSync,
  onRotateMcpKey,
  onClearMcpKey,
  onCopyMcpKey,
  onRemoteMcp,
  mcpRevealedKeys,
  mcpKeyBusy,
  saveAlert,
  mcpAlert,
}: AdvancedSettingsProps) {
  const { confirm, modal } = useConfirmModal();
  const [carefulNotice, setCarefulNotice] = useState("");

  async function handleRestartConfirm() {
    const ok = await confirm({
      title: "Restart the server?",
      body: 'Everyone watching sees "Back in a moment" for about 20 seconds.',
      confirmLabel: "Restart",
      danger: true,
    });
    if (ok) {
      setCarefulNotice(
        "In-app server restart is coming soon — restart the Projectionist container from your host.",
      );
    }
  }

  async function handleClearCachesConfirm() {
    const ok = await confirm({
      title: "Clear artwork and search caches?",
      body: "Artwork and search caches rebuild over the next hour.",
      confirmLabel: "Clear caches",
      danger: true,
    });
    if (ok) {
      setCarefulNotice("Cache clearing endpoint is coming soon.");
    }
  }

  const llmSummary = [settings?.llm_provider, settings?.llm_model].filter(Boolean).join(" · ") || "Configured under Connections";

  return (
    <div className="advanced-settings" data-testid="advanced-settings">
      <div className="mna-g2" data-testid="advanced-board-grid">
        <div className="mna-stack">
          <section className="mna-card" data-testid="advanced-config-card">
            <h2 className="mna-ch">Configuration</h2>
            <div className="mna-row">
              <div className="mna-row-copy">
                <p className="mna-row-title">Configuration</p>
                <p className="mna-row-desc">
                  Every setting as a file, for backups or moving servers.
                </p>
              </div>
              <div className="mna-row-actions">
                <span className="mna-coming-soon">Coming soon</span>
              </div>
            </div>
            <div className="mna-row">
              <div className="mna-row-copy">
                <p className="mna-row-title">Onboarding steps</p>
                <p className="mna-row-desc">Show the first-run checklist again.</p>
              </div>
              <div className="mna-row-actions">
                <span className="mna-coming-soon">Coming soon</span>
              </div>
            </div>
            <div className="mna-row">
              <div className="mna-row-copy">
                <p className="mna-row-title">Data folder</p>
                <p className="mna-row-desc">Container configuration directory.</p>
              </div>
              <div className="mna-row-actions">
                <input
                  type="text"
                  className="mna-inp mna-inp-mono"
                  style={{ width: 150, minWidth: 120 }}
                  value="/config"
                  readOnly
                  aria-label="Data folder"
                />
              </div>
            </div>
          </section>

          <section className="mna-card" data-testid="advanced-llm-card">
            <h2 className="mna-ch">Language model</h2>
            <div className="mna-row">
              <div className="mna-row-copy">
                <p className="mna-row-title">Language model</p>
                <p className="mna-row-desc">{llmSummary}</p>
              </div>
              <div className="mna-row-actions">
                <Link to="/admin/connections" className="btn-link ghost">
                  Connections
                </Link>
              </div>
            </div>
            <div className="mna-row">
              <div className="mna-row-copy">
                <p className="mna-row-title">Monthly cap</p>
                <p className="mna-row-desc">Stops non-essential calls at the cap.</p>
              </div>
              <div className="mna-row-actions">
                <span className="mna-coming-soon">Coming soon</span>
              </div>
            </div>
          </section>
        </div>

        <div className="mna-stack">
          <section className="mna-card" data-testid="advanced-support-card">
            <h2 className="mna-ch">Support</h2>
            <div className="mna-row">
              <div className="mna-row-copy">
                <p className="mna-row-title">Diagnostics</p>
                <p className="mna-row-desc">A bundle for troubleshooting; secrets removed.</p>
              </div>
              <div className="mna-row-actions">
                <span className="mna-coming-soon">Coming soon</span>
              </div>
            </div>
            <div className="mna-row">
              <div className="mna-row-copy">
                <p className="mna-row-title">Server logs</p>
                <p className="mna-row-desc">Inspect recent activity with secrets stripped.</p>
              </div>
              <div className="mna-row-actions">
                <Link to="/admin/logs" className="btn-link ghost">
                  Open logs
                </Link>
              </div>
            </div>
          </section>

          <section className="mna-card mna-dz" data-testid="advanced-danger-card">
            <h2 className="mna-ch">Careful</h2>
            <div className="mna-row">
              <div className="mna-row-copy">
                <p className="mna-row-title">Restart the server</p>
                <p className="mna-row-desc">
                  Everyone watching sees &ldquo;Back in a moment&rdquo; for about 20 seconds.
                </p>
              </div>
              <div className="mna-row-actions">
                <button
                  type="button"
                  className="mna-btnd"
                  data-testid="advanced-restart-btn"
                  onClick={() => void handleRestartConfirm()}
                >
                  Restart
                </button>
              </div>
            </div>
            <div className="mna-row">
              <div className="mna-row-copy">
                <p className="mna-row-title">Clear caches</p>
                <p className="mna-row-desc">
                  Artwork and search caches rebuild over the next hour.
                </p>
              </div>
              <div className="mna-row-actions">
                <button
                  type="button"
                  className="mna-btnd"
                  data-testid="advanced-clear-caches-btn"
                  onClick={() => void handleClearCachesConfirm()}
                >
                  Clear
                </button>
              </div>
            </div>
            {carefulNotice ? (
              <div className="mna-pad" data-testid="advanced-careful-notice">
                <p className="mna-row-desc">{carefulNotice}</p>
              </div>
            ) : null}
          </section>
        </div>
      </div>

      <div className="advanced-settings-group" data-testid="advanced-paths-sync">
        <section className="config-panel">
          <header className="config-panel-header">
            <h2>Disk paths</h2>
            <p className="config-panel-lead">
              TV and movie library paths this container can see. Bind-mount them read-write (
              <code>/tv</code> and <code>/movies</code>) so Investigate can rename files on disk.
            </p>
          </header>
          <div className="config-grid config-grid-2col">
            {DISK_PATH_FIELDS.map((key) => (
              <label key={key} className="config-form-field">
                <span>{fieldLabel(key)}</span>
                <input
                  type="text"
                  value={settings[key] ?? ""}
                  onChange={(event) =>
                    updateSettings({ [key]: parseNumericSetting(key, event.target.value) })
                  }
                />
                {(FIELD_HELP as Record<string, string>)[key] ? (
                  <span className="field-help">{(FIELD_HELP as Record<string, string>)[key]}</span>
                ) : null}
              </label>
            ))}
          </div>
        </section>

        <section className="config-panel">
          <header className="config-panel-header">
            <h2>Sync schedule &amp; performance</h2>
            <p className="config-panel-lead">
              Control automatic library refresh timing and how hard sync runs on your host.
            </p>
          </header>
          <div className="config-grid config-grid-2col">
            {SYNC_FIELDS.map((key) => (
              <label key={key} className="config-form-field">
                <span>{fieldLabel(key)}</span>
                <input
                  type="text"
                  value={settings[key] ?? ""}
                  onChange={(event) =>
                    updateSettings({ [key]: parseNumericSetting(key, event.target.value) })
                  }
                />
                {(FIELD_HELP as Record<string, string>)[key] ? (
                  <span className="field-help">{(FIELD_HELP as Record<string, string>)[key]}</span>
                ) : null}
              </label>
            ))}
            <label className="config-form-field">
              <span>{fieldLabel("library_sync_hour")}</span>
              <select
                data-testid="library-sync-hour"
                value={
                  settings.library_sync_hour === null || settings.library_sync_hour === undefined
                    ? ""
                    : String(settings.library_sync_hour)
                }
                onChange={(event) => {
                  const raw = event.target.value;
                  updateSettings({
                    library_sync_hour: raw === "" ? null : Number(raw),
                  });
                }}
              >
                <option value="">Any time (interval only)</option>
                {Array.from({ length: 24 }, (_, hour) => (
                  <option key={hour} value={hour}>
                    {String(hour).padStart(2, "0")}:00 (local)
                  </option>
                ))}
              </select>
              <span className="field-help">
                Uses the container clock. Set <code>TZ</code> on Unraid if the hour looks wrong.
              </span>
            </label>
          </div>
          <footer className="config-panel-footer">
            <button
              type="button"
              className="primary"
              data-testid="advanced-paths-sync-save"
              onClick={onSavePathsAndSync}
            >
              Save paths &amp; sync
            </button>
            <InlineAlert type={saveAlert?.type} message={saveAlert?.message} />
          </footer>
        </section>
      </div>

      <section className="config-panel" data-testid="advanced-mcp">
        <header className="config-panel-header">
          <h2>MCP (Model Context Protocol)</h2>
          <p className="config-panel-lead">
            Dual-mode HTTP endpoint at <code>/mcp</code>. Send <code>X-Projectionist-MCP-Key</code>{" "}
            or Bearer auth. Keys must differ. Regenerating writes <code>settings.json</code>. See{" "}
            <Link to="/privacy">Privacy</Link> for exposure details.
          </p>
        </header>
        <div className="config-form-field">
          <label className="config-toggle">
            <input
              type="checkbox"
              role="switch"
              data-testid="mcp-remote-enabled"
              checked={Boolean(settings?.mcp_remote_enabled)}
              onChange={(event) => onRemoteMcp?.(event.target.checked)}
            />
            <span>Allow MCP from the public address</span>
          </label>
          <span className="field-help">MCP answers only on the home network until this is on.</span>
        </div>
        <div className="mcp-key-list">
          <McpKeyRow
            which="privacy"
            settings={settings}
            revealed={mcpRevealedKeys.privacy || ""}
            busy={mcpKeyBusy}
            onRotate={() => onRotateMcpKey?.("privacy")}
            onClear={() => onClearMcpKey?.("privacy")}
            onCopy={() => onCopyMcpKey?.("privacy")}
          />
          <McpKeyRow
            which="full"
            settings={settings}
            revealed={mcpRevealedKeys.full || ""}
            busy={mcpKeyBusy}
            onRotate={() => onRotateMcpKey?.("full")}
            onClear={() => onClearMcpKey?.("full")}
            onCopy={() => onCopyMcpKey?.("full")}
          />
        </div>
        <footer className="config-panel-footer">
          <button
            type="button"
            className="primary"
            data-testid="mcp-remote-save"
            onClick={onSavePathsAndSync}
          >
            Save
          </button>
          <InlineAlert type={mcpAlert?.type} message={mcpAlert?.message} />
        </footer>
      </section>
      {modal}
    </div>
  );
}
