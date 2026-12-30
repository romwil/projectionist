import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { describe, it } from "node:test";

import {
  completionConfidenceLabel,
  completionExplanation,
  episodeHistorySummary,
  lastWatchedLabel,
  normalizeWatchSummary,
  sittingsObservedLabel,
  trackedCompletionCardLabel,
} from "./watchTracker.ts";

describe("watch tracker presentation", () => {
  it("says when the newest viewing was, whatever the order", () => {
    const at = (day) => ({ completed_at_ms: new Date(2026, 0, day, 12).getTime() });
    assert.equal(lastWatchedLabel([]), "");
    assert.match(lastWatchedLabel([at(5)]), /5/);
    assert.match(lastWatchedLabel([at(5), at(20), at(9)]), /^last on .*20/);
  });

  it("keeps no-coverage summaries on the labeled Plex fallback", () => {
    const summary = normalizeWatchSummary({
      tracker_coverage: "none",
      plex_played_event_count: 3,
    });

    assert.equal(summary.hasCoverage, false);
    assert.equal(summary.fallbackLabel, "Plex marked played 3 times");
    assert.equal(trackedCompletionCardLabel(summary), "");
  });

  it("labels empty no-coverage summaries as None", () => {
    const summary = normalizeWatchSummary({
      tracker_coverage: "none",
      plex_played_event_count: 0,
    });

    assert.equal(summary.hasCoverage, false);
    assert.equal(summary.fallbackLabel, "None");
  });

  it("uses honest tracked-completion and confidence vocabulary", () => {
    const summary = normalizeWatchSummary({
      tracker_coverage: "partial",
      tracked_completions: 2,
      logical_viewings: 2,
      sittings_observed: 4,
      completion_confidence: { certain: 1, likely: 0, plex_event_only: 1 },
      completion_timeline: [
        {
          completed_at_ms: 1_704_067_800_000,
          confidence: "plex_event_only",
          basis: "unique_played_event",
        },
      ],
    });

    assert.equal(trackedCompletionCardLabel(summary), "Watched 2 times");
    assert.equal(sittingsObservedLabel(summary.sittings_observed), "4 sittings observed");
    assert.equal(sittingsObservedLabel(1), "1 sitting observed");
    assert.equal(sittingsObservedLabel(0), "");
    assert.equal(
      episodeHistorySummary({
        unique_episodes_completed: 4,
        total_episode_completions: 5,
        repeat_episode_completions: 1,
      }),
      "4 episodes watched · 1 watched again",
    );
    assert.doesNotMatch(episodeHistorySummary({
      unique_episodes_completed: 4,
      total_episode_completions: 5,
      repeat_episode_completions: 1,
    }), /tracked|repeat episode/i);
    assert.equal(completionConfidenceLabel("certain"), "Certain");
    assert.equal(completionConfidenceLabel("plex_event_only"), "Plex played event");
    assert.match(completionExplanation(summary.timeline[0]), /does not prove uninterrupted/);
  });

  it("wires title, show, episode, and card surfaces", () => {
    const src = dirname(fileURLToPath(import.meta.url));
    const components = join(src, "..", "components");
    const detail = readFileSync(join(components, "TitleDetailContent.tsx"), "utf8");
    const seasons = readFileSync(join(components, "ShowSeasonsPanel.tsx"), "utf8");
    const card = readFileSync(join(components, "TitleCard.tsx"), "utf8");
    const timeline = readFileSync(join(components, "WatchHistoryTimeline.tsx"), "utf8");

    assert.match(detail, /WatchHistoryTimeline/);
    assert.match(seasons, /getShowWatchSummary/);
    assert.match(seasons, /episode_completions/);
    assert.match(seasons, /episodeHistorySummary/);
    assert.doesNotMatch(seasons, /tracked completion/i);
    assert.doesNotMatch(seasons, /repeat episode completion/i);
    assert.doesNotMatch(seasons, /episode-first/);
    assert.match(card, /trackedCompletionCardLabel/);
    assert.doesNotMatch(timeline, /tracked completion/i);
    // Closed by default: a <details> that never sets "open".
    assert.match(timeline, /<details className="title-detail-section watch-history"/);
    assert.doesNotMatch(timeline, /\sopen[=>\s]/);
    assert.match(timeline, /completionConfidenceLabel/);
    assert.match(timeline, /completionExplanation/);
    assert.match(timeline, /sittingsObservedLabel/);
    assert.match(timeline, /Your watch history/);
  });
});
