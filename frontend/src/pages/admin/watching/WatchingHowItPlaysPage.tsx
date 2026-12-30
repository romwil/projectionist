import { useEffect, useState } from "react";
import {
  getFeatures,
  getQualityCeiling,
  patchAuthMe,
  putPlayThroughProjectionist,
  putQualityCeiling,
} from "../../../api/client";
import AdminStatusStrip from "../../../components/admin/AdminStatusStrip";
import PlaybackReportCard from "../../../components/settings/PlaybackReportCard";
import SettingsPageHeader from "../../../components/settings/SettingsPageHeader";

type PlayThroughMode = "off" | "just_me" | "everyone";

const MODE_WORDS: Record<PlayThroughMode, string> = {
  off: "Play through Projectionist is off",
  just_me: "Play through Projectionist is just for you",
  everyone: "Play through Projectionist is on for everyone",
};

/** Watching → How it plays: household play mode, quality ceiling, how playback is going. */
export default function WatchingHowItPlaysPage() {
  const [playThrough, setPlayThrough] = useState(false);
  const [justForMe, setJustForMe] = useState(false);
  const [savingMode, setSavingMode] = useState(false);
  const [qualityCeiling, setQualityCeiling] = useState("1080p");
  const [status, setStatus] = useState<{ type: string; message: string } | null>(null);

  useEffect(() => {
    let live = true;
    getFeatures()
      .then((features) => {
        if (!live) return;
        setPlayThrough(Boolean(features?.features?.play_through_projectionist));
        setJustForMe(
          Boolean(
            features?.features?.play_through_just_for_me ||
              features?.user?.play_through_just_for_me,
          ),
        );
      })
      .catch(() => {
        if (live) setPlayThrough(false);
      });
    getQualityCeiling()
      .then((payload) => {
        if (!live) return;
        const ceiling = String((payload as { quality_ceiling?: string })?.quality_ceiling || "");
        if (ceiling) setQualityCeiling(ceiling);
      })
      .catch(() => {
        if (live) setQualityCeiling("1080p");
      });
    return () => {
      live = false;
    };
  }, []);

  const activeMode: PlayThroughMode = playThrough ? "everyone" : justForMe ? "just_me" : "off";

  async function selectPlayThroughMode(nextMode: PlayThroughMode) {
    if (savingMode || nextMode === activeMode) return;
    const prevPlayThrough = playThrough;
    const prevJustForMe = justForMe;
    const nextPlayThrough = nextMode === "everyone";
    const nextJustForMe = nextMode === "just_me";
    setPlayThrough(nextPlayThrough);
    setJustForMe(nextJustForMe);
    setSavingMode(true);
    setStatus(null);
    try {
      if (nextPlayThrough !== prevPlayThrough) {
        await putPlayThroughProjectionist(nextPlayThrough);
      }
      if (nextJustForMe !== prevJustForMe) {
        await patchAuthMe({ play_through_just_for_me: nextJustForMe });
      }
      setStatus({ type: "ok", message: "Saved playback mode." });
    } catch (error) {
      setPlayThrough(prevPlayThrough);
      setJustForMe(prevJustForMe);
      setStatus({
        type: "error",
        message: (error as { message?: string })?.message || "Couldn’t save playback.",
      });
    } finally {
      setSavingMode(false);
    }
  }

  return (
    <div className="settings-stack" data-testid="household-playback">
      <SettingsPageHeader title="How it plays" testId="household-playback-header">
        Who streams from Projectionist, and how much each stream may use.
      </SettingsPageHeader>
      <AdminStatusStrip testId="watching-how-it-plays-status">
        {`${MODE_WORDS[activeMode]}. Quality ceiling: ${qualityCeiling}.`}
      </AdminStatusStrip>
      {status ? (
        <p
          className={`status ${status.type === "error" ? "status-error" : ""}`}
          data-testid="household-playback-status"
        >
          {status.message}
        </p>
      ) : null}

      <section className="olp-card" id="playback" data-testid="household-play-through">
        <div className="olp-row" id="play-through-projectionist">
          <div className="olp-row-copy">
            <p className="olp-row-title">Play through Projectionist</p>
            <p className="olp-row-desc">
              Projectionist streams itself instead of handing off to Plex. Better subtitles and
              Live; uses this server&apos;s CPU.
            </p>
            <span className="olp-note-line" data-testid="play-through-household-note">
              This affects everyone in the household.
            </span>
          </div>
          <div
            className="olp-ptabs"
            role="radiogroup"
            aria-label="Play through Projectionist"
            data-testid="play-through-mode"
          >
            <button
              type="button"
              role="radio"
              aria-checked={activeMode === "off"}
              className={`olp-ptab ${activeMode === "off" ? "is-on" : ""}`}
              data-testid="play-through-off"
              disabled={savingMode}
              onClick={() => void selectPlayThroughMode("off")}
            >
              Off
            </button>
            <button
              type="button"
              role="radio"
              aria-checked={activeMode === "just_me"}
              className={`olp-ptab ${activeMode === "just_me" ? "is-on" : ""}`}
              data-testid="play-through-just-for-me"
              disabled={savingMode}
              onClick={() => void selectPlayThroughMode("just_me")}
            >
              Just me
            </button>
            <button
              type="button"
              role="radio"
              aria-checked={activeMode === "everyone"}
              className={`olp-ptab ${activeMode === "everyone" ? "is-on" : ""}`}
              data-testid="play-through-projectionist"
              disabled={savingMode}
              onClick={() => void selectPlayThroughMode("everyone")}
            >
              Everyone
            </button>
          </div>
        </div>

        <div className="olp-row" id="quality-ceiling" data-testid="household-quality-ceiling">
          <div className="olp-row-copy">
            <label className="olp-row-title" htmlFor="quality-ceiling-input">
              Quality ceiling
            </label>
            <p className="olp-row-desc">
              The most any one stream may use. Lower it if the house shares a slow line.
            </p>
          </div>
          <div className="olp-row-actions">
            <select
              id="quality-ceiling-input"
              aria-label="Quality ceiling"
              data-testid="quality-ceiling"
              className="olp-sel"
              value={qualityCeiling}
              onChange={async (event) => {
                const next = event.target.value;
                const previous = qualityCeiling;
                setQualityCeiling(next);
                try {
                  const saved = await putQualityCeiling(next);
                  const ceiling = String(
                    (saved as { quality_ceiling?: string })?.quality_ceiling || next,
                  );
                  setQualityCeiling(ceiling);
                  setStatus({ type: "ok", message: "Saved the quality ceiling." });
                } catch (error) {
                  setQualityCeiling(previous);
                  setStatus({
                    type: "error",
                    message:
                      (error as { message?: string })?.message ||
                      "Couldn’t save the quality ceiling.",
                  });
                }
              }}
            >
              <option value="720p">720p</option>
              <option value="1080p">1080p</option>
              <option value="2160p">4K</option>
            </select>
          </div>
        </div>
      </section>

      <PlaybackReportCard />
    </div>
  );
}
