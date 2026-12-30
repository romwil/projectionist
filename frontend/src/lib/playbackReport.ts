/** Formatting for the owner's "How playback is going" card. */

export type PlaybackReportClient = {
  plays?: number;
  ttff_p50_ms?: number | null;
  ttff_p95_ms?: number | null;
  seek_p50_ms?: number | null;
  seek_p95_ms?: number | null;
  stalls_per_hour?: number;
  plex_share?: number;
  wrong_start_count?: number;
  disk_wait_p95_ms?: number | null;
  first_segment_p50_ms?: number | null;
  preroll_asked?: number;
  preroll_played?: number;
  preroll_skipped?: number;
  preroll_not_asked?: number;
};

export type PlaybackReportTitle = {
  rating_key: string;
  title: string;
  count: number;
  reason: string;
};

export type PlaybackReport = {
  days: number;
  clients: Record<string, PlaybackReportClient>;
  top_fallback_titles: PlaybackReportTitle[];
};

export type PlaybackReportRow = {
  key: string;
  name: string;
  plays: number;
  ttff: string;
  diskWait: string;
  firstSegment: string;
  seek: string;
  stalls: string;
  plex: string;
  wrongStart: number;
  preroll: string;
};

const CLIENT_ORDER = ["web", "appletv", "iphone", "ipad", "mac", "unknown"];
const CLIENT_NAMES: Record<string, string> = {
  web: "Web",
  appletv: "Apple TV",
  iphone: "iPhone",
  ipad: "iPad",
  mac: "Mac",
  unknown: "Other",
};

export function clientLabel(client: string): string {
  return CLIENT_NAMES[client] || client;
}

export function formatSeconds(ms: number | null | undefined): string {
  if (ms === null || ms === undefined || !Number.isFinite(ms)) return "–";
  return `${(ms / 1000).toFixed(1)} s`;
}

export function formatShare(share: number | null | undefined): string {
  return `${Math.round((Number(share) || 0) * 100)}%`;
}

export function formatStalls(perHour: number | null | undefined): string {
  return (Number(perHour) || 0).toFixed(1);
}

export function reasonLabel(reason: string): string {
  const text = String(reason || "").replace(/_/g, " ").trim();
  if (!text) return "Unknown";
  return text.charAt(0).toUpperCase() + text.slice(1);
}

export function reportRows(
  clients: Record<string, PlaybackReportClient> | null | undefined,
): PlaybackReportRow[] {
  const source = clients || {};
  return CLIENT_ORDER.filter((key) => {
    const c = source[key];
    if (!c) return false;
    return (c.plays || 0) > 0 || (c.preroll_asked || 0) + (c.preroll_played || 0) + (c.preroll_skipped || 0) + (c.preroll_not_asked || 0) > 0;
  }).map((key) => {
    const c = source[key];
    const hasTtff = c.ttff_p50_ms != null;
    const asked = c.preroll_asked || 0;
    const played = c.preroll_played || 0;
    const skipped = c.preroll_skipped || 0;
    const notAsked = c.preroll_not_asked || 0;
    return {
      key,
      name: clientLabel(key),
      plays: c.plays || 0,
      ttff: hasTtff ? `${formatSeconds(c.ttff_p50_ms)} / ${formatSeconds(c.ttff_p95_ms)}` : "–",
      diskWait: formatSeconds(c.disk_wait_p95_ms),
      firstSegment: formatSeconds(c.first_segment_p50_ms),
      seek: formatSeconds(c.seek_p50_ms),
      stalls: formatStalls(c.stalls_per_hour),
      plex: formatShare(c.plex_share),
      wrongStart: c.wrong_start_count || 0,
      preroll: `${played} played · ${skipped} skipped · ${notAsked} not asked · ${asked} asked`,
    };
  });
}
