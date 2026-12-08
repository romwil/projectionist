import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { MemoryRouter } from "react-router-dom";
import TitleEpisodes from "../components/title/TitleEpisodes.tsx";
import {
  applySeasonsWatchedState,
  formatEpisodeCode,
  formatSeasonLabel,
  formatShowBytes,
  normalizeShowSeasonsPayload,
  showSeasonsSummaryLine,
} from "./showSeasons.ts";
import { getToasts, resetToasts, toast } from "./toast.ts";

describe("showSeasons helpers", () => {
  it("formats episode codes and season labels", () => {
    assert.equal(formatEpisodeCode(1, 2), "S01E02");
    assert.equal(formatSeasonLabel(0), "Specials");
    assert.equal(formatSeasonLabel(3), "Season 3");
    assert.equal(formatSeasonLabel(null), "Specials");
  });

  it("normalizes seasons payload, preserves season_rating_key, and builds summary line", () => {
    const data = normalizeShowSeasonsPayload({
      show_id: 9,
      show_title: "Harbor Light",
      total_seasons: 1,
      total_episodes: 2,
      file_size_bytes: 1024 ** 3,
      seasons: [
        {
          season_number: 1,
          season_rating_key: "season-1-rk",
          episode_count: 2,
          watched_count: 1,
          file_size_bytes: 1024 ** 3,
          episodes: [
            {
              id: 1,
              rating_key: "ep-1",
              season_rating_key: "season-1-rk",
              season_number: 1,
              episode_number: 1,
              title: "First Watch",
              view_count: 1,
              file_size: 500,
            },
            {
              id: 2,
              rating_key: "ep-2",
              season_rating_key: "season-1-rk",
              season_number: 1,
              episode_number: 2,
              title: "Fog Bell",
              view_count: 0,
              file_size: 500,
            },
          ],
        },
      ],
    });
    assert.equal(data.seasons[0].season_rating_key, "season-1-rk");
    assert.equal(data.seasons[0].episodes.length, 2);
    assert.equal(data.seasons[0].episodes[1].unwatched, true);
    assert.equal(showSeasonsSummaryLine(data), "1 season · 2 episodes · 1.0 GB");
    assert.equal(formatShowBytes(0), "");
  });

  it("applies optimistic watched state and computes exact undo keys", () => {
    const initial = [
      {
        season_number: 1,
        season_rating_key: "s1",
        episode_count: 2,
        watched_count: 1,
        episodes: [
          {
            id: 1,
            rating_key: "ep-1",
            season_number: 1,
            episode_number: 1,
            title: "First Watch",
            runtime_minutes: 44,
            view_count: 1,
            unwatched: false,
          },
          {
            id: 2,
            rating_key: "ep-2",
            season_number: 1,
            episode_number: 2,
            title: "Fog Bell",
            runtime_minutes: 44,
            view_count: 0,
            unwatched: true,
            progress_pct: 40,
            remaining_ms: 1200000,
          },
        ],
      },
    ];

    // Marking whole season watched only records ep-2 as changed (ep-1 was already watched).
    const marked = applySeasonsWatchedState(initial, ["ep-1", "ep-2"], true);
    assert.deepEqual(marked.changedKeys, ["ep-2"]);
    assert.equal(marked.watchedEpisodes, 2);
    assert.equal(marked.seasons[0].watched_count, 2);
    assert.equal(marked.seasons[0].episodes[1].unwatched, false);
    assert.equal(marked.seasons[0].episodes[1].progress_pct, 0);

    // Undoing with changedKeys restores ep-2 while leaving ep-1 watched.
    const undone = applySeasonsWatchedState(marked.seasons, marked.changedKeys, false);
    assert.equal(undone.watchedEpisodes, 1);
    assert.equal(undone.seasons[0].watched_count, 1);
    assert.equal(undone.seasons[0].episodes[0].unwatched, false);
    assert.equal(undone.seasons[0].episodes[1].unwatched, true);
  });

  it("renders episode watched toggle, dimmed watched row, season header menu, and undo toast", () => {
    resetToasts();
    const seasons = [
      {
        season_number: 1,
        season_rating_key: "s1",
        episode_count: 2,
        watched_count: 1,
        episodes: [
          {
            id: 1,
            rating_key: "ep-1",
            season_number: 1,
            episode_number: 1,
            title: "First Watch",
            runtime_minutes: 44,
            view_count: 1,
            unwatched: false,
          },
          {
            id: 2,
            rating_key: "ep-2",
            season_number: 1,
            episode_number: 2,
            title: "Fog Bell",
            runtime_minutes: 44,
            view_count: 0,
            unwatched: true,
          },
        ],
      },
    ];

    const html = renderToStaticMarkup(
      createElement(
        MemoryRouter,
        null,
        createElement(TitleEpisodes, {
          seasons,
          activeSeason: 1,
          onSelectSeason() {},
          loading: false,
          error: "",
          onToggleEpisodeWatched() {},
          onMarkSeasonWatched() {},
        }),
      ),
    );

    assert.match(html, /data-testid="td-season-header"/);
    assert.match(html, /2 episodes · 1 of 2 watched/);
    assert.match(html, /data-testid="td-season-menu-trigger"/);
    assert.match(html, /td-episode-row is-watched/);
    assert.match(html, /data-testid="td-episode-watched-toggle-1-1"/);
    assert.match(html, /aria-pressed="true"/);
    assert.match(html, /data-testid="td-episode-watched-toggle-1-2"/);
    assert.match(html, /aria-pressed="false"/);

    // Undo toast callback restores state cleanly.
    let current = applySeasonsWatchedState(seasons, ["ep-1", "ep-2"], true);
    toast({
      tone: "success",
      text: "Season 1 marked watched",
      actionLabel: "Undo",
      onAction: () => {
        current = applySeasonsWatchedState(current.seasons, current.changedKeys, false);
      },
    });
    const activeToast = getToasts()[0];
    assert.equal(activeToast.text, "Season 1 marked watched");
    assert.equal(activeToast.actionLabel, "Undo");
    activeToast.onAction?.();
    assert.equal(current.watchedEpisodes, 1);
    resetToasts();
  });
});
