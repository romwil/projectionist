import assert from "node:assert/strict";
import { describe, it } from "node:test";
import {
  pickQuery,
  tasteDismissedDetail,
  tastePayload,
  thinkingPhraseAt,
  thinkingPhrases,
} from "./memberTouches.ts";

describe("member touches", () => {
  it("maps runtime and mood chips onto the quick-pick query", () => {
    assert.equal(pickQuery("any", ""), "");
    assert.equal(pickQuery("under-90", "light"), "max_runtime=90&mood=laugh");
    assert.equal(pickQuery("under-2h", "gripping"), "max_runtime=120&mood=thrill");
    assert.equal(pickQuery("any", "cosy"), "mood=cozy");
    assert.equal(pickQuery("any", "strange"), "mood=escape");
  });

  it("builds a taste signal without inventing a title", () => {
    assert.deepEqual(
      tastePayload({ title: "Sample Feature", tmdb_id: 12, media_type: "movie" }, "dismiss"),
      {
        signal_type: "dismiss",
        text: "Sample Feature",
        tmdb_id: 12,
        tvdb_id: null,
        media_type: "movie",
      },
    );
    assert.equal(tastePayload({ title: "  " }, "positive").text, "");
  });

  it("falls back to Thinking when the curator sends no phrases", () => {
    assert.deepEqual(thinkingPhrases({}), ["Thinking…"]);
    assert.deepEqual(thinkingPhrases({ typing_phrases: ["  Looking.  ", ""] }), ["Looking."]);
    assert.equal(thinkingPhraseAt(["One", "Two"], 3), "Two");
    assert.equal(thinkingPhraseAt([], 0), "Thinking…");
  });

  it("names the dismissed card by rating key and tmdb id", () => {
    assert.deepEqual(
      tasteDismissedDetail({ rating_key: "rk-1", tmdb_id: 12, title: "Sample Feature" }),
      { ratingKeys: ["rk-1"], tmdbIds: ["12"] },
    );
    assert.deepEqual(tasteDismissedDetail({ title: "Sample Feature" }), {
      ratingKeys: [],
      tmdbIds: [],
    });
  });
});
