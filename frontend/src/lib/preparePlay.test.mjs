import assert from "node:assert/strict";
import test from "node:test";
import { createPreparer, playKeyFor, PREPARE_EVERY_MS } from "./preparePlay.ts";

test("a film asks for itself, a show for the episode Play would start", () => {
  assert.equal(playKeyFor({ media_type: "movie", in_library: true, rating_key: 100001 }), "100001");
  assert.equal(
    playKeyFor({ media_type: "show", in_library: true, rating_key: "1", resume: { plex_rating_key: "200002" } }),
    "200002",
  );
  assert.equal(playKeyFor({ media_type: "show", in_library: true, rating_key: "1", resume: null }), "");
});

test("a title that is not in the library asks for nothing", () => {
  assert.equal(playKeyFor({ media_type: "movie", in_library: false, rating_key: "100001" }), "");
  assert.equal(playKeyFor(null), "");
});

test("one ask per title until the time is up", () => {
  let now = 0;
  const sent = [];
  const prepare = createPreparer(async (key) => sent.push(key), () => now);
  assert.equal(prepare("100001"), true);
  assert.equal(prepare("100001"), false);
  assert.equal(prepare("100002"), true);
  now = PREPARE_EVERY_MS;
  assert.equal(prepare("100001"), true);
  assert.equal(prepare(""), false);
});

test("a refused ask never reaches the page", async () => {
  const prepare = createPreparer(async () => {
    throw new Error("no");
  });
  assert.equal(prepare("100001"), true);
  await new Promise((resolve) => setTimeout(resolve, 5));
});
