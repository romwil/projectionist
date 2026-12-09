import assert from "node:assert/strict";
import { describe, it } from "node:test";

import { findMainLandmark } from "./skipLink.ts";

function fakeRoot({ byId = null, first = null } = {}) {
  return {
    getElementById: (id) => (id === "main" ? byId : null),
    querySelector: () => first,
  };
}

describe("findMainLandmark (A11Y-008)", () => {
  it("prefers #main", () => {
    const byId = { id: "main" };
    assert.equal(findMainLandmark(fakeRoot({ byId, first: { id: "other" } })), byId);
  });

  it("falls back to the page's own main", () => {
    const first = { tagName: "MAIN" };
    assert.equal(findMainLandmark(fakeRoot({ first })), first);
  });

  it("returns null when the page has no landmark", () => {
    assert.equal(findMainLandmark(fakeRoot()), null);
    assert.equal(findMainLandmark(null), null);
  });
});
