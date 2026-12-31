import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import {
  AUDIO_LANGUAGE_OPTIONS,
  AUTOPLAY_COUNTDOWN_OPTIONS,
  QUALITY_OPTIONS,
  STILL_WATCHING_OPTIONS,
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
  type SubtitlePosition,
  type SubtitleSize,
} from "../../api/playbackPrefs";
import KitRow from "../../components/kit/KitRow";
import { PartError, Skeleton } from "../../components/states";
import { toast } from "../../lib/toast";

export default function PlaybackSettingsPage() {
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState("");
  const [prefs, setPrefs] = useState<PlaybackPrefs>(() => defaultPlaybackPrefs(false));
  const [isYouth, setIsYouth] = useState(false);
  const [isOwner, setIsOwner] = useState(false);

  useEffect(() => {
    let active = true;
    getMyPlaybackPrefs()
      .then((ctx) => {
        if (!active) return;
        if (!ctx) {
          setLoadError("Sign in to edit your playback defaults.");
          return;
        }
        setPrefs(ctx.playback);
        setIsYouth(ctx.isYouth);
        setIsOwner(ctx.isOwner);
        setLoadError("");
      })
      .catch((error: unknown) => {
        if (!active) return;
        const message =
          error instanceof Error && error.message ? error.message : "Could not load playback defaults.";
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
        error instanceof Error && error.message ? error.message : "Could not save playback preference.";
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
        <h1 className="settings-page-title">Playback</h1>
        <p className="settings-page-lead">
          Your defaults when you watch movies and shows. These apply only to your account.
        </p>
      </header>

      {loading ? (
        <div data-testid="settings-playback-loading">
          <Skeleton kind="row" count={4} testId="settings-playback-loading-rows" label="Loading playback defaults" />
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
              Subtitles &amp; audio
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
                    onChange={(event) => void savePatch({ subtitles_default: event.target.checked })}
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
                        onChange={() => void savePatch({ subtitle_size: option.value as SubtitleSize })}
                      />
                      {option.label}
                    </label>
                  ))}
                </div>
              </KitRow>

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
              Episodes &amp; quality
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
                description="Pause and check in after this many episodes autoplay in a row with no input"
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
            </div>
          </section>

          {isOwner ? (
            <div className="kit-card pb-owner-note" data-testid="settings-playback-owner-link">
              <p className="pb-owner-note-copy">
                Looking for household-wide playback settings like quality ceiling and copies ahead?
              </p>
              <Link className="kit-btn--ghost" to="/admin/watching/how-it-plays">
                Admin → Watching
              </Link>
            </div>
          ) : null}
        </>
      )}
    </div>
  );
}
