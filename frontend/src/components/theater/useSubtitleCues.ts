import { useEffect, useState } from "react";
import { parseVtt, SUBTITLE_FETCH_FAILED } from "../../lib/subtitleCues.js";
import type { JsParam } from "../../api/types";

/** "preparing": the server is still reading the track out of the video file. */
type SubtitleCueState = "idle" | "loading" | "preparing" | "ready" | "error";

type SubtitleCueResult = {
  url: string;
  cues: JsParam[];
  state: SubtitleCueState;
  error: string;
};

export type SubtitleCues = {
  cues: JsParam[];
  state: SubtitleCueState;
  error: string;
};

/** Wait, and wake early when the track is no longer wanted. */
function pause(ms: number, signal: AbortSignal) {
  return new Promise<void>((resolve) => {
    const timer = setTimeout(resolve, ms);
    signal.addEventListener("abort", () => {
      clearTimeout(timer);
      resolve();
    });
  });
}

/**
 * Fetch + parse one proxied subtitle track. Same-origin, cookie-authed — the
 * browser never sees a Plex URL or token.
 * @param url `/api/library/items/:key/subtitles/:id/file` or ""
 */
export default function useSubtitleCues(url: string): SubtitleCues {
  const [result, setResult] = useState<SubtitleCueResult>({
    url: "",
    cues: [],
    state: "idle",
    error: "",
  });

  useEffect(() => {
    if (!url) return undefined;
    let cancelled = false;
    const controller = new AbortController();
    (async () => {
      try {
        let response = await fetch(url, { credentials: "include", signal: controller.signal });
        while (response.status === 202) {
          setResult({ url, cues: [], state: "preparing", error: "" });
          const seconds = Number(response.headers.get("Retry-After")) || 2;
          await pause(Math.min(10, Math.max(0.5, seconds)) * 1000, controller.signal);
          if (cancelled) return;
          response = await fetch(url, { credentials: "include", signal: controller.signal });
        }
        if (!response.ok) {
          throw new Error(SUBTITLE_FETCH_FAILED);
        }
        const cues = parseVtt(await response.text());
        if (cancelled) return;
        if (!cues.length) {
          setResult({ url, cues: [], state: "error", error: SUBTITLE_FETCH_FAILED });
          return;
        }
        setResult({ url, cues, state: "ready", error: "" });
      } catch (error: unknown) {
        if (cancelled || (error as { name?: string })?.name === "AbortError") return;
        setResult({
          url,
          cues: [],
          state: "error",
          error: (error as { message?: string })?.message || SUBTITLE_FETCH_FAILED,
        });
      }
    })();
    return () => {
      cancelled = true;
      controller.abort();
    };
  }, [url]);

  if (!url) return { cues: [], state: "idle", error: "" };
  if (result.url !== url) return { cues: [], state: "loading", error: "" };
  return { cues: result.cues, state: result.state, error: result.error };
}
