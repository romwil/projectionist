import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { playbackLegacyDestination } from "./playbackLegacyRedirect.ts";

describe("playbackLegacyDestination", () => {
  it("sends old Playback hashes to the Watching or Network home", () => {
    assert.equal(playbackLegacyDestination(""), "/admin/watching/how-it-plays");
    assert.equal(playbackLegacyDestination("#before-the-film"), "/admin/watching/before-the-film");
    assert.equal(playbackLegacyDestination("#copies"), "/admin/watching/copies");
    assert.equal(playbackLegacyDestination("#playability"), "/admin/watching/playability");
    assert.equal(playbackLegacyDestination("#away-address"), "/admin/system/network");
    assert.equal(playbackLegacyDestination("#proxy"), "/admin/system/network");
    assert.equal(
      playbackLegacyDestination("#play-through-projectionist"),
      "/admin/watching/how-it-plays#play-through-projectionist",
    );
  });
});
