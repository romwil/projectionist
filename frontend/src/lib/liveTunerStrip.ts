/**
 * View-model helpers for the Brand v2 Live Guide antenna tuner status strip
 * (design/boards/brand/tokens-specimens.html, Specimen C).
 *
 * The strip is strictly gated off real antenna data: when no antenna/tuners
 * are present, the strip does not render.
 */

export type LiveTunerState = "active" | "busy" | "idle" | "error";

export type LiveTunerItem = {
  id: string;
  label: string;
  state: LiveTunerState;
  detail?: string;
};

export type LiveTunerEpgSummary = {
  label: string;
  state?: "ok" | "warn" | "err";
};

export type LiveTunerStripData = {
  tuners: LiveTunerItem[];
  epg?: LiveTunerEpgSummary | null;
};

export type LiveTunerDotVariant = "ok" | "warn" | "idle" | "err";

export function hasLiveTunerStripData(
  data: LiveTunerStripData | null | undefined,
): data is LiveTunerStripData {
  return Boolean(data && Array.isArray(data.tuners) && data.tuners.length > 0);
}

export function tunerDotVariant(state: LiveTunerState): LiveTunerDotVariant {
  switch (state) {
    case "active":
      return "ok";
    case "busy":
      return "warn";
    case "error":
      return "err";
    case "idle":
    default:
      return "idle";
  }
}

export function formatLiveTunerCellText(item: LiveTunerItem): string {
  const parts = [item.label.trim(), (item.detail || "").trim()].filter(Boolean);
  return parts.join(" · ");
}

/** `GET /api/live/tuners` → `{ strip }`. `epg.until` is epoch seconds; the label is built here. */
export type LiveTunersApiStrip = {
  tuners?: { id?: unknown; label?: unknown; state?: unknown; detail?: unknown }[];
  epg?: { until?: number | null; without_guide?: number; state?: string } | null;
} | null;

const TUNER_STATES: LiveTunerState[] = ["active", "busy", "idle", "error"];

export function liveTunerEpgLabel(
  epg: { until?: number | null; without_guide?: number } | null | undefined,
  locale?: string,
): string {
  if (!epg) return "";
  const without = Number(epg.without_guide || 0);
  const until = Number(epg.until || 0);
  const parts: string[] = [];
  if (until > 0) {
    const day = new Date(until * 1000).toLocaleDateString(locale, { month: "short", day: "numeric" });
    parts.push(`Guide through ${day}`);
  } else {
    parts.push("No guide yet");
  }
  if (without > 0) parts.push(`${without} ${without === 1 ? "channel" : "channels"} without`);
  return parts.join(" · ");
}

/** Turn the server's strip into the strip's view model. Null hides it. */
export function liveTunerStripFromApi(strip: LiveTunersApiStrip, locale?: string): LiveTunerStripData | null {
  if (!strip || !Array.isArray(strip.tuners)) return null;
  const tuners: LiveTunerItem[] = strip.tuners
    .map((t, i) => ({
      id: String(t?.id || `tuner-${i}`),
      label: String(t?.label || "Tuner"),
      state: (TUNER_STATES.includes(t?.state as LiveTunerState) ? t?.state : "idle") as LiveTunerState,
      detail: t?.detail ? String(t.detail) : undefined,
    }));
  if (!tuners.length) return null;
  const epgState = strip.epg?.state === "warn" ? "warn" : strip.epg?.state === "err" ? "err" : "ok";
  const label = liveTunerEpgLabel(strip.epg, locale);
  return { tuners, epg: label ? { label, state: epgState } : null };
}
