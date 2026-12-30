/** Player log: what only the web player sees, sent to POST /api/playback/events. */

export type PlayEventKind =
  | "open"
  | "first_frame"
  | "seek"
  | "stall"
  | "fallback"
  | "quality"
  | "error"
  | "stop"
  | "preroll_asked"
  | "preroll_played"
  | "preroll_skipped"
  | "preroll_not_asked";

export type PlayEventDetail = Record<string, string | number | boolean>;

export interface PlayEvent {
  event_id: string;
  session_id: string;
  client: string;
  profile_id: string;
  rating_key: string;
  path: "engine" | "plex" | "live";
  kind: PlayEventKind;
  at: number;
  value_ms: number | null;
  detail: PlayEventDetail;
}

export const PLAY_EVENT_FLUSH_MS = 15_000;
export const PLAY_EVENT_FLUSH_AT = 20;
export const PLAY_EVENT_MAX_PER_CALL = 50;
export const STALL_MIN_MS = 250;
export const WRONG_START_TOLERANCE_MS = 2000;

function eventId(): string {
  const c: any = (globalThis as any).crypto;
  if (c?.randomUUID) return c.randomUUID();
  return `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 12)}`;
}

/** A first frame is wrong when it is not within 2 s of where the play was asked to start. */
export function isWrongStart({ expectedMs, actualMs }: { expectedMs: number; actualMs: number }) {
  return Math.abs((Number(actualMs) || 0) - (Number(expectedMs) || 0)) > WRONG_START_TOLERANCE_MS;
}

export interface PlayEventLogOptions {
  sessionId: string;
  ratingKey: string;
  path: "engine" | "plex" | "live";
  profileId?: string;
  client?: string;
  post: (events: PlayEvent[]) => Promise<unknown>;
  now?: () => number;
  /** Sends to the server while the page is going away; returns false if refused. */
  beacon?: ((events: PlayEvent[]) => boolean) | null;
  /** Page events and timers; omit in tests that do not need them. */
  win?: {
    addEventListener: (name: string, fn: (e: any) => void) => void;
    removeEventListener: (name: string, fn: (e: any) => void) => void;
  } | null;
  /** Extra detail for the final stop event (played_ms). */
  stopDetail?: () => PlayEventDetail;
  flushEveryMs?: number;
  flushAt?: number;
}

export interface PlayEventLog {
  mark: (kind: PlayEventKind, valueMs?: number | null, detail?: PlayEventDetail) => void;
  stop: (detail?: PlayEventDetail) => void;
  flush: () => void;
  close: () => void;
}

/** Buffers events and sends them in batches. It never throws and never retries. */
export function createPlayEventLog(opts: PlayEventLogOptions): PlayEventLog {
  const now = opts.now || Date.now;
  const flushAt = opts.flushAt || PLAY_EVENT_FLUSH_AT;
  let buffer: PlayEvent[] = [];
  let stopped = false;
  let closed = false;
  let timer: any = null;

  const take = () => {
    const out = buffer;
    buffer = [];
    return out;
  };

  const send = (events: PlayEvent[], viaBeacon = false) => {
    for (let i = 0; i < events.length; i += PLAY_EVENT_MAX_PER_CALL) {
      const chunk = events.slice(i, i + PLAY_EVENT_MAX_PER_CALL);
      try {
        if (viaBeacon && opts.beacon) {
          if (opts.beacon(chunk)) continue;
        }
        Promise.resolve(opts.post(chunk)).catch(() => {
          // Dropped on purpose: the log must never disturb playback.
        });
      } catch {
        // Same: a failing send is dropped.
      }
    }
  };

  const flush = () => {
    if (buffer.length) send(take());
  };

  const mark: PlayEventLog["mark"] = (kind, valueMs = null, detail = {}) => {
    if (closed) return;
    try {
      const value = valueMs == null || !Number.isFinite(Number(valueMs)) ? null : Math.max(0, Math.round(Number(valueMs)));
      buffer.push({
        event_id: eventId(),
        session_id: opts.sessionId,
        client: opts.client || "web",
        profile_id: opts.profileId || "",
        rating_key: opts.ratingKey || "",
        path: opts.path,
        kind,
        at: now() / 1000,
        value_ms: value,
        detail: { ...detail },
      });
      if (buffer.length >= flushAt) flush();
    } catch {
      // never throw
    }
  };

  const stop: PlayEventLog["stop"] = (detail = {}) => {
    if (stopped || closed) return;
    stopped = true;
    let extra: PlayEventDetail = {};
    try {
      extra = opts.stopDetail ? opts.stopDetail() : {};
    } catch {
      extra = {};
    }
    mark("stop", null, { ...extra, ...detail });
  };

  const onPageHide = (event: any) => {
    // A persisted pagehide (iPad lock, bfcache) keeps the session; only a real exit is a stop.
    if (!event?.persisted) stop();
    if (buffer.length) send(take(), true);
  };

  if (opts.win) {
    opts.win.addEventListener("pagehide", onPageHide);
    timer = setInterval(flush, opts.flushEveryMs || PLAY_EVENT_FLUSH_MS);
  }

  const close = () => {
    if (closed) return;
    stop();
    flush();
    closed = true;
    if (timer) clearInterval(timer);
    opts.win?.removeEventListener("pagehide", onPageHide);
  };

  return { mark, stop, flush, close };
}

