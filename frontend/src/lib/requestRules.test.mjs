import assert from "node:assert/strict";
import test from "node:test";

import { remainingCopy, seerrConfirmCopy, titleIsHeld, waitingLabel } from "./requestRules.ts";

test("remaining copy is hidden for owners and when there is no limit", () => {
  assert.equal(remainingCopy({ owner: true, limit: 5, remaining: 2 }), "");
  assert.equal(remainingCopy({ limit: 0, remaining: null }), "");
  assert.equal(remainingCopy({ limit: 5, remaining: 2 }), "2 of 5 left this month");
});

test("held confirm copy waits for the owner", () => {
  const copy = seerrConfirmCopy({ held: true, waiting_for: "Alex Owner" }, "Sunny Day");
  assert.equal(copy.held, true);
  assert.equal(copy.label, "Waiting for Alex Owner");
  assert.equal(waitingLabel("Alex Owner"), "Waiting for Alex Owner");
  assert.equal(titleIsHeld("Sunny Day", ["Sunny Day"]), true);
  assert.equal(titleIsHeld("Night Harbor", ["Sunny Day"]), false);
});
