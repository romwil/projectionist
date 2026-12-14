import { useEffect, useState } from "react";

type HostHealthState =
  | { status: "checking" }
  | { status: "reachable"; rttMs: number; version: string | null }
  | { status: "unreachable" };

function formatVersion(raw: unknown): string | null {
  if (typeof raw !== "string") return null;
  const trimmed = raw.trim();
  if (!trimmed) return null;
  return trimmed.startsWith("v") ? trimmed : `v${trimmed}`;
}

/**
 * Brand v2 Specimen A host status strip.
 * Probes unauthenticated `GET /api/health` to report live reachability,
 * measured round-trip latency, and server version in IBM Plex Mono.
 */
export default function AuthHostStrip() {
  const [health, setHealth] = useState<HostHealthState>({ status: "checking" });
  const hostLabel = typeof window !== "undefined" ? window.location.host : "";

  useEffect(() => {
    let active = true;
    const controller = typeof AbortController !== "undefined" ? new AbortController() : null;
    const started = typeof performance !== "undefined" ? performance.now() : Date.now();

    fetch("/api/health", {
      credentials: "same-origin",
      cache: "no-store",
      signal: controller?.signal,
    })
      .then(async (res) => {
        const elapsed = Math.max(
          1,
          Math.round((typeof performance !== "undefined" ? performance.now() : Date.now()) - started),
        );
        if (!res.ok) {
          throw new Error(`HTTP ${res.status}`);
        }
        const data = (await res.json().catch(() => null)) as {
          status?: unknown;
          version?: unknown;
        } | null;
        if (!active) return;
        if (data && data.status === "ok") {
          setHealth({
            status: "reachable",
            rttMs: elapsed,
            version: formatVersion(data.version),
          });
        } else {
          setHealth({ status: "unreachable" });
        }
      })
      .catch(() => {
        if (!active) return;
        setHealth({ status: "unreachable" });
      });

    return () => {
      active = false;
      controller?.abort();
    };
  }, []);

  const dotClass =
    health.status === "reachable"
      ? "au-host-dot au-host-dot--ok"
      : health.status === "unreachable"
        ? "au-host-dot au-host-dot--err"
        : "au-host-dot au-host-dot--wait";

  return (
    <div
      className="au-host-strip"
      data-testid="auth-host-strip"
      data-status={health.status}
      role="status"
      aria-live="polite"
    >
      <span className={dotClass} aria-hidden="true" />
      <span className="au-host-strip-text">
        {hostLabel || "local"}
        {" · "}
        {health.status === "checking" ? (
          "checking…"
        ) : health.status === "reachable" ? (
          <>
            reachable · <span data-testid="auth-host-latency">{health.rttMs} ms</span>
            {health.version ? (
              <>
                {" · "}
                <span data-testid="auth-host-version">{health.version}</span>
              </>
            ) : null}
          </>
        ) : (
          "unreachable"
        )}
      </span>
    </div>
  );
}
