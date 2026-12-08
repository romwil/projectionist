import { useEffect, useState } from "react";
import { getPersonaPresets, getPersonaPreview, putPersona } from "../api/client";
import { personaDropdownLabel } from "../lib/personaLabels";
import {
  CURATOR_CAPABILITIES,
  curatorCapabilitiesIntro,
} from "../lib/curatorCapabilities.js";
import InlineAlert from "./InlineAlert";

const PERSONA_FIELDS = [
  {
    key: "val_bro_prof",
    label: "Vocabulary",
    low: "Bro",
    high: "Professorial",
    help:
      "How film-literate the voice sounds. Low = casual fan talk; high = craft and auteur vocabulary.",
  },
  {
    key: "val_dipl_snark",
    label: "Directness",
    low: "Diplomatic",
    high: "Snarky",
    help:
      "How blunt recommendations and critiques are. Low = context-first; high = lead with verdicts.",
  },
  {
    key: "val_pass_auto",
    label: "Initiative",
    low: "Passive",
    high: "Autonomous",
    help:
      "How proactively the curator proposes next steps. Low = suggest and wait; high = concrete plans.",
  },
];

const FALLBACK_SAMPLES = [
  "You finished two noirs this week, so I lined up a third you haven't seen. Bring a hat.",
  "Rain on the window calls for something unhurried with great dialogue and zero explosions.",
  "A tight ninety-minute thriller for tonight — sharp, clever, and over before midnight.",
];

function sliderValue(persona: any, key: any) {
  const raw = persona?.[key];
  const num = typeof raw === "number" ? raw : Number(raw);
  return Number.isFinite(num) ? num : 0.5;
}

function hasLegacyCustomPrompt(persona: any) {
  return persona?.persona_mode === "custom" || Boolean(String(persona?.persona_prompt_override || "").trim());
}

type PersonaSectionProps = {
  persona?: any;
  setPersona?: (...args: any[]) => void;
  savingPersona?: any;
  setSavingPersona?: (...args: any[]) => void;
  actionAlert?: any;
  setActionFeedback?: (...args: any[]) => void;
  showIdentityField?: boolean;
  showCuratorName?: boolean;
  onCuratorNameBlur?: (...args: any[]) => void;
};

