import { useCallback, useEffect, useRef, useState } from "react";
import { getPlaybackThumbs } from "../../api/client";
import { preloadUrlsForTimeMs, resolveTrickplayCue } from "../../lib/trickplay";
import type { TrickplayIndex, TrickplayPreview } from "../../lib/trickplay";

/**
 * Loads the scrubber thumbnail index once playback starts and warms nearby
 * sheets/frames in the browser image cache. Never exposes a loading spinner:
 * callers only show a thumbnail once its image has loaded cleanly.
 */
export function useTrickplay(sessionId: string | null | undefined, nowMs: number) {
  const [index, setIndex] = useState<TrickplayIndex | null>(null);
  const [loadTick, setLoadTick] = useState(0);
  const loadedRef = useRef<Set<string>>(new Set());
  const failedRef = useRef<Set<string>>(new Set());
  const inFlightRef = useRef<Map<string, HTMLImageElement>>(new Map());
  const sessionKeyRef = useRef<string>("");

  const warmUrl = useCallback((url: string) => {
    if (!url) return;
    if (loadedRef.current.has(url) || failedRef.current.has(url)) return;
    if (inFlightRef.current.has(url)) return;
    if (typeof Image === "undefined") return;

    const sessionAtStart = sessionKeyRef.current;
    const img = new Image();
    img.decoding = "async";
    inFlightRef.current.set(url, img);

    const markLoaded = () => {
      if (sessionKeyRef.current !== sessionAtStart) return;
      inFlightRef.current.delete(url);
      loadedRef.current.add(url);
      setLoadTick((n) => n + 1);
    };

    const markFailed = () => {
      if (sessionKeyRef.current !== sessionAtStart) return;
      inFlightRef.current.delete(url);
      failedRef.current.add(url);
      setLoadTick((n) => n + 1);
    };

    img.onload = markLoaded;
    img.onerror = markFailed;
    img.src = url;
    if (img.complete && img.naturalWidth > 0) {
      markLoaded();
    }
  }, []);

  useEffect(() => {
    const key = String(sessionId || "").trim();
    sessionKeyRef.current = key;
    loadedRef.current = new Set();
    failedRef.current = new Set();
    inFlightRef.current = new Map();
    setIndex(null);

    if (!key) return undefined;

    let cancelled = false;
    void getPlaybackThumbs(key)
      .then((payload) => {
        if (cancelled) return;
        if (payload && typeof payload === "object" && payload.available) {
          setIndex(payload as TrickplayIndex);
        } else {
          setIndex(null);
        }
      })
      .catch(() => {
        if (!cancelled) setIndex(null);
      });

    return () => {
      cancelled = true;
    };
  }, [sessionId]);

  // Bucket playhead prewarming to 30-second windows so timeupdate doesn't re-run every tick.
  const prewarmBucket = Math.floor(Math.max(0, Number(nowMs || 0)) / 30000);

  useEffect(() => {
    if (!index?.available) return;
    const urls = preloadUrlsForTimeMs(prewarmBucket * 30000, index);
    for (const url of urls) warmUrl(url);
  }, [index, prewarmBucket, warmUrl]);

  const getPreview = useCallback(
    (timeMs: number): TrickplayPreview | null => {
      void loadTick;
      const cue = resolveTrickplayCue(timeMs, index);
      if (!cue) return null;
      const urls = preloadUrlsForTimeMs(timeMs, index);
      for (const url of urls) warmUrl(url);
      if (failedRef.current.has(cue.url)) return null;
      return {
        cue,
        ready: loadedRef.current.has(cue.url),
      };
    },
    [index, warmUrl, loadTick],
  );

  return { index, getPreview };
}