/** Whether a media element is playing on, with enough loaded to move. */
export function isAdvancing(video: { paused: boolean; ended: boolean; readyState: number }): boolean {
  return !video.paused && !video.ended && video.readyState > 2;
}

/** Wall-clock time the picture was actually playing (not the playhead position). */
export function createPlayedMeter(now: () => number = Date.now) {
  let since: number | null = null;
  let total = 0;
  return {
    playing() {
      if (since == null) since = now();
    },
    paused() {
      if (since != null) {
        total += Math.max(0, now() - since);
        since = null;
      }
    },
    playedMs() {
      return Math.round(total + (since != null ? Math.max(0, now() - since) : 0));
    },
  };
}

/** Turns video element events into seek latency and stall length marks. */
export function createLatencyTracker(
  log: Pick<PlayEventLog, "mark">,
  now: () => number = Date.now,
) {
  let seekingAt: number | null = null;
  let waitingAt: number | null = null;
  let restartAt: number | null = null;
  return {
    /**
     * A seek that restarts the stream (out of buffer) has no seeking/seeked pair of its own:
     * time it from the user's commit to the first picture. The first commit of a scrub wins.
     */
    restartBegin() {
      if (restartAt == null) restartAt = now();
      seekingAt = null;
      waitingAt = null;
    },
    /** The restart failed or was abandoned: drop it so a later picture is not timed as a seek. */
    restartCancel() {
      restartAt = null;
    },
    seeking() {
      // The restart owns this seek; the element's own pair must not log it a second time.
      if (restartAt != null) return;
      seekingAt = now();
      waitingAt = null;
    },
    seeked() {
      if (restartAt != null) return;
      if (seekingAt == null) return;
      log.mark("seek", now() - seekingAt);
      seekingAt = null;
    },
    waiting() {
      // The buffer running dry while a seek is pending is part of the seek, not a stall.
      if (seekingAt != null || waitingAt != null) return;
      waitingAt = now();
    },
    /** The restarted stream's first picture is ready (it may be held while paused). */
    pictureReady() {
      if (restartAt == null) return;
      log.mark("seek", Math.max(0, now() - restartAt));
      restartAt = null;
      waitingAt = null;
    },
    /** A new session starts: nothing pending from the old one may be logged on it. */
    reset() {
      seekingAt = null;
      waitingAt = null;
      restartAt = null;
    },
    playing() {
      if (restartAt != null) {
        log.mark("seek", Math.max(0, now() - restartAt));
        restartAt = null;
        waitingAt = null;
        return;
      }
      if (waitingAt == null) return;
      const length = now() - waitingAt;
      waitingAt = null;
      if (length >= STALL_MIN_MS) log.mark("stall", length);
    },
  };
}

/**
 * One first_frame per start attempt. A Start over can reuse the session id, so the
 * attempt count (not the id alone) decides whether a new first_frame is due.
 * The Start over override (expected 0, ttff from the press) belongs to that one claim.
 */
export function createFirstFrameGate(now: () => number = Date.now, timeoutMs = 8000) {
  let generation = 0;
  let claimed = "";
  let pending: { pressAt: number; seeked: boolean } | null = null;
  return {
    /** Start over pressed: the next real frame on this session is a new attempt. */
    restart() {
      generation += 1;
      pending = { pressAt: now(), seeked: false };
    },
    /** A seeked after the press means the restart took effect. */
    noteSeeked() {
      if (pending) pending.seeked = true;
    },
    /**
     * Null when this attempt already logged, or (after a Start over) the frame is still the
     * old picture. Otherwise the ttff and the position this start was asked for.
     */
    claim(sessionId: string, sinceMs: number, expectedMs: number, positionMs = 0) {
      const key = `${sessionId}#${generation}`;
      if (claimed === key) return null;
      if (pending) {
        const waited = now() - pending.pressAt;
        const landed = pending.seeked || Math.abs(positionMs) <= WRONG_START_TOLERANCE_MS;
        if (!landed && waited < timeoutMs) return null;
        const ttffMs = Math.max(0, now() - pending.pressAt);
        pending = null;
        claimed = key;
        return { ttffMs, expectedMs: 0 };
      }
      claimed = key;
      return { ttffMs: sinceMs ? Math.max(0, now() - sinceMs) : null, expectedMs };
    },
  };
}

/**
 * Fallback reason vocabulary shared with the server and the Apple app (see the playback_log
 * events module in the server): a short snake_case code in detail.reason, the sentence in detail.message.
 */
export const WEB_FALLBACK_CODES = ["engine_failed", "engine_not_ready", "engine_no_progress", "other"];

export function fallbackReasonCode(sentence: string): string {
  const text = String(sentence || "").toLowerCase();
  if (WEB_FALLBACK_CODES.includes(text)) return text;
  if (text.includes("not ready within")) return "engine_not_ready";
  if (text.includes("no progress")) return "engine_no_progress";
  if (text.includes("failed before")) return "engine_failed";
  return "other";
}

/** Records why a client abandoned an engine session for Plex, on the engine session's log. */
export function markFallback(log: Pick<PlayEventLog, "mark"> | null | undefined, reason: string) {
  try {
    const text = String(reason || "");
    const code = fallbackReasonCode(text);
    log?.mark("fallback", null, code === text ? { reason: code } : { reason: code, message: text.slice(0, 200) });
  } catch {
    // never disturb playback
  }
}
