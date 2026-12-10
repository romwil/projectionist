import type { LiveSourceCounts, LiveSourceFilter as Filter } from "../../lib/liveSources";

type Props = {
  value: Filter;
  counts: LiveSourceCounts;
  onChange: (value: Filter) => void;
};

const OPTIONS: { value: Filter; label: string; icon: string; aria: string; testId: string }[] = [
  { value: "all", label: "All", icon: "", aria: "All channels", testId: "live-source-filter-all" },
  {
    value: "projectionist",
    label: "Projectionist",
    icon: "live_tv",
    aria: "Projectionist channels",
    testId: "live-source-filter-projectionist",
  },
  {
    value: "ota",
    label: "Antenna",
    icon: "settings_input_antenna",
    aria: "Antenna channels",
    testId: "live-source-filter-ota",
  },
];

/** design/boards/live-antenna: `.lg-src` segmented filter (phone: icon + count only). */
export default function LiveSourceFilter({ value, counts, onChange }: Props) {
  return (
    <div
      className="live-src-filter"
      role="group"
      aria-label="Show channels from"
      data-testid="live-source-filter"
    >
      {OPTIONS.map((option) => {
        const count = counts[option.value];
        const on = value === option.value;
        return (
          <button
            key={option.value}
            type="button"
            className={on ? "is-on" : ""}
            aria-pressed={on}
            aria-label={`${option.aria}, ${count}`}
            data-testid={option.testId}
            onClick={() => onChange(option.value)}
          >
            {option.icon ? (
              <span className="material-symbols-outlined live-src-icon" aria-hidden="true">
                {option.icon}
              </span>
            ) : null}
            <span className={`live-src-label${option.icon ? " has-icon" : ""}`}>{option.label}</span>
            <i>{count}</i>
          </button>
        );
      })}
    </div>
  );
}

/** The row's source glyph: part of the row header's accessible name. */
export function LiveSourceIcon({ source, className = "" }: { source?: string; className?: string }) {
  const ota = source === "ota";
  return (
    <span
      className={`material-symbols-outlined live-src-row-icon ${className}`.trim()}
      role="img"
      aria-label={ota ? "Antenna channel" : "Projectionist channel"}
      data-testid="live-row-source-icon"
      data-source={ota ? "ota" : "projectionist"}
    >
      {ota ? "settings_input_antenna" : "live_tv"}
    </span>
  );
}
