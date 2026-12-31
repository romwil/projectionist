import test from "node:test";
import assert from "node:assert/strict";
import {
  buildRediscoverCards,
  collectionTabFeedRequest,
  feedPageHasMore,
  mergeRailItems,
  newCollectionCardMeta,
  NEW_COLLECTION_PAGE,
  filterNewCollectionItems,
  formatHeroFactsLine,
  formatTonightEyebrow,
  continuingCardFor,
  mergeContinueItems,
  resolveTonightHeroSelection,
  selectTonightHeroCandidates,
} from "./exploreNew.ts";

test("formatTonightEyebrow formats weekday cleanly", () => {
  // 2026-12-03 is a Thursday
  assert.equal(formatTonightEyebrow(new Date(2026, 11, 3, 19, 0, 0)), "Tonight · Thursday");
});

test("selectTonightHeroCandidates prioritizes curated specific reasons, then first-run, then no-llm", () => {
  const curated = selectTonightHeroCandidates({
    forYou: [
      { title: "Plain Pick", tmdb_id: 1 },
      {
        title: "Harbor Watch",
        tmdb_id: 2,
        reason: {
          sentence: "You watched Salt Fog; Harbor Watch shares the coast.",
          seed_title: "Salt Fog",
        },
      },
    ],
    pickForMe: [{ title: "Signal Tower", tmdb_id: 3 }],
    recentlyAdded: [],
    llmConfigured: true,
  });
  assert.equal(curated.mode, "curated");
  assert.equal(curated.candidates[0].item.title, "Harbor Watch");
  assert.equal(curated.candidates[0].seedTitle, "Salt Fog");

  const firstRun = selectTonightHeroCandidates({
    forYou: [],
    pickForMe: [],
    recentlyAdded: [
      { title: "Quiet Pier", tmdb_id: 10, rating: 7.2 },
      { title: "Lantern Bay", tmdb_id: 11, rating: 8.6 },
    ],
    llmConfigured: true,
  });
  assert.equal(firstRun.mode, "first-run");
  assert.equal(firstRun.candidates[0].item.title, "Lantern Bay");
  assert.equal(firstRun.candidates[0].reasonSentence, "");

  const noLlm = selectTonightHeroCandidates({
    forYou: [{ title: "Harbor Watch", tmdb_id: 2, why: "Should be stripped" }],
    pickForMe: [{ title: "Signal Tower", tmdb_id: 3 }],
    recentlyAdded: [],
    llmConfigured: false,
  });
  assert.equal(noLlm.mode, "no-llm");
  assert.equal(noLlm.candidates[0].item.title, "Signal Tower");
  assert.equal(noLlm.candidates[0].reasonSentence, "");
});

test("resolveTonightHeroSelection reads hub.tonight when present and falls back when missing", () => {
  const fromHub = resolveTonightHeroSelection({
    hub: {
      tonight: {
        mode: "curated",
        items: [
          {
            item: { title: "Lantern District", tmdb_id: 3, rating_key: "rk-3" },
            reason: { sentence: "A quiet harbour after Harbor Watch.", seed_title: "Harbor Watch" },
            backdrop_url: "/lantern.jpg",
            poster_url: "/lantern-p.jpg",
            accent: "#3a2a1c",
          },
          {
            item: { title: "Quiet Pier", tmdb_id: 2, rating_key: "rk-2" },
            reason: { sentence: "", seed_title: "" },
            accent: null,
          },
        ],
      },
    },
    forYou: [
      {
        title: "Should Not Lead",
        tmdb_id: 9,
        reason: { sentence: "Local chooser.", seed_title: "X" },
      },
    ],
    pickForMe: [],
    recentlyAdded: [],
    llmConfigured: true,
  });
  assert.equal(fromHub.mode, "curated");
  assert.equal(fromHub.candidates[0].item.title, "Lantern District");
  assert.equal(fromHub.candidates[0].accent, "#3a2a1c");
  assert.equal(fromHub.candidates[0].item.backdrop_url, "/lantern.jpg");
  assert.equal(fromHub.candidates[1].item.title, "Quiet Pier");

  const capped = resolveTonightHeroSelection({
    hub: {
      tonight: {
        mode: "no-llm",
        items: Array.from({ length: 8 }, (_, i) => ({
          item: { title: `Placeholder ${i + 1}`, tmdb_id: i + 1 },
        })),
      },
    },
  });
  assert.equal(capped.candidates.length, 6);
  assert.equal(capped.mode, "no-llm");

  const fallback = resolveTonightHeroSelection({
    hub: { rails: {} },
    forYou: [
      {
        title: "Harbor Watch",
        tmdb_id: 2,
        reason: {
          sentence: "You watched Salt Fog; Harbor Watch shares the coast.",
          seed_title: "Salt Fog",
        },
      },
    ],
    pickForMe: [],
    recentlyAdded: [],
    llmConfigured: true,
  });
  assert.equal(fallback.mode, "curated");
  assert.equal(fallback.candidates[0].item.title, "Harbor Watch");
});

