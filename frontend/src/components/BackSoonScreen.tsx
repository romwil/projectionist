import { useCallback, useEffect, useRef, useState, useSyncExternalStore } from "react";
import { createPortal } from "react-dom";
import ProjectorIllustration from "./brand/ProjectorIllustration";
import {
  backoffDelay,
  currentHostLabel,
  formatLastSeen,
  formatRetryCountdown,
  getLastSeenAt,
  getServerState,
  markServerDown,
  markServerUp,
  markSignInNeeded,
  probeServer,
  retryStatus,
  subscribeServerState,
} from "../lib/serverHealth";

/**
 * Covers the page while the server is unreachable (boards/system/back-soon,
 * tokens-specimens.html §04). Mounted once at the app root; the route
 * underneath is left alone, so the page is back as it was when the server
 * answers. When a sign-in page in front of the app has expired instead, it asks
 * for a refresh, and still lifts by itself after a sign-in in another tab.
 */
export default function BackSoonScreen() {
  const state = useSyncExternalStore(subscribeServerState, getServerState, getServerState);
  const [tries, setTries] = useState(0);
  const [secondsLeft, setSecondsLeft] = useState(0);
  const [probing, setProbing] = useState(false);
  const [lastSeenAt, setLastSeenAt] = useState(() => getLastSeenAt());
  const timersRef = useRef<{ tick?: number; timeout?: number }>({});
  const probingRef = useRef(false);
  const mountedRef = useRef(true);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
    };
  }, []);

  const clearTimers = useCallback(() => {
    if (timersRef.current.tick !== undefined) {
      window.clearInterval(timersRef.current.tick);
      timersRef.current.tick = undefined;
    }
    if (timersRef.current.timeout !== undefined) {
      window.clearTimeout(timersRef.current.timeout);
      timersRef.current.timeout = undefined;
    }
  }, []);

  // A failed request: confirm with the health check before covering the page.
  useEffect(() => {
    if (state !== "checking") return undefined;
    let cancelled = false;
    probeServer().then((result) => {
      if (cancelled) return;
      if (result === "up") {
        markServerUp();
        return;
      }
      setLastSeenAt(getLastSeenAt());
      setTries(1);
      if (result === "signin") markSignInNeeded();
      else markServerDown();
    });
    return () => {
      cancelled = true;
    };
  }, [state]);

  const runProbe = useCallback(async () => {
    if (probingRef.current) return;
    clearTimers();
    probingRef.current = true;
    setProbing(true);
    setSecondsLeft(0);
    const result = await probeServer();
    probingRef.current = false;
    if (!mountedRef.current) return;
    setProbing(false);
    if (result === "up") {
      setTries(0);
      markServerUp();
      return;
    }
    if (result === "signin") markSignInNeeded();
    else markServerDown();
    setTries((n) => n + 1);
  }, [clearTimers]);

  // Covered: wait, retry, back off (2s -> 4s -> 8s -> 15s cap).
  useEffect(() => {
    if ((state !== "down" && state !== "signin") || tries < 1) return undefined;
    const wait = backoffDelay(tries - 1);
    const due = Date.now() + wait;
    setSecondsLeft(wait / 1000);
    let cancelled = false;
    const tick = window.setInterval(() => {
      if (cancelled) return;
      setSecondsLeft(Math.max(0, (due - Date.now()) / 1000));
    }, 200);
    const timeout = window.setTimeout(() => {
      if (cancelled) return;
      void runProbe();
    }, wait);
    timersRef.current = { tick, timeout };
    return () => {
      cancelled = true;
      window.clearInterval(tick);
      window.clearTimeout(timeout);
      if (timersRef.current.tick === tick) timersRef.current.tick = undefined;
      if (timersRef.current.timeout === timeout) timersRef.current.timeout = undefined;
    };
  }, [state, tries, runProbe]);

  if (typeof document === "undefined") return null;
  if (state === "signin") {
    return createPortal(
      <div
        className="back-soon"
        role="alertdialog"
        aria-modal="true"
        aria-labelledby="sign-in-again-title"
        aria-describedby="sign-in-again-lede"
        data-testid="sign-in-again"
      >
        <ProjectorIllustration className="back-soon-art" width={380} />
        <h1 id="sign-in-again-title">Sign in again</h1>
        <p id="sign-in-again-lede" className="back-soon-lede">
          Your sign-in for {currentHostLabel()} has ended. Refresh to sign in, and you’ll come back to
          this page.
        </p>
        <button
          type="button"
          className="back-soon-retry"
          autoFocus
          onClick={() => window.location.reload()}
        >
          Refresh and sign in
        </button>
      </div>,
      document.body,
    );
  }
  if (state !== "down") return null;
  const currentWaitMs = backoffDelay(Math.max(0, tries - 1));
  const host = currentHostLabel();
  const lastSeen = formatLastSeen(lastSeenAt);

  return createPortal(
    <div
      className="back-soon"
      role="alertdialog"
      aria-modal="true"
      aria-labelledby="back-soon-title"
      data-testid="back-soon"
      data-backoff-ms={currentWaitMs}
      data-attempt={tries}
    >
      <ProjectorIllustration className="back-soon-art" width={380} />
      <h1 id="back-soon-title">Back in a moment</h1>
      <p className="back-soon-lede">
        Can’t reach Projectionist. Reconnects automatically; playback picks up where it left off.
      </p>
      <div className="back-soon-strip">
        <span className="back-soon-strip-icon" aria-hidden="true">
          <svg
            viewBox="0 0 24 24"
            width="20"
            height="20"
            fill="none"
            stroke="currentColor"
            strokeWidth="1.8"
            strokeLinecap="round"
            strokeLinejoin="round"
          >
            <path d="M12 4 2.5 20h19z" />
            <path d="M12 10v4M12 17v.5" />
          </svg>
        </span>
        <div className="back-soon-strip-copy">
          <b className="back-soon-strip-title">Can’t reach Projectionist</b>
          <div className="back-soon-meta" data-testid="back-soon-meta">
            {host} · last seen {lastSeen} ·{" "}
            {probing ? "retrying…" : `retry ${formatRetryCountdown(secondsLeft)}`}
          </div>
        </div>
        <button
          type="button"
          className="back-soon-retry"
          data-testid="back-soon-retry"
          disabled={probing}
          onClick={() => void runProbe()}
        >
          {probing ? "Retrying…" : "Retry"}
        </button>
      </div>
      <p className="back-soon-tries" role="status" aria-live="polite" data-testid="back-soon-status">
        <span className="back-soon-dots" aria-hidden="true">
          <i />
          <i />
          <i />
        </span>
        {retryStatus(secondsLeft, tries)}
      </p>
    </div>,
    document.body,
  );
}
