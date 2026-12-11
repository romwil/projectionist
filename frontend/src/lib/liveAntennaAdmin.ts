/** Admin · Live · Antenna lineup helpers (design/specs/live-antenna.md). Pure, unit-tested. */

export type AntennaSource = {
  tuner_id: string;
  tuner_name?: string;
  guide_number?: string;
  state: string;
  tuner_enabled?: boolean;
  video_codec?: string | null;
  audio_codec?: string | null;
  is_hd?: boolean;
  last_signal?: number | null;
};

export type AntennaChannel = {
  id: string;
  display_number: string;
  sort_key?: number[];
  name: string;
  callsign?: string | null;
  affiliate?: string | null;
  enabled: boolean;
  state: "ok" | "missing" | "unavailable" | string;
  sources?: AntennaSource[];
  guide_channel_id?: string | null;
  match_method?: string | null;
  guide?: { provider_id: string; until: number; via: string } | null;
  logo_url?: string | null;
  logo_src?: string | null;
  logo_uploaded?: boolean;
  guide_suggestion?: {
    provider_id: string;
    provider_name?: string;
    guide_channel_id: string;
    method: string;
  } | null;
};

export type AntennaLineupFilter = "all" | "on" | "off" | "missing" | "no_guide";

export function antennaFilterCounts(channels: AntennaChannel[]) {
  return {
    all: channels.length,
    on: channels.filter((c) => c.enabled && c.state === "ok").length,
    off: channels.filter((c) => !c.enabled).length,
    missing: channels.filter((c) => c.state === "missing").length,
    noGuide: channels.filter((c) => !c.guide).length,
  };
}

export function filterAntennaLineup(channels: AntennaChannel[], filter: AntennaLineupFilter): AntennaChannel[] {
  switch (filter) {
    case "on":
      return channels.filter((c) => c.enabled && c.state === "ok");
    case "off":
      return channels.filter((c) => !c.enabled);
    case "missing":
      return channels.filter((c) => c.state === "missing");
    case "no_guide":
      return channels.filter((c) => !c.guide);
    default:
      return channels;
  }
}

const PROVIDER_NAMES: Record<string, string> = {
  psip: "Broadcast (PSIP)",
  schedules_direct: "Schedules Direct",
  hdhomerun: "HDHomeRun guide",
  xmltv: "XMLTV",
  xmltv_url: "XMLTV",
  xmltv_file: "XMLTV file",
  m3u_epg: "M3U guide",
};

const MATCH_WORDS: Record<string, string> = {
  psip: "from the signal",
  number_callsign: "by number + call sign",
  number: "by number",
  callsign: "by call sign",
  manual: "set by you",
  explicit: "saved mapping",
  suggested: "suggested",
};

/** The Guide column: provider, and how it matched (12 px muted under it). */
export function antennaGuideLabel(channel: AntennaChannel): { provider: string; how: string } | null {
  const guide = channel.guide;
  if (!guide) return null;
  const key = String(guide.provider_id || "");
  const provider = PROVIDER_NAMES[key] || PROVIDER_NAMES[key.split(":")[0]] || key || "Guide";
  const how = MATCH_WORDS[guide.via] || guide.via.replace(/_/g, " ");
  return { provider, how };
}

/** Best signal across the channel's sources, 0–100, or null when never measured. */
export function antennaSignal(channel: AntennaChannel): number | null {
  const values = (channel.sources || [])
    .map((s) => (s.last_signal == null ? NaN : Number(s.last_signal)))
    .filter((v) => Number.isFinite(v));
  return values.length ? Math.max(...values) : null;
}

const CODEC_NAMES: Record<string, string> = {
  mpeg2: "MPEG-2",
  mpeg2video: "MPEG-2",
  h264: "H.264",
  hevc: "HEVC",
  ac3: "AC-3",
  eac3: "E-AC-3",
  aac: "AAC",
  ac4: "AC-4",
  mp2: "MP2",
};

/** `MPEG-2 · AC-3` from the first present source; `HD` tags a source marked HD. */
export function antennaFormat(channel: AntennaChannel): string {
  const source = (channel.sources || []).find((s) => s.state === "present") || (channel.sources || [])[0];
  if (!source) return "—";
  const named = (codec?: string | null) => {
    const raw = String(codec || "").trim().toLowerCase();
    return raw ? CODEC_NAMES[raw] || raw.toUpperCase() : "";
  };
  const parts = [source.is_hd ? "HD" : "", named(source.video_codec), named(source.audio_codec)].filter(Boolean);
  return parts.length ? parts.join(" · ") : "—";
}

export function hdChannelIds(channels: AntennaChannel[]): string[] {
  return channels
    .filter((c) => !c.enabled && c.state === "ok" && (c.sources || []).some((s) => s.is_hd))
    .map((c) => c.id);
}

/** Subchannels: anything past the first minor (6.2, 6.3…). */
export function subchannelIds(channels: AntennaChannel[]): string[] {
  return channels
    .filter((c) => {
      if (!c.enabled) return false;
      const minor = Array.isArray(c.sort_key) ? Number(c.sort_key[1]) : Number(String(c.display_number).split(".")[1]);
      return Number.isFinite(minor) && minor > 1;
    })
    .map((c) => c.id);
}

/** `to 6 AM tomorrow` / `through Dec 23`. */
export function guideUntilLabel(untilEpoch: number, now = Date.now()): string {
  const until = new Date(untilEpoch * 1000);
  const today = new Date(now);
  const tomorrow = new Date(now);
  tomorrow.setDate(today.getDate() + 1);
  const time = until.toLocaleTimeString(undefined, { hour: "numeric", minute: until.getMinutes() ? "2-digit" : undefined });
  if (until.toDateString() === today.toDateString()) return `to ${time} today`;
  if (until.toDateString() === tomorrow.toDateString()) return `to ${time} tomorrow`;
  return `through ${until.toLocaleDateString(undefined, { month: "short", day: "numeric" })}`;
}

