import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import type { PublicCurator } from "../../api/client";
import { getMyCuratorContext, patchMyCurator } from "../../api/curatorPrefs";
import { useCuratorPanel } from "../../components/CuratorPanelProvider";
import StatusPill from "../../components/kit/StatusPill";
import SettingsPageHeader from "../../components/settings/SettingsPageHeader";
import SettingsPanel from "../../components/settings/SettingsPanel";
import { PartError, Skeleton } from "../../components/states";
import { curatorToneModifier } from "../../lib/curatorSettings";
import { toast } from "../../lib/toast";
import TasteSettingsPage from "./TasteSettingsPage";
import VoicePage from "./VoicePage";
import CuratorMemoryPanel from "./CuratorMemoryPanel";

export default function CuratorSettingsPage() {
  const { openCuratorPanel } = useCuratorPanel();
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState("");
  const [curators, setCurators] = useState<PublicCurator[]>([]);
  const [activeId, setActiveId] = useState("");
  const [isYouth, setIsYouth] = useState(false);
  const [isOwner, setIsOwner] = useState(false);
  const [savingId, setSavingId] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    getMyCuratorContext()
      .then((ctx) => {
        if (!active) return;
        if (!ctx) {
          setLoadError("Sign in to choose your curator.");
          return;
        }
        setCurators(ctx.curators);
        setActiveId(ctx.activeCuratorId);
        setIsYouth(ctx.isYouth);
        setIsOwner(ctx.isOwner);
        setLoadError("");
      })
      .catch((error: unknown) => {
        if (!active) return;
        const message =
          error instanceof Error && error.message
            ? error.message
            : "Could not load curator voices.";
        setLoadError(message);
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, []);

  const currentCurator =
    curators.find((c) => c.id === activeId) || curators[0] || null;

  async function handleSelect(nextId: string) {
    if (isYouth || savingId !== null || nextId === activeId) return;
    const previous = activeId;
    setActiveId(nextId);
    setSavingId(nextId);
    try {
      const saved = await patchMyCurator(nextId);
      setActiveId(saved || nextId);
      toast({
        id: "settings-saved",
        tone: "success",
        text: "Saved",
        testId: "settings-saved-toast",
      });
    } catch (error: unknown) {
      setActiveId(previous);
      const message =
        error instanceof Error && error.message
          ? error.message
          : "Could not save your curator choice.";
      toast({
        id: "settings-curator-error",
        tone: "error",
        text: message,
        testId: "settings-curator-error-toast",
      });
    } finally {
      setSavingId(null);
    }
  }

  return (
    <div className="cur-page" data-testid="settings-curator">
      <SettingsPageHeader title="Your curator" testId="settings-curator-header">
        Choose the voice that writes your notes, recommendations, and Sunday letter.
      </SettingsPageHeader>

      {loading ? (
        <div data-testid="settings-curator-loading">
          <Skeleton kind="row" count={4} testId="settings-curator-loading-rows" label="Loading curator voices" />
        </div>
      ) : loadError ? (
        <PartError
          cause={loadError}
          isOwner={isOwner}
          onRetry={() => window.location.reload()}
          testId="settings-curator-error"
        />
      ) : (
        <>
          {currentCurator ? (
            <section
              className="kit-card cur-current"
              aria-label="Current curator"
              data-testid="settings-curator-current"
            >
              <div className="cur-current-head">
                <span
                  className={`cur-avatar cur-avatar--lg cur-tone--${curatorToneModifier(currentCurator.accent_tone)}`}
                  aria-hidden="true"
                >
                  {currentCurator.avatar}
                </span>
                <div className="cur-current-meta">
                  <div className="cur-current-title-row">
                    <h3 className="cur-current-name" data-testid="settings-curator-current-name">
                      {currentCurator.name}
                    </h3>
                    <StatusPill
                      tone={isYouth ? "mut" : "ok"}
                      testId="settings-curator-status-pill"
                    >
                      {isYouth ? "Owner-set" : "Active"}
                    </StatusPill>
                  </div>
                  <p className="cur-current-tagline">{currentCurator.tagline}</p>
                  <p className="cur-current-personality">{currentCurator.personality}</p>
                </div>
              </div>

              <blockquote
                className="cur-sample-quote"
                data-testid="settings-curator-current-note"
              >
                “{currentCurator.sample_note}”
              </blockquote>

              <div className="cur-actions">
                <button
                  type="button"
                  className="ghost"
                  data-testid="curator-ask-button"
                  onClick={() => openCuratorPanel()}
                >
                  <span className="material-symbols-outlined" aria-hidden="true">
                    chat
                  </span>
                  Ask {currentCurator.name}
                </button>
                <a href="#taste" className="ghost" data-testid="curator-taste-link">
                  Taste
                </a>
                {isOwner ? (
                  <Link
                    to="/admin/persona"
                    className="ghost"
                    data-testid="curator-admin-persona-link"
                  >
                    Household persona
                  </Link>
                ) : null}
              </div>
            </section>
          ) : null}

          {isYouth ? (
            <section
              className="kit-card cur-youth-note"
              aria-label="Curator managed by household owner"
              data-testid="settings-curator-youth-note"
            >
              <span className="material-symbols-outlined cur-youth-icon" aria-hidden="true">
                lock
              </span>
              <div className="cur-youth-copy">
                <div className="cur-youth-head">
                  <p className="cur-youth-title">Chosen by the household owner</p>
                  <StatusPill tone="ok">Youth mode</StatusPill>
                </div>
                <p className="cur-youth-desc">
                  Your curator is set by the household owner and cannot be changed here. Ask
                  them if you would like to try a different voice.
                </p>
              </div>
            </section>
          ) : null}

          <SettingsPanel
            title={isYouth ? "Household voices" : "Choose your voice"}
            lead={
              isYouth
                ? "Your household owner selects which curator guides your account."
                : "Select a curator below — your choice saves right away and applies only to your account."
            }
            testId="settings-curator-roster"
          >
            <div className="cur-roster-grid" role="group" aria-label="Curator voices">
              {curators.map((curator) => {
                const isSelected = curator.id === activeId;
                const tone = curatorToneModifier(curator.accent_tone);
                return (
                  <button
                    key={curator.id}
                    type="button"
                    className={[
                      "kit-card",
                      "cur-option",
                      isSelected ? "cur-option--selected" : "",
                      isYouth ? "cur-option--locked" : "",
                    ]
                      .filter(Boolean)
                      .join(" ")}
                    aria-pressed={isSelected}
                    disabled={isYouth || savingId !== null}
                    data-testid={`curator-option-${curator.id}`}
                    onClick={() => void handleSelect(curator.id)}
                  >
                    <div className="cur-option-head">
                      <span
                        className={`cur-avatar cur-tone--${tone}`}
                        aria-hidden="true"
                      >
                        {curator.avatar}
                      </span>
                      <div className="cur-option-meta">
                        <span className="cur-option-name">{curator.name}</span>
                        <span className="cur-option-tagline">{curator.tagline}</span>
                      </div>
                      {isSelected ? (
                        <StatusPill tone="ok" testId={`curator-selected-${curator.id}`}>
                          Current
                        </StatusPill>
                      ) : null}
                    </div>
                    <p className="cur-option-personality">{curator.personality}</p>
                    <p className="cur-option-sample">“{curator.sample_note}”</p>
                  </button>
                );
              })}
            </div>
          </SettingsPanel>

          <section id="taste" className="you-curator-extra" data-testid="settings-curator-taste">
            <h2 className="pb-section-heading">Taste</h2>
            <TasteSettingsPage embedded />
          </section>

          <section className="you-curator-extra" data-testid="settings-curator-memory">
            <h2 className="pb-section-heading">What it remembers</h2>
            <CuratorMemoryPanel />
          </section>

          <section className="you-curator-extra" data-testid="settings-curator-voice">
            <h2 className="pb-section-heading">Voice on this device</h2>
            <VoicePage embedded />
          </section>
        </>
      )}
    </div>
  );
}
