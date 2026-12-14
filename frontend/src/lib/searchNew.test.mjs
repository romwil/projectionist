import test from "node:test";
import assert from "node:assert/strict";

import {
  availableSearchScopes,
  buildHighlightSegments,
  buildSafeFtsPlotQuery,
  extractSnippet,
  formatResultFacts,
  isItemWatched,
  itemProgressPercent,
  loadRecentSearches,
  recordRecentSearch,
  removeRecentSearch,
  resolveSearchStarters,
  searchWatchHref,
  splitSearchResults,
} from "./searchNew.ts";

test("buildSafeFtsPlotQuery quotes tokens and strips FTS5 operators/punctuation", () => {
  assert.equal(
    buildSafeFtsPlotQuery('blade runner: "2049" OR (test)*'),
    '"blade" "runner" "2049" "or" "test"',
  );
  assert.equal(buildSafeFtsPlotQuery("a"), "");
  assert.equal(buildSafeFtsPlotQuery("   "), "");
});

test("splitSearchResults ranks exact/prefix title matches first and separates plot matches", () => {
  const primary = [
    {
      id: 1,
      rating_key: "101",
      title: "Blade Runner 2049",
      year: 2017,
      summary: "A young blade runner.",
    },
    {
      id: 2,
      rating_key: "102",
      title: "Blade Runner",
      year: 1982,
      summary: "A blade runner must pursue.",
    },
    {
      id: 3,
      rating_key: "103",
      title: "Dark City",
      year: 1998,
      summary: "A man wakes up in a blade-sharp mystery.",
    },
  ];
  const plot = [
    { id: 2, rating_key: "102", title: "Blade Runner", year: 1982, summary: "Duplicate from FTS" },
    {
      id: 4,
      rating_key: "104",
      title: "Solaris",
      year: 1972,
      summary: "A psychologist investigates a station.",
    },
  ];

  const split = splitSearchResults("blade runner", primary, plot);
  assert.equal(split.topMatch?.title, "Blade Runner");
  assert.deepEqual(
    split.titleMatches.map((m) => m.title),
    ["Blade Runner", "Blade Runner 2049"],
  );
  assert.deepEqual(
    split.plotMatches.map((m) => m.title),
    ["Dark City", "Solaris"],
  );
});

test("buildHighlightSegments safely marks matching words without HTML injection", () => {
  const segments = buildHighlightSegments("A blade runner hunts <script> in rain.", "blade");
  assert.deepEqual(segments, [
    { text: "A ", match: false },
    { text: "blade", match: true },
    { text: " runner hunts <script> in rain.", match: false },
  ]);
});

test("extractSnippet centers around matching term when summary is long", () => {
  const long = `${"intro ".repeat(35)}the detective walks through rain at midnight${" outro".repeat(35)}`;
  const snippet = extractSnippet(long, "detective", 120);
  assert.ok(snippet.includes("detective"));
  assert.ok(snippet.startsWith("…"));
  assert.ok(snippet.endsWith("…"));
  assert.ok(snippet.length <= 130);
});

test("recent search list deduplicates case-insensitively and caps at 8", () => {
  let list = [];
  for (let i = 1; i <= 10; i += 1) {
    list = recordRecentSearch(list, `Query ${i}`);
  }
  assert.equal(list.length, 8);
  assert.equal(list[0], "Query 10");

  list = recordRecentSearch(list, "query 5");
  assert.equal(list[0], "query 5");
  assert.equal(list.filter((q) => q.toLowerCase() === "query 5").length, 1);

  list = removeRecentSearch(list, "QUERY 5");
  assert.equal(
    list.some((q) => q.toLowerCase() === "query 5"),
    false,
  );
});

test("loadRecentSearches tolerates corrupted JSON", () => {
  const badStorage = { getItem: () => "{not-json" };
  assert.deepEqual(loadRecentSearches(badStorage, "u1"), []);
});

test("availableSearchScopes hides zero-count scopes and omits Beyond until loaded", () => {
  assert.deepEqual(
    availableSearchScopes({ titleCount: 0, plotCount: 0, beyondCount: 0, beyondLoaded: false }),
    [],
  );
  const onlyTitles = availableSearchScopes({
    titleCount: 3,
    plotCount: 0,
    beyondCount: 4,
    beyondLoaded: false,
  });
  assert.deepEqual(
    onlyTitles.map((t) => t.id),
    ["all", "titles"],
  );
  const allLoaded = availableSearchScopes({
    titleCount: 2,
    plotCount: 1,
    beyondCount: 5,
    beyondLoaded: true,
  });
  assert.deepEqual(
    allLoaded.map((t) => t.id),
    ["all", "titles", "plot", "beyond"],
  );
});

test("formatResultFacts, searchWatchHref, watched and progress helpers", () => {
  const item = {
    rating_key: "rk-42",
    media_type: "movie",
    year: 1982,
    genres: ["Sci-Fi", "Noir"],
    duration_ms: 117 * 60 * 1000,
    view_count: 1,
    view_offset_ms: 30 * 60 * 1000,
  };
  assert.equal(formatResultFacts(item), "1982 · Sci-Fi · 1h 57m");
  assert.equal(searchWatchHref(item), "/watch/rk-42");
  assert.equal(isItemWatched(item), true);
  assert.equal(itemProgressPercent(item), 26);
});

test("resolveSearchStarters uses persona welcome_starters or falls back", () => {
  assert.deepEqual(
    resolveSearchStarters({ persona_ui: { welcome_starters: ["One", "Two", "Three", "Four"] } }),
    ["One", "Two", "Three"],
  );
  assert.equal(resolveSearchStarters(null).length, 3);
});
