import {
  formatLiveTunerCellText,
  hasLiveTunerStripData,
  tunerDotVariant,
  type LiveTunerStripData,
} from "../../lib/liveTunerStrip";

export type LiveTunerStripProps = {
  /** Real antenna tuner telemetry; when absent or empty, the strip stays hidden. */
  data?: LiveTunerStripData | null;
};

/**
 * Brand v2 antenna tuner / EPG status strip rendered under the Live Guide grid
 * only when real antenna tuner data is present (Specimen C).
 */
export default function LiveTunerStrip({ data = null }: LiveTunerStripProps) {
  if (!hasLiveTunerStripData(data)) return null;

  return (
    <div
      className="live-tuner-strip"
      role="status"
      aria-label="Antenna tuners"
      data-testid="live-tuner-strip"
    >
      {data.tuners.map((tuner) => {
        const variant = tunerDotVariant(tuner.state);
        return (
          <div
            key={tuner.id}
            className="live-tuner-cell"
            data-testid="live-tuner-cell"
            data-state={tuner.state}
          >
            <span
              className={`live-tuner-dot is-${variant}`}
              aria-hidden="true"
            />
            <span className="live-tuner-text">
              {formatLiveTunerCellText(tuner)}
            </span>
          </div>
        );
      })}
      {data.epg?.label ? (
        <div
          className="live-tuner-cell live-tuner-cell--epg"
          data-testid="live-tuner-epg"
        >
          <span
            className={`live-tuner-dot is-${data.epg.state || "ok"}`}
            aria-hidden="true"
          />
          <span className="live-tuner-text">{data.epg.label}</span>
        </div>
      ) : null}
    </div>
  );
}