/** Initials for a channel with no logo: the call sign's letters (KAAA-HD → KA), else the number. */
export function antennaLogoInitials(channel: { name?: string | null; callsign?: string | null; display_number?: string }): string {
  const source = String(channel.callsign || channel.name || "").replace(/-(HD|DT|LD|CD|SD|TV)\b.*/i, "");
  const letters = source.replace(/[^A-Za-z0-9]/g, "");
  if (letters) return letters.slice(0, 2).toUpperCase();
  return String(channel.display_number || "?").slice(0, 3);
}

export type AntennaStreamViewer = { user_id?: string; name?: string; quality: string; remote?: boolean };

export type AntennaStream = {
  id: string;
  channel_id: string;
  tuner_id: string;
  guide_number: string;
  display_number?: string;
  channel_name?: string;
  tuner_name?: string;
  uptime_s?: number;
  qualities: string[];
  viewers: AntennaStreamViewer[];
  mbps_in?: number;
  failovers?: number;
  dropped_chunks?: number;
  log_tail?: string[];
};

/** `1 h 05 min`, `12 min`, `40 s`. */
export function formatStreamUptime(seconds: number | undefined): string {
  const s = Math.max(0, Math.floor(Number(seconds || 0)));
  if (s < 60) return `${s} s`;
  const m = Math.floor(s / 60);
  if (m < 60) return `${m} min`;
  return `${Math.floor(m / 60)} h ${String(m % 60).padStart(2, "0")} min`;
}

/** Who is watching, for the owner: `Sam (High), Alex away (Medium)`. */
export function streamViewersLabel(viewers: AntennaStreamViewer[], qualityLabel: Record<string, string>): string {
  if (!viewers.length) return "Nobody (stopping)";
  return viewers
    .map((v) => `${v.name || "A member"}${v.remote ? " away" : ""} (${qualityLabel[v.quality] || v.quality})`)
    .join(", ");
}

export type AntennaGuideProvider = {
  id: string;
  kind: "psip" | "schedules_direct" | "hdhomerun" | "xmltv_url" | "xmltv_file" | "m3u_epg" | string;
  name: string;
  priority?: number;
  enabled: boolean;
  config?: Record<string, unknown>;
  has_secret?: boolean;
  last_refresh_at?: number | null;
  last_status?: string | null;
  last_error?: string | null;
  guide_until?: number | null;
  outside_host?: string | null;
};

/** `just now` / `2 h ago` / `3 days ago`. */
export function agoLabel(epoch: number | null | undefined, now = Date.now()): string {
  if (!epoch) return "never";
  const minutes = Math.max(0, Math.round((now / 1000 - epoch) / 60));
  if (minutes < 2) return "just now";
  if (minutes < 60) return `${minutes} min ago`;
  const hours = Math.round(minutes / 60);
  if (hours < 36) return `${hours} h ago`;
  return `${Math.round(hours / 24)} days ago`;
}

/** Whole days of guide left, floored (0 when it ends today). */
export function guideDaysLeft(untilEpoch: number | null | undefined, now = Date.now()): number {
  if (!untilEpoch) return 0;
  return Math.max(0, Math.floor((untilEpoch * 1000 - now) / 86_400_000));
}

/** The provider row's pill and second line, per the Guide card on the board. */
export function guideProviderStatus(
  provider: AntennaGuideProvider,
  now = Date.now(),
): { tone: "ok" | "warn" | "mut"; pill: string; detail: string } {
  const until = Number(provider.guide_until) || 0;
  const fresh = until * 1000 > now;
  const refreshed = provider.last_refresh_at ? `refreshed ${agoLabel(provider.last_refresh_at, now)}` : "";
  if (!provider.enabled) return { tone: "mut", pill: "Off", detail: "Turned off" };
  if (provider.last_status === "not_entitled") {
    return { tone: "mut", pill: "Not entitled", detail: "Needs a DVR subscription" };
  }
  if (provider.last_status === "failed") {
    const when = provider.last_refresh_at ? ` ${agoLabel(provider.last_refresh_at, now)}` : "";
    const left = fresh ? ` · ${guideDaysLeft(until, now)} days left` : "";
    return {
      tone: "warn",
      pill: "Refresh failed",
      detail: `Guide refresh failed${when}: ${provider.last_error || "unknown error"}${left}`,
    };
  }
  if (!provider.last_refresh_at) return { tone: "mut", pill: "Waiting", detail: "First refresh is running" };
  if (!fresh) return { tone: "warn", pill: "No guide", detail: `No programmes yet · ${refreshed}` };
  const days = guideDaysLeft(until, now);
  const label = guideUntilLabel(until, now);
  return {
    tone: "ok",
    pill: label.charAt(0).toUpperCase() + label.slice(1),
    detail: `${days} ${days === 1 ? "day" : "days"} · ${refreshed}`,
  };
}

/** `suggested · call sign` under the provider name in the Guide column. */
export function guideSuggestionLabel(channel: AntennaChannel): { provider: string; how: string } | null {
  const s = channel.guide_suggestion;
  if (!s) return null;
  const key = String(s.provider_id || "");
  const provider = s.provider_name || PROVIDER_NAMES[key.split(":")[0]] || key;
  const how = MATCH_WORDS[s.method] || s.method.replace(/_/g, " ");
  return { provider, how: `suggested · ${how.replace(/^by /, "")}` };
}
