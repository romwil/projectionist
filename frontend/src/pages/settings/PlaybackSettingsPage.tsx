import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { getAuthMe, getFeatures, patchAuthMe } from "../../api/client";
import {
  AUDIO_LANGUAGE_OPTIONS,
  AUTOPLAY_COUNTDOWN_OPTIONS,
  QUALITY_OPTIONS,
  STILL_WATCHING_OPTIONS,
  SUBTITLE_BACKGROUND_OPTIONS,
  SUBTITLE_COLOR_OPTIONS,
  SUBTITLE_LANGUAGE_OPTIONS,
  SUBTITLE_POSITION_OPTIONS,
  SUBTITLE_SIZE_OPTIONS,
  defaultPlaybackPrefs,
  getMyPlaybackPrefs,
  patchMyPlaybackPrefs,
  type AutoplayCountdownSeconds,
  type DefaultQuality,
  type PlaybackPrefs,
  type PlaybackPrefsPatch,
  type SubtitleBackground,
  type SubtitleColor,
  type SubtitlePosition,
  type SubtitleSize,
} from "../../api/playbackPrefs";
import KitRow from "../../components/kit/KitRow";
import { PartError, Skeleton } from "../../components/states";
import {
  applyUiFontSize,
  applyUiTheme,
  loadPauseWhenBackgrounded,
  loadPlayBlackFrame,
  normalizeUiFontSize,
  normalizeUiTheme,
  persistPauseWhenBackgrounded,
  persistPlayBlackFrame,
} from "../../lib/uiPrefs.js";
import { toast } from "../../lib/toast";
import { isSyncChimeMuted, setSyncChimeMuted } from "../../lib/syncChime";

const FONT_OPTIONS = [
  { value: "small", label: "Small" },
  { value: "medium", label: "Medium" },
  { value: "large", label: "Large" },
];

const THEME_OPTIONS = [
  { value: "lights_down", label: "Lights Down" },
  { value: "lights_up", label: "Lights Up" },
  { value: "system", label: "Match the device" },
];

