import { useEffect, useState } from "react";
import { getWatchSummary } from "../api/client.js";
import {
  completionConfidenceLabel,
  completionExplanation,
  formatTrackedDate,
  lastWatchedLabel,
  normalizeWatchSummary,
  sittingsObservedLabel,
  watchedTimesLabel,
} from "../lib/watchTracker.js";

/** Props for WatchHistoryTimeline. `any` = API/handler bags until Wave 4 client generics. */
type WatchHistoryTimelineProps = {
  ratingKey?: any;
  plexPlayedEventCount?: number;
};

export default function WatchHistoryTimeline({ ratingKey, plexPlayedEventCount = 0 }: WatchHistoryTimelineProps) {
  const [summary, setSummary] = useState<any | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    if (!ratingKey) return undefined;
    let cancelled = false;
    getWatchSummary(ratingKey)
      .then((payload) => {
        if (!cancelled) {
          setError("");
          setSummary(
            normalizeWatchSummary({
              ...payload,
              plex_played_event_count: plexPlayedEventCount,
            }),
          );
        }
      })
      .catch((err) => {
        if (!cancelled) setError(err?.message || "Watch history is unavailable.");
      });
    return () => {
      cancelled = true;
    };
  }, [ratingKey, plexPlayedEventCount]);

  if (!ratingKey) return null;

  const watchedLabel = summary ? watchedTimesLabel(summary.tracked_completions) : "";
  const sittingsLabel = summary ? sittingsObservedLabel(summary.sittings_observed) : "";
  const timeline: any[] = summary?.timeline || [];
  const headline = [watchedLabel || "Not watched yet", lastWatchedLabel(timeline)].filter(Boolean).join(" · ");

  // Nothing to open: one plain line.
  if (error || !summary || !summary.hasCoverage) {
    return (
      <section className="title-detail-section watch-history" data-testid="watch-history">
        <h2 className="title-detail-section-label">Your watch history</h2>
        {error ? (
          <p className="status status-secondary">{error}</p>
        ) : !summary ? (
          <p className="status status-secondary">Loading…</p>
        ) : (
          <p data-testid="watch-history-fallback">{summary.fallbackLabel}</p>
        )}
      </section>
    );
  }

  return (
    <details className="title-detail-section watch-history" data-testid="watch-history">
      <summary className="watch-history-head">
        <h2 className="title-detail-section-label">Your watch history</h2>
        <span className="watch-history-summary" data-testid="watch-history-summary">
          {headline}
        </span>
      </summary>
      {timeline.length ? (
        <ul className="watch-history-timeline">
          {timeline.map((completion: any, index: number) => (
            <li key={`${completion.completed_at_ms || "unknown"}-${index}`}>
              <span className="watch-history-date">{formatTrackedDate(completion.completed_at_ms)}</span>
              <details>
                <summary className={`watch-confidence is-${completion.confidence || "unknown"}`}>
                  {completionConfidenceLabel(completion.confidence)}
                </summary>
                <p>{completionExplanation(completion)}</p>
              </details>
            </li>
          ))}
        </ul>
      ) : null}
      {sittingsLabel ? <p className="watch-history-note">{sittingsLabel}</p> : null}
    </details>
  );
}
