import assert from "node:assert/strict";
import { beforeEach, describe, it } from "node:test";
import {
  applyBrandMotionAttributes,
  applyReducedMotionAttribute,
  getBrandMotionState,
  prefersReducedMotion,
  resetBrandMotionForTests,
  setBrandBusySource,
  setBrandOfflineSource,
  subscribeBrandMotion,
} from "./brandMotion.ts";

function makeFakeRoot() {
  const attrs = new Map();
  return {
    attrs,
    setAttribute(name, value) {
      attrs.set(name, String(value));
    },
    removeAttribute(name) {
      attrs.delete(name);
    },
  };
}

describe("brandMotion", () => {
  beforeEach(() => {
    resetBrandMotionForTests();
  });

  it("starts idle and online with neither data-busy nor data-offline set", () => {
    const root = makeFakeRoot();
    const state = getBrandMotionState();
    assert.deepEqual(state, { busy: false, offline: false });

    applyBrandMotionAttributes(root, state);
    assert.equal(root.attrs.has("data-busy"), false);
    assert.equal(root.attrs.has("data-offline"), false);
  });

  it("sets data-busy when any activity source is running and clears when all finish", () => {
    const root = makeFakeRoot();
    let notifications = 0;
    const unsubscribe = subscribeBrandMotion(() => {
      notifications += 1;
      applyBrandMotionAttributes(root, getBrandMotionState());
    });

    setBrandBusySource("bulk", true);
    assert.equal(getBrandMotionState().busy, true);
    assert.equal(root.attrs.get("data-busy"), "true");
    assert.equal(root.attrs.has("data-offline"), false);

    // Adding a second busy source keeps data-busy true without redundant notifications.
    setBrandBusySource("bell-activity", true);
    assert.equal(notifications, 1);
    assert.equal(root.attrs.get("data-busy"), "true");

    // Clearing only the first source keeps data-busy active until the second also finishes.
    setBrandBusySource("bulk", false);
    assert.equal(getBrandMotionState().busy, true);
    assert.equal(root.attrs.get("data-busy"), "true");

    setBrandBusySource("bell-activity", false);
    assert.equal(getBrandMotionState().busy, false);
    assert.equal(root.attrs.has("data-busy"), false);
    assert.equal(notifications, 2);

    unsubscribe();
  });

  it("offline takes precedence over busy and restores busy once back online", () => {
    const root = makeFakeRoot();
    const unsubscribe = subscribeBrandMotion(() => {
      applyBrandMotionAttributes(root, getBrandMotionState());
    });

    setBrandBusySource("bell-activity", true);
    assert.equal(root.attrs.get("data-busy"), "true");
    assert.equal(root.attrs.has("data-offline"), false);

    // Browser goes offline (or server health reports down): data-offline wins and data-busy clears.
    setBrandOfflineSource("navigator", true);
    assert.equal(getBrandMotionState().offline, true);
    assert.equal(root.attrs.get("data-offline"), "true");
    assert.equal(root.attrs.has("data-busy"), false);

    // Server down while navigator recovers still keeps offline active.
    setBrandOfflineSource("server-health", true);
    setBrandOfflineSource("navigator", false);
    assert.equal(root.attrs.get("data-offline"), "true");
    assert.equal(root.attrs.has("data-busy"), false);

    // Once all offline sources clear, busy state is reflected again.
    setBrandOfflineSource("server-health", false);
    assert.equal(root.attrs.has("data-offline"), false);
    assert.equal(root.attrs.get("data-busy"), "true");

    unsubscribe();
  });

  it("reads Reduce Motion from the system query or html[data-reduce-motion]", () => {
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
        documentElement: {
          getAttribute: (name) => (name === "data-reduce-motion" ? "true" : null),
        },
      }),
      true,
    );
    assert.equal(
      prefersReducedMotion({
        matchMedia: () => ({ matches: false }),
        documentElement: { dataset: {} },
      }),
      false,
    );
    const root = makeFakeRoot();
    applyReducedMotionAttribute(root, true);
    assert.equal(root.attrs.get("data-reduce-motion"), "true");
    applyReducedMotionAttribute(root, false);
    assert.equal(root.attrs.has("data-reduce-motion"), false);
  });
});
