import { useEffect, useMemo, useRef, useState } from "react";
import { useLocation, useParams } from "react-router-dom";
import { renderSVG } from "uqr";
import {
  decideJoinRequest,
  decideQueuedSend,
  getAuthMe,
  getFeatures,
  listHouseholdPeers,
  listJoinRequests,
  listQueuedSends,
  listRooms,
  patchSharedSession,
  postRoomCommand,
  postSessionCommand,
  readJoinCode,
  readSessionCaptions,
  readSharedSession,
} from "../api/client";
import type { JsonObject } from "../api/types";
import Button from "../components/Button";
import { ActionError, PartError, Skeleton } from "../components/states";
import AppShell from "../layouts/AppShell";
import {
  capabilityOn,
  captionCues,
  cueAtPlayhead,
  curatorNoteFrom,
  formatPlayhead,
  heldSentence,
  joinShareUrl,
  mayUseRemote,
  peopleHere,
  personInitial,
  playheadNow,
  remoteRole,
  sessionLiveUrl,
  transportCommand,
  type CaptionCue,
  type RemoteRole,
  type SessionClock,
} from "../lib/sessionRemote";

type JoinAsk = { id: string; display_name: string };
type QueuedSend = { id: string; sender_name: string };

function clockFrom(payload: JsonObject, previous: SessionClock | null): SessionClock {
  return {
    position_ms: Number(payload.position_ms ?? previous?.position_ms ?? 0),
    server_time_ms: Number(payload.server_time_ms ?? Date.now()),
    state: String(payload.state || previous?.state || "paused"),
  };
}

function guestIds(session: JsonObject): string[] {
  return Array.isArray(session.guests) ? session.guests.map(String).filter(Boolean) : [];
}

function peerNames(payload: unknown): Record<string, string> {
  const items = Array.isArray((payload as { items?: unknown } | null)?.items)
    ? (payload as { items: unknown[] }).items
    : [];
  const names: Record<string, string> = {};
  for (const row of items) {
    if (!row || typeof row !== "object") continue;
    const item = row as JsonObject;
    const id = String(item.id || "").trim();
    const name = String(item.display_name || "").trim();
    if (id && name) names[id] = name;
  }
  return names;
}