test("mergeContinueItems merges progress items and member new episodes with badges", () => {
  const merged = mergeContinueItems(
    [
      {
        title: "Harbor Watch",
        rating_key: "rk-1",
        view_offset_ms: 1_800_000,
        duration_ms: 5_400_000,
      },
    ],
    [
      {
        card_kind: "new_episode",
        show_title: "Signal Tower",
        episode_rating_key: "rk-ep-205",
        season_number: 2,
        episode_number: 5,
        episode_title: "Low Tide",
      },
    ],
  );
  assert.equal(merged.length, 2);
  assert.equal(merged[0].isNewEpisode, false);
  assert.equal(merged[0].progressPct, 33);
  assert.equal(merged[0].subtitle, "1:00:00 left");
  assert.equal(merged[1].isNewEpisode, true);
  assert.equal(merged[1].playRatingKey, "rk-ep-205");
  assert.equal(merged[1].subtitle, "S2 E5 · Low Tide");

  // Empty member new-episodes feed yields no New episode cards.
  const noNew = mergeContinueItems(
    [
      {
        title: "Harbor Watch",
        rating_key: "rk-1",
        view_offset_ms: 1_800_000,
        duration_ms: 5_400_000,
      },
    ],
    [],
  );
  assert.equal(noNew.length, 1);
  assert.equal(noNew[0].isNewEpisode, false);

  // New episodes alone must not replace in-progress titles; merge needs both lists.
  const episodesOnly = mergeContinueItems(
    [],
    [
      {
        card_kind: "new_episode",
        show_title: "Signal Tower",
        episode_rating_key: "rk-ep-205",
        season_number: 2,
        episode_number: 5,
        episode_title: "Low Tide",
      },
    ],
  );
  assert.equal(episodesOnly.length, 1);
  assert.equal(episodesOnly[0].isNewEpisode, true);
  const restored = mergeContinueItems(
    [
      {
        title: "Harbor Watch",
        rating_key: "rk-1",
        view_offset_ms: 1_800_000,
        duration_ms: 5_400_000,
      },
    ],
    [
      {
        card_kind: "new_episode",
        show_title: "Signal Tower",
        episode_rating_key: "rk-ep-205",
        season_number: 2,
        episode_number: 5,
        episode_title: "Low Tide",
      },
    ],
  );
  assert.equal(restored.length, 2);
  assert.equal(restored[0].isNewEpisode, false);
  assert.equal(restored[1].isNewEpisode, true);
});

test("filterNewCollectionItems supports all, movie, show, and recent_releases", () => {
  const added = [
    { title: "M1", media_type: "movie" },
    { title: "S1", media_type: "show" },
  ];
  const recent = [{ title: "R1", media_type: "movie" }];
  assert.equal(filterNewCollectionItems(added, recent, "all").length, 2);
  assert.equal(filterNewCollectionItems(added, recent, "movie").length, 1);
  assert.equal(filterNewCollectionItems(added, recent, "show").length, 1);
  assert.deepEqual(filterNewCollectionItems(added, recent, "recent_releases"), recent);
});

test("buildRediscoverCards omits empty sources", () => {
  const cards = buildRediscoverCards({
    revisit: [{ title: "Salt Fog", year: 2020, why: "A favorite from last winter." }],
    onThisDay: [],
    afterglow: [{ title: "Breakwater", year: 2018 }],
  });
  assert.equal(cards.length, 2);
  assert.equal(cards[0].kicker, "REVISIT");
  assert.equal(cards[1].kicker, "AFTERGLOW");
});

