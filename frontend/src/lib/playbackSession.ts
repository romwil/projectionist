/**
 * Native Play: one session client for the web player.
 *
 * The server owns the play: it picks copy, file or Plex, fails over inside the
 * same master playlist and never asks the player to fall back. The client opens
 * the session, plays its one master URL, and sends seek, quality, audio,
 * subtitles, progress and stop. A seek, quality or audio change starts a new
 * epoch at the same master URL (the player reloads it; `start_offset_ms` is the
 * epoch's origin on the title's timeline).
 *
 * Used only when `capabilities.native_play` is 1. With it absent, nothing here runs.
 */

import { SEEK_RESTART_DEBOUNCE_MS } from "./theaterPlayer";

export type SessionTransport = {
  post: (path: string, body?: Record<string, unknown>) => Promise<any>;
  get: (path: string) => Promise<any>;
};

export type OpenSessionOptions = {
  startOver?: boolean;
  /** The pick this play came from; the server checks it. */
  rec?: string;
  preroll?: boolean;
  profile?: unknown;
  offsetMs?: number | null;
};

export type ProgressReport = { timeMs: number; durationMs?: number; state?: string };

export type SessionHandle = {
  /** The open answer shaped for the player (engine: true, native: true, stream_url). */
  session: any;
  masterUrl: string;
  seek: (positionMs: number) => Promise<any>;
  setQuality: (quality: string, positionMs?: number | null) => Promise<any>;
  setAudio: (audioId: string, positionMs?: number | null) => Promise<any>;
  setSubtitles: (subtitleId: string | null) => Promise<any>;
  progress: (report: ProgressReport) => Promise<any>;
  stats: () => Promise<any>;
  stop: () => Promise<any>;
};

/** True when the server says Native Play is on for this household. */
export function nativePlayOn(features: any): boolean {
  return Number(features?.capabilities?.native_play || 0) >= 1;
}

/** The open (or seek/quality/audio) answer, shaped like an engine session for the player. */
export function nativeSessionForPlayer(body: any): any {
  const url = String(body?.master_url || body?.stream_url || "");
  if (!body?.session_id || !url) return null;
  // Every native plan is an fMP4 HLS run from its epoch origin, so the player treats
  // "direct" like a remux: a seek past the produced end restarts at the server.
  const plan = String(body.plan || "") === "direct" ? "remux" : body.plan;
  return { ...body, plan, native_plan: body.plan, engine: true, native: true, stream_url: url, playlist_url: url };
}

function sessionPath(sessionId: string, tail = ""): string {
  return `/playback/sessions/${encodeURIComponent(sessionId)}${tail ? `/${tail}` : ""}`;
}

export async function openSession(
  ratingKey: string,
  options: OpenSessionOptions,
  transport: SessionTransport,
  { debounceMs = SEEK_RESTART_DEBOUNCE_MS }: { debounceMs?: number } = {},
): Promise<SessionHandle> {
  const body: Record<string, unknown> = {
    rating_key: String(ratingKey || ""),
    client: "web",
    start_over: Boolean(options.startOver),
    preroll: Boolean(options.preroll),
  };
  if (options.rec) body.rec = options.rec;
  if (options.profile) body.profile = options.profile;
  if (options.offsetMs != null && Number.isFinite(Number(options.offsetMs))) {
    body.offset_ms = Math.max(0, Math.floor(Number(options.offsetMs)));
  }
  const opened = nativeSessionForPlayer(await transport.post("/playback/sessions", body));
  if (!opened) throw new Error("We can't play this right now. Try again in a moment.");
  const sessionId = String(opened.session_id);
  let stopped: Promise<any> | null = null;

  // Seeks: only the last one inside the debounce window reaches the server.
  let seekTimer: ReturnType<typeof setTimeout> | null = null;
  let seekWaiters: { resolve: (value: any) => void; reject: (error: unknown) => void }[] = [];
  let seekTarget = 0;

  const shaped = (answer: any) => nativeSessionForPlayer(answer) || answer;

  const handle: SessionHandle = {
    session: opened,
    masterUrl: String(opened.stream_url),
    seek(positionMs: number) {
      if (stopped) return Promise.resolve(handle.session);
      seekTarget = Math.max(0, Math.floor(Number(positionMs) || 0));
      if (seekTimer) clearTimeout(seekTimer);
      return new Promise((resolve, reject) => {
        seekWaiters.push({ resolve, reject });
        seekTimer = setTimeout(async () => {
          seekTimer = null;
          const waiters = seekWaiters;
          seekWaiters = [];
          try {
            const answer = shaped(
              await transport.post(sessionPath(sessionId, "seek"), { position_ms: seekTarget }),
            );
            handle.session = answer;
            for (const waiter of waiters) waiter.resolve(answer);
          } catch (error) {
            for (const waiter of waiters) waiter.reject(error);
          }
        }, Math.max(0, debounceMs));
      });
    },
    async setQuality(quality: string, positionMs?: number | null) {
      const payload: Record<string, unknown> = { quality: String(quality || "original") };
      if (positionMs != null) payload.offset_ms = Math.max(0, Math.floor(Number(positionMs) || 0));
      handle.session = shaped(await transport.post(sessionPath(sessionId, "quality"), payload));
      return handle.session;
    },
    async setAudio(audioId: string, positionMs: number | null = null) {
      handle.session = shaped(
        await transport.post(sessionPath(sessionId, "audio"), {
          audio_stream_id: String(audioId),
          ...(positionMs == null ? {} : { offset_ms: Math.max(0, Math.floor(positionMs)) }),
        }),
      );
      return handle.session;
    },
    async setSubtitles(subtitleId: string | null) {
      return transport.post(sessionPath(sessionId, "subtitles"), {
        subtitle_id: subtitleId == null ? null : String(subtitleId),
      });
    },
    async progress({ timeMs, durationMs = 0, state = "playing" }: ProgressReport) {
      if (stopped) return null;
      return transport.post(sessionPath(sessionId, "progress"), {
        time_ms: Math.max(0, Math.floor(Number(timeMs) || 0)),
        duration_ms: Math.max(0, Math.floor(Number(durationMs) || 0)),
        state,
      });
    },
    async stats() {
      return transport.get(sessionPath(sessionId, "stats"));
    },
    stop() {
      if (!stopped) {
        if (seekTimer) {
          clearTimeout(seekTimer);
          seekTimer = null;
          const waiters = seekWaiters;
          seekWaiters = [];
          for (const waiter of waiters) waiter.resolve(handle.session);
        }
        stopped = transport.post(sessionPath(sessionId, "stop"), {});
      }
      return stopped;
    },
  };
  return handle;
}
