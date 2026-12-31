import assert from "node:assert/strict";
import { describe, it } from "node:test";
import {
  darkenHex,
  formatProgrammeEyebrow,
  heroArtUrls,
  nextProgrammeIndex,
  prefersSaveData,
  prevProgrammeIndex,
  programmeDurationMs,
  roomLightFromAccent,
  sampleBackdropAccent,
  shouldAutoCycle,
  shouldPlayHeroMotion,
  wrapIndex,
} from "./exploreHeroMotion.ts";
import { prefersReducedMotion, resetBrandMotionForTests } from "./brandMotion.ts";

describe("exploreHeroMotion", () => {
  it("walks picks in curator order and wraps", () => {
    assert.equal(nextProgrammeIndex(0, 4), 1);
    assert.equal(nextProgrammeIndex(3, 4), 0);
    assert.equal(prevProgrammeIndex(0, 4), 3);
    assert.equal(wrapIndex(-1, 4), 3);
  });

  it("skips a pick whose image has not loaded this lap", () => {
    const loaded = new Set([0, 2]);
    assert.equal(nextProgrammeIndex(0, 4, loaded), 2);
    assert.equal(nextProgrammeIndex(2, 4, loaded), 0);
  });

  it("holds the cycle when paused, hidden, reduced, or alone", () => {
    assert.equal(
      shouldAutoCycle({ count: 4, paused: false, reducedMotion: false, hidden: false }),
      true,
    );
    assert.equal(
      shouldAutoCycle({ count: 4, paused: true, reducedMotion: false, hidden: false }),
      false,
    );
    assert.equal(
      shouldAutoCycle({ count: 4, paused: false, reducedMotion: false, hidden: true }),
      false,
    );
    assert.equal(
      shouldAutoCycle({ count: 4, paused: false, reducedMotion: true, hidden: false }),
      false,
    );
    assert.equal(
      shouldAutoCycle({ count: 1, paused: false, reducedMotion: false, hidden: false }),
      false,
    );
  });

  it("uses 12 s and no push-in on Save-Data", () => {
    assert.equal(programmeDurationMs(false), 8000);
    assert.equal(programmeDurationMs(true), 12000);
    assert.equal(prefersSaveData({ connection: { saveData: true } }), true);
    assert.equal(prefersSaveData({ connection: { saveData: false } }), false);
  });

  it("names the programme eyebrow from the visible pick", () => {
    assert.equal(formatProgrammeEyebrow(1, 4), "Tonight's programme · 2 of 4");
    assert.equal(formatProgrammeEyebrow(0, 1), "Tonight's programme · 1 of 1");
  });

  it("reads Reduce Motion from the system or the app flag", () => {
    resetBrandMotionForTests();
    assert.equal(
      prefersReducedMotion({
        matchMedia: () => ({ matches: true }),
        documentElement: { dataset: {} },
      }),
      true,
    );
    assert.equal(
      prefersReducedMotion({
        matchMedia: () => ({ matches: false }),
        documentElement: { dataset: { reduceMotion: "true" } },
      }),
      true,
    );
    assert.equal(
      shouldPlayHeroMotion({
        matchMedia: () => ({ matches: false }),
        documentElement: { dataset: {} },
      }),
      true,
    );
  });

  it("prefers a stored accent, then falls back when sampling fails", () => {
    assert.equal(roomLightFromAccent("#7a5a33").startsWith("#"), true);
    assert.equal(roomLightFromAccent(null), "");
    assert.equal(darkenHex("not-a-colour"), "");
    const fake = {
      naturalWidth: 10,
      naturalHeight: 10,
      width: 10,
      height: 10,
    };
    assert.equal(sampleBackdropAccent(fake), "");
  });

  it("uses backdrop first, then poster, for hero art", () => {
    assert.deepEqual(heroArtUrls({ item: { backdrop_url: "/b.jpg", poster_url: "/p.jpg" } }), {
      backdrop: "/b.jpg",
      poster: "/p.jpg",
    });
    assert.deepEqual(heroArtUrls({ posterUrl: "/p.jpg", item: {} }), {
      backdrop: "",
      poster: "/p.jpg",
    });
  });
});
