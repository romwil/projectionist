import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { liveTuneAbsoluteUrl, tuneLinkCardDataUrl } from "./liveTuneLink.ts";

describe("liveTuneLink", () => {
  it("builds an absolute /live/watch deep-link with no token", () => {
    const url = liveTuneAbsoluteUrl("abc-123", { origin: "http://tv.local:8788" });
    assert.equal(url, "http://tv.local:8788/live/watch?channel=abc-123");
    assert.doesNotMatch(url, /token|session|auth/i);
  });

  it("builds a CSP-safe SVG link card data URL", () => {
    const card = tuneLinkCardDataUrl("http://tv.local:8788/live?channel=abc");
    assert.match(card, /^data:image\/svg\+xml/);
    assert.match(card, /Tune%20link|Tune link/);
  });
});
