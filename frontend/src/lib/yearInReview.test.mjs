import { describe, it } from "node:test";
import assert from "node:assert/strict";
import {
  buildCardShareData,
  chapterDurationMs,
  clampCardIndex,
  detectSwipeDirection,
  formatCardShareFilename,
  getAvailableYirCardIds,
  monthBarPercents,
  nextChapterIndex,
  posterPreviewCount,
  prevChapterIndex,
  recapIsReady,
  recapShareText,
  resolveYearInReviewYear,
  runConfirmedYirGenerate,
  shareCardText,
  shouldAutoAdvance,
  visiblePosters,
  yirPath,
  yirPathFromGenerateResult,
  YIR_BINGE_POSTER_PREVIEW_DEFAULT,
  YIR_CARD_IDS,
  YIR_DEFAULT_DURATION_MS,
  YIR_POSTER_PREVIEW_DEFAULT,
  YIR_SELF_GENERATE_PAYLOAD,
} from "./yearInReview.ts";

describe("yearInReview helpers", () => {
  it("uses chapter duration when valid", () => {
    assert.equal(chapterDurationMs([{ duration_ms: 7000 }], 0), 7000);
    assert.equal(chapterDurationMs([{ duration_ms: 500 }], 0), YIR_DEFAULT_DURATION_MS);
  });

  it("advances and retreats chapter indexes safely", () => {
    assert.equal(nextChapterIndex(0, 3), 1);
    assert.equal(nextChapterIndex(2, 3), 2);
    assert.equal(prevChapterIndex(0, 3), 0);
    assert.equal(prevChapterIndex(2, 3), 1);
  });

  it("builds share text and respects pause / reduced motion", () => {
    assert.match(shareCardText({ title: "Hello", body: "World" }, 2025), /2025/);
    assert.equal(shouldAutoAdvance({ paused: false, prefersReducedMotion: false }), true);
    assert.equal(shouldAutoAdvance({ paused: true, prefersReducedMotion: false }), false);
    assert.equal(shouldAutoAdvance({ paused: false, prefersReducedMotion: true }), false);
    assert.equal(yirPath(2024), "/year-in-review/2024");
  });

  it("builds recap share text and month bar percents", () => {
    const recap = {
      headline: "Horror movies. Drama TV. That was your year.",
      hero: [{ value: "47", label: "movies finished" }],
      movie_genre: { name: "Horror" },
      tv_genre: { name: "Drama" },
      monthly_counts: { 6: 10, 7: 5 },
    };
    const text = recapShareText(recap, 2026);
    assert.match(text, /Horror movies/);
    assert.match(text, /47 movies finished/);
    assert.match(text, /Movies: Horror/);
    const bars = monthBarPercents(recap.monthly_counts);
    assert.equal(bars.length, 12);
    assert.equal(bars[5], 1);
    assert.equal(bars[6], 0.5);
    assert.equal(recapIsReady({ status: "ready", recap }), true);
    assert.equal(recapIsReady({ status: "tease", recap }), false);
    assert.equal(
      yirPathFromGenerateResult({ year: 2026, status: "ready", path: "/year-in-review/2026" }),
      "/year-in-review/2026",
    );
    assert.equal(yirPathFromGenerateResult({ year: 2026, status: "empty" }), null);
    assert.equal(yirPathFromGenerateResult({ year: 2026, status: "empty", path: null }), null);
    assert.equal(
      yirPathFromGenerateResult({ year: 2026, status: "tease", delivered: 1 }),
      "/year-in-review/2026",
    );
    assert.equal(yirPathFromGenerateResult({ year: 2026 }), null);
  });

  it("expands poster strips beyond the preview count", () => {
    assert.equal(posterPreviewCount({ kind: "tv_depth" }), YIR_BINGE_POSTER_PREVIEW_DEFAULT);
    assert.equal(posterPreviewCount({ posters_preview: 8 }), 8);
    assert.equal(posterPreviewCount({ kind: "top_movies" }), YIR_POSTER_PREVIEW_DEFAULT);
    const posters = Array.from({ length: 7 }, (_, i) => ({ title: `T${i}` }));
    assert.equal(visiblePosters(posters, 4, false).length, 4);
    assert.equal(visiblePosters(posters, 4, true).length, 7);
    assert.equal(visiblePosters(posters, 6, false).length, 6);
  });

  it("runs generateYearInReview only after confirm", async () => {
    const calls = [];
    const generate = async (payload) => {
      calls.push(payload);
      return { ok: true };
    };
    assert.equal(await runConfirmedYirGenerate({ confirmed: false, generate }), null);
    assert.deepEqual(calls, []);
    const snap = await runConfirmedYirGenerate({ confirmed: true, generate });
    assert.deepEqual(calls, [YIR_SELF_GENERATE_PAYLOAD]);
    assert.deepEqual(snap, { ok: true });
  });

  it("resolves default year before and on/after December 1", () => {
    assert.equal(resolveYearInReviewYear(undefined, new Date("2026-10-15T12:00:00Z")), 2025);
    assert.equal(resolveYearInReviewYear(undefined, new Date("2026-12-01T00:00:00Z")), 2026);
    assert.equal(resolveYearInReviewYear("2024", new Date("2026-12-05T00:00:00Z")), 2024);
    assert.equal(resolveYearInReviewYear("1990"), null);
    assert.equal(resolveYearInReviewYear("not-a-year"), null);
  });

  it("clamps card index and detects horizontal swipes", () => {
    assert.equal(YIR_CARD_IDS.length, 6);
    assert.equal(clampCardIndex(-2), 0);
    assert.equal(clampCardIndex(99), 5);
    assert.equal(clampCardIndex(3), 3);
    assert.equal(detectSwipeDirection(-72, 10), "next");
    assert.equal(detectSwipeDirection(72, -12), "prev");
    assert.equal(detectSwipeDirection(-20, 4), null);
    assert.equal(detectSwipeDirection(-60, 70), null);
    assert.equal(formatCardShareFilename(2026, 0), "projectionist-year-in-review-2026-card-1.png");
    assert.equal(formatCardShareFilename(2026, 5), "projectionist-year-in-review-2026-card-6.png");
  });

  it("builds privacy-safe share data for all six cards", () => {
    const cards = {
      overview: {
        hours_label: "412",
        headline_accent: "mostly after dark.",
        titles_finished: 168,
        favorite_year_label: "1953",
        live_nights: 31,
        curator_quote: "A memorable year.",
        curator_name: "The Professor",
      },
      top_titles: {
        headline: "Top titles",
        headline_accent: "the standouts on your screen.",
        items: [{ title: "Solar Drift" }],
        total_movies: 40,
        total_episodes: 128,
        total_shows: 9,
        rewatch_count: 3,
      },
      genre_shift: {
        top_genre: "Noir",
        top_genre_count: 24,
        previous_top_genre: "Drama",
        genre_change: "up from #4 last year",
        genres: [{ name: "Noir", share_pct: 38 }],
      },
      live_nights: {
        live_nights: 31,
        live_hours: 44.5,
        top_channel: "Late Night",
        headline_accent: "tuned in together.",
        note: "31 nights on Live.",
      },
      household_together: {
        household_hours: 980,
        household_titles_count: 412,
        together_nights: 19,
        active_members_count: 3,
        note: "Combined totals only; individual titles stay private.",
      },
      next_year: {
        headline: "Next year, try…",
        headline_accent: "waiting on your shelf.",
        recommendations: [{ title: "Paper Lanterns", year: 2022 }],
      },
    };

    const overviewShare = buildCardShareData("overview", cards, 2026, "Alex");
    assert.equal(overviewShare.stats.length, 4);
    assert.equal(overviewShare.stats[0].label, "Hours");
    assert.equal(overviewShare.attribution, "— The Professor");

    const hhShare = buildCardShareData("household_together", cards, 2026, "Alex");
    assert.equal(hhShare.cardIndex, 4);
    assert.equal(hhShare.stats[0].value, "980");
    assert.equal(JSON.stringify(hhShare).includes("Solar Drift"), false);
  });

  it("leaves out Live numbers nobody has", () => {
    const labels = (id, cards) => buildCardShareData(id, cards, 2026, "Alex").stats.map((s) => s.label);
    const quiet = { overview: { hours_label: "12", live_nights: 0 }, live_nights: { live_nights: 1, live_hours: 0 } };
    assert.equal(labels("overview", quiet).includes("Live nights"), false);
    assert.deepEqual(labels("live_nights", quiet), ["Live nights", "Top channel"]);
    assert.equal(buildCardShareData("live_nights", quiet, 2026, "Alex").headline, "1 night,");
  });

  it("skips missing or empty cards via getAvailableYirCardIds", () => {
    const partial = {
      overview: { hours_label: "120" },
      top_titles: { items: [{ title: "Midnight Harbor" }] },
      genre_shift: { genres: [] },
      live_nights: { live_nights: 0, live_hours: 0 },
      household_together: null,
      next_year: { recommendations: [{ title: "Paper Lanterns" }] },
    };
    assert.deepEqual(getAvailableYirCardIds(partial), ["overview", "top_titles", "next_year"]);
    assert.deepEqual(getAvailableYirCardIds(null), []);
  });
});
