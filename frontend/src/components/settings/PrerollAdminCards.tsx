import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { fetchNextPreroll, getAdminPreroll, putAdminPreroll } from "../../api/client";
import SettingsToggle from "./SettingsToggle";

type PrerollStatus = {
  folder?: string;
  files_found?: number;
  files_readable?: number;
  last_scan_at?: number;
  last_scan_error?: string;
  subfolders?: string[];
};

type PrerollBody = {
  play?: { enabled?: boolean; clips?: string; members_can_skip?: boolean };
  live?: { enabled?: boolean; clips?: string; when?: string };
  status?: PrerollStatus;
};

function statusLine(status: PrerollStatus | undefined): string {
  if (!status) return "Folder status is loading.";
  const folder = String(status.folder || "").trim();
  if (!folder) return "No preroll folder is mounted.";
  const found = Number(status.files_found) || 0;
  const readable = Number(status.files_readable) || 0;
  const error = String(status.last_scan_error || "").trim();
  const bits = [`${readable} of ${found} clips readable`, folder];
  if (error) bits.push(error);
  return bits.join(" · ");
}

function clipOptions(status: PrerollStatus | undefined) {
  const names = Array.isArray(status?.subfolders) ? status!.subfolders! : [];
  return ["", ...names];
}

function FolderStatus({ status }: { status?: PrerollStatus }) {
  return (
    <p className="olp-note-line preroll-admin-status" data-testid="preroll-folder-status">
      {statusLine(status)}
    </p>
  );
}

/** Play pre-rolls, on Watching → Before the film. */
export function PrerollPlayCard() {
  const [body, setBody] = useState<PrerollBody | null>(null);
  const [error, setError] = useState("");
  const [sample, setSample] = useState("");
  const play = body?.play || {};
  const status = body?.status;

  useEffect(() => {
    let live = true;
    getAdminPreroll()
      .then((payload) => {
        if (live) setBody(payload as PrerollBody);
      })
      .catch((err: { message?: string }) => {
        if (live) setError(err?.message || "Couldn’t load pre-roll settings.");
      });
    return () => {
      live = false;
    };
  }, []);

  async function save(next: Record<string, unknown>) {
    setError("");
    try {
      const saved = (await putAdminPreroll({ play: next })) as PrerollBody;
      setBody(saved);
    } catch (err) {
      setError((err as { message?: string })?.message || "Couldn’t save pre-roll settings.");
    }
  }

  return (
    <section className="olp-card" id="before-the-film" data-testid="preroll-play-card">
      <p className="olp-ch">Before the film</p>
      <div className="olp-row">
        <div className="olp-row-copy">
          <p className="olp-row-title">Play pre-rolls</p>
          <p className="olp-row-desc">A resumed film never gets one. Live has its own switch.</p>
        </div>
        <SettingsToggle
          checked={play.enabled !== false}
          label="Play pre-rolls"
          hideLabel
          testId="preroll-play-enabled"
          onChange={(checked) => void save({ enabled: checked, clips: play.clips || "", members_can_skip: Boolean(play.members_can_skip) })}
        />
      </div>
      <div className="olp-row">
        <div className="olp-row-copy">
          <label className="olp-row-title" htmlFor="preroll-play-clips">
            Clips
          </label>
          <p className="olp-row-desc">The whole folder, or one subfolder.</p>
        </div>
        <select
          id="preroll-play-clips"
          className="olp-sel"
          data-testid="preroll-play-clips"
          value={String(play.clips || "")}
          onChange={(event) =>
            void save({
              enabled: play.enabled !== false,
              clips: event.target.value,
              members_can_skip: Boolean(play.members_can_skip),
            })
          }
        >
          {clipOptions(status).map((name) => (
            <option key={name || "all"} value={name}>
              {name || "Whole folder"}
            </option>
          ))}
        </select>
      </div>
      <div className="olp-row">
        <div className="olp-row-copy">
          <p className="olp-row-title">Members can skip</p>
          <p className="olp-row-desc">Off until you turn it on. The trailer still has no title on screen.</p>
        </div>
        <SettingsToggle
          checked={Boolean(play.members_can_skip)}
          label="Members can skip"
          hideLabel
          testId="preroll-play-skip"
          onChange={(checked) =>
            void save({ enabled: play.enabled !== false, clips: play.clips || "", members_can_skip: checked })
          }
        />
      </div>
      <FolderStatus status={status} />
      <div className="olp-row">
        <div className="olp-row-copy">
          <p className="olp-row-title">Play a sample</p>
          <p className="olp-row-desc">
            Live film starts are set on{" "}
            <Link to="/admin/live/filler" data-testid="preroll-play-live-link">
              Live &amp; Lobby → Filler &amp; station IDs
            </Link>
            .
          </p>
        </div>
        <button
          type="button"
          className="olp-btn"
          data-testid="preroll-play-sample"
          onClick={() => {
            setSample("");
            void fetchNextPreroll("movie")
              .then((item: { url?: string } | null) => {
                if (!item?.url) {
                  setSample("No clip to play.");
                  return;
                }
                setSample(String(item.url));
              })
              .catch(() => setSample("No clip to play."));
          }}
        >
          Play a sample
        </button>
      </div>
      {sample && sample.startsWith("/") ? (
        <video className="preroll-admin-sample" src={sample} controls data-testid="preroll-play-sample-video" />
      ) : sample ? (
        <p className="olp-note-line">{sample}</p>
      ) : null}
      {error ? (
        <p className="status status-error" data-testid="preroll-play-error">
          {error}
        </p>
      ) : null}
    </section>
  );
}