export default function PlaybackSettingsPage() {
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState("");
  const [prefs, setPrefs] = useState<PlaybackPrefs>(() => defaultPlaybackPrefs(false));
  const [isYouth, setIsYouth] = useState(false);
  const [isOwner, setIsOwner] = useState(false);
  const [uiTheme, setUiTheme] = useState("system");
  const [fontSize, setFontSize] = useState("medium");
  const [defaultPage, setDefaultPage] = useState("auto");
  const [llmConfigured, setLlmConfigured] = useState(true);
  const [justForMe, setJustForMe] = useState(false);
  const [pauseWhenBackgrounded, setPauseWhenBackgrounded] = useState(() =>
    loadPauseWhenBackgrounded(),
  );
  const [playBlackFrame, setPlayBlackFrame] = useState(() => loadPlayBlackFrame());
  const [syncChimeOn, setSyncChimeOn] = useState(() => !isSyncChimeMuted());

  useEffect(() => {
    let active = true;
    Promise.all([getMyPlaybackPrefs(), getAuthMe(), getFeatures()])
      .then(([ctx, me, features]) => {
        if (!active) return;
        if (!ctx) {
          setLoadError("Sign in to edit your playback defaults.");
          return;
        }
        setPrefs(ctx.playback);
        setIsYouth(ctx.isYouth);
        setIsOwner(ctx.isOwner);
        const user = (me as { user?: Record<string, unknown> } | null)?.user || {};
        setUiTheme(normalizeUiTheme(user.ui_theme));
        setFontSize(normalizeUiFontSize(user.ui_font_size));
        setDefaultPage(String(user.default_page || "auto"));
        setJustForMe(Boolean(user.play_through_just_for_me));
        setLlmConfigured(Boolean(features?.features?.llm_configured));
        setLoadError("");
      })
      .catch((error: unknown) => {
        if (!active) return;
        const message =
          error instanceof Error && error.message
            ? error.message
            : "Could not load playback defaults.";
        setLoadError(message);
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, []);

  async function savePatch(patch: PlaybackPrefsPatch) {
    const previous = prefs;
    const optimistic: PlaybackPrefs = { ...prefs, ...patch };
    setPrefs(optimistic);
    try {
      const saved = await patchMyPlaybackPrefs(patch, isYouth);
      setPrefs(saved);
      toast({
        id: "settings-playback-saved",
        tone: "success",
        text: "Saved",
        testId: "settings-saved-toast",
      });
    } catch (error: unknown) {
      setPrefs(previous);
      const message =
        error instanceof Error && error.message
          ? error.message
          : "Could not save playback preference.";
      toast({
        id: "settings-playback-error",
        tone: "error",
        text: message,
        testId: "settings-playback-error-toast",
      });
    }
  }

  async function saveMe(patch: Record<string, unknown>) {
    try {
      await patchAuthMe(patch);
      toast({
        id: "settings-saved",
        tone: "success",
        text: "Saved",
        testId: "settings-saved-toast",
      });
    } catch (error: unknown) {
      const message =
        error instanceof Error && error.message ? error.message : "Could not save that choice.";
      toast({
        id: "settings-playback-error",
        tone: "error",
        text: message,
        testId: "settings-playback-error-toast",
      });
    }
  }

  return (
    <div className="pb-page" data-testid="settings-playback">
      <header className="settings-page-header" data-testid="settings-playback-header">
        <h1 className="settings-page-title">Watching</h1>
        <p className="settings-page-lead">
          Your defaults when you watch movies and shows. These follow you to every screen.
        </p>
      </header>

      {loading ? (
        <div data-testid="settings-playback-loading">
          <Skeleton
            kind="row"
            count={4}
            testId="settings-playback-loading-rows"
            label="Loading playback defaults"
          />
        </div>
      ) : loadError ? (
        <PartError
          cause={loadError}
          isOwner={isOwner}
          onRetry={() => window.location.reload()}
          testId="settings-playback-error"
        />
      ) : (
        <>
          <section aria-labelledby="pb-captions-heading">
            <h2 id="pb-captions-heading" className="pb-section-heading">
              Subtitles
            </h2>
            <div className="kit-card kit-card--rows" data-testid="settings-playback-captions-card">
              <KitRow
                title="Subtitles by default"
                description="Turn subtitles on automatically when you start watching"
                testId="playback-subtitles-default-row"
              >
                <label className="kit-switch">
                  <input
                    type="checkbox"
                    aria-label="Subtitles by default"
                    data-testid="playback-subtitles-default"
                    checked={prefs.subtitles_default}
                    onChange={(event) =>
                      void savePatch({ subtitles_default: event.target.checked })
                    }
                  />
                  <span className="kit-switch-track" aria-hidden="true" />
                </label>
              </KitRow>

              <KitRow
                title="Subtitle language"
                description="Preferred language for captions and subtitles"
                testId="playback-subtitle-language-row"
              >
                <select
                  className="kit-input pb-select"
                  aria-label="Subtitle language"
                  data-testid="playback-subtitle-language"
                  value={prefs.subtitle_language}
                  onChange={(event) => void savePatch({ subtitle_language: event.target.value })}
                >
                  {SUBTITLE_LANGUAGE_OPTIONS.map((option) => (
                    <option key={option.value} value={option.value}>
                      {option.label}
                    </option>
                  ))}
                </select>
              </KitRow>

              <KitRow
                title="Subtitle position"
                description="Place captions at the bottom or top of the picture"
                testId="playback-subtitle-position-row"
              >
                <div className="kit-segment" role="radiogroup" aria-label="Subtitle position">
                  {SUBTITLE_POSITION_OPTIONS.map((option) => (
                    <label key={option.value} className="kit-chip">
                      <input
                        type="radio"
                        name="playback-subtitle-position"
                        value={option.value}
                        checked={prefs.subtitle_position === option.value}
                        data-testid={`playback-subtitle-position-${option.value}`}
                        onChange={() =>
                          void savePatch({ subtitle_position: option.value as SubtitlePosition })
                        }
                      />
                      {option.label}
                    </label>
                  ))}
                </div>
              </KitRow>

              <KitRow
                title="Subtitle size"
                description="Text size for on-screen subtitles"
                testId="playback-subtitle-size-row"
              >
                <div className="kit-segment" role="radiogroup" aria-label="Subtitle size">
                  {SUBTITLE_SIZE_OPTIONS.map((option) => (
                    <label key={option.value} className="kit-chip">
                      <input
                        type="radio"
                        name="playback-subtitle-size"
                        value={option.value}
                        checked={prefs.subtitle_size === option.value}
                        data-testid={`playback-subtitle-size-${option.value}`}
                        onChange={() =>
                          void savePatch({ subtitle_size: option.value as SubtitleSize })
                        }
                      />
                      {option.label}
                    </label>
                  ))}
                </div>
              </KitRow>

              <KitRow
                title="Subtitle colour"
                description="The colour of the caption text"
                testId="playback-subtitle-color-row"
              >
                <div className="kit-segment" role="radiogroup" aria-label="Subtitle colour">
                  {SUBTITLE_COLOR_OPTIONS.map((option) => (
                    <label key={option.value} className="kit-chip">
                      <input
                        type="radio"
                        name="playback-subtitle-color"
                        value={option.value}
                        checked={prefs.subtitle_color === option.value}
                        data-testid={`playback-subtitle-color-${option.value}`}
                        onChange={() =>
                          void savePatch({ subtitle_color: option.value as SubtitleColor })
                        }
                      />
                      {option.label}
                    </label>
                  ))}
                </div>
              </KitRow>

              <KitRow
                title="Subtitle background"
                description="How the captions sit on the picture"
                testId="playback-subtitle-background-row"
              >
                <div className="kit-segment" role="radiogroup" aria-label="Subtitle background">
                  {SUBTITLE_BACKGROUND_OPTIONS.map((option) => (
                    <label key={option.value} className="kit-chip">
                      <input
                        type="radio"
                        name="playback-subtitle-background"
                        value={option.value}
                        checked={prefs.subtitle_background === option.value}
                        data-testid={`playback-subtitle-background-${option.value}`}
                        onChange={() =>
                          void savePatch({
                            subtitle_background: option.value as SubtitleBackground,
                          })
                        }
                      />
                      {option.label}
                    </label>
                  ))}
                </div>
              </KitRow>
            </div>
          </section>

          <section aria-labelledby="pb-sound-heading">
            <h2 id="pb-sound-heading" className="pb-section-heading">
              Sound
            </h2>
            <div className="kit-card kit-card--rows" data-testid="settings-playback-sound-card">
              <KitRow
                title="Audio language"
                description="Preferred spoken track when multiple audio streams exist"
                testId="playback-audio-language-row"
              >
                <select
                  className="kit-input pb-select"
                  aria-label="Audio language"
                  data-testid="playback-audio-language"
                  value={prefs.audio_language}
                  onChange={(event) => void savePatch({ audio_language: event.target.value })}
                >
                  {AUDIO_LANGUAGE_OPTIONS.map((option) => (
                    <option key={option.value} value={option.value}>
                      {option.label}
                    </option>
                  ))}
                </select>
              </KitRow>
            </div>
          </section>

          <section aria-labelledby="pb-watching-heading">
            <h2 id="pb-watching-heading" className="pb-section-heading">
              Next episode
            </h2>
            <div className="kit-card kit-card--rows" data-testid="settings-playback-watching-card">
              <KitRow
                title="Play the next episode automatically"
                description={
                  isYouth
                    ? "Start the next episode automatically after the credits. Off by default for Youth accounts."
                    : "Start the next episode automatically after the credits"
                }
                testId="playback-autoplay-next-row"
              >
                <label className="kit-switch">
                  <input
                    type="checkbox"
                    aria-label="Play the next episode automatically"
                    data-testid="playback-autoplay-next"
                    checked={prefs.autoplay_next}
                    onChange={(event) => void savePatch({ autoplay_next: event.target.checked })}
                  />
                  <span className="kit-switch-track" aria-hidden="true" />
                </label>
              </KitRow>

              <KitRow
                title="Autoplay countdown"
                description="How long the Up next card counts down before starting the next episode"
                testId="playback-autoplay-countdown-row"
              >
                <div className="kit-segment" role="radiogroup" aria-label="Autoplay countdown">
                  {AUTOPLAY_COUNTDOWN_OPTIONS.map((option) => (
                    <label key={option.value} className="kit-chip">
                      <input
                        type="radio"
                        name="playback-autoplay-countdown"
                        value={option.value}
                        checked={prefs.autoplay_countdown_s === option.value}
                        data-testid={`playback-autoplay-countdown-${option.value}`}
                        onChange={() =>
                          void savePatch({
                            autoplay_countdown_s: option.value as AutoplayCountdownSeconds,
                          })
                        }
                      />
                      {option.label}
                    </label>
                  ))}
                </div>
              </KitRow>

              <KitRow
                title="Ask 'Still watching?' after"
                description="Pause and check in after this many episodes autoplay in a row with no input. The count stays on this device."
                testId="playback-still-watching-row"
              >
                <select
                  className="kit-input pb-select"
                  aria-label="Still watching prompt"
                  data-testid="playback-still-watching"
                  value={prefs.still_watching_after}
                  onChange={(event) =>
                    void savePatch({ still_watching_after: Number(event.target.value) })
                  }
                >
                  {STILL_WATCHING_OPTIONS.map((option) => (
                    <option key={option.value} value={option.value}>
                      {option.label}
                    </option>
                  ))}
                </select>
              </KitRow>
            </div>
          </section>

          <section aria-labelledby="pb-picture-heading">
            <h2 id="pb-picture-heading" className="pb-section-heading">
              Picture
            </h2>
            <div className="kit-card kit-card--rows" data-testid="settings-playback-picture-card">
              <KitRow
                title="Quality"
                description="Automatic adapts to your connection, or pick a resolution cap"
                testId="playback-default-quality-row"
              >
                <select
                  className="kit-input pb-select"
                  aria-label="Quality"
                  data-testid="playback-default-quality"
                  value={prefs.default_quality}
                  onChange={(event) =>
                    void savePatch({ default_quality: event.target.value as DefaultQuality })
                  }
                >
                  {QUALITY_OPTIONS.map((option) => (
                    <option key={option.value} value={option.value}>
                      {option.label}
                    </option>
                  ))}
                </select>
              </KitRow>
              {isOwner ? (
                <KitRow
                  title="Play through Plex just for me"
                  description="Keep films on Plex for your own account, even when the household plays through Projectionist."
                  testId="playback-just-for-me-row"
                >
                  <label className="kit-switch">
                    <input
                      type="checkbox"
                      aria-label="Play through Plex just for me"
                      data-testid="playback-just-for-me"
                      checked={justForMe}
                      onChange={(event) => {
                        const next = event.target.checked;
                        setJustForMe(next);
                        void saveMe({ play_through_just_for_me: next }).catch(() =>
                          setJustForMe(!next),
                        );
                      }}
                    />
                    <span className="kit-switch-track" aria-hidden="true" />
                  </label>
                </KitRow>
              ) : null}
            </div>
          </section>

          <section className="you-look-section" aria-labelledby="pb-look-heading">
            <h2 id="pb-look-heading" className="pb-section-heading">
              Look
            </h2>
            <div className="kit-card kit-card--rows" data-testid="settings-playback-look-card">
              <KitRow
                title="Look"
                description="Lights Down is the dark theater; Lights Up for daytime"
                testId="ui-theme-fieldset"
              >
                <div className="kit-segment" role="radiogroup" aria-label="Look">
                  {THEME_OPTIONS.map((option) => (
                    <label key={option.value} className="kit-chip">
                      <input
                        type="radio"
                        name="ui-theme"
                        value={option.value}
                        checked={uiTheme === option.value}
                        data-testid={`ui-theme-${option.value}`}
                        onChange={() => {
                          setUiTheme(option.value);
                          applyUiTheme(option.value);
                          void saveMe({ ui_theme: option.value });
                        }}
                      />
                      {option.label}
                    </label>
                  ))}
                </div>
              </KitRow>
              <KitRow
                title="Text size"
                description="Scales text across Projectionist"
                testId="font-size-fieldset"
              >
                <div className="kit-segment" role="radiogroup" aria-label="Text size">
                  {FONT_OPTIONS.map((option) => (
                    <label key={option.value} className="kit-chip">
                      <input
                        type="radio"
                        name="ui-font-size"
                        value={option.value}
                        checked={fontSize === option.value}
                        data-testid={`font-size-${option.value}`}
                        onChange={() => {
                          setFontSize(option.value);
                          applyUiFontSize(option.value);
                          void saveMe({ ui_font_size: option.value });
                        }}
                      />
                      {option.label}
                    </label>
                  ))}
                </div>
              </KitRow>
              <KitRow
                title="Start on"
                description={
                  llmConfigured
                    ? "Where Projectionist opens after you sign in"
                    : "Where Projectionist opens after you sign in. Chat needs a language model first."
                }
                testId="default-page-fieldset"
              >
                <div className="kit-segment" role="radiogroup" aria-label="Start on">
                  {[
                    { value: "auto", label: "Auto" },
                    { value: "chat", label: "The curator" },
                    { value: "explore", label: "Explore" },
                  ].map((option) => (
                    <label key={option.value} className="kit-chip">
                      <input
                        type="radio"
                        name="default-page"
                        value={option.value}
                        checked={defaultPage === option.value}
                        data-testid={`default-page-${option.value}`}
                        onChange={() => {
                          setDefaultPage(option.value);
                          void saveMe({ default_page: option.value });
                        }}
                      />
                      {option.label}
                    </label>
                  ))}
                </div>
              </KitRow>
            </div>
          </section>

          <section className="you-watching-device" aria-labelledby="pb-device-heading">
            <h2 id="pb-device-heading" className="pb-section-heading">
              On this device
            </h2>
            <div className="kit-card kit-card--rows" data-testid="settings-playback-device-card">
              <KitRow
                title="Pause when in the background"
                description="Pause the picture when you switch away from Projectionist. This browser only."
                testId="playback-prefs-fieldset"
              >
                <label className="kit-switch">
                  <input
                    type="checkbox"
                    role="switch"
                    aria-label="Pause when in the background"
                    checked={pauseWhenBackgrounded}
                    data-testid="pause-when-backgrounded"
                    onChange={(event) => {
                      const next = event.target.checked;
                      setPauseWhenBackgrounded(next);
                      persistPauseWhenBackgrounded(next);
                      toast({
                        id: "settings-saved",
                        text: "Saved",
                        tone: "success",
                        testId: "settings-saved-toast",
                      });
                    }}
                  />
                  <span className="kit-switch-track" aria-hidden="true" />
                </label>
              </KitRow>
              <KitRow
                title="Sync chime"
                description="A short sound when a library sync finishes. This browser only."
                testId="sync-chime-row"
              >
                <label className="kit-switch">
                  <input
                    type="checkbox"
                    role="switch"
                    aria-label="Sync chime"
                    checked={syncChimeOn}
                    data-testid="sync-chime-toggle"
                    onChange={(event) => {
                      const next = event.target.checked;
                      setSyncChimeOn(next);
                      setSyncChimeMuted(!next);
                      toast({
                        id: "settings-saved",
                        text: "Saved",
                        tone: "success",
                        testId: "settings-saved-toast",
                      });
                    }}
                  />
                  <span className="kit-switch-track" aria-hidden="true" />
                </label>
              </KitRow>
              <KitRow
                title="Black frame before play"
                description="Use a black frame instead of the poster around the picture. This browser only."
                testId="play-black-frame-row"
              >
                <label className="kit-switch">
                  <input
                    type="checkbox"
                    role="switch"
                    aria-label="Black frame before play"
                    checked={playBlackFrame}
                    data-testid="play-black-frame"
                    onChange={(event) => {
                      const next = event.target.checked;
                      setPlayBlackFrame(next);
                      persistPlayBlackFrame(next);
                      toast({
                        id: "settings-saved",
                        text: "Saved",
                        tone: "success",
                        testId: "settings-saved-toast",
                      });
                    }}
                  />
                  <span className="kit-switch-track" aria-hidden="true" />
                </label>
              </KitRow>
            </div>
          </section>

          {isOwner ? (
            <div className="kit-card pb-owner-note" data-testid="settings-playback-owner-link">
              <p className="pb-owner-note-copy">
                Looking for household-wide playback settings like quality ceiling and copies ahead?
              </p>
              <Link className="kit-btn--ghost" to="/admin/watching/how-it-plays">
                Admin · Watching
              </Link>
            </div>
          ) : null}
        </>
      )}
    </div>
  );
}
