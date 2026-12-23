import test from "node:test";
import assert from "node:assert/strict";
import {
  createNoPictureRecovery,
  describeMediaElement,
  noPictureMessage,
} from "./noPictureRecovery.ts";

test("rebuild once, then the next method, then give up, then nothing", () => {
  const recovery = createNoPictureRecovery();
  assert.deepEqual(
    [recovery.next("a"), recovery.next("a"), recovery.next("a"), recovery.next("a")],
    ["rebuild", "next_method", "give_up", null],
  );
});

test("a new session, or a picture, starts the steps over", () => {
  const recovery = createNoPictureRecovery();
  recovery.next("a");
  assert.equal(recovery.next("b"), "rebuild");
  assert.equal(recovery.next("b"), "next_method");
  recovery.reset();
  assert.equal(recovery.next("b"), "rebuild");
});

test("an iPad asking for desktop sites still gets the app switcher advice", () => {
  assert.match(noPictureMessage({ userAgent: "Mozilla/5.0 (Macintosh)", maxTouchPoints: 5 }), /app switcher/);
  assert.match(noPictureMessage({ userAgent: "Mozilla/5.0 (Macintosh)", maxTouchPoints: 0 }), /Quit the browser/);
});

test("the player log describes the element and survives a detached source", () => {
  const video = {
    readyState: 0,
    networkState: 2,
    videoWidth: 0,
    paused: false,
    error: null,
    buffered: {
      length: 1,
      end() {
        throw new Error("detached");
      },
    },
  };
  const detail = describeMediaElement(video, 6787652);
  assert.equal(detail.bytes, 6787652);
  assert.equal(detail.buffered_ms, 0);
  assert.equal(detail.paused, false);
  assert.equal(describeMediaElement(null).ready_state, 0);
});
