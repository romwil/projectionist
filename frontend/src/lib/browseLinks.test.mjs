import assert from "node:assert/strict";
import { describe, it } from "node:test";
import {
  decadeYearRange,
  exploreCastPath,
  exploreCountryPath,
  exploreDecadePath,
  exploreDirectorsPath,
  exploreGenrePath,
  exploreLanguagePath,
  exploreSectionPath,
  libraryBrowsePath,
  personPath,
  personRef,
  tagPath,
} from "./browseLinks.ts";

describe("browseLinks", () => {
  it("builds person paths from numeric ids", () => {
    assert.equal(personPath(287), "/person/287");
    assert.equal(personPath("31"), "/person/31");
    assert.equal(personPath(null), null);
    assert.equal(personPath(""), null);
  });

  it("builds encoded tag and explore deep-links", () => {
    assert.equal(tagPath("time travel"), "/tag/time%20travel");
    assert.equal(exploreGenrePath("Sci-Fi"), "/explore?genre=Sci-Fi");
    assert.equal(exploreCastPath("Keanu Reeves"), "/explore?cast=Keanu%20Reeves");
    assert.equal(exploreDirectorsPath("Lana Wachowski"), "/explore?directors=Lana%20Wachowski");
    assert.equal(exploreDecadePath("2020s"), "/explore?decade=2020s");
    assert.equal(exploreLanguagePath("hi"), "/explore?language=hi");
    assert.equal(exploreLanguagePath("EN").includes("://"), false);
    assert.equal(exploreCountryPath("India"), "/explore?country=India");
    assert.deepEqual(decadeYearRange("1970s"), { year_from: 1970, year_to: 1979 });
    assert.equal(
      exploreSectionPath("recently-added", { mediaType: "movie" }),
      "/explore/section/recently-added?media_type=movie",
    );
    assert.equal(exploreSectionPath("recent-releases"), "/explore/section/recent-releases");
  });

  it("builds unified Search deep-links", () => {
    assert.equal(libraryBrowsePath(), "/search");
    assert.equal(libraryBrowsePath({ mediaType: "movie" }), "/search?media_type=movie");
    assert.equal(
      libraryBrowsePath({ mediaType: "show" }),
      "/search?media_type=show&sort=episode_added_at&sort_dir=desc",
    );
    // Unknown media types are dropped rather than forwarded.
    assert.equal(libraryBrowsePath({ mediaType: "episode" }), "/search");
    assert.equal(libraryBrowsePath({ q: "blade runner" }), "/search?q=blade+runner");
    assert.equal(
      libraryBrowsePath({ mediaType: "movie", q: "noir" }),
      "/search?media_type=movie&q=noir",
    );
  });
});

describe("personRef", () => {
  it("prefers our own number and falls back to an older TMDB one", () => {
    assert.equal(personPath(personRef({ person_id: 12, tmdb_person_id: 287 })), "/person/p12");
    assert.equal(personPath(personRef({ tmdb_person_id: 287 })), "/person/287");
    assert.equal(personPath(personRef({ name: "Example" })), null);
    assert.equal(personPath("pickle"), null);
  });
});
