import { useCallback, useEffect, useRef, useState, useSyncExternalStore } from "react";
import {
  backoffDelay,
  currentHostLabel,
  formatLastSeen,
  formatRetryCountdown,
  getLastSeenAt,
  markServerUp,
  noteServerSeen,
  probeServerHealth,
} from "../lib/serverHealth";

function subscribeOnlineStatus(onStoreChange: () => void): () => void {
  const handleOnline = () => {
    noteServerSeen();
    onStoreChange();
  };
  window.addEventListener("online", handleOnline);
  window.addEventListener("offline", onStoreChange);
  return () => {
    window.removeEventListener("online", handleOnline);
    window.removeEventListener("offline", onStoreChange);
  };
}

function getOfflineSnapshot(): boolean {
  return typeof navigator !== "undefined" && navigator.onLine === false;
}

function getServerOfflineSnapshot(): boolean {
  return false;
}

/**
 * Full-width "Can't reach Projectionist" bar directly under the top bar while
 * the browser is offline (tokens-specimens.html §04). Shows host in mono,
 * last seen time, retry countdown backing off 2 / 4 / 8 / 15 s, and a manual
 * Retry button.
 */
export default function OfflineBar({ classic = false }: { classic?: boolean }) {
  const offline = useSyncExternalStore(
    subscribeOnlineStatus,
    getOfflineSnapshot,
    getServerOfflineSnapshot,
  );
  const [attempt, setAttempt] = useState(0);
  const [secondsLeft, setSecondsLeft] = useState(() => backoffDelay(0) / 1000);
  const [probing, setProbing] = useState(false);
  const [recovered, setRecovered] = useState(false);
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

  useEffect(() => {
    if (!offline) {
      clearTimers();
      probingRef.current = false;
      setProbing(false);
      setRecovered(false);
      setAttempt(0);
      setSecondsLeft(backoffDelay(0) / 1000);
      return;
    }
    setLastSeenAt(getLastSeenAt());
  }, [offline, clearTimers]);

  const runProbe = useCallback(async () => {
    if (probingRef.current) return;
    clearTimers();
    probingRef.current = true;
    setProbing(true);
    setSecondsLeft(0);
    const ok = await probeServerHealth();
    probingRef.current = false;
    if (!mountedRef.current) return;
    setProbing(false);
    if (ok) {
      markServerUp();
      setLastSeenAt(getLastSeenAt());
      setRecovered(true);
    } else {
      setAttempt((n) => n + 1);
    }
  }, [clearTimers]);

  useEffect(() => {
    if (!offline || recovered) return undefined;
    const wait = backoffDelay(attempt);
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
  }, [offline, recovered, attempt, runProbe]);

  if (!offline || recovered) return null;

  const host = currentHostLabel();
  const lastSeen = formatLastSeen(lastSeenAt);

  return (
    <div
      className={`offline-bar${classic ? " offline-bar--classic" : ""}`}
      role="status"
      aria-live="polite"
      data-testid="offline-bar"
      data-backoff-ms={backoffDelay(attempt)}
      data-attempt={attempt + 1}
    >
      <span className="offline-bar-icon" aria-hidden="true">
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
      <div className="offline-bar-copy">
        <b className="offline-bar-title">Can’t reach Projectionist</b>
        <span className="offline-bar-meta" data-testid="offline-bar-meta">
          {host} · last seen {lastSeen} ·{" "}
          {probing ? "retrying…" : `retry ${formatRetryCountdown(secondsLeft)}`}
        </span>
      </div>
      <button
        type="button"
        className="offline-bar-retry"
        data-testid="offline-bar-retry"
        disabled={probing}
        onClick={() => void runProbe()}
      >
        {probing ? "Retrying…" : "Retry"}
      </button>
    </div>
  );
}
