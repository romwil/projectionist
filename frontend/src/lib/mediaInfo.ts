/** Formatting for the owner's Media info panel. */

export type MediaInfoStream = {
  index: number;
  codec_type: string;
  codec: string;
  language?: string;
  width?: number;
  height?: number;
  coded_width?: number;
  coded_height?: number;
  channels?: number;
  channel_layout?: string;
  bitrate?: number;
  profile?: string;
  level?: string;
  hdr?: string;
  bit_depth?: number;
  frame_rate?: number;
  chroma?: string;
  sample_rate?: number;
  subtitle_kind?: string;
  title?: string;
  default?: boolean;
};

export type MediaDetails = {
  rating_key: string;
  container: string;
  duration_s: number;
  streams: MediaInfoStream[];
  file?: {
    name: string;
    path: string;
    size_bytes: number;
    bitrate_bps: number;
    format_name: string;
  };
};

export function formatBytes(bytes: number): string {
  const n = Number(bytes) || 0;
  if (n <= 0) return "";
  const units = ["B", "KB", "MB", "GB", "TB"];
  let value = n;
  let unit = 0;
  while (value >= 1024 && unit < units.length - 1) {
    value /= 1024;
    unit += 1;
  }
  return `${value.toFixed(unit >= 3 ? 2 : unit === 0 ? 0 : 1)} ${units[unit]}`;
}

export function formatBitrate(bps: number): string {
  const n = Number(bps) || 0;
  if (n <= 0) return "";
  if (n >= 1_000_000) return `${(n / 1_000_000).toFixed(1)} Mbps`;
  return `${Math.round(n / 1000)} kbps`;
}

/** ffprobe levels arrive as 41 for H.264 4.1; HEVC as 153 for 5.1. */
export function formatLevel(codec: string, level: string | number | undefined): string {
  const raw = Number(level);
  if (!Number.isFinite(raw) || raw <= 0) return String(level || "");
  const name = String(codec || "").toLowerCase();
  if (name === "hevc" || name === "h265") return (raw / 30).toFixed(1);
  if (raw >= 10) return (raw / 10).toFixed(1);
  return String(raw);
}

function frameRate(value: number | undefined): string {
  const n = Number(value) || 0;
  if (n <= 0) return "";
  return `${Number.isInteger(n) ? n : n.toFixed(3)} fps`;
}

export function describeVideoStream(stream: MediaInfoStream): [string, string][] {
  const coded =
    stream.coded_width &&
    stream.coded_height &&
    (stream.coded_width !== stream.width || stream.coded_height !== stream.height)
      ? `${stream.coded_width}×${stream.coded_height}`
      : "";
  return [
    ["Codec", String(stream.codec || "").toUpperCase()],
    ["Profile", stream.profile || ""],
    ["Level", formatLevel(stream.codec, stream.level)],
    ["Resolution", stream.width && stream.height ? `${stream.width}×${stream.height}` : ""],
    ["Coded size", coded],
    ["Frame rate", frameRate(stream.frame_rate)],
    ["Bit depth", stream.bit_depth ? `${stream.bit_depth}-bit` : ""],
    ["Chroma", stream.chroma || ""],
    ["HDR", stream.hdr ? stream.hdr.toUpperCase() : ""],
    ["Bitrate", formatBitrate(stream.bitrate || 0)],
  ];
}

export function describeAudioStream(stream: MediaInfoStream): [string, string][] {
  const channels = stream.channel_layout || (stream.channels ? `${stream.channels} ch` : "");
  return [
    [
      "Track",
      [stream.language ? stream.language.toUpperCase() : "", stream.title || "", stream.default ? "default" : ""]
        .filter(Boolean)
        .join(" · "),
    ],
    ["Codec", String(stream.codec || "").toUpperCase()],
    ["Profile", stream.profile || ""],
    ["Channels", channels],
    ["Sample rate", stream.sample_rate ? `${(stream.sample_rate / 1000).toFixed(1)} kHz` : ""],
    ["Bitrate", formatBitrate(stream.bitrate || 0)],
  ];
}

/** Seconds buffered ahead of the playhead. */
export function bufferAheadSec(video: {
  currentTime: number;
  buffered: { length: number; start(i: number): number; end(i: number): number };
}): number {
  const now = Number(video.currentTime) || 0;
  const ranges = video.buffered;
  for (let i = 0; i < (ranges?.length || 0); i += 1) {
    if (ranges.start(i) <= now + 0.25 && ranges.end(i) >= now) {
      return Math.max(0, ranges.end(i) - now);
    }
  }
  return 0;
}
