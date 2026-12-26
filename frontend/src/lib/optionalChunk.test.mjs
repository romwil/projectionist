import assert from "node:assert/strict";
import { test } from "node:test";
import { loadOptional, reloadForMissingChunk } from "./optionalChunk.ts";

const settle = () => new Promise((resolve) => setTimeout(resolve, 5));

/** What Vite does when a chunk can't be fetched: tell the page, then reject. */
const failing = (error, reloads) => async () => {
  await null;
  reloadForMissingChunk(error, () => reloads.push(error.message));
  throw error;
};

test("a missing page chunk reloads at once", () => {
  const reloads = [];
  reloadForMissingChunk(new Error("page"), () => reloads.push("page"));
  assert.deepEqual(reloads, ["page"]);
});

test("a missing optional chunk doesn't reload, and its caller is told", async () => {
  const reloads = [];
  await assert.rejects(loadOptional(failing(new Error("optional"), reloads)), /optional/);
  await settle();
  assert.deepEqual(reloads, []);
});

test("a page chunk that fails while an optional one loads still reloads", async () => {
  const reloads = [];
  const optional = loadOptional(failing(new Error("optional"), reloads)).catch(() => {});
  reloadForMissingChunk(new Error("page"), () => reloads.push("page"));
  await optional;
  await settle();
  assert.deepEqual(reloads, ["page"]);
});
