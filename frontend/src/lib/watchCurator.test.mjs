import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { serializeCuratorContext } from "./curatorPanel.ts";
import {
  buildWatchCuratorContext,
  formatWatchCuratorContextPill,
  isWatchCuratorSheetViewport,
  isWatchTitleLinkHref,
  resolveWatchTitleLinkAction,
  watchCuratorPlaybackDecision,
  watchCuratorPlayheadMinute,
  watchCuratorSuggestions,
} from "./watchCurator.ts";

describe("watchCurator helpers", () => {
  it("classifies phone / narrow viewports as bottom sheet and desktop as side panel", () => {
    assert.equal(isWatchCuratorSheetViewport(390, 844), true);
    assert.equal(isWatchCuratorSheetViewport(680, 900), true);
    assert.equal(isWatchCuratorSheetViewport(844, 390), true);
    assert.equal(isWatchCuratorSheetViewport(681, 900), false);
    assert.equal(isWatchCuratorSheetViewport(1440, 810), false);
    assert.equal(isWatchCuratorSheetViewport(1280, 720), false);
  });

  it("computes whole playhead minutes safely", () => {
    assert.equal(watchCuratorPlayheadMinute(0), 0);
    assert.equal(watchCuratorPlayheadMinute(59_999), 0);
    assert.equal(watchCuratorPlayheadMinute(60_000), 1);
    assert.equal(watchCuratorPlayheadMinute(2_530_000), 42);
    assert.equal(watchCuratorPlayheadMinute(-500), 0);
    assert.equal(watchCuratorPlayheadMinute(null), 0);
  });

  it("builds movie and episode contexts with playhead seconds", () => {
    const movieCtx = buildWatchCuratorContext(
      {
        rating_key: "rk-42",
        media_type: "movie",
        title: "Sample Noir Feature",
        year: 1949,
      },
      2_530_400,
    );
    assert.deepEqual(movieCtx, {
      type: "title",
      id: "rk-42",
      title: "Sample Noir Feature",
      year: 1949,
      position_s: 2530,
    });
    assert.deepEqual(serializeCuratorContext(movieCtx), {
      type: "title",
      id: "rk-42",
      title: "Sample Noir Feature (1949)",
      position_s: 2530,
    });

    const episodeCtx = buildWatchCuratorContext(
      {
        rating_key: "rk-ep-5",
        media_type: "episode",
        show_title: "Sample Series",
        season: 2,
        episode: 5,
        title: "The Harbor",
      },
      42_900,
    );
    assert.deepEqual(episodeCtx, {
      type: "episode",
      id: "rk-ep-5",
      title: "Sample Series · S2 E5 · The Harbor",
      year: undefined,
      position_s: 42,
    });

    assert.equal(buildWatchCuratorContext(null, 10_000), null);
    assert.equal(buildWatchCuratorContext({ rating_key: "  " }, 10_000), null);
  });

  it("formats the context pill with title and formatted playhead clock", () => {
    const movieCtx = buildWatchCuratorContext(
      { rating_key: "rk-42", media_type: "movie", title: "Sample Feature", year: 1949 },
      2_530_000,
    );
    assert.equal(
      formatWatchCuratorContextPill(movieCtx, 2_530_000),
      "Sample Feature (1949) · 42:10",
    );
    assert.equal(
      formatWatchCuratorContextPill(movieCtx, 3_922_000),
      "Sample Feature (1949) · 1:05:22",
    );

    const episodeCtx = buildWatchCuratorContext(
      {
        rating_key: "rk-ep-5",
        media_type: "episode",
        show_title: "Sample Series",
        season: 2,
        episode: 5,
        title: "The Harbor",
      },
      42_000,
    );
    assert.equal(
      formatWatchCuratorContextPill(episodeCtx, 42_000),
      "Sample Series · S2 E5 · The Harbor · 0:42",
    );
  });

  it("chooses Watch starter prompts and prefers assistant suggested replies", () => {
    assert.deepEqual(watchCuratorSuggestions({ type: "title", id: "rk-1" }, []), [
      "Who's in this scene?",
      "Who directed this?",
      "More like this",
    ]);
    assert.deepEqual(watchCuratorSuggestions({ type: "episode", id: "rk-2" }, []), [
      "Who's in this scene?",
      "Recap before this",
      "More like this",
    ]);

    const followUps = watchCuratorSuggestions({ type: "title", id: "rk-1" }, [
      {
        id: "m1",
        role: "assistant",
        blocks: [
          { type: "text", content: "That actor also led a later thriller." },
          {
            type: "suggested_replies",
            payload: { replies: ["Show their other films", "Any in my library?"] },
          },
        ],
      },
    ]);
    assert.deepEqual(followUps, ["Show their other films", "Any in my library?"]);
  });

  it("classifies title/library links and decides new-tab vs phone confirmation", () => {
    assert.equal(isWatchTitleLinkHref("/title/movie/42"), true);
    assert.equal(isWatchTitleLinkHref("/title/show/19?id_type=rating_key"), true);
    assert.equal(isWatchTitleLinkHref("/title/episode/rk-5"), true);
    assert.equal(isWatchTitleLinkHref("/library/rk-5"), true);
    assert.equal(isWatchTitleLinkHref("/watch/rk-5"), true);
    assert.equal(isWatchTitleLinkHref("//evil.example/title/movie/1"), false);
    assert.equal(isWatchTitleLinkHref("https://example.com"), false);
    assert.equal(isWatchTitleLinkHref("/settings"), false);

    assert.equal(resolveWatchTitleLinkAction("/title/movie/42", false), "new-tab");
    assert.equal(resolveWatchTitleLinkAction("/library/rk-5", false), "new-tab");
    assert.equal(resolveWatchTitleLinkAction("/title/movie/42", true), "confirm");
    assert.equal(resolveWatchTitleLinkAction("/library/rk-5", true), "confirm");
    assert.equal(resolveWatchTitleLinkAction("https://example.com", false), "default");
    assert.equal(resolveWatchTitleLinkAction("https://example.com", true), "default");
  });

  it("keeps desktop playback running and pauses/resumes phone playback", () => {
    assert.deepEqual(
      watchCuratorPlaybackDecision({ opening: true, isSheet: false, wasPlaying: true }),
      { action: "keep", rememberPlaying: false },
    );
    assert.deepEqual(
      watchCuratorPlaybackDecision({ opening: true, isSheet: true, wasPlaying: true }),
      { action: "pause", rememberPlaying: true },
    );
    assert.deepEqual(
      watchCuratorPlaybackDecision({ opening: true, isSheet: true, wasPlaying: false }),
      { action: "keep", rememberPlaying: false },
    );
    assert.deepEqual(
      watchCuratorPlaybackDecision({ opening: false, isSheet: true, wasPlaying: true }),
      { action: "resume", rememberPlaying: false },
    );
    assert.deepEqual(
      watchCuratorPlaybackDecision({ opening: false, isSheet: false, wasPlaying: false }),
      { action: "keep", rememberPlaying: false },
    );
  });
});
