import assert from "node:assert/strict";
import test from "node:test";
import { beginWork, isWorking, noteGesture } from "./working.ts";

test("a request after a tap counts until every one has ended", () => {
  noteGesture();
  const first = beginWork();
  const second = beginWork();
  assert.equal(isWorking(), true);
  first();
  first();
  assert.equal(isWorking(), true);
  second();
  assert.equal(isWorking(), false);
});

test("background polling never counts", () => {
  noteGesture();
  const end = beginWork(performance.now() + 5000);
  assert.equal(isWorking(), false);
  end();
  assert.equal(isWorking(), false);
});