test("a Rediscover sentence shows no Markdown stars", () => {
  const [card] = buildRediscoverCards({
    afterglow: [{ title: "Breakwater", why: "You've reached 90% of **Breakwater**." }],
  });
  assert.equal(card.sentence, "You've reached 90% of Breakwater.");
});

test("formatHeroFactsLine formats facts without star icon", () => {
  assert.equal(
    formatHeroFactsLine({
      year: 2022,
      genres: ["Mystery", "Drama", "Thriller"],
      runtime_minutes: 128,
      content_rating: "PG-13",
      rating: 8.1,
    }),
    "2022 · Mystery, Drama · 2h 8m · PG-13 · TMDB 8.1",
  );
});

test("each New in the collection tab pages its own feed", () => {
  assert.deepEqual(collectionTabFeedRequest("show", 20), {
    feed: "recently-added",
    days: 30,
    mediaType: "show",
    offset: 20,
    limit: NEW_COLLECTION_PAGE,
  });
  assert.equal(collectionTabFeedRequest("movie", 0).mediaType, "movie");
  assert.equal(collectionTabFeedRequest("all", 0).mediaType, undefined);
  assert.deepEqual(collectionTabFeedRequest("recent_releases", 0), {
    feed: "recent-releases",
    days: 90,
    offset: 0,
    limit: NEW_COLLECTION_PAGE,
  });
});

test("mergeRailItems appends only new titles, in order", () => {
  const a = [{ rating_key: "1" }, { rating_key: "2" }];
  const b = [{ rating_key: "2" }, { rating_key: "3" }];
  assert.deepEqual(
    mergeRailItems(a, b).map((i) => i.rating_key),
    ["1", "2", "3"],
  );
});

test("feedPageHasMore reads has_more, then total", () => {
  assert.equal(feedPageHasMore({ has_more: false, items: [1] }, 0), false);
  assert.equal(feedPageHasMore({ total: 25, items: new Array(20) }, 0), true);
  assert.equal(feedPageHasMore({ total: 25, items: new Array(5) }, 20), false);
});

test("newCollectionCardMeta classifies single episode, multi-episode batch, and movie/new show", () => {
  assert.deepEqual(
    newCollectionCardMeta({
      media_type: "show",
      title: "Only Murders",
      year: 2021,
      recent_arrival_kind: "episode",
      episode_rating_key: "ep-603",
      episode_label: "S6E3 · The Hothouse Flower",
      new_episode_count: 1,
    }),
    {
      subtitle: "S6E3 · The Hothouse Flower",
      episodeRatingKey: "ep-603",
      isSingleEpisode: true,
    },
  );
  assert.deepEqual(
    newCollectionCardMeta({
      media_type: "show",
      title: "Poker Face",
      year: 2023,
      recent_arrival_kind: "episodes",
      episode_label: "3 new episodes",
      new_episode_count: 3,
    }),
    {
      subtitle: "3 new episodes",
      episodeRatingKey: "",
      isSingleEpisode: false,
    },
  );
  assert.deepEqual(
    newCollectionCardMeta({
      media_type: "show",
      title: "Bosch",
      year: 2014,
      recent_arrival_kind: "show",
    }),
    {
      subtitle: "2014",
      episodeRatingKey: "",
      isSingleEpisode: false,
    },
  );
});

test("a pick finds where the member is: the film, or the show's current episode", () => {
  const cards = mergeContinueItems(
    [
      { media_type: "movie", tmdb_id: 1, title: "Film", rating_key: "f1", view_offset_ms: 60_000 },
      {
        media_type: "show",
        tmdb_id: 2,
        title: "Show",
        rating_key: "s2",
        episode_rating_key: "e9",
        view_offset_ms: 90_000,
      },
      { media_type: "show", tmdb_id: 3, title: "Next", rating_key: "s3", episode_rating_key: "e1" },
    ],
    [],
  );
  const find = (item, key) => continuingCardFor(item, key, cards)?.playRatingKey || "";
  assert.equal(find({ media_type: "movie", tmdb_id: 1 }, "f1"), "f1");
  assert.equal(find({ media_type: "show", tmdb_id: 2 }, "s2"), "e9");
  assert.equal(find({ media_type: "show", tmdb_id: 2, episode_rating_key: "e1" }, "e1"), "");
  assert.equal(find({ media_type: "movie", tmdb_id: 2 }, "f2"), "");
  assert.equal(find({ media_type: "show", tmdb_id: 3 }, "s3"), "");
});