/** Live pre-rolls, on Live & Lobby → Filler & station IDs. Independent of Play. */
export function PrerollLiveCard() {
  const [body, setBody] = useState<PrerollBody | null>(null);
  const [error, setError] = useState("");
  const live = body?.live || {};
  const status = body?.status;

  useEffect(() => {
    let alive = true;
    getAdminPreroll()
      .then((payload) => {
        if (alive) setBody(payload as PrerollBody);
      })
      .catch((err: { message?: string }) => {
        if (alive) setError(err?.message || "Couldn’t load pre-roll settings.");
      });
    return () => {
      alive = false;
    };
  }, []);

  async function save(next: Record<string, unknown>) {
    setError("");
    try {
      const saved = (await putAdminPreroll({ live: next })) as PrerollBody;
      setBody(saved);
    } catch (err) {
      setError((err as { message?: string })?.message || "Couldn’t save pre-roll settings.");
    }
  }

  return (
    <section className="olp-card" id="before-films-on-live" data-testid="preroll-live-card">
      <p className="olp-ch">Before films on Live</p>
      <div className="olp-row">
        <div className="olp-row-copy">
          <p className="olp-row-title">Live pre-rolls</p>
          <p className="olp-row-desc">Only when a movie is starting. A show, or a film already underway, gets none.</p>
        </div>
        <SettingsToggle
          checked={live.enabled !== false}
          label="Live pre-rolls"
          hideLabel
          testId="preroll-live-enabled"
          onChange={(checked) => void save({ enabled: checked, clips: live.clips || "" })}
        />
      </div>
      <div className="olp-row">
        <div className="olp-row-copy">
          <label className="olp-row-title" htmlFor="preroll-live-clips">
            Clips
          </label>
          <p className="olp-row-desc">Can differ from Play.</p>
        </div>
        <select
          id="preroll-live-clips"
          className="olp-sel"
          data-testid="preroll-live-clips"
          value={String(live.clips || "")}
          onChange={(event) => void save({ enabled: live.enabled !== false, clips: event.target.value })}
        >
          {clipOptions(status).map((name) => (
            <option key={name || "all"} value={name}>
              {name || "Whole folder"}
            </option>
          ))}
        </select>
      </div>
      <FolderStatus status={status} />
      <p className="olp-note-line">
        Play pre-rolls are set on{" "}
        <Link to="/admin/watching/before-the-film" data-testid="preroll-live-play-link">
          Watching → Before the film
        </Link>
        .
      </p>
      {error ? (
        <p className="status status-error" data-testid="preroll-live-error">
          {error}
        </p>
      ) : null}
    </section>
  );
}
