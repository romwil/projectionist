/** Admin → Health: the four stat cards and Recent problems (design/boards/settings-admin/admin-health). */

export type ArrivalsSourceHealth = {
  last_at: number | null;
  count_24h: number;
  enabled?: boolean;
  configured?: boolean;
  registered?: boolean;
  registered_origin?: string;
};

export type ArrivalsHealthSummary = {
  last_seen_at: number | null;
  last_source: string | null;
  poll_interval_minutes: number;
  warn_after_seconds?: number;
  status: "healthy" | "warn" | "idle";
  stale: boolean;
  sources: Record<string, ArrivalsSourceHealth>;
};

export type HealthSummary = {
  server: { version: string; uptime_s: number; status: "healthy" | "attention"; errors_24h: number };
  playing: { total: number; engine: number; plex: number | null };
  disk: { path: string; used_percent: number; free_bytes: number; total_bytes: number } | null;
  backup: { latest_at: number; size_bytes: number; kept: number } | null;
  arrivals?: ArrivalsHealthSummary | null;
  antenna?: AntennaHealthSummary | null;
  preroll?: { play_on: boolean; files_readable: number; folder: string; needs_attention: boolean } | null;
  problems: { at: number; level: string; logger: string; message: string }[];
  generated_at: number;
};

export function formatUptime(seconds: number): string {
  const s = Math.max(0, Math.floor(Number(seconds) || 0));
  const days = Math.floor(s / 86400);
  if (days >= 1) return `up ${days} ${days === 1 ? "day" : "days"}`;
  const hours = Math.floor(s / 3600);
  if (hours >= 1) return `up ${hours} ${hours === 1 ? "hour" : "hours"}`;
  return `up ${Math.max(1, Math.floor(s / 60))} min`;
}

export function formatBytes(bytes: number): string {
  const units = ["B", "KB", "MB", "GB", "TB", "PB"];
  let value = Math.max(0, Number(bytes) || 0);
  let unit = 0;
  while (value >= 1000 && unit < units.length - 1) {
    value /= 1000;
    unit += 1;
  }
  const digits = value >= 10 || unit === 0 ? 0 : 1;
  return `${value.toFixed(digits)} ${units[unit]}`;
}

export function playingSentence(playing: HealthSummary["playing"]): string {
  const parts: string[] = [];
  if (playing.engine > 0) parts.push(`${playing.engine} through Projectionist`);
  if (playing.plex === null) parts.push("Plex not reachable");
  else if (playing.plex > 0) parts.push(`${playing.plex} on Plex`);
  return parts.length ? parts.join(" · ") : "Nothing playing";
}

function sameDay(a: Date, b: Date): boolean {
  return a.getFullYear() === b.getFullYear() && a.getMonth() === b.getMonth() && a.getDate() === b.getDate();
}

function pad(n: number): string {
  return String(n).padStart(2, "0");
}

/** Backup card value: the clock time today, otherwise the date. */
export function formatBackupWhen(epochS: number, now: Date = new Date()): string {
  const at = new Date(epochS * 1000);
  if (sameDay(at, now)) return at.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
  return at.toLocaleDateString([], { month: "short", day: "numeric" });
}

/** Problem line time: "03:00:14" today, "Yesterday 21:12" before that. */
export function formatProblemTime(epochS: number, now: Date = new Date()): string {
  const at = new Date(epochS * 1000);
  if (sameDay(at, now)) return `${pad(at.getHours())}:${pad(at.getMinutes())}:${pad(at.getSeconds())}`;
  return `Yesterday ${pad(at.getHours())}:${pad(at.getMinutes())}`;
}

export function problemLevelLabel(level: string): "ERROR" | "WARN" {
  return level === "ERROR" || level === "CRITICAL" ? "ERROR" : "WARN";
}

const ARRIVAL_SOURCE_LABELS: Record<string, string> = {
  "plex-events": "the event stream",
  "plex-poll": "Plex poll",
  "plex-webhook": "Plex webhook",
  sonarr: "Sonarr",
  radarr: "Radarr",
  "arr-imports": "Sonarr / Radarr",
};

export function formatArrivalsSourceName(source: string | null | undefined): string {
  const key = String(source || "").trim().toLowerCase();
  if (!key) return "unknown source";
  return ARRIVAL_SOURCE_LABELS[key] || source || "unknown source";
}

export function formatRelativeMinutes(
  epochS: number | null | undefined,
  nowS: number = Date.now() / 1000,
): string {
  if (epochS == null || !Number.isFinite(epochS)) return "never";
  const diffS = Math.max(0, Math.floor(nowS - epochS));
  if (diffS < 60) return "just now";
  const mins = Math.floor(diffS / 60);
  if (mins < 60) return `${mins} min ago`;
  const hours = Math.floor(mins / 60);
  if (hours < 24) return `${hours} ${hours === 1 ? "hour" : "hours"} ago`;
  const days = Math.floor(hours / 24);
  return `${days} ${days === 1 ? "day" : "days"} ago`;
}

export function arrivalsHealthLine(
  arrivals: ArrivalsHealthSummary | null | undefined,
  nowS: number = Date.now() / 1000,
): string {
  if (!arrivals || arrivals.last_seen_at == null) {
    return "Arrivals: none seen yet";
  }
  const rel = formatRelativeMinutes(arrivals.last_seen_at, nowS);
  const via = formatArrivalsSourceName(arrivals.last_source);
  return `Arrivals: last seen ${rel} via ${via}`;
}

/** Health → Antenna row (Live Antenna on, at least one tuner). */
export type AntennaHealthSummary = {
  tuners: number;
  online: number;
  guide_until?: number | null;
  last_error?: string;
};

export function antennaHealthLine(antenna: AntennaHealthSummary | null | undefined, locale?: string): string {
  if (!antenna || !antenna.tuners) return "";
  const parts = [
    antenna.online === antenna.tuners
      ? `Antenna: ${antenna.tuners === 1 ? "tuner" : `all ${antenna.tuners} tuners`} online`
      : `Antenna: ${antenna.online} of ${antenna.tuners} tuners online`,
  ];
  if (antenna.guide_until) {
    const day = new Date(antenna.guide_until * 1000).toLocaleDateString(locale, { month: "short", day: "numeric" });
    parts.push(`guide through ${day}`);
  } else {
    parts.push("no guide yet");
  }
  if (antenna.last_error) parts.push(antenna.last_error);
  return parts.join(" · ");
}
