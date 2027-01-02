import { useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import {
  getFeatures,
  listSendTargets,
  openBrowserTab,
  openSharedSession,
  throwToAppleTv,
} from "../api/client";
import {
  capabilityOn,
  openSessionBody,
  playInFailSentence,
  playInSentSentence,
  sendTargetHint,
  sendTargetRows,
  type SendTarget,
} from "../lib/sessionRemote";

const TAB_KEY = "pj-watch-together-tab";

/** Play stays here. Play in… sends the title to another screen. */
export default function PlayInMenu({
  ratingKey,
  mediaType = "movie",
}: {
  ratingKey: string;
  mediaType?: string;
}) {
  const navigate = useNavigate();
  const [targets, setTargets] = useState<SendTarget[] | null>(null);
  const [hostHere, setHostHere] = useState(false);
  const [open, setOpen] = useState(false);
  const [error, setError] = useState("");
  const [status, setStatus] = useState("");
  const [remoteTo, setRemoteTo] = useState("");

  useEffect(() => {
    let cancelled = false;
    getFeatures()
      .then(async (features) => {
        const canSend = capabilityOn(features, "send_targets") || capabilityOn(features, "throw");
        const canHost = capabilityOn(features, "browser_tab_host");
        if (!cancelled) setHostHere(canHost);
        if (!canSend) return [];
        const payload = await listSendTargets(ratingKey);
        return sendTargetRows(payload);
      })
      .then((rows) => {
        if (!cancelled) setTargets(rows);
      })
      .catch(() => {
        if (!cancelled) setTargets([]);
      });
    return () => {
      cancelled = true;
    };
  }, [ratingKey]);

  if (!ratingKey || targets === null) return null;

  const house = targets.filter((row) => row.group !== "yours");
  const yours = targets.filter((row) => row.group === "yours");
  const empty = targets.length === 0 && !hostHere;

  async function send(target: SendTarget) {
    if (target.above_limit) return;
    setError("");
    setStatus("");
    setRemoteTo("");
    try {
      const kind = mediaType === "show" ? "show" : "movie";
      const result = (await throwToAppleTv(target.id, {
        kind: "title",
        media_type: kind,
        item_id: ratingKey,
        id_type: "rating_key",
      })) as { status?: string; detail?: string; session_id?: string };
      const sentence = playInSentSentence(
        target,
        String(result?.status || ""),
        String(result?.detail || ""),
      );
      setStatus(sentence);
      setOpen(false);
      if (target.starts_now && result?.session_id) {
        setRemoteTo(`/remote/${encodeURIComponent(String(result.session_id))}`);
      }
    } catch (err) {
      setError(playInFailSentence(err instanceof Error ? err.message : ""));
    }
  }

  async function watchHere() {
    setError("");
    setStatus("");
    try {
      const tab = await openBrowserTab("This browser");
      const tabId = String(tab?.id || "");
      if (!tabId) throw new Error("This tab cannot host right now.");
      sessionStorage.setItem(TAB_KEY, tabId);
      const session = await openSharedSession(openSessionBody(tabId, ratingKey));
      const id = String(session?.id || "");
      if (!id) throw new Error("That room is not available.");
      navigate(`/watch-together/${encodeURIComponent(id)}`, {
        state: { tabId, ratingKey },
      });
    } catch (err) {
      setError(err instanceof Error && err.message ? err.message : "This tab cannot host right now.");
    }
  }

  return (
    <div className="play-in">
      <button
        type="button"
        className="title-cta title-cta-ghost title-cta-secondary"
        data-testid="play-in-button"
        aria-expanded={open}
        aria-haspopup="menu"
        onClick={() => setOpen((value) => !value)}
      >
        Play in…
      </button>
      {open ? (
        <div className="play-in-menu" role="menu" data-testid="play-in-menu">
          {empty ? (
            <p className="play-in-empty" data-testid="play-in-empty">
              No other screens are signed in. Set one up and it shows here.
            </p>
          ) : null}
          {house.length ? <p className="play-in-group">Screens in the house</p> : null}
          {house.map((target) => (
            <button
              key={target.id}
              type="button"
              role="menuitem"
              className="play-in-room"
              data-testid={`play-in-${target.id}`}
              disabled={target.above_limit}
              onClick={() => void send(target)}
            >
              <span>{target.label}</span>
              <span className="play-in-hint">{sendTargetHint(target)}</span>
            </button>
          ))}
          {yours.length ? <p className="play-in-group">Your devices</p> : null}
          {yours.map((target) => (
            <button
              key={target.id}
              type="button"
              role="menuitem"
              className="play-in-room"
              data-testid={`play-in-${target.id}`}
              disabled={target.above_limit}
              onClick={() => void send(target)}
            >
              <span>{target.label}</span>
              <span className="play-in-hint">{sendTargetHint(target)}</span>
            </button>
          ))}
          {hostHere ? (
            <button
              type="button"
              role="menuitem"
              className="play-in-room"
              data-testid="play-in-here"
              onClick={() => void watchHere()}
            >
              <span>Watch together here</span>
              <span className="play-in-hint">this tab becomes the screen</span>
            </button>
          ) : null}
          {empty ? (
            <Link className="play-in-add" to="/settings/devices" data-testid="play-in-add">
              Add a device
            </Link>
          ) : null}
        </div>
      ) : null}
      {status ? (
        <p className="field-help" data-testid="play-in-status">
          {status}{" "}
          {remoteTo ? (
            <Link to={remoteTo} data-testid="play-in-remote">
              Open the remote
            </Link>
          ) : null}
        </p>
      ) : null}
      {error ? (
        <p className="field-help" role="alert" data-testid="play-in-error">
          {error}
        </p>
      ) : null}
    </div>
  );
}
