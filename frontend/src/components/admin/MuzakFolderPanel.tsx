import { useEffect, useState } from "react";
import { browseLiveMedia, saveLiveMuzakFolder } from "../../api/client";

/**
 * Owner picker for the Weather Channel music folder.
 * Roots are container-visible media paths; bind mounts are marked Shared in.
 */
/** Props for MuzakFolderPanel. `any` = API/handler bags until Wave 4 client generics. */
type MuzakFolderPanelProps = {
  currentPath?: any;
  serverNote?: string;
  onSaved?: (...args: any[]) => void;
};

export default function MuzakFolderPanel({
  currentPath = "",
  serverNote = "",
  onSaved,
}: MuzakFolderPanelProps) {
  const [browserPath, setBrowserPath] = useState("");
  const [entries, setEntries] = useState<any[]>([]);
  const [parent, setParent] = useState<any | null>(null);
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [status, setStatus] = useState("");
  const [pathDraft, setPathDraft] = useState(currentPath || "");
  const savedPath = currentPath || "";

  useEffect(() => {
    setPathDraft(currentPath || "");
  }, [currentPath]);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      setBusy(true);
      try {
        const payload = await browseLiveMedia(browserPath);
        if (cancelled) return;
        setEntries(Array.isArray(payload?.entries) ? payload.entries : []);
        setParent(payload?.parent ?? null);
        setNote(payload?.note || "");
        setStatus("");
      } catch (error: unknown) {
        if (!cancelled) {
          setEntries([]);
          setStatus((error as any)?.message || "Could not open that folder.");
        }
      } finally {
        if (!cancelled) setBusy(false);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [browserPath]);

  async function handleSave(path: any) {
    setBusy(true);
    setStatus("");
    try {
      const payload = await saveLiveMuzakFolder(path);
      const next = payload?.muzak_folder || "";
      onSaved?.(next);
      setPathDraft(next);
      setStatus(
        next
          ? `Music folder set to ${next}.`
          : "Music folder cleared. Weather plays without music.",
      );
    } catch (error: unknown) {
      setStatus((error as any)?.message || "Could not save that folder.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="service-card live-channels-muzak-card" data-testid="live-muzak-folder">
      <div className="service-card-header">
        <div className="service-card-title">
          <h3>Weather Channel music</h3>
        </div>
      </div>
      <div className="muzak-folder-panel">
        <p className="wizard-note">
          Choose a folder of audio this container can see. Folders marked <strong>Shared in</strong>{" "}
          are mounted from the host (for example preroll, movies, or TV). The rest of the container
          stays hidden. If this is empty, the Weather Channel says so and plays the forecast without
          music.
        </p>
        <label className="lls-row-title" htmlFor="live-muzak-path">
          Music folder
        </label>
        <div className="media-browser-nav">
          <input
            id="live-muzak-path"
            className="lls-inp lls-inp-mono"
            data-testid="live-muzak-path"
            aria-label="Music folder"
            value={pathDraft}
            disabled={busy}
            onChange={(event) => setPathDraft(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === "Enter") {
                event.preventDefault();
                void handleSave(pathDraft);
              }
            }}
          />
          <button
            type="button"
            className="ghost"
            data-testid="live-muzak-save-path"
            disabled={busy}
            onClick={() => void handleSave(pathDraft)}
          >
            Use this folder
          </button>
        </div>
        <p data-testid="live-muzak-current">
          {savedPath ? (
            <>
              Current folder: <code>{savedPath}</code>
            </>
          ) : (
            "No music folder yet."
          )}
        </p>
        <p className="field-help" data-testid="live-muzak-shuffle">
          Plays in random order.
        </p>
        {serverNote ? (
          <p className="field-help" data-testid="live-muzak-note">
            {serverNote}
          </p>
        ) : null}
        <div className="media-browser" data-testid="live-media-browser">
          <div className="media-browser-nav">
            {browserPath ? (
              <button
                type="button"
                className="ghost"
                data-testid="live-media-up"
                disabled={busy}
                onClick={() => setBrowserPath(parent || "")}
              >
                Up
              </button>
            ) : (
              <span className="muted">Media folders</span>
            )}
            {browserPath ? <code>{browserPath}</code> : null}
            {browserPath ? (
              <button
                type="button"
                className="ghost"
                data-testid="live-muzak-use-folder"
                disabled={busy}
                onClick={() => handleSave(browserPath)}
              >
                Use this folder
              </button>
            ) : null}
          </div>
          <ul className="media-browser-list">
            {entries.map((entry) => (
              <li key={entry.path}>
                <button
                  type="button"
                  className={`media-browser-row${entry.bind_mount ? " is-mount" : ""}`}
                  data-testid={`live-media-entry-${entry.name}`}
                  data-bind-mount={entry.bind_mount ? "true" : "false"}
                  disabled={busy}
                  onClick={() => setBrowserPath(entry.path)}
                >
                  <span>{entry.name}</span>
                  {entry.bind_mount ? <span className="media-browser-badge">Shared in</span> : null}
                </button>
              </li>
            ))}
          </ul>
          {!busy && entries.length === 0 ? <p className="muted">No folders here.</p> : null}
        </div>
        {note ? <p className="field-help">{note}</p> : null}
        {savedPath ? (
          <button
            type="button"
            className="ghost"
            data-testid="live-muzak-clear"
            disabled={busy}
            onClick={() => handleSave("")}
          >
            Clear music folder
          </button>
        ) : null}
        {status ? (
          <p className="muzak-folder-status" role="status" data-testid="live-muzak-status">
            {status}
          </p>
        ) : null}
      </div>
    </div>
  );
}
