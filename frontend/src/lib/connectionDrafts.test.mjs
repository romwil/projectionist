import assert from "node:assert/strict";
import { describe, it } from "node:test";
import {
  cardSavePayload,
  clearDrafts,
  hasDrafts,
  markDraft,
  otherDraftValues,
  testFailureMessage,
} from "./connectionDrafts.ts";

describe("markDraft", () => {
  it("keeps the value from before the first edit", () => {
    let drafts = markDraft({}, "tautulli_url", "http://old:8181");
    drafts = markDraft(drafts, "tautulli_url", "http://typed");
    assert.deepEqual(drafts, { tautulli_url: "http://old:8181" });
  });

  it("starts a masked secret from blank", () => {
    assert.deepEqual(markDraft({}, "fanart_api_key", undefined), { fanart_api_key: "" });
  });
});

describe("clearDrafts / hasDrafts", () => {
  it("clears only the saved card", () => {
    const drafts = { fanart_api_key: "", tautulli_api_key: "" };
    const next = clearDrafts(drafts, ["fanart_api_key"]);
    assert.deepEqual(next, { tautulli_api_key: "" });
    assert.equal(hasDrafts(next, ["fanart_api_key"]), false);
    assert.equal(hasDrafts(next, ["tautulli_url", "tautulli_api_key"]), true);
    assert.equal(hasDrafts(next), true);
    assert.equal(hasDrafts({}), false);
  });

  it("returns the same object when nothing changes", () => {
    const drafts = { fanart_api_key: "" };
    assert.equal(clearDrafts(drafts, ["tmdb_api_key"]), drafts);
  });
});

describe("cardSavePayload", () => {
  const settings = {
    fanart_api_key: "typed-fanart",
    tautulli_url: "http://half-typed",
    tautulli_api_key: "typed-tautulli",
    tmdb_api_key: "",
    plex_url: "http://plex:32400",
  };
  const drafts = { fanart_api_key: "", tautulli_url: "http://stored:8181", tautulli_api_key: "" };

  it("sends this card's edits and puts other drafts back", () => {
    const payload = cardSavePayload(settings, drafts, ["fanart_api_key"]);
    assert.equal(payload.fanart_api_key, "typed-fanart");
    assert.equal(payload.tautulli_url, "http://stored:8181");
    assert.equal(payload.tautulli_api_key, "");
    assert.equal(payload.plex_url, "http://plex:32400");
  });

  it("keeps the other drafts on screen", () => {
    assert.deepEqual(otherDraftValues(settings, drafts, ["fanart_api_key"]), {
      tautulli_url: "http://half-typed",
      tautulli_api_key: "typed-tautulli",
    });
  });
});

describe("testFailureMessage", () => {
  it("says the key was not saved when there are unsaved edits", () => {
    assert.equal(
      testFailureMessage("HTTP 401", true),
      "Not saved: HTTP 401. Fix it and test again, or choose Save to keep it anyway.",
    );
  });

  it("leaves the message alone when nothing was typed", () => {
    assert.equal(testFailureMessage("HTTP 401", false), "HTTP 401");
  });

  it("has a fallback reason", () => {
    assert.match(testFailureMessage("", true), /^Not saved: The test failed\./);
  });
});
