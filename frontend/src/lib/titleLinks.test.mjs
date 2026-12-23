import assert from "node:assert/strict";
import test from "node:test";

import {
  canWatchOnPlex,
  libraryEpisodePath,
  libraryWatchPath,
  plexClientPlayUrl,
  plexPlayRatingKey,
  plexWatchUrl,
  preferPhonePlexPlayHref,
  titleDetailPath,
  titleDetailTo,
} from "./titleLinks.ts";

test("libraryEpisodePath encodes the rating key", () => {
  assert.equal(libraryEpisodePath("ep-1"), "/title/episode/ep-1");
  assert.equal(libraryEpisodePath("a/b"), "/title/episode/a%2Fb");
  assert.equal(libraryEpisodePath(""), "");
});

test("titleDetailPath prefers tmdb id", () => {
  assert.equal(
    titleDetailPath({ media_type: "movie", tmdb_id: 78, rating_key: "123" }),
    "/title/movie/78",
  );
  assert.equal(
    titleDetailPath({ media_type: "show", tmdb_id: 1396 }),
    "/title/show/1396",
  );
  assert.equal(
    titleDetailPath({ media_type: "tv", tmdb_id: 1396 }),
    "/title/show/1396",
  );
});

test("titleDetailPath falls back to rating_key then tvdb", () => {
  assert.equal(
    titleDetailPath({ media_type: "movie", rating_key: "abc/1" }),
    "/title/movie/abc%2F1?id_type=rating_key",
  );
  assert.equal(
    titleDetailPath({ media_type: "movie", plex_rating_key: "plex-9" }),
    "/title/movie/plex-9?id_type=rating_key",
  );
  assert.equal(
    titleDetailPath({ media_type: "show", tvdb_id: 12345 }),
    "/title/show/12345?id_type=tvdb",
  );
  assert.equal(titleDetailPath({ media_type: "movie", title: "Nope" }), null);
});

test("titleDetailTo carries return state from the current location", () => {
  assert.deepEqual(
    titleDetailTo({ media_type: "show", tmdb_id: 2199 }, { pathname: "/chat", search: "" }),
    {
      pathname: "/title/show/2199",
      search: "",
      state: { from: "/chat" },
    },
  );
  assert.deepEqual(
    titleDetailTo(
      { media_type: "movie", tmdb_id: 78 },
      { pathname: "/explore", search: "?genre=Horror" },
    ),
    {
      pathname: "/title/movie/78",
      search: "",
      state: { from: "/explore?genre=Horror" },
    },
  );
});

test("titleDetailTo preserves prior from across title hops", () => {
  assert.deepEqual(
    titleDetailTo(
      { media_type: "movie", tmdb_id: 78 },
      {
        pathname: "/title/show/2199",
        search: "",
        state: { from: "/chat" },
      },
    ),
    {
      pathname: "/title/movie/78",
      search: "",
      state: { from: "/chat" },
    },
  );
});

test("plexWatchUrl requires rating key and machine id", () => {
  assert.equal(plexWatchUrl("", "server-1"), "");
  assert.equal(plexWatchUrl("99", ""), "");
  assert.equal(
    plexWatchUrl("99", "machine-abc", { toClient: false }),
    "https://app.plex.tv/desktop/#!/server/machine-abc/details?key=%2Flibrary%2Fmetadata%2F99",
  );
});

test("in-app Play path is /watch, not plex://", () => {
  assert.equal(libraryWatchPath("plex-949"), "/watch/plex-949");
  assert.notEqual(libraryWatchPath("99"), plexClientPlayUrl("99", "machine-abc"));
});

test("Open in Plex overflow still uses the Plex client scheme on phone", () => {
  assert.equal(
    plexClientPlayUrl("99", "machine-abc"),
    "plex://preplay/?metadataKey=%2Flibrary%2Fmetadata%2F99&server=machine-abc",
  );
  assert.equal(
    plexWatchUrl("99", "machine-abc", { toClient: true }),
    plexClientPlayUrl("99", "machine-abc"),
  );
  assert.equal(
    plexWatchUrl("99", "machine-abc", { viewportWidth: 390 }),
    plexClientPlayUrl("99", "machine-abc"),
  );
  const desktop = plexWatchUrl("99", "machine-abc", { toClient: false });
  assert.equal(
    preferPhonePlexPlayHref(desktop, { viewportWidth: 390 }),
    plexClientPlayUrl("99", "machine-abc"),
  );
  assert.equal(preferPhonePlexPlayHref(desktop, { viewportWidth: 1024 }), desktop);
});

test("canWatchOnPlex only when in library with rating_key", () => {
  assert.equal(canWatchOnPlex({ in_library: true, rating_key: "1" }), true);
  assert.equal(canWatchOnPlex({ in_library: false, rating_key: "1" }), false);
  assert.equal(canWatchOnPlex({ in_library: true, rating_key: "" }), false);
  assert.equal(canWatchOnPlex({ in_library: true }), false);
  assert.equal(canWatchOnPlex({ in_library: true, play_rating_key: "ep-9" }), true);
});

test("plexPlayRatingKey prefers play_rating_key for resume", () => {
  assert.equal(plexPlayRatingKey({ play_rating_key: "ep-1", rating_key: "show-1" }), "ep-1");
  assert.equal(plexPlayRatingKey({ rating_key: "movie-1" }), "movie-1");
});
