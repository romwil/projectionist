/** Owner tools the server already has: play plan, speed, watch ledger, repairs, task runs. */

import type { JsParam } from "../api/types";
import { repairActionsFor, titlesSoftMatch } from "./rematchStudio.js";

export const WEEKLY_RAIL_TASK = "member_weekly_rail";

export const PLAY_PLAN_PROFILES = [
  { id: "chrome", label: "Chrome" },
  { id: "safari", label: "Safari" },
  { id: "apple-tv-4k-3", label: "Apple TV" },
] as const;

/** Typical and slowest limits in milliseconds. Green under typical, amber under slow, red past slow. */
export const RUNTIME_LIMITS: Record<string, { typical_ms: number; slow_ms: number }> = {
  probe: { typical_ms: 50, slow_ms: 200 },
  api: { typical_ms: 200, slow_ms: 800 },
  library_query: { typical_ms: 400, slow_ms: 800 },
  playback: { typical_ms: 500, slow_ms: 2000 },
  live: { typical_ms: 400, slow_ms: 1500 },
  chat: { typical_ms: 2000, slow_ms: 8000 },
};

export const RUNTIME_AREA_ORDER = [
  "probe",
  "api",
  "library_query",
  "playback",
  "live",
  "chat",
] as const;

export const RUNTIME_AREA_LABELS: Record<string, string> = {
  probe: "Health checks",
  api: "Other pages",
  library_query: "Library search",
  playback: "Playback",
  live: "Live",
  chat: "Ask the curator",
};

const PLAN_HEADLINES: Record<string, string> = {
  direct: "This title would play as it is.",
  remux: "The picture and sound stay; the file is rewrapped for this device.",
  audio: "The picture stays; the sound is converted.",
  transcode: "The picture is converted for this device.",
  try: "This device gets one try at the original picture.",
  "source-transcode": "This title would play through Plex.",
  "plex-fallback": "This title would play through Plex.",
};

export type SpeedTone = "ok" | "warn" | "err" | "mut";

