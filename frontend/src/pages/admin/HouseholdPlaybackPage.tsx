import { useEffect, useState } from "react";
import { useLocation } from "react-router-dom";
import {
  getFeatures,
  getQualityCeiling,
  patchAuthMe,
  putPlayThroughProjectionist,
  putPublicBaseUrl,
  putQualityCeiling,
} from "../../api/client";
import CopiesAhead from "../../components/settings/CopiesAhead";
import { PrerollPlayCard } from "../../components/settings/PrerollAdminCards";
import PlayabilityReport from "../../components/settings/PlayabilityReport";
import PlaybackReportCard from "../../components/settings/PlaybackReportCard";
import ProxyInFront from "../../components/settings/ProxyInFront";
import SettingsPageHeader from "../../components/settings/SettingsPageHeader";

type PlayThroughMode = "off" | "just_me" | "everyone";

/**
 * Owner-only household playback (design/boards/settings-admin/admin-playback.html).
 * Personal prefs stay on Settings → Profile.
 */
export default function HouseholdPlaybackPage() {
  const location = useLocation();
  const [playThrough, setPlayThrough] = useState(false);
  const [justForMe, setJustForMe] = useState(false);
  const [savingMode, setSavingMode] = useState(false);
  const [qualityCeiling, setQualityCeiling] = useState("1080p");
  const [listRevision, setListRevision] = useState(0);
  const [awayAddress, setAwayAddress] = useState("");
  const [awaySaving, setAwaySaving] = useState(false);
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
        setAwayAddress(String(features?.addresses?.away || ""));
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

  useEffect(() => {
    const id = String(location.hash || "").replace(/^#/, "");
    if (!id) return;
    const el = document.getElementById(id);
    if (el && typeof el.scrollIntoView === "function") el.scrollIntoView();
  }, [location.hash]);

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
      <SettingsPageHeader title="Playback" testId="household-playback-header">
        How the household&apos;s video gets from the server to the screen.
      </SettingsPageHeader>
      {status ? (
        <p
          className={`status ${status.type === "error" ? "status-error" : ""}`}
          data-testid="household-playback-status"
        >
          {status.message}
        </p>
      ) : null}

      <PrerollPlayCard />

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
                  setListRevision((current) => current + 1);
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

        <div className="olp-row" id="away-address" data-testid="household-away">
          <div className="olp-row-copy">
            <label className="olp-row-title" htmlFor="away-address-input">
              Away address
            </label>
            <p className="olp-row-desc">Used when someone watches outside the house.</p>
          </div>
          <div className="olp-away-control">
            <input
              id="away-address-input"
              type="url"
              aria-label="Away address"
              data-testid="away-address"
              className="olp-inp olp-inp-mono"
              value={awayAddress}
              placeholder="https://your-household"
              autoComplete="off"
              spellCheck={false}
              onChange={(event) => setAwayAddress(event.target.value)}
            />
            <button
              type="button"
              className="ghost"
              data-testid="away-address-save"
              disabled={awaySaving}
              onClick={async () => {
                setAwaySaving(true);
                try {
                  const saved = await putPublicBaseUrl(awayAddress.trim());
                  setAwayAddress(String(saved?.public_base_url || ""));
                  setStatus({ type: "ok", message: "Saved the away address." });
                } catch (error) {
                  setStatus({
                    type: "error",
                    message:
                      (error as { message?: string })?.message ||
                      "Could not save the away address.",
                  });
                } finally {
                  setAwaySaving(false);
                }
              }}
            >
              {awaySaving ? "Saving…" : "Save"}
            </button>
          </div>
        </div>

        <ProxyInFront onStatus={setStatus} />

        <div id="copies" data-testid="household-copies">
          <div className="olp-row">
            <div className="olp-row-copy">
              <p className="olp-row-title">Copies made ahead</p>
              <p className="olp-row-desc">
                Prepare a ready-to-play copy of the next episode overnight.
              </p>
            </div>
          </div>
          <div className="olp-subpanel-wrap">
            <CopiesAhead />
          </div>
        </div>
      </section>

      <PlaybackReportCard />

      <section className="olp-card" id="playability" data-testid="household-playability">
        <p className="olp-ch">Playability</p>
        <div className="olp-subpanel-wrap">
          <PlayabilityReport listRevision={listRevision} />
        </div>
      </section>
    </div>
  );
}
