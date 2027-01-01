import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import ConnectionsOverview from "./ConnectionsOverview";
import SecretsConnectionsCard from "../../components/admin/SecretsConnectionsCard";
import AdminStatusStrip from "../../components/admin/AdminStatusStrip";
import InlineAlert from "../../components/InlineAlert";
import StatusPill from "../../components/kit/StatusPill";
import {
  LLM_MODEL_DEFAULTS,
  LLM_PROVIDER_DEFAULTS,
} from "../../api/client";
import { secretPlaceholder } from "../../lib/secretField.js";
import {
  buildConnectionCards,
  connectionState,
  connectionsStatusLine,
} from "../../lib/connectionsOverview";

/**
 * Admin Connections — LLM, Plex/Radarr/Sonarr, optional enrichments.
 * Key forms open in a sheet. Library folders live on Advanced.
 */

type ConnectionsSectionProps = { [key: string]: any };

const SHEET_TITLE: Record<string, string> = {
  llm: "Language model",
  plex: "Plex",
  radarr: "Radarr",
  sonarr: "Sonarr",
  tmdb: "TMDB",
  fanart: "Fanart.tv",
  opensubtitles: "OpenSubtitles",
  tautulli: "Tautulli",
  research: "Research keys",
};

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
  const [openSheet, setOpenSheet] = useState<string | null>(null);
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

  const cards = useMemo(
    () => buildConnectionCards(settings, certifications || {}, testResults || {}),
    [settings, certifications, testResults],
  );
  const statusLine = connectionsStatusLine(cards);

  const serviceFields = (id: string, fields: string[]) => {
    const result = testResults[id];
    const configured = cards.find((card) => card.id === id);
    const state = configured
      ? { tone: configured.tone, status: configured.status }
      : connectionState(false, false);
    return (
      <div className={`service-card ${result?.state === "success" ? "service-ok" : ""} ${testing === id ? "service-loading" : ""} ${result?.state === "error" ? "service-error" : ""}`}>
        <div className="service-card-header">
          <div className="service-card-title">
            <h3>{SHEET_TITLE[id] || id}</h3>
            <StatusPill tone={state.tone} testId={`connection-sheet-status-${id}`}>
              {state.status}
            </StatusPill>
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
        {id === "tmdb" ? (
          <>
            <label className="olp-backup-ack">
              <input
                type="checkbox"
                checked={Boolean(settings.tmdb_enabled)}
                onChange={(event) => edit("tmdb_enabled", event.target.checked)}
                data-testid="tmdb-enabled"
              />
              <span>Use TMDB for titles you don’t own</span>
            </label>
            <p className="wizard-note" data-testid="tmdb-notice">
              Only for pictures and search on pages. The curator never sees it, because TMDB’s terms rule out use with
              AI. This product uses the TMDB API but is not endorsed or certified by TMDB.
            </p>
          </>
        ) : null}
        {(() => {
          const alert = connectionStatusAlert(
            actionAlert,
            id,
            result,
            certifications[id]?.certified,
          );
          return alert.message ? <InlineAlert type={alert.type} message={alert.message} /> : null;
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
            {osDiagnostics?.error ? <InlineAlert type="error" message={osDiagnostics.error} /> : null}
            {osDiagnostics?.result?.steps?.length ? (
              <ol className="os-diagnostics-steps" data-testid="os-diagnostics-steps">
                {osDiagnostics.result.steps.map((row: any, index: number) => (
                  <li
                    key={`${row.step}-${index}`}
                    className={`os-diagnostics-step os-diagnostics-${row.status}`}
                    data-status={row.status}
                  >
                    <span className="os-diagnostics-mark" aria-hidden="true">
                      {row.status === "ok" ? "✓" : row.status === "fail" ? "✗" : row.status === "warn" ? "!" : "–"}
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
  };

  const llmForm = (
    <section className="config-section" id="connections-llm">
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
  );

  const researchForm = (
    <section className="config-section" id="connections-research">
      <p className="wizard-note" data-testid="research-source-readiness">
        The curator reads Wikidata, Wikipedia and TVmaze, which need no key · OMDb {settings.omdb_api_key_set ? "configured" : "optional (API key)"} · TVDB{" "}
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
  );

  const sheetBody = (() => {
    if (!openSheet) return null;
    if (openSheet === "llm") return llmForm;
    if (openSheet === "research") return researchForm;
    if (openSheet === "plex") return serviceFields("plex", ["plex_url", "plex_token"]);
    if (openSheet === "radarr") return serviceFields("radarr", ["radarr_url", "radarr_api_key"]);
    if (openSheet === "sonarr") return serviceFields("sonarr", ["sonarr_url", "sonarr_api_key"]);
    const optional = (OPTIONAL_SERVICES || []).find((row: any) => row.id === openSheet);
    if (optional) return serviceFields(optional.id, optional.fields);
    return null;
  })();

  return (
    <div data-testid="system-connections">
      <AdminStatusStrip testId="system-connections-status">{statusLine}</AdminStatusStrip>
      <ConnectionsOverview
        settings={settings}
        certifications={certifications || {}}
        testResults={testResults || {}}
        testing={testing}
        runTest={runTest}
        onOpenSheet={setOpenSheet}
      />
      <p className="connections-more-keys">
        <button
          type="button"
          className="ghost"
          data-testid="connection-open-research"
          onClick={() => setOpenSheet("research")}
        >
          Research keys (OMDb, TVDB)
        </button>
      </p>
      <p className="wizard-note connections-paths-link" data-testid="connections-paths-link">
        TV and movie folders live on{" "}
        <Link to="/admin/system/advanced">Advanced</Link>, with the other disk paths.
      </p>
      <SecretsConnectionsCard />

      {openSheet ? (
        <div
          className="connection-sheet-backdrop"
          data-testid="connection-sheet"
          role="presentation"
          onClick={() => setOpenSheet(null)}
        >
          <div
            className="connection-sheet"
            role="dialog"
            aria-modal="true"
            aria-labelledby="connection-sheet-title"
            onClick={(event) => event.stopPropagation()}
          >
            <div className="connection-sheet-head">
              <h2 id="connection-sheet-title">{SHEET_TITLE[openSheet] || "Connection"}</h2>
              <button type="button" className="ghost" data-testid="connection-sheet-close" onClick={() => setOpenSheet(null)}>
                Close
              </button>
            </div>
            {sheetBody}
          </div>
        </div>
      ) : null}
    </div>
  );
}