export function looksLikeFilePath(text: unknown): boolean {
  const value = String(text || "");
  if (!value) return false;
  if (/[A-Za-z]:\\/.test(value)) return true;
  if (/(^|[\s"'=])\/(?:data|media|mnt|movies|tv|Volumes|Users|home)\b/i.test(value)) return true;
  if (value.includes("\\") && value.includes(".")) return true;
  return /\/[^/\s]+\.[A-Za-z0-9]{2,4}\b/.test(value);
}

export function withoutFilePaths(text: unknown): string {
  const value = String(text || "").trim();
  if (!value || looksLikeFilePath(value)) return "";
  return value;
}

export function describePlaybackPlan(plan: JsParam): {
  headline: string;
  why: string;
  profile: string;
} {
  const kind = String(plan?.plan || "").trim();
  const fromCopy = Boolean(plan?.from_copy);
  let headline = PLAN_HEADLINES[kind] || "This title has a playback plan.";
  if (fromCopy && (kind === "direct" || kind === "remux")) {
    headline = "A prepared copy would play.";
  }
  const why = withoutFilePaths(plan?.reason);
  return {
    headline,
    why,
    profile: String(plan?.profile || ""),
  };
}

export function runtimeTone(sample: JsParam, area: string): SpeedTone {
  const limits = RUNTIME_LIMITS[area];
  if (!limits) return "mut";
  const window = Number(sample?.window || 0);
  if (!window) return "mut";
  const typical = Number(sample?.p50_ms);
  const slowest = Number(sample?.max_ms);
  if (!Number.isFinite(typical) || !Number.isFinite(slowest)) return "mut";
  if (typical > limits.typical_ms * 2 || slowest > limits.slow_ms) return "err";
  if (typical > limits.typical_ms || slowest > limits.slow_ms * 0.75) return "warn";
  return "ok";
}

export function formatRuntimeMs(ms: unknown): string {
  const value = Number(ms);
  if (!Number.isFinite(value) || value < 0) return "—";
  if (value < 1000) return `${Math.round(value)} ms`;
  return `${(value / 1000).toFixed(1)} s`;
}

export function runtimeAreaRows(snapshot: JsParam): Array<{
  id: string;
  label: string;
  typical: string;
  slowest: string;
  tone: SpeedTone;
  empty: boolean;
}> {
  const latency = snapshot?.latency && typeof snapshot.latency === "object" ? snapshot.latency : {};
  return RUNTIME_AREA_ORDER.map((id) => {
    const sample = latency[id] || {};
    const window = Number(sample.window || 0);
    return {
      id,
      label: RUNTIME_AREA_LABELS[id] || id,
      typical: window ? formatRuntimeMs(sample.p50_ms) : "No samples yet",
      slowest: window ? formatRuntimeMs(sample.max_ms) : "—",
      tone: runtimeTone(sample, id),
      empty: !window,
    };
  });
}

export function watchLedgerLines(status: JsParam): string[] {
  const total = Number(status?.events_total || 0);
  const mapped = Number(status?.events_mapped || 0);
  const unmapped = Number(status?.events_unmapped || 0);
  const sessions = Number(status?.sessions || 0);
  const completions = Number(status?.completions || 0);
  const lines = [
    `${total.toLocaleString()} watch ${total === 1 ? "event" : "events"} kept.`,
    `${mapped.toLocaleString()} linked to a household account.`,
  ];
  if (unmapped) {
    lines.push(`${unmapped.toLocaleString()} not linked yet.`);
  }
  lines.push(
    `${sessions.toLocaleString()} ${sessions === 1 ? "session" : "sessions"} · ${completions.toLocaleString()} finished ${completions === 1 ? "play" : "plays"}.`,
  );
  const sources = Array.isArray(status?.sources) ? status.sources : [];
  for (const source of sources) {
    const name = String(source?.source || "source").replaceAll("_", " ");
    const capability = String(source?.capability || "unknown");
    const word =
      capability === "available"
        ? "keeping up"
        : capability === "degraded"
          ? "needs a look"
          : "not seen yet";
    lines.push(`${name}: ${word}.`);
  }
  return lines;
}

export function watchLedgerNeedsRepair(status: JsParam): boolean {
  return Number(status?.events_unmapped || 0) > 0;
}

export function mapRepairApiItem(raw: JsParam): JsParam {
  const kind = String(raw?.kind || "failed").toLowerCase();
  const mediaType = String(raw?.media_type || raw?.mediaType || "movie").toLowerCase();
  const softMatch =
    Boolean(raw?.soft_match || raw?.softMatch) ||
    (kind === "path_conflict" &&
      titlesSoftMatch(raw?.plex_title || raw?.title, raw?.radarr_title || raw?.occupant_title));
  const plexTmdb = raw?.plex_tmdb_id ?? raw?.tmdb_id ?? raw?.plexTmdbId;
  const folderPath = String(raw?.folder_path || raw?.folderPath || raw?.folder || "").trim();
  const actions =
    Array.isArray(raw?.actions) && raw.actions.length
      ? raw.actions
      : repairActionsFor(kind, mediaType, softMatch);
  return {
    id: raw?.id,
    source: raw?.source || "radarr_register",
    title: raw?.title || raw?.name || "This title",
    year: raw?.year,
    kind,
    message: String(raw?.message || raw?.error || ""),
    mediaType,
    tmdbId: plexTmdb,
    plexTmdbId: plexTmdb,
    radarrTmdbId: raw?.radarr_tmdb_id ?? raw?.radarrTmdbId,
    folderPath: folderPath || undefined,
    softMatch,
    sameTitle: Boolean(raw?.same_title || raw?.sameTitle) || softMatch,
    actions,
  };
}

export function groupTaskLogByTask(events: JsParam[]): Record<string, JsParam[]> {
  const grouped: Record<string, JsParam[]> = {};
  for (const event of Array.isArray(events) ? events : []) {
    const name = String(event?.task || "").trim();
    if (!name) continue;
    if (!grouped[name]) grouped[name] = [];
    grouped[name].push(event);
  }
  return grouped;
}

export function formatTaskLogRunLine(event: JsParam): string {
  if (!event) return "";
  const message = String(event.message || "").trim();
  const level = String(event.level || "").toLowerCase();
  if (!message) return level ? level : "Run";
  return message;
}
