import ConnectionsOverview from "./ConnectionsOverview";
import InlineAlert from "../../components/InlineAlert";
import {
  LLM_MODEL_DEFAULTS,
  LLM_PROVIDER_DEFAULTS,
} from "../../api/client";
import { secretPlaceholder } from "../../lib/secretField.js";

/**
 * Admin Connections — LLM, Plex/Radarr/Sonarr, optional enrichments.
 * Extracted from ConfigPage (H1 remaining carve after Household/Libraries).
 */

type SettingsBag = any; // ConfigPage settings blob until Wave 4

type ActionAlert = {
  area?: string;
  type?: string;
  message?: string;
  block?: string;
  details?: unknown;
} | null;

type SetActionFeedback = (
  area: string,
  type?: string,
  message?: string,
  options?: Record<string, unknown>,
) => void;

type PersistSettings = (patch: Record<string, unknown>) => Promise<unknown> | unknown;

type CertifiedBadgeComponent = React.ComponentType<{
  certified?: boolean;
  testing?: boolean;
  serviceId?: string;
}>;


/** Props for ConnectionsSection. */
type ConnectionsSectionProps = { [key: string]: any }; // Admin section bags until Wave 4

export default function ConnectionsSection({
  settings,
  updateSettings,
  handleProviderChange,
  renderSecretInput,
  modelPickerOptions,
  modelCatalog,
  modelCatalogLoading,
  refreshModelCatalog,
  runTest,
  testing,
  editField,
  saveConnection,
  savingConnection,
  unsavedConnection,
  osDiagnostics,
  runOsDiagnostics,
  certifications,
  testResults,
  actionAlert,
  CertifiedBadge,
  ProviderSelect,
  connectionStatusAlert,
  OPTIONAL_SERVICES,
  SECRET_FIELDS,
  FIELD_PLACEHOLDERS,
  FIELD_HELP,
  fieldLabel,
}: ConnectionsSectionProps) {
  const edit = (field: string, value: unknown) =>
    editField ? editField(field, value) : updateSettings({ [field]: value });
  const secretInput = (field: string, options: Record<string, unknown> = {}) =>
    renderSecretInput(field, { ...options, onEdit: editField });
  const saveControls = (area: string, label = "Save") => {
    const unsaved = Boolean(unsavedConnection?.(area));
    const saving = savingConnection === area;
    return (
      <>
        {unsaved ? (
          <span className="wizard-note connection-unsaved" data-testid={`connection-unsaved-${area}`}>
            Unsaved changes
          </span>
        ) : null}
        <button
          type="button"
          className={unsaved ? "primary" : "ghost"}
          onClick={() => saveConnection?.(area)}
          disabled={!saveConnection || saving}
          data-testid={`connection-save-${area}`}
        >
          {saving ? "Saving…" : label}
        </button>
      </>
    );
  };
  const areaAlert = (area: string) =>
    actionAlert?.area === area && actionAlert?.message ? (
      <InlineAlert type={actionAlert.type} message={actionAlert.message} />
    ) : null;
  return (
    <>
      <ConnectionsOverview
        settings={settings}
        certifications={certifications || {}}
        testResults={testResults || {}}
        testing={testing}
        runTest={runTest}
      />
      <section className="config-section" id="connections-llm">
        <h2>Language model</h2>
        <p className="wizard-note">The AI that powers chat recommendations. Bring your own key or run Ollama locally.</p>
        <div className="connections-field-grid" data-testid="connections-llm-fields">
          <label>
            <span>Provider</span>
            <ProviderSelect
              value={settings.llm_provider}
              onChange={(event: any) => handleProviderChange?.(event.target.value)}
            />
          </label>
          <label>
            <span>API base URL</span>
            <input
              type="text"
              value={settings.llm_base_url ?? ""}
              onChange={(event) => edit("llm_base_url", event.target.value)}
              placeholder={(LLM_PROVIDER_DEFAULTS as any)[settings.llm_provider] || "https://api.openai.com/v1"}
            />
          </label>
          <label>
            <span>API key</span>
            {secretInput("llm_api_key", {
              placeholder: secretPlaceholder(settings, "llm_api_key", "Required except for Ollama"),
            })}
          </label>
          <label>
            <span>Model name</span>
            <input
              type="text"
              list="llm-model-options-connections"
              value={settings.llm_model ?? ""}
              onChange={(event) => edit("llm_model", event.target.value)}
              placeholder={(LLM_MODEL_DEFAULTS as any)[settings.llm_provider] || "gpt-4o-mini"}
              data-testid="llm-model-input-llm-model-options-connections"
            />
            <datalist id="llm-model-options-connections">
              {modelPickerOptions().map((row: any) => (
                <option key={row.id} value={row.id}>
                  {row.hint === "cheaper-tier" ? "cheaper tier" : row.hint === "standard-tier" ? "standard" : ""}
                </option>
              ))}
            </datalist>
          </label>
        </div>
        {(() => {
          const options = modelPickerOptions();
          const cheaper = options.filter((row: any) => row.hint === "cheaper-tier").slice(0, 4);
          return (
            <>
              {cheaper.length ? (
                <div className="llm-cheaper-picks" data-testid="llm-cheaper-picks-llm-model-options-connections">
                  {cheaper.map((row: any) => (
                    <button
                      key={row.id}
                      type="button"
                      className="ghost"
                      onClick={() => edit("llm_model", row.id)}
                    >
                      {row.id}
                      <span className="llm-model-hint">cheaper</span>
                    </button>
                  ))}
                </div>
              ) : null}
              <p className="llm-model-catalog-note">
                {modelCatalogLoading
                  ? "Loading provider model list…"
                  : modelCatalog?.source === "pinned"
                    ? modelCatalog?.note || modelCatalog?.error || "Showing pinned model options."
                    : `Loaded ${options.length} models from ${modelCatalog?.source || "provider"}.`}
                {" "}
                <button type="button" className="ghost" onClick={() => refreshModelCatalog()} disabled={modelCatalogLoading}>
                  Refresh models
                </button>
              </p>
            </>
          );
        })()}
        <div className="connections-llm-actions">
          {saveControls("llm")}
          <button type="button" className="primary" onClick={() => runTest("llm")} disabled={testing === "llm"}>
            Test connection
          </button>
          <CertifiedBadge certified={certifications.llm?.certified} testing={testing === "llm"} serviceId="llm" />
        </div>
        {(() => {
          const alert = connectionStatusAlert(
            actionAlert,
            "llm",
            testResults.llm,
            certifications.llm?.certified,
          );
          return <InlineAlert type={alert.type} message={alert.message} />;
        })()}
      </section>

      <section className="config-section" id="connections-stack">
        <h2>Plex, Radarr &amp; Sonarr</h2>
        <p className="wizard-note">
          Library and download stack. Plex is required; Radarr and Sonarr unlock add/remove after you confirm in chat.
        </p>
        <div className="service-cards">
          {[
            { id: "plex", label: "Plex", fields: ["plex_url", "plex_token"] },
            { id: "radarr", label: "Radarr", fields: ["radarr_url", "radarr_api_key"] },
            { id: "sonarr", label: "Sonarr", fields: ["sonarr_url", "sonarr_api_key"] },
          ].map(({ id, label, fields }) => {
            const result = testResults[id];
            return (
              <div key={id} className={`service-card ${result?.state === "success" ? "service-ok" : ""} ${testing === id ? "service-loading" : ""} ${result?.state === "error" ? "service-error" : ""}`}>
                <div className="service-card-header">
                  <div className="service-card-title">
                    <h3>{label}</h3>
                    <CertifiedBadge
                      certified={certifications[id]?.certified}
                      testing={testing === id}
                      serviceId={id}
                    />
                  </div>
                  <div className="service-card-actions">
                    {saveControls(id)}
                    <button type="button" className="primary" onClick={() => runTest(id)} disabled={testing === id}>
                      {testing === id ? "Testing…" : "Test"}
                    </button>
                  </div>
                </div>
                <div className="service-fields">
                  {fields.map((field) => (
                    <label key={field}>
                      <span>{fieldLabel?.(field)}</span>
                      {SECRET_FIELDS.includes(field) ? (
                        secretInput(field, {
                          placeholder: secretPlaceholder(settings, field, FIELD_PLACEHOLDERS[field] || ""),
                        })
                      ) : (
                        <input
                          type="text"
                          value={settings[field] ?? ""}
                          placeholder={FIELD_PLACEHOLDERS[field] || ""}
                          onChange={(event) => edit(field, event.target.value)}
                        />
                      )}
                      {FIELD_HELP[field] ? (
                        <span className="wizard-note field-help">{FIELD_HELP[field]}</span>
                      ) : null}
                    </label>
                  ))}
                </div>
                {(() => {
                  const alert = connectionStatusAlert(
                    actionAlert,
                    id,
                    result,
                    certifications[id]?.certified,
                  );
                  return alert.message ? (
                    <InlineAlert
                      type={alert.type}
                      message={alert.message}
                    />
                  ) : null;
                })()}
              </div>
            );
          })}
        </div>
      </section>

      <section className="config-section" data-testid="library-folder-paths">
        <h2>Library folders</h2>
        <p className="wizard-note">
          Paths this container uses for TV and movies. Bind-mount them read-write
          (<code>/tv</code> and <code>/movies</code>, or the same host path) so Investigate can rename files on disk.
          <code>PROJECTIONIST_TV_MEDIA</code> / <code>PROJECTIONIST_MOVIE_MEDIA</code> win when set on the host.
        </p>
        <div className="connections-field-grid">
          <label>
            <span>{fieldLabel?.("tv_root")}</span>
            <input
              type="text"
              value={settings.tv_root ?? ""}
              onChange={(event) => edit("tv_root", event.target.value)}
              placeholder="/tv or /mnt/user/data/media/tv"
              data-testid="tv-library-path"
            />
            {FIELD_HELP.tv_root ? (
              <span className="wizard-note field-help">{FIELD_HELP.tv_root}</span>
            ) : null}
          </label>
          <label>
            <span>{fieldLabel?.("movies_root")}</span>
            <input
              type="text"
              value={settings.movies_root ?? ""}
              onChange={(event) => edit("movies_root", event.target.value)}
              placeholder="/movies or /mnt/user/data/media/movies"
              data-testid="movie-library-path"
            />
            {FIELD_HELP.movies_root ? (
              <span className="wizard-note field-help">{FIELD_HELP.movies_root}</span>
            ) : null}
          </label>
        </div>
        <div className="connections-llm-actions">{saveControls("folders", "Save folders")}</div>
        {areaAlert("folders")}
      </section>

      <section className="config-section" id="connections-optional">
        <h2>Optional enrichments</h2>
        <p className="wizard-note">
          TMDB improves discovery and artwork. Wikipedia research is available without a key; OMDb and TVDB are optional
          research sources. Fanart.tv, OpenSubtitles and Tautulli are optional extras.
        </p>
        <div className="service-cards">
          {OPTIONAL_SERVICES.map(({ id, label, fields }: any) => {
            const result = testResults[id];
            return (
              <div key={id} className={`service-card ${result?.state === "success" ? "service-ok" : ""} ${testing === id ? "service-loading" : ""} ${result?.state === "error" ? "service-error" : ""}`}>
                <div className="service-card-header">
                  <div className="service-card-title">
                    <h3>{label}</h3>
                    <CertifiedBadge
                      certified={certifications[id]?.certified}
                      testing={testing === id}
                      serviceId={id}
                    />
                  </div>
                  <div className="service-card-actions">
                    {saveControls(id)}
                    <button type="button" className="primary" onClick={() => runTest(id)} disabled={testing === id}>
                      {testing === id ? "Testing…" : "Test"}
                    </button>
                  </div>
                </div>
                <div className="service-fields">
                  {fields.map((field: any) => (
                    <label key={field}>
                      <span>{fieldLabel?.(field)}</span>
                      {SECRET_FIELDS.includes(field) ? (
                        secretInput(field, {
                          placeholder: secretPlaceholder(settings, field, FIELD_PLACEHOLDERS[field] || ""),
                        })
                      ) : (
                        <input
                          type="text"
                          value={settings[field] ?? ""}
                          placeholder={FIELD_PLACEHOLDERS[field] || ""}
                          onChange={(event) => edit(field, event.target.value)}
                        />
                      )}
                      {FIELD_HELP[field] ? (
                        <span className="wizard-note field-help">{FIELD_HELP[field]}</span>
                      ) : null}
                    </label>
                  ))}
                </div>
                {(() => {
                  const alert = connectionStatusAlert(
                    actionAlert,
                    id,
                    result,
                    certifications[id]?.certified,
                  );
                  return alert.message ? (
                    <InlineAlert
                      type={alert.type}
                      message={alert.message}
                    />
                  ) : null;
                })()}
                {id === "opensubtitles" && runOsDiagnostics ? (
                  <div className="os-diagnostics" data-testid="os-diagnostics">
                    <button
                      type="button"
                      className="ghost"
                      onClick={() => runOsDiagnostics()}
                      disabled={osDiagnostics?.loading}
                      data-testid="os-diagnostics-run"
                    >
                      {osDiagnostics?.loading ? "Checking…" : "Run diagnostics"}
                    </button>
                    {osDiagnostics?.error ? (
                      <InlineAlert type="error" message={osDiagnostics.error} />
                    ) : null}
                    {osDiagnostics?.result?.steps?.length ? (
                      <ol className="os-diagnostics-steps" data-testid="os-diagnostics-steps">
                        {osDiagnostics.result.steps.map((row: any, index: number) => (
                          <li
                            key={`${row.step}-${index}`}
                            className={`os-diagnostics-step os-diagnostics-${row.status}`}
                            data-status={row.status}
                          >
                            <span className="os-diagnostics-mark" aria-hidden="true">
                              {row.status === "ok"
                                ? "✓"
                                : row.status === "fail"
                                  ? "✗"
                                  : row.status === "warn"
                                    ? "!"
                                    : "–"}
                            </span>
                            <strong>{row.step}</strong> {row.detail}
                          </li>
                        ))}
                      </ol>
                    ) : null}
                  </div>
                ) : null}
              </div>
            );
          })}
        </div>
        <p className="wizard-note" data-testid="research-source-readiness">
          Chat research sources: TMDB {settings.tmdb_api_key_set ? "configured" : "needs an API key"} · Wikipedia available
          without a key · OMDb {settings.omdb_api_key_set ? "configured" : "optional (API key)"} · TVDB{" "}
          {settings.tvdb_api_key_set ? "configured" : "optional (v4 API key/subscription)"}.
        </p>
        <div className="service-fields">
          <label>
            <span>OMDb API key (optional)</span>
            {secretInput("omdb_api_key", {
              placeholder: secretPlaceholder(settings, "omdb_api_key", "Optional IMDb-aligned research"),
            })}
          </label>
          <label>
            <span>TVDB API key (optional)</span>
            {secretInput("tvdb_api_key", {
              placeholder: secretPlaceholder(settings, "tvdb_api_key", "Optional TVDB v4 key"),
            })}
          </label>
        </div>
        <div className="connections-llm-actions">{saveControls("research", "Save research keys")}</div>
        {areaAlert("research")}
      </section>
    </>
  );
}