/** A second screen for a session. Commands go on the live channel. */
export default function SessionRemotePage() {
  const { sessionId = "" } = useParams();
  const location = useLocation();
  const roomName =
    String((location.state as { roomName?: string } | null)?.roomName || "").trim() || "This room";
  const [clock, setClock] = useState<SessionClock | null>(null);
  const [shown, setShown] = useState(0);
  const [role, setRole] = useState<RemoteRole>("screen");
  const [guestsMayRemote, setGuestsMayRemote] = useState(false);
  const [held, setHeld] = useState(false);
  const [ceiling, setCeiling] = useState("");
  const [title, setTitle] = useState("");
  const [screenId, setScreenId] = useState("");
  const [here, setHere] = useState<{ id: string; name: string }[]>([]);
  const [code, setCode] = useState("");
  const [requests, setRequests] = useState<JoinAsk[]>([]);
  const [queued, setQueued] = useState<QueuedSend[]>([]);
  const [ended, setEnded] = useState(false);
  const [loadError, setLoadError] = useState("");
  const [actionError, setActionError] = useState("");
  const [loading, setLoading] = useState(true);
  const [isOwner, setIsOwner] = useState(false);
  const [channel, setChannel] = useState<"connecting" | "open" | "down">("connecting");
  const [captionsOn, setCaptionsOn] = useState(false);
  const [cues, setCues] = useState<CaptionCue[]>([]);
  const [captionsReady, setCaptionsReady] = useState(false);
  const [soundOpen, setSoundOpen] = useState(false);
  const [volume, setVolume] = useState(100);
  const [muted, setMuted] = useState(false);
  const [subtitlesOn, setSubtitlesOn] = useState(false);
  const [note, setNote] = useState("");
  const socketRef = useRef<WebSocket | null>(null);
  const loadGen = useRef(0);

  async function loadRoom() {
    const gen = ++loadGen.current;
    setLoading(true);
    setLoadError("");
    try {
      const session = await readSharedSession(sessionId);
      if (gen !== loadGen.current) return;
      setClock(clockFrom(session, null));
      setGuestsMayRemote(Boolean(session.guests_may_remote));
      setHeld(Boolean(session.held_for_ceiling));
      setCeiling(String(session.ceiling || ""));
      setScreenId(String(session.screen_id || ""));
      setNote(curatorNoteFrom(session));
      const guests = guestIds(session);
      const me = await getAuthMe();
      if (gen !== loadGen.current) return;
      const owner = String(me?.user?.role || "") === "owner";
      setIsOwner(owner);
      const userId = String(me?.user?.id || "");
      const nextRole = remoteRole(session, userId);
      setRole(nextRole);
      const names: Record<string, string> = {};
      const myName = String(me?.user?.display_name || "").trim();
      if (userId && myName) names[userId] = myName;
      const peers = await listHouseholdPeers().catch(() => null);
      if (gen !== loadGen.current) return;
      Object.assign(names, peerNames(peers));
      const ownerId = String(session.owner_id || "");
      setHere(peopleHere([ownerId, ...guests], names));
      const rooms = await listRooms().catch(() => null);
      if (gen !== loadGen.current) return;
      const match = (rooms?.rooms || []).find(
        (room) =>
          String(room.session_id || "") === sessionId ||
          String(room.id || "") === String(session.screen_id || ""),
      );
      const playing = match?.now_playing;
      setTitle(String(playing?.title || "").trim());
      if (playing) {
        setSubtitlesOn(Boolean(playing.subtitles_on));
        if (typeof playing.volume === "number") setVolume(playing.volume);
        setMuted(Boolean(playing.muted));
      }
      const features = await getFeatures().catch(() => null);
      if (gen !== loadGen.current) return;
      setCaptionsReady(capabilityOn(features, "session_captions"));
      if (nextRole !== "guest") {
        const ticket = await readJoinCode(sessionId).catch(() => null);
        if (gen !== loadGen.current) return;
        if (ticket?.code) setCode(String(ticket.code));
      }
      if (nextRole === "owner") {
        const waiting = await listJoinRequests(sessionId).catch(() => null);
        if (gen !== loadGen.current) return;
        setRequests(
          (waiting?.requests || [])
            .map((row) => ({
              id: String(row.id || ""),
              display_name: String(row.display_name || "Someone"),
            }))
            .filter((row) => row.id),
        );
        const sends = await listQueuedSends(sessionId).catch(() => null);
        if (gen !== loadGen.current) return;
        setQueued(
          (sends?.sends || [])
            .map((row) => ({
              id: String(row.id || ""),
              sender_name: String(row.sender_name || "Someone"),
            }))
            .filter((row) => row.id),
        );
      }
    } catch {
      if (gen === loadGen.current) {
        setEnded(true);
        setLoadError("");
      }
    } finally {
      if (gen === loadGen.current) setLoading(false);
    }
  }

  useEffect(() => {
    let closed = false;
    let opened: WebSocket | null = null;
    void loadRoom();
    try {
      opened = new WebSocket(sessionLiveUrl(sessionId, window.location.href));
    } catch {
      opened = null;
    }
    if (opened) {
      opened.onopen = () => {
        if (!closed) setChannel("open");
      };
      opened.onerror = () => {
        if (!closed) setChannel("down");
      };
      opened.onmessage = (event) => {
        let payload: JsonObject = {};
        try {
          payload = JSON.parse(String(event.data || "{}")) as JsonObject;
        } catch {
          return;
        }
        if (payload.type === "error") {
          setActionError(String(payload.detail || "That command is not allowed."));
          return;
        }
        if (payload.type === "ended" || payload.state === "ended") setEnded(true);
        if ("held_for_ceiling" in payload) setHeld(Boolean(payload.held_for_ceiling));
        if ("ceiling" in payload) setCeiling(String(payload.ceiling || ""));
        setClock((current) => clockFrom(payload, current));
        setActionError("");
      };
      socketRef.current = opened;
    }
    return () => {
      closed = true;
      loadGen.current += 1;
      opened?.close();
    };
    // loadRoom closes over sessionId; a new id reloads the room.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sessionId]);

  useEffect(() => {
    const tick = () => setShown(playheadNow(clock));
    tick();
    if (clock?.state !== "playing") return undefined;
    const timer = window.setInterval(tick, 1000);
    return () => window.clearInterval(timer);
  }, [clock]);

  async function send(command: "play" | "pause" | "skip" | "end", seconds = 0) {
    if (command !== "end" && !mayUseRemote(role, guestsMayRemote)) return;
    if (command === "play" && held) return;
    const body = transportCommand(command, seconds);
    setActionError("");
    const live = socketRef.current;
    if (live && live.readyState === WebSocket.OPEN) {
      live.send(JSON.stringify(body));
      return;
    }
    try {
      const payload = (await postSessionCommand(sessionId, body)) as JsonObject;
      if (payload.type === "ended" || payload.state === "ended") setEnded(true);
      setClock((current) => clockFrom(payload, current));
    } catch (err) {
      setActionError(
        err instanceof Error && err.message ? err.message : "That command is not allowed.",
      );
    }
  }

  async function allowGuests(next: boolean) {
    setActionError("");
    try {
      const updated = await patchSharedSession(sessionId, { guests_may_remote: next });
      setGuestsMayRemote(Boolean(updated.guests_may_remote));
    } catch (err) {
      setActionError(
        err instanceof Error && err.message ? err.message : "That change was not saved.",
      );
    }
  }

  async function answer(requestId: string, decision: "approve" | "not_now") {
    setActionError("");
    try {
      await decideJoinRequest(sessionId, requestId, decision);
      setRequests((current) => current.filter((row) => row.id !== requestId));
      const session = await readSharedSession(sessionId).catch(() => null);
      if (session) {
        const guests = guestIds(session);
        const me = await getAuthMe().catch(() => null);
        const names: Record<string, string> = {};
        const userId = String(me?.user?.id || "");
        const myName = String(me?.user?.display_name || "").trim();
        if (userId && myName) names[userId] = myName;
        Object.assign(names, peerNames(await listHouseholdPeers().catch(() => null)));
        setHere(peopleHere([String(session.owner_id || ""), ...guests], names));
        setHeld(Boolean(session.held_for_ceiling));
        setCeiling(String(session.ceiling || ""));
      }
    } catch (err) {
      setActionError(
        err instanceof Error && err.message ? err.message : "That request is not available.",
      );
    }
  }

  async function toggleCaptions() {
    setActionError("");
    if (captionsOn) {
      setCaptionsOn(false);
      return;
    }
    if (!captionsReady) return;
    try {
      const payload = await readSessionCaptions(sessionId);
      setCues(captionCues(payload));
      setCaptionsOn(true);
    } catch (err) {
      setActionError(
        err instanceof Error && err.message ? err.message : "Captions are not available.",
      );
    }
  }

  async function toggleRoomSubtitles() {
    if (!screenId || role === "guest") return;
    setActionError("");
    try {
      const result = await postRoomCommand(screenId, { command: "subtitles" });
      setSubtitlesOn(Boolean(result.subtitles_on));
    } catch (err) {
      setActionError(
        err instanceof Error && err.message ? err.message : "Subtitles did not change.",
      );
    }
  }

  async function sendSound(command: "volume_up" | "volume_down" | "mute") {
    if (!screenId) return;
    if (role === "guest" && !guestsMayRemote) return;
    setActionError("");
    try {
      const result = await postRoomCommand(screenId, { command });
      if (typeof result.volume === "number") setVolume(result.volume);
      setMuted(Boolean(result.muted));
    } catch (err) {
      setActionError(err instanceof Error && err.message ? err.message : "Sound did not change.");
    }
  }

  const transport = mayUseRemote(role, guestsMayRemote);
  const paused = !ended && clock?.state === "paused";
  const holdLine = heldSentence(held, ceiling);
  const share = joinShareUrl(
    typeof window !== "undefined" ? window.location.origin : "",
    screenId,
    code,
  );
  const qrSvg = useMemo(() => {
    if (!share) return "";
    try {
      return renderSVG(share, { ecc: "M", border: 2 });
    } catch {
      return "";
    }
  }, [share]);
  const guestView = role === "guest";
  const spoken = cueAtPlayhead(cues, shown);
  const showHost = role !== "guest";

  return (
    <AppShell>
      <div className="settings-page rooms-v3" data-testid="session-remote">
        {loading && !clock ? (
          <Skeleton kind="row" count={4} testId="session-remote-loading" label="Loading the room" />
        ) : null}
        {ended && !clock ? (
          <div data-testid="session-remote-ended">
            <h1>The room has ended.</h1>
            <p>Your place is saved.</p>
          </div>
        ) : null}
        {loadError ? (
          <PartError
            cause={loadError}
            isOwner={isOwner}
            onRetry={() => void loadRoom()}
            testId="session-remote-error"
          />
        ) : null}
        <header className="rooms-v3-head">
          <p className="rooms-v3-kicker" data-testid="session-remote-room">
            {roomName}
          </p>
          <h1 data-testid="session-remote-title">{title || roomName}</h1>
          <p data-testid="session-remote-position">{formatPlayhead(shown)}</p>
          <p data-testid="session-remote-state">{ended ? "ended" : clock?.state || "…"}</p>
        </header>
        {code ? (
          <div className="rooms-v3-join">
            <p className="rooms-v3-code" data-testid="session-remote-code">
              Code {code}
            </p>
            {qrSvg ? (
              <div
                className="rooms-v3-qr"
                data-testid="session-remote-qr"
                role="img"
                aria-label="Join code QR"
                // Local SVG generated by MIT uqr from this origin's join URL; zero network requests.
                dangerouslySetInnerHTML={{ __html: qrSvg }}
              />
            ) : null}
          </div>
        ) : null}
        {here.length ? (
          <ul className="rooms-v3-here" data-testid="session-remote-here" aria-label="Who is here">
            {here.map((person) => (
              <li key={person.id} title={person.name}>
                {personInitial(person.name)}
              </li>
            ))}
          </ul>
        ) : null}
        {holdLine ? <p data-testid="session-remote-held">{holdLine}</p> : null}
        {actionError ? <ActionError message={actionError} testId="session-remote-action" /> : null}
        {ended ? null : transport ? (
          guestView ? (
            <div className="rooms-v3-round" data-testid="session-remote-round">
              <Button
                variant="secondary"
                className="rooms-v3-round-btn"
                data-testid="session-remote-back"
                onClick={() => void send("skip", -10)}
              >
                Back 10 seconds
              </Button>
              <Button
                variant="primary"
                className="rooms-v3-round-btn rooms-v3-round-main"
                data-testid="session-remote-pause"
                disabled={channel === "connecting"}
                onClick={() => void send(clock?.state === "playing" ? "pause" : "play")}
              >
                {clock?.state === "playing" ? "Pause" : "Play"}
              </Button>
              <Button
                variant="secondary"
                className="rooms-v3-round-btn"
                data-testid="session-remote-forward"
                onClick={() => void send("skip", 10)}
              >
                Forward 10 seconds
              </Button>
            </div>
          ) : (
            <div className="rooms-remote">
              {paused ? (
                <Button
                  variant="primary"
                  data-testid="session-remote-start"
                  disabled={held || channel === "connecting"}
                  onClick={() => void send("play")}
                >
                  Start
                </Button>
              ) : null}
              <Button
                variant="primary"
                data-testid="session-remote-pause"
                disabled={channel === "connecting"}
                onClick={() => void send("pause")}
              >
                Pause
              </Button>
              <Button
                variant="secondary"
                data-testid="session-remote-play"
                disabled={held}
                onClick={() => void send("play")}
              >
                Play
              </Button>
              <Button
                variant="secondary"
                data-testid="session-remote-back"
                onClick={() => void send("skip", -10)}
              >
                Back 10 seconds
              </Button>
              <Button
                variant="secondary"
                data-testid="session-remote-forward"
                onClick={() => void send("skip", 10)}
              >
                Forward 10 seconds
              </Button>
              {role === "owner" ? (
                <Button
                  variant="danger"
                  data-testid="session-remote-end"
                  onClick={() => void send("end")}
                >
                  End
                </Button>
              ) : null}
            </div>
          )
        ) : (
          <p data-testid="session-remote-locked">
            The remote stays off until the person who started this session allows it.
          </p>
        )}
        {!ended && (guestView || showHost) ? (
          <div className="rooms-v3-chips" data-testid="session-remote-chips">
            {captionsReady ? (
              <Button
                variant={captionsOn ? "primary" : "secondary"}
                size="sm"
                data-testid="session-remote-subtitles"
                aria-pressed={captionsOn}
                onClick={() => void toggleCaptions()}
              >
                Subtitles
              </Button>
            ) : null}
            {showHost && screenId ? (
              <Button
                variant={subtitlesOn ? "primary" : "secondary"}
                size="sm"
                data-testid="session-remote-room-subtitles"
                aria-pressed={subtitlesOn}
                onClick={() => void toggleRoomSubtitles()}
              >
                Subtitles on the screen
              </Button>
            ) : null}
            {screenId && (role !== "guest" || guestsMayRemote) ? (
              <Button
                variant={soundOpen || muted ? "primary" : "secondary"}
                size="sm"
                data-testid="session-remote-sound"
                aria-expanded={soundOpen}
                onClick={() => setSoundOpen((open) => !open)}
              >
                Sound
              </Button>
            ) : null}
          </div>
        ) : null}
        {soundOpen && screenId ? (
          <div className="rooms-v3-sound" data-testid="session-remote-sound-panel">
            <Button
              variant="secondary"
              size="sm"
              data-testid="session-remote-mute"
              onClick={() => void sendSound("mute")}
            >
              {muted ? "Unmute" : "Mute"}
            </Button>
            <Button
              variant="secondary"
              size="sm"
              data-testid="session-remote-volume-down"
              onClick={() => void sendSound("volume_down")}
            >
              Quieter
            </Button>
            <span data-testid="session-remote-volume">{muted ? "Muted" : `${volume}%`}</span>
            <Button
              variant="secondary"
              size="sm"
              data-testid="session-remote-volume-up"
              onClick={() => void sendSound("volume_up")}
            >
              Louder
            </Button>
          </div>
        ) : null}
        {captionsOn ? (
          <p className="rooms-v3-cue" data-testid="session-remote-cue">
            {spoken || "No line right now."}
          </p>
        ) : null}
        {note ? (
          <p className="rooms-v3-note" data-testid="session-remote-note">
            {note}
          </p>
        ) : null}
        {role === "owner" && !ended ? (
          <div data-testid="session-remote-host">
            <label className="rooms-v3-switch" htmlFor="session-remote-guests">
              <input
                id="session-remote-guests"
                type="checkbox"
                role="switch"
                checked={guestsMayRemote}
                data-testid="session-remote-guests"
                aria-label="Let guests use the remote"
                onChange={(event) => void allowGuests(event.target.checked)}
              />
              Let guests use the remote
            </label>
            <p className="field-help">
              Pause, skip back, and subtitles. Only the host changes what is playing.
            </p>
            {queued.map((item) => (
              <div key={item.id} className="queued-send-card" data-testid={`queued-send-${item.id}`}>
                <p>{item.sender_name} sent a title. It is up next.</p>
                <Button
                  variant="secondary"
                  size="sm"
                  data-testid={`queued-keep-${item.id}`}
                  onClick={() =>
                    void decideQueuedSend(sessionId, { decision: "keep", send_id: item.id }).then(
                      () => loadRoom(),
                    )
                  }
                >
                  Keep for after this
                </Button>
                <Button
                  variant="primary"
                  size="sm"
                  data-testid={`queued-switch-${item.id}`}
                  onClick={() =>
                    void decideQueuedSend(sessionId, { decision: "switch", send_id: item.id }).then(
                      () => loadRoom(),
                    )
                  }
                >
                  Switch now, for everyone
                </Button>
                <Button
                  size="sm"
                  data-testid={`queued-remove-${item.id}`}
                  onClick={() =>
                    void decideQueuedSend(sessionId, { decision: "remove", send_id: item.id }).then(
                      () => loadRoom(),
                    )
                  }
                >
                  Remove
                </Button>
              </div>
            ))}
            {requests.map((row) => (
              <div key={row.id} data-testid={`join-request-${row.id}`}>
                <p>{row.display_name} wants to join.</p>
                <Button
                  variant="primary"
                  size="sm"
                  data-testid={`join-approve-${row.id}`}
                  onClick={() => void answer(row.id, "approve")}
                >
                  Let in
                </Button>
                <Button
                  size="sm"
                  data-testid={`join-decline-${row.id}`}
                  onClick={() => void answer(row.id, "not_now")}
                >
                  Not now
                </Button>
              </div>
            ))}
          </div>
        ) : null}
      </div>
    </AppShell>
  );
}
