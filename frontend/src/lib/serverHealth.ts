/**
 * "Back in a moment" (design/specs/system.md §6): when the server stops
 * answering (a network error while the browser is online, or a 502/503/504 from
 * the proxy), confirm with the health check, then cover the page and retry with
 * a 2 → 4 → 8 → 15 s back-off until it answers. The route never changes, so the
 * page comes back as it was.
 *
 * "Sign in again": the household may sit behind a sign-in page of its own
 * (Cloudflare Access, Authelia). When that session ends, every request is
 * redirected to another site, which the browser reports as a network error,
 * the same as a server that is gone. The health check tells them apart.
 */

export const HEALTH_PATH = "/api/health";
export const BACKOFF_MS = [2000, 4000, 8000, 15000] as const;

export type ServerState = "ok" | "checking" | "down" | "signin";
export type ProbeResult = "up" | "down" | "signin";

/** The wait before retry number `attempt` (0-based), capped at the last step. */
export function backoffDelay(attempt: number): number {
  const index = Math.max(0, Math.min(BACKOFF_MS.length - 1, Math.floor(attempt)));
  return BACKOFF_MS[index];
}

/** The status line under the sentence: "Trying again in 4 s · tried 3 times". */
export function retryStatus(secondsLeft: number, tries: number): string {
  const tried = tries === 1 ? "tried once" : `tried ${tries} times`;
  if (secondsLeft <= 0) return `Trying again now · ${tried}`;
  return `Trying again in ${Math.ceil(secondsLeft)} s · ${tried}`;
}

/** Format a retry countdown as M:SS (e.g. "0:08") matching Brand v2 §04. */
export function formatRetryCountdown(secondsLeft: number): string {
  const totalSeconds = Math.max(0, Math.ceil(secondsLeft));
  const minutes = Math.floor(totalSeconds / 60);
  const seconds = totalSeconds % 60;
  return `${minutes}:${String(seconds).padStart(2, "0")}`;
}

/** Format a local HH:MM timestamp for the "last seen" readout. */
export function formatLastSeen(timestampMs: number): string {
  const date = new Date(timestampMs);
  const hours = String(date.getHours()).padStart(2, "0");
  const minutes = String(date.getMinutes()).padStart(2, "0");
  return `${hours}:${minutes}`;
}

/** Current host:port label without inventing any server endpoint. */
export function currentHostLabel(): string {
  if (typeof window !== "undefined" && window.location?.host) {
    return window.location.host;
  }
  return "localhost";
}

/** Statuses that mean the server (not the request) is the problem. */
export function isServerDownStatus(status: number): boolean {
  return status === 502 || status === 503 || status === 504;
}

/**
 * A 401 or 403 that didn't come from Projectionist, whose own refusals are always
 * JSON: a sign-in page in front (Authelia, a proxy's password) answered instead.
 */
export function isFrontDoorRefusal(response: Pick<Response, "status" | "headers">): boolean {
  if (response.status !== 401 && response.status !== 403) return false;
  return !String(response.headers.get("content-type") || "").toLowerCase().includes("json");
}

let state: ServerState = "ok";
let lastSeenAt: number = Date.now();
const listeners = new Set<() => void>();

function setState(next: ServerState) {
  if (next === state) return;
  state = next;
  for (const listener of listeners) listener();
}

export function getServerState(): ServerState {
  return state;
}

export function getLastSeenAt(): number {
  return lastSeenAt;
}

export function noteServerSeen(at: number = Date.now()): void {
  lastSeenAt = at;
}

export function subscribeServerState(listener: () => void): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

function browserOnline(): boolean {
  return typeof navigator === "undefined" || navigator.onLine !== false;
}

/**
 * Ask `/api/health`. It is open to everyone and never redirects, so a redirect
 * or a refusal comes from a sign-in page in front of the app. The redirect is
 * not followed: across sites the browser blocks it and hides why.
 */
export async function probeServer(): Promise<ProbeResult> {
  try {
    const response = await fetch(HEALTH_PATH, {
      credentials: "include",
      cache: "no-store",
      redirect: "manual",
    });
    if (response.ok) {
      noteServerSeen();
      return "up";
    }
    if (response.type === "opaqueredirect" || response.status === 401 || response.status === 403) {
      return "signin";
    }
    return "down";
  } catch {
    return "down";
  }
}

export async function probeServerHealth(): Promise<boolean> {
  return (await probeServer()) === "up";
}

/**
 * A request failed in a way that may mean the server is gone. Offline browsers
 * get the offline bar instead, so this ignores them.
 */
export function noteServerTrouble(): void {
  if (!browserOnline()) return;
  if (state === "ok") setState("checking");
}

export function markServerDown(): void {
  setState("down");
}

/** The server is there, behind a sign-in page whose session has ended. */
export function markSignInNeeded(): void {
  setState("signin");
}

export function markServerUp(): void {
  noteServerSeen();
  setState("ok");
}

/** Test helper. */
export function resetServerState(): void {
  state = "ok";
  lastSeenAt = Date.now();
}