export default function PersonaSection({
  persona,
  setPersona,
  savingPersona,
  setSavingPersona,
  actionAlert,
  setActionFeedback,
  showIdentityField = true,
  showCuratorName = false,
  onCuratorNameBlur,
}: PersonaSectionProps) {
  const [presets, setPresets] = useState<any[]>([]);
  const [showCapabilities, setShowCapabilities] = useState(false);
  const [confirmAction, setConfirmAction] = useState<any | null>(null);
  const [sampleQuote, setSampleQuote] = useState<string>(FALLBACK_SAMPLES[0]);
  const [sampleIndex, setSampleIndex] = useState(0);
  const [sampleLoading, setSampleLoading] = useState(false);

  const legacyCustom = hasLegacyCustomPrompt(persona);

  useEffect(() => {
    getPersonaPresets().then(setPresets).catch(console.error);
  }, []);

  async function refreshSampleNote(nextIdx?: number) {
    const idx = nextIdx != null ? nextIdx : (sampleIndex + 1) % FALLBACK_SAMPLES.length;
    setSampleIndex(idx);
    setSampleLoading(true);
    try {
      const res = await getPersonaPreview({
        val_bro_prof: sliderValue(persona, "val_bro_prof"),
        val_dipl_snark: sliderValue(persona, "val_dipl_snark"),
        val_pass_auto: sliderValue(persona, "val_pass_auto"),
      });
      const text = String(res?.sample || res?.preview || res?.quote || res?.text || "").trim();
      setSampleQuote(text || FALLBACK_SAMPLES[idx]);
    } catch {
      setSampleQuote(FALLBACK_SAMPLES[idx]);
    } finally {
      setSampleLoading(false);
    }
  }

  async function persistPersona(payload: any, successMessage = "Persona updated.") {
    setSavingPersona?.(true);
    try {
      const updated = await putPersona(payload);
      setPersona?.(updated);
      if (payload.curator_name !== undefined && onCuratorNameBlur) {
        await onCuratorNameBlur(payload.curator_name);
      }
      setActionFeedback?.("persona", "success", successMessage);
      return updated;
    } catch (error: unknown) {
      setActionFeedback?.("persona", "error", (error as { message?: string }).message);
      throw error;
    } finally {
      setSavingPersona?.(false);
    }
  }

  async function saveIdentity(value: any) {
    await persistPersona({ persona_identity: value });
  }

  async function applySliderChange(key: any, value: any, clearOverride = false) {
    await persistPersona({
      [key]: value,
      clear_persona_override: clearOverride,
    });
  }

  function handleSliderChange(key: any, value: any) {
    if (legacyCustom) {
      setConfirmAction({ type: "slider", key, value });
      return;
    }
    setPersona?.({ ...persona, [key]: value });
  }

  async function confirmPendingAction() {
    if (!confirmAction) return;
    const { type } = confirmAction;
    try {
      if (type === "slider") {
        const { key, value } = confirmAction;
        setPersona?.({ ...persona, [key]: value, persona_mode: "sliders", persona_prompt_override: null });
        await applySliderChange(key, value, true);
      } else if (type === "preset") {
        const { presetId } = confirmAction;
        const preset = presets.find((item) => item.id === presetId);
        if (!preset) return;
        const updated = await persistPersona({
          apply_preset: presetId,
          clear_persona_override: true,
        });
        setPersona?.(updated);
      }
    } finally {
      setConfirmAction(null);
    }
  }

  function handlePresetSelect(presetId: any) {
    if (legacyCustom) {
      setConfirmAction({ type: "preset", presetId });
      return;
    }
    persistPersona({ apply_preset: presetId });
  }

  async function resetLegacyCustomPrompt() {
    const updated = await persistPersona(
      { clear_persona_override: true },
      "Reset to preset sliders.",
    );
    setPersona?.(updated);
  }

  if (!persona) return null;

  const activeName = String(persona.curator_name || "").trim();

  return (
    <section className="persona-section" data-testid="persona-section">
      <div className="klc-head">
        <div>
          <h2>Curators</h2>
          <p className="klc-sub">
            The personalities that write notes and letters. Each member picks one.
          </p>
        </div>
        <div className="klc-head-actions">
          <span className="klc-coming-soon" data-testid="curator-new-coming-soon">
            Custom curators · Coming soon
          </span>
        </div>
      </div>

      {presets.length > 0 ? (
        <div className="klc-pgrid" data-testid="persona-preset-grid">
          {presets.map((preset) => {
            const label = personaDropdownLabel(preset);
            const isOn = persona.persona_preset_id === preset.id;
            return (
              <button
                key={preset.id}
                type="button"
                className={`klc-pc2 ${isOn ? "is-on preset-card-active" : ""}`}
                data-testid={`persona-preset-${preset.id}`}
                disabled={savingPersona}
                onClick={() => handlePresetSelect(preset.id)}
              >
                <div className="klc-who">
                  <span className="klc-av" aria-hidden="true">
                    {label.charAt(0).toUpperCase()}
                  </span>
                  <div>
                    <span className="klc-who-name">{label}</span>
                    {preset.tagline ? <span className="klc-who-tag">{preset.tagline}</span> : null}
                  </div>
                </div>
                <q className="klc-quote">{preset.description}</q>
                <div className="klc-pc2-foot">
                  <span>{isOn ? "Active household voice" : "Preset"}</span>
                  <span className="ghost">{isOn ? "Active" : "Select"}</span>
                </div>
              </button>
            );
          })}
        </div>
      ) : null}

      <div className="klc-g2">
        <div className="klc-stack">
          <div className="klc-card" data-testid="curator-editor-card">
            <h3 className="klc-ch">{activeName ? `Editing ${activeName}` : "Editing voice"}</h3>

            {showCuratorName ? (
              <div className="klc-row">
                <div className="klc-row-copy">
                  <label htmlFor="curator-name-input-field" className="klc-row-title">
                    Name
                  </label>
                </div>
                <div className="klc-row-actions">
                  <input
                    id="curator-name-input-field"
                    type="text"
                    className="klc-inp"
                    data-testid="curator-name-input"
                    value={persona.curator_name}
                    disabled={savingPersona}
                    onChange={(event) => setPersona?.({ ...persona, curator_name: event.target.value })}
                    onBlur={(event) => persistPersona({ curator_name: event.target.value })}
                  />
                </div>
              </div>
            ) : null}

            {showIdentityField ? (
              <div className="klc-row" style={{ alignItems: "flex-start" }}>
                <div className="klc-row-copy">
                  <label htmlFor="persona-identity-field" className="klc-row-title">
                    Personality
                  </label>
                  <p className="klc-row-desc">
                    One or two sentences the curator writes from. Never overwritten by sliders.
                  </p>
                </div>
                <div className="klc-row-actions" style={{ flex: "1 1 260px" }}>
                  <textarea
                    id="persona-identity-field"
                    className="klc-ta"
                    data-testid="persona-identity"
                    rows={3}
                    placeholder="Voice, taste, and personality — written here is never overwritten by sliders."
                    value={persona.persona_identity || ""}
                    disabled={savingPersona}
                    onChange={(event) => setPersona?.({ ...persona, persona_identity: event.target.value })}
                    onBlur={(event) => saveIdentity(event.target.value)}
                  />
                </div>
              </div>
            ) : null}

            <div className="klc-row">
              <div className="klc-row-copy">
                <p className="klc-row-title">Writes</p>
                <p className="klc-row-desc">Notes, the Sunday letter, and chat replies.</p>
              </div>
              <div className="klc-row-actions">
                <span className="klc-coming-soon">Style presets · Coming soon</span>
              </div>
            </div>
          </div>

          <div
            className={`klc-card persona-sliders ${legacyCustom ? "persona-sliders-disabled" : ""}`}
            style={{ padding: "14px 20px 18px" }}
          >
            <div className="persona-sliders-header">
              <h3 className="klc-ch" style={{ padding: 0, marginBottom: 8 }}>
                Behavior sliders
              </h3>
              {legacyCustom ? (
                <span className="persona-mode-badge" data-testid="persona-legacy-custom-badge">
                  Legacy custom prompt — reset to use sliders
                </span>
              ) : null}
            </div>
            <div className="slider-grid">
              {PERSONA_FIELDS.map(({ key, label, low, high, help }) => (
                <label key={key} className="slider-field">
                  <div className="slider-labels">
                    <span className="slider-label-with-help">
                      {label}
                      <button
                        type="button"
                        className="slider-help"
                        title={help}
                        aria-label={`${label} slider effect`}
                        data-testid={`persona-slider-help-${key}`}
                      >
                        ?
                      </button>
                    </span>
                    <span className="slider-value">{sliderValue(persona, key).toFixed(2)}</span>
                  </div>
                  <p className="slider-help-text">{help}</p>
                  <input
                    type="range"
                    min="0"
                    max="1"
                    step="0.01"
                    value={sliderValue(persona, key)}
                    disabled={legacyCustom || savingPersona}
                    data-testid={`persona-slider-${key}`}
                    onChange={(event) => handleSliderChange(key, Number(event.target.value))}
                    onMouseUp={(event) => {
                      if (!legacyCustom) applySliderChange(key, Number((event.target as any).value));
                    }}
                    onTouchEnd={(event) => {
                      if (!legacyCustom) applySliderChange(key, Number((event.target as any).value));
                    }}
                  />
                  <div className="slider-range-labels">
                    <span>{low}</span>
                    <span>{high}</span>
                  </div>
                </label>
              ))}
            </div>
            {legacyCustom ? (
              <div className="persona-legacy-reset">
                <p className="wizard-note">
                  This install still has a legacy custom system prompt from an earlier version. Reset to presets and
                  sliders — editing raw prompts is no longer supported in Admin.
                </p>
                <button
                  type="button"
                  className="ghost"
                  data-testid="persona-reset-legacy-custom"
                  onClick={resetLegacyCustomPrompt}
                  disabled={savingPersona}
                >
                  Reset to slider-based persona
                </button>
              </div>
            ) : null}
          </div>
        </div>

        <div className="klc-stack">
          <div className="klc-card" data-testid="curator-sample-card">
            <h3 className="klc-ch">Sample note</h3>
            <blockquote className="klc-sample-quote" data-testid="curator-sample-quote">
              &ldquo;{sampleQuote}&rdquo;
            </blockquote>
            <div className="klc-sample-foot">
              <button
                type="button"
                className="ghost"
                data-testid="curator-try-another"
                disabled={sampleLoading}
                onClick={() => void refreshSampleNote()}
              >
                {sampleLoading ? "Generating…" : "Try another"}
              </button>
            </div>
          </div>

          <div className="klc-card" style={{ padding: "14px 20px 18px" }} data-testid="persona-capabilities">
            <div className="persona-capabilities-header">
              <h3 className="klc-ch" style={{ padding: 0 }}>
                What your curator can do
              </h3>
              <button
                type="button"
                className="ghost persona-capabilities-toggle"
                data-testid="persona-capabilities-toggle"
                onClick={() => setShowCapabilities((open) => !open)}
              >
                {showCapabilities ? "Hide details" : "Show details"}
              </button>
            </div>
            <p className="wizard-note">{curatorCapabilitiesIntro()}</p>
            <ul className="persona-capabilities-list">
              {CURATOR_CAPABILITIES.slice(0, showCapabilities ? undefined : 4).map((item) => (
                <li key={item.id}>
                  <strong>{item.label}</strong>
                  {showCapabilities && item.detail ? (
                    <span className="persona-capability-detail">{item.detail}</span>
                  ) : null}
                </li>
              ))}
            </ul>
          </div>
        </div>
      </div>

      {confirmAction ? (
        <div className="persona-confirm-banner" data-testid="persona-confirm-banner" role="alertdialog">
          <p>
            {confirmAction.type === "preset"
              ? "Applying a preset will replace your legacy custom prompt and update sliders. Your identity text is kept unless empty. Continue?"
              : "Adjusting sliders will replace your legacy custom prompt with the slider-generated default. Continue?"}
          </p>
          <div className="persona-confirm-actions">
            <button type="button" data-testid="persona-confirm-yes" onClick={confirmPendingAction}>
              Continue
            </button>
            <button type="button" className="ghost" data-testid="persona-confirm-no" onClick={() => setConfirmAction(null)}>
              Cancel
            </button>
          </div>
        </div>
      ) : null}

      <InlineAlert
        type={actionAlert?.area === "persona" ? actionAlert.type : null}
        message={actionAlert?.area === "persona" ? actionAlert.message : null}
      />
    </section>
  );
}
