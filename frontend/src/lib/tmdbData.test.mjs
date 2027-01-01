import assert from "node:assert/strict";
import test from "node:test";
import { tmdbDataLines, tmdbDataSummary } from "./tmdbData.ts";

const data = (extra = {}) => ({
  needs_owner: true,
  since: 1_790_000_000,
  oldest: Date.UTC(2026, 6, 16, 12) / 1000,
  kinds: [
    { id: "people", label: "People no title names any more", count: 22824 },
    { id: "pages", label: "Saved answers", count: 0 },
  ],
  ...extra,
});

test("one line per kind that is left", () => {
  assert.deepEqual(tmdbDataLines(data()), ["People no title names any more: 22,824"]);
});

test("says by when it has to go", () => {
  assert.match(tmdbDataSummary(data()), /Jan 16, 2027/);
});

test("says so when nothing is left, and when the rest goes by itself", () => {
  const empty = data({ needs_owner: false, kinds: [], oldest: null });
  assert.equal(tmdbDataSummary(empty), "Nothing from TMDB is left.");
  assert.match(tmdbDataSummary(data({ needs_owner: false })), /by itself/);
});
