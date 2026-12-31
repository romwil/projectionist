import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { libraryLegacyDestination } from "./libraryLegacyRedirect.ts";

describe("libraryLegacyDestination", () => {
  it("sends old Libraries hashes to the matching Library page", () => {
    assert.equal(libraryLegacyDestination(""), "/admin/library/plex");
    assert.equal(libraryLegacyDestination("#sync"), "/admin/library/plex");
    assert.equal(libraryLegacyDestination("#library-arrivals"), "/admin/library/arrivals");
    assert.equal(libraryLegacyDestination("#arr"), "/admin/library/requests");
    assert.equal(libraryLegacyDestination("#identify"), "/admin/library/fix-ups");
    assert.equal(libraryLegacyDestination("#rematch-studio"), "/admin/library/fix-ups");
    assert.equal(libraryLegacyDestination("#collections"), "/admin/library/knowledge");
  });
});
