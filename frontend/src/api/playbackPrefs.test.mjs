import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { defaultPlaybackPrefs, normalizePlaybackPrefs } from "./playbackPrefs.ts";

describe("playbackPrefs", () => {
  it("defaults autoplay_next to true for adults and false for Youth", () => {
    const adult = defaultPlaybackPrefs(false);
    assert.equal(adult.autoplay_next, true);
    assert.equal(adult.autoplay_countdown_s, 8);
    assert.equal(adult.subtitles_default, false);
    assert.equal(adult.subtitle_language, "en");
    assert.equal(adult.subtitle_position, "bottom");
    assert.equal(adult.subtitle_size, "medium");
    assert.equal(adult.subtitle_color, "white");
    assert.equal(adult.subtitle_background, "box");
    assert.equal(adult.audio_language, "original");
    assert.equal(adult.still_watching_after, 3);
    assert.equal(adult.default_quality, "auto");

    const youth = defaultPlaybackPrefs(true);
    assert.equal(youth.autoplay_next, false);
    assert.equal(youth.autoplay_countdown_s, 8);
    assert.equal(youth.default_quality, "auto");
  });

  it("normalizes partial server objects and rejects invalid enum values", () => {
    const clean = normalizePlaybackPrefs(
      {
        subtitles_default: true,
        subtitle_language: "ja",
        subtitle_position: "top",
        subtitle_size: "large",
        subtitle_color: "yellow",
        subtitle_background: "outline",
        audio_language: "ja",
        autoplay_next: false,
        autoplay_countdown_s: 15,
        still_watching_after: 5,
        default_quality: "1080p",
      },
      false,
    );
    assert.deepEqual(clean, {
      subtitles_default: true,
      subtitle_language: "ja",
      subtitle_position: "top",
      subtitle_size: "large",
      subtitle_color: "yellow",
      subtitle_background: "outline",
      audio_language: "ja",
      autoplay_next: false,
      autoplay_countdown_s: 15,
      still_watching_after: 5,
      default_quality: "1080p",
    });

    const fallback = normalizePlaybackPrefs(
      {
        subtitle_language: "bad-code!",
        subtitle_position: "middle",
        subtitle_size: "huge",
        subtitle_color: "purple",
        subtitle_background: "glow",
        audio_language: "123",
        autoplay_countdown_s: 10,
        still_watching_after: 99,
        default_quality: "999p",
      },
      true,
    );
    assert.deepEqual(fallback, defaultPlaybackPrefs(true));
  });
});
