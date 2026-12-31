import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { describe, it } from "node:test";
import { fileURLToPath } from "node:url";
import {
  SKELETON_DELAY_MS,
  emptyVoice,
  ownerSeesDetails,
  prefersReducedMotion,
  skeletonShouldShow,
} from "./statesKit.ts";

const here = dirname(fileURLToPath(import.meta.url));
const kit = (name) => readFileSync(join(here, "../components/states", name), "utf8");
const css = readFileSync(join(here, "../styles/89-states-kit.css"), "utf8");

describe("states kit", () => {
  it("keeps skeletons still when Reduce Motion is on", () => {
    assert.equal(prefersReducedMotion({ matches: true }), true);
    assert.equal(prefersReducedMotion({ matches: false }), false);
    assert.match(css, /prefers-reduced-motion:\s*reduce/);
    assert.match(css, /animation:\s*none/);
    assert.match(kit("Skeleton.tsx"), /is-still/);
  });

  it("waits 150 ms before a skeleton appears", () => {
    assert.equal(SKELETON_DELAY_MS, 150);
    assert.equal(skeletonShouldShow(0), false);
    assert.equal(skeletonShouldShow(149), false);
    assert.equal(skeletonShouldShow(150), true);
    assert.match(kit("useDelayedShow.ts"), /SKELETON_DELAY_MS/);
  });

  it("Try again on a part error calls back", () => {
    const source = kit("PartError.tsx");
    assert.match(source, /Try again/);
    assert.match(source, /onClick=\{onRetry\}/);
  });

  it("owners see Details; members do not", () => {
    assert.equal(ownerSeesDetails(true), true);
    assert.equal(ownerSeesDetails(false), false);
    assert.equal(emptyVoice(true), "owner");
    assert.equal(emptyVoice(false), "member");
    const source = kit("PartError.tsx");
    assert.match(source, /ownerSeesDetails\(isOwner\)/);
    assert.match(source, /Details/);
  });
});
