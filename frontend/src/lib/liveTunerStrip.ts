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
