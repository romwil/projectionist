import assert from "node:assert/strict";
import { describe, it } from "node:test";
import {
  LIBRARY_FIRST_PAGE_KEY,
  libraryViewerKey,
  readLibraryFirstPage,
  writeLibraryFirstPage,
} from "./libraryFirstPage.ts";
import { PER_USER_LOCAL_KEYS } from "./signOut.ts";

function memory() {
  const map = new Map();
  return {
    getItem: (key) => map.get(key) ?? null,
    setItem: (key, value) => map.set(key, value),
    removeItem: (key) => map.delete(key),
  };
}

describe("library first page", () => {
  const page = { items: [{ title: "Example" }], total: 90, hasMore: true };

  it("comes back for the same member only, for a week", () => {
    const store = memory();
    writeLibraryFirstPage("user:1", page, store, 1000);
    assert.deepEqual(readLibraryFirstPage("user:1", store, 2000), page);
    assert.equal(readLibraryFirstPage("user:2", store, 2000), null);
    assert.equal(readLibraryFirstPage("", store, 2000), null);
    assert.equal(readLibraryFirstPage("user:1", store, 1000 + 8 * 86_400_000), null);
  });

  it("keeps nothing when it can't tell who is watching, and is cleared on sign-out", () => {
    assert.equal(libraryViewerKey(null), "");
    assert.equal(libraryViewerKey({ multiUserEnabled: true, user: null }), "");
    assert.equal(libraryViewerKey({ multiUserEnabled: true, user: { id: 7 } }), "user:7");
    assert.equal(libraryViewerKey({ multiUserEnabled: true, isYouth: true, user: { id: 7 } }), "");
    assert.equal(libraryViewerKey({ multiUserEnabled: false, user: null }), "household");
    assert.ok(PER_USER_LOCAL_KEYS.includes(LIBRARY_FIRST_PAGE_KEY));
  });

  it("survives broken storage", () => {
    const store = memory();
    store.setItem(LIBRARY_FIRST_PAGE_KEY, "{nope");
    assert.equal(readLibraryFirstPage("user:1", store), null);
  });
});
