import assert from "node:assert/strict";
import { afterEach, beforeEach, describe, it, mock } from "node:test";
import { followLateFacts } from "./lateFacts.ts";

const settle = async () => {
  for (let i = 0; i < 5; i += 1) await Promise.resolve();
};

async function pass(ms) {
  for (let left = ms; left > 0; left -= 1_000) {
    mock.timers.tick(1_000);
    await settle();
  }
}

describe("followLateFacts", () => {
  beforeEach(() => mock.timers.enable({ apis: ["setTimeout"] }));
  afterEach(() => mock.timers.reset());

  it("asks nothing more when the facts came with the page", async () => {
    const load = mock.fn();
    followLateFacts({ facts_pending: false }, load, () => {});
    await pass(60_000);
    assert.equal(load.mock.callCount(), 0);
  });

  it("asks until they are here, then shows them once", async () => {
    const answers = [{ facts_pending: true }, { facts_pending: false, biography: "A life." }];
    const load = mock.fn(async () => answers.shift());
    const shown = [];
    followLateFacts({ facts_pending: true }, load, (found) => shown.push(found));
    await pass(60_000);
    assert.equal(load.mock.callCount(), 2);
    assert.deepEqual(shown, [{ facts_pending: false, biography: "A life." }]);
  });

  it("gives up quietly after a few tries, failures included", async () => {
    const load = mock.fn(async () => {
      throw new Error("away");
    });
    const show = mock.fn();
    followLateFacts({ facts_pending: true }, load, show);
    await pass(600_000);
    assert.equal(load.mock.callCount(), 4);
    assert.equal(show.mock.callCount(), 0);
  });

  it("stops when the page is left, also in the middle of an answer", async () => {
    let answer;
    const load = mock.fn(() => new Promise((resolve) => (answer = resolve)));
    const show = mock.fn();
    const stop = followLateFacts({ facts_pending: true }, load, show);
    await pass(3_000);
    stop();
    answer({ facts_pending: false });
    await settle();
    await pass(60_000);
    assert.equal(load.mock.callCount(), 1);
    assert.equal(show.mock.callCount(), 0);
  });
});
