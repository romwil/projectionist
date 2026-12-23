import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import {
  listRooms,
  postRoomCommand,
  type RoomCommandName,
  type RoomCommandPayload,
  type RoomInfo,
} from "../api/client";
import Poster from "../components/Poster";
import AppShell from "../layouts/AppShell";
import {
  applyCommandResultToRoom,
  formatClockMs,
  formatNowPlayingMeta,
  formatRemainingMs,
  friendlyCommandError,
  friendlyCommandFeedback,
  mapRemoteKeyToCommand,
  normalizeRooms,
  pickInitialRoomId,
  roomStatusLabel,
  roomStatusTone,
  scrubberPercent,
} from "../lib/roomRemote";
import { toast } from "../lib/toast";

const POLL_MS = 1000;

function isInteractiveElement(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) return false;
  const tag = target.tagName;
  if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || tag === "BUTTON" || tag === "A") {
    return true;
  }
  return Boolean(target.closest("[contenteditable='true'], [role='listbox'], [role='menu'], [role='dialog']"));
}

/**
 * Phone Remote (`design/boards/more/remote-phone.html`).
 * Handheld remote control for household rooms with 1-second visibility-aware polling,
 * D-pad + desktop keyboard navigation, transport controls, and quick actions.
 */
export default function RemotePhonePage() {
  const { roomId: routeRoomId = "" } = useParams();
  const navigate = useNavigate();

  const [rooms, setRooms] = useState<RoomInfo[] | null>(null);
  const [selectedId, setSelectedId] = useState<string>(routeRoomId);
  const [pickerOpen, setPickerOpen] = useState(false);
  const [volumeOpen, setVolumeOpen] = useState(false);
  const [busyCommand, setBusyCommand] = useState<RoomCommandName | null>(null);
  const [scrubDraftMs, setScrubDraftMs] = useState<number | null>(null);
  const [feedback, setFeedback] = useState<{ text: string; tone: "info" | "error" } | null>(null);
  const [loadError, setLoadError] = useState("");

  const pickerRef = useRef<HTMLDivElement | null>(null);
  const feedbackTimerRef = useRef<number | null>(null);

  const showFeedback = useCallback((text: string, tone: "info" | "error" = "info") => {
    setFeedback({ text, tone });
    if (feedbackTimerRef.current) window.clearTimeout(feedbackTimerRef.current);
    feedbackTimerRef.current = window.setTimeout(() => {
      setFeedback(null);
    }, 3500);
  }, []);

  useEffect(() => {
    return () => {
      if (feedbackTimerRef.current) window.clearTimeout(feedbackTimerRef.current);
    };
  }, []);

  const fetchRooms = useCallback(async () => {
    try {
      const payload = await listRooms();
      const next = normalizeRooms(payload);
      setRooms(next);
      setLoadError("");
      setSelectedId((current) => {
        if (routeRoomId && next.some((r) => r.id.toLowerCase() === routeRoomId.toLowerCase())) {
          return next.find((r) => r.id.toLowerCase() === routeRoomId.toLowerCase())!.id;
        }
        if (current && next.some((r) => r.id === current)) return current;
        return pickInitialRoomId(next, routeRoomId);
      });
    } catch (err) {
      setRooms((current) => current ?? []);
      setLoadError(friendlyCommandError(err));
    }
  }, [routeRoomId]);

  // Initial load + 1-second polling while tab is visible (pause when hidden).
  useEffect(() => {
    let active = true;
    let timer: number | null = null;

    const runPoll = () => {
      if (!active) return;
      if (typeof document !== "undefined" && document.visibilityState === "hidden") return;
      void fetchRooms();
    };

    const startPolling = () => {
      if (timer !== null) window.clearInterval(timer);
      timer = window.setInterval(runPoll, POLL_MS);
    };

    const stopPolling = () => {
      if (timer !== null) {
        window.clearInterval(timer);
        timer = null;
      }
    };

    const onVisibility = () => {
      if (document.visibilityState === "visible") {
        runPoll();
        startPolling();
      } else {
        stopPolling();
      }
    };

    runPoll();
    if (typeof document === "undefined" || document.visibilityState === "visible") {
      startPolling();
    }
    document.addEventListener("visibilitychange", onVisibility);

    return () => {
      active = false;
      stopPolling();
      document.removeEventListener("visibilitychange", onVisibility);
    };
  }, [fetchRooms]);

  // Close room picker on outside click or Escape.
  useEffect(() => {
    if (!pickerOpen) return undefined;
    const onPointerDown = (event: MouseEvent) => {
      if (pickerRef.current && !pickerRef.current.contains(event.target as Node)) {
        setPickerOpen(false);
      }
    };
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") setPickerOpen(false);
    };
    document.addEventListener("mousedown", onPointerDown);
    document.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("mousedown", onPointerDown);
      document.removeEventListener("keydown", onKeyDown);
    };
  }, [pickerOpen]);

  const activeRoom = useMemo(() => {
    if (!rooms || rooms.length === 0) return null;
    return rooms.find((room) => room.id === selectedId) ?? rooms[0] ?? null;
  }, [rooms, selectedId]);

  const sendCommand = useCallback(
    async (payload: RoomCommandPayload) => {
      if (!activeRoom) return;
      setBusyCommand(payload.command);
      try {
        const result = await postRoomCommand(activeRoom.id, payload);
        setRooms((current) =>
          (current ?? []).map((room) =>
            room.id === activeRoom.id ? applyCommandResultToRoom(room, result) : room,
          ),
        );
        const message = friendlyCommandFeedback(payload.command, result);
        showFeedback(message, "info");
      } catch (err) {
        const message = friendlyCommandError(err, activeRoom.name);
        showFeedback(message, "error");
        toast({
          id: "remote-command-error",
          text: message,
          tone: "error",
        });
      } finally {
        setBusyCommand(null);
      }
    },
    [activeRoom, showFeedback],
  );

  // Desktop keyboard support: Arrow keys, Enter (OK), Backspace (Back), Space (Play/Pause).
  useEffect(() => {
    if (!activeRoom) return undefined;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.metaKey || event.ctrlKey || event.altKey) return;
      if (pickerOpen) return;
      if (isInteractiveElement(event.target)) return;
      const command = mapRemoteKeyToCommand(event.key);
      if (!command) return;
      event.preventDefault();
      void sendCommand({ command });
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [activeRoom, pickerOpen, sendCommand]);

  function selectRoom(room: RoomInfo) {
    setSelectedId(room.id);
    setPickerOpen(false);
    setScrubDraftMs(null);
    setFeedback(null);
    navigate(`/rooms/${encodeURIComponent(room.id)}/remote`, { replace: true });
  }

  const nowPlaying = activeRoom?.now_playing ?? null;
  const isPlaying = activeRoom?.status === "playing";
  const statusTone = activeRoom ? roomStatusTone(activeRoom.status) : "mut";
  const statusLabel = activeRoom ? roomStatusLabel(activeRoom.status) : "Idle";
  const displayPosMs = scrubDraftMs ?? nowPlaying?.position_ms ?? 0;
  const durationMs = nowPlaying?.duration_ms ?? 0;
  const progressPct = scrubberPercent(displayPosMs, durationMs);
  const remainingText = formatRemainingMs(displayPosMs, durationMs);
  const metaLine = formatNowPlayingMeta(nowPlaying, activeRoom?.started_by);
  const subtitlesOn = Boolean(nowPlaying?.subtitles_on);
  const muted = Boolean(nowPlaying?.muted);
  const volumeLevel = typeof nowPlaying?.volume === "number" ? nowPlaying.volume : 100;

  return (
    <AppShell className="app-root remote-shell" testId="remote-phone-shell">
      <main className="rm-page" data-testid="remote-phone-page">
        <h1 className="sr-only">Remote</h1>

        <div className="rm-card" data-testid="remote-card">
          {rooms === null ? (
            <div className="rm-empty" data-testid="remote-loading">
              <p className="rm-empty-title">Loading rooms…</p>
            </div>
          ) : rooms.length === 0 ? (
            <section className="rm-empty" data-testid="remote-no-rooms">
              <span className="material-symbols-outlined rm-empty-ic" aria-hidden="true">
                tv
              </span>
              <h2 className="rm-empty-title">No rooms paired yet</h2>
              <p className="rm-empty-sub">
                {loadError || "Pair a TV screen in Settings to control playback from your phone."}
              </p>
              <div className="rm-empty-actions">
                <Link to="/settings/rooms" className="rm-btn-primary" data-testid="remote-manage-rooms">
                  Manage rooms
                </Link>
                <Link to="/explore" className="rm-btn-ghost">
                  Explore
                </Link>
                <Link to="/live" className="rm-btn-ghost">
                  Live TV
                </Link>
              </div>
            </section>
          ) : activeRoom ? (
            <>
              {/* Room picker row (board top row) */}
              <div className="rm-room-row" ref={pickerRef}>
                <button
                  type="button"
                  className="rm-room-trigger"
                  data-testid="remote-room-picker"
                  aria-haspopup="listbox"
                  aria-expanded={pickerOpen}
                  aria-label={`Selected room: ${activeRoom.name}. Switch room`}
                  onClick={() => setPickerOpen((open) => !open)}
                >
                  <span className="material-symbols-outlined rm-tv-ic" aria-hidden="true">
                    tv
                  </span>
                  <span className="rm-room-name" data-testid="remote-room-name">
                    {activeRoom.name}
                  </span>
                  <span className="material-symbols-outlined rm-chev-ic" aria-hidden="true">
                    expand_more
                  </span>
                </button>

                <span
                  className={`rm-pill rm-pill--${statusTone}`}
                  data-testid="remote-status-pill"
                >
                  <i aria-hidden="true" />
                  {statusLabel}
                </span>

                {pickerOpen ? (
                  <div
                    className="rm-room-menu"
                    role="listbox"
                    aria-label="Household rooms"
                    data-testid="remote-room-menu"
                  >
                    {rooms.map((room) => {
                      const selected = room.id === activeRoom.id;
                      const tone = roomStatusTone(room.status);
                      return (
                        <button
                          key={room.id}
                          type="button"
                          role="option"
                          aria-selected={selected}
                          className={`rm-room-opt${selected ? " is-selected" : ""}`}
                          data-testid={`remote-room-option-${room.id}`}
                          onClick={() => selectRoom(room)}
                        >
                          <span className="rm-room-opt-name">{room.name}</span>
                          <span className={`rm-pill rm-pill--${tone}`}>
                            <i aria-hidden="true" />
                            {roomStatusLabel(room.status)}
                          </span>
                        </button>
                      );
                    })}
                  </div>
                ) : null}
              </div>

              {/* Now-playing card OR idle state */}
              {nowPlaying ? (
                <section
                  className="rm-np"
                  aria-label="Now playing"
                  data-testid="remote-now-playing"
                >
                  <Poster
                    src={nowPlaying.poster_url}
                    title={nowPlaying.title}
                    year={nowPlaying.year}
                    itemId={nowPlaying.rating_key || nowPlaying.title}
                    className="rm-poster"
                  />
                  <div className="rm-np-body">
                    <strong className="rm-np-title" data-testid="remote-now-playing-title">
                      {nowPlaying.title}
                    </strong>
                    {metaLine ? (
                      <span className="rm-np-meta" data-testid="remote-now-playing-meta">
                        {metaLine}
                      </span>
                    ) : null}

                    <div className="rm-scr-wrap">
                      <div className="rm-scr" aria-hidden="true">
                        <i style={{ width: `${progressPct}%` }} />
                      </div>
                      <input
                        type="range"
                        className="rm-scr-input"
                        data-testid="remote-scrubber"
                        aria-label="Playback position"
                        min={0}
                        max={durationMs > 0 ? durationMs : Math.max(displayPosMs, 1000)}
                        step={1000}
                        value={Math.min(
                          displayPosMs,
                          durationMs > 0 ? durationMs : Math.max(displayPosMs, 1000),
                        )}
                        aria-valuetext={`${formatClockMs(displayPosMs)}${durationMs > 0 ? ` of ${formatClockMs(durationMs)}` : ""}`}
                        onChange={(event) => setScrubDraftMs(Number(event.target.value))}
                        onMouseUp={(event) => {
                          const target = Number((event.target as HTMLInputElement).value);
                          setScrubDraftMs(null);
                          void sendCommand({ command: "seek", ms: target });
                        }}
                        onTouchEnd={(event) => {
                          const target = Number((event.target as HTMLInputElement).value);
                          setScrubDraftMs(null);
                          void sendCommand({ command: "seek", ms: target });
                        }}
                        onKeyUp={(event) => {
                          if (
                            event.key === "ArrowLeft" ||
                            event.key === "ArrowRight" ||
                            event.key === "Home" ||
                            event.key === "End"
                          ) {
                            const target = Number((event.target as HTMLInputElement).value);
                            setScrubDraftMs(null);
                            void sendCommand({ command: "seek", ms: target });
                          }
                        }}
                      />
                    </div>

                    <div className="rm-tms">
                      <span data-testid="remote-time-elapsed">{formatClockMs(displayPosMs)}</span>
                      <span data-testid="remote-time-remaining">
                        {remainingText || (durationMs > 0 ? formatClockMs(durationMs) : "0:00")}
                      </span>
                    </div>
                  </div>
                </section>
              ) : (
                <section className="rm-idle" data-testid="remote-idle-state">
                  <p className="rm-idle-title">Nothing playing in {activeRoom.name}</p>
                  <p className="rm-idle-sub">
                    Start something from Explore or Live TV to control it here.
                  </p>
                  <div className="rm-empty-actions">
                    <Link to="/explore" className="rm-btn-primary" data-testid="remote-idle-explore">
                      Explore
                    </Link>
                    <Link to="/live" className="rm-btn-ghost" data-testid="remote-idle-live">
                      Live TV
                    </Link>
                  </div>
                </section>
              )}

              {/* Circular D-pad with OK center */}
              <div className="rm-pad" role="group" aria-label="Directional pad" data-testid="remote-dpad">
                <button
                  type="button"
                  className="rm-pad-dir rm-pad-up"
                  aria-label="Up"
                  data-testid="remote-dpad-up"
                  disabled={busyCommand === "up"}
                  onClick={() => void sendCommand({ command: "up" })}
                >
                  <span className="material-symbols-outlined" aria-hidden="true">
                    keyboard_arrow_up
                  </span>
                </button>
                <button
                  type="button"
                  className="rm-pad-dir rm-pad-down"
                  aria-label="Down"
                  data-testid="remote-dpad-down"
                  disabled={busyCommand === "down"}
                  onClick={() => void sendCommand({ command: "down" })}
                >
                  <span className="material-symbols-outlined" aria-hidden="true">
                    keyboard_arrow_down
                  </span>
                </button>
                <button
                  type="button"
                  className="rm-pad-dir rm-pad-left"
                  aria-label="Left"
                  data-testid="remote-dpad-left"
                  disabled={busyCommand === "left"}
                  onClick={() => void sendCommand({ command: "left" })}
                >
                  <span className="material-symbols-outlined" aria-hidden="true">
                    keyboard_arrow_left
                  </span>
                </button>
                <button
                  type="button"
                  className="rm-pad-dir rm-pad-right"
                  aria-label="Right"
                  data-testid="remote-dpad-right"
                  disabled={busyCommand === "right"}
                  onClick={() => void sendCommand({ command: "right" })}
                >
                  <span className="material-symbols-outlined" aria-hidden="true">
                    keyboard_arrow_right
                  </span>
                </button>
                <button
                  type="button"
                  className="rm-pad-ok"
                  aria-label="OK"
                  data-testid="remote-dpad-ok"
                  disabled={busyCommand === "ok"}
                  onClick={() => void sendCommand({ command: "ok" })}
                >
                  OK
                </button>
              </div>

              {/* Transport row: Back 10s, larger accent Play/Pause, Forward 10s */}
              <div className="rm-rb" role="group" aria-label="Playback controls" data-testid="remote-transport">
                <button
                  type="button"
                  className="rm-rb-btn"
                  aria-label="Back 10 seconds"
                  data-testid="remote-seek-back"
                  disabled={busyCommand === "seek-10"}
                  onClick={() => void sendCommand({ command: "seek-10" })}
                >
                  <span className="material-symbols-outlined" aria-hidden="true">
                    replay_10
                  </span>
                </button>
                <button
                  type="button"
                  className="rm-rb-btn rm-rb-primary"
                  aria-label={isPlaying ? "Pause" : "Play"}
                  aria-pressed={isPlaying}
                  data-testid="remote-play-pause"
                  disabled={busyCommand === "play" || busyCommand === "pause" || busyCommand === "toggle"}
                  onClick={() => void sendCommand({ command: isPlaying ? "pause" : "play" })}
                >
                  <span className="material-symbols-outlined" aria-hidden="true">
                    {isPlaying ? "pause" : "play_arrow"}
                  </span>
                </button>
                <button
                  type="button"
                  className="rm-rb-btn"
                  aria-label="Forward 10 seconds"
                  data-testid="remote-seek-forward"
                  disabled={busyCommand === "seek+10"}
                  onClick={() => void sendCommand({ command: "seek+10" })}
                >
                  <span className="material-symbols-outlined" aria-hidden="true">
                    forward_10
                  </span>
                </button>
              </div>

              {/* Quick action chips: Subtitles, Volume, Next */}
              <div className="rm-chips" role="group" aria-label="Quick actions" data-testid="remote-chips">
                <button
                  type="button"
                  className={`rm-chip${subtitlesOn ? " is-on" : ""}`}
                  aria-pressed={subtitlesOn}
                  data-testid="remote-chip-subtitles"
                  disabled={busyCommand === "subtitles"}
                  onClick={() => void sendCommand({ command: "subtitles" })}
                >
                  <span className="material-symbols-outlined" aria-hidden="true">
                    subtitles
                  </span>
                  Subtitles
                </button>
                <button
                  type="button"
                  className={`rm-chip${volumeOpen || muted ? " is-on" : ""}`}
                  aria-expanded={volumeOpen}
                  data-testid="remote-chip-volume"
                  onClick={() => setVolumeOpen((open) => !open)}
                >
                  <span className="material-symbols-outlined" aria-hidden="true">
                    {muted ? "volume_off" : "volume_up"}
                  </span>
                  Volume
                </button>
                <button
                  type="button"
                  className="rm-chip"
                  data-testid="remote-chip-next"
                  disabled={busyCommand === "next"}
                  onClick={() => void sendCommand({ command: "next" })}
                >
                  <span className="material-symbols-outlined" aria-hidden="true">
                    skip_next
                  </span>
                  Next
                </button>
              </div>

              {/* Expandable inline volume control */}
              {volumeOpen ? (
                <div
                  className="rm-vol-bar"
                  role="group"
                  aria-label="Volume controls"
                  data-testid="remote-volume-panel"
                >
                  <button
                    type="button"
                    className="rm-vol-btn"
                    aria-label={muted ? "Unmute" : "Mute"}
                    aria-pressed={muted}
                    data-testid="remote-volume-mute"
                    onClick={() => void sendCommand({ command: "mute" })}
                  >
                    <span className="material-symbols-outlined" aria-hidden="true">
                      {muted ? "volume_off" : "volume_up"}
                    </span>
                  </button>
                  <button
                    type="button"
                    className="rm-vol-btn"
                    aria-label="Volume down"
                    data-testid="remote-volume-down"
                    onClick={() => void sendCommand({ command: "volume_down" })}
                  >
                    <span className="material-symbols-outlined" aria-hidden="true">
                      remove
                    </span>
                  </button>
                  <span className="rm-vol-val" data-testid="remote-volume-value">
                    {muted ? "Muted" : `${volumeLevel}%`}
                  </span>
                  <button
                    type="button"
                    className="rm-vol-btn"
                    aria-label="Volume up"
                    data-testid="remote-volume-up"
                    onClick={() => void sendCommand({ command: "volume_up" })}
                  >
                    <span className="material-symbols-outlined" aria-hidden="true">
                      add
                    </span>
                  </button>
                </div>
              ) : null}

              {/* Inline polite feedback line */}
              <p
                className={`rm-feedback${feedback?.tone === "error" ? " is-error" : ""}`}
                role="status"
                aria-live="polite"
                data-testid="remote-feedback"
              >
                {feedback?.text ?? ""}
              </p>
            </>
          ) : null}
        </div>
      </main>
    </AppShell>
  );
}
