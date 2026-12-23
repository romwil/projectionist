import assert from "node:assert/strict";
import { beforeEach, describe, it } from "node:test";

import {
  TOAST_MAX,
  TOAST_MS,
  dismissToast,
  getToasts,
  resetToasts,
  subscribeToasts,
  toast,
  toastDuration,
} from "./toast.ts";

describe("toast store", () => {
  beforeEach(() => resetToasts());

  it("keeps the newest on top and at most three", () => {
    for (const text of ["one", "two", "three", "four"]) toast({ text });
    assert.equal(getToasts().length, TOAST_MAX);
    assert.deepEqual(
      getToasts().map((item) => item.text),
      ["four", "three", "two"],
    );
  });

  it("replaces a toast with the same id instead of stacking", () => {
    toast({ id: "undo", text: "first" });
    toast({ text: "other" });
    toast({ id: "undo", text: "second" });
    assert.deepEqual(
      getToasts().map((item) => item.text),
      ["second", "other"],
    );
  });

  it("picks an icon by tone", () => {
    toast({ text: "a", tone: "success" });
    toast({ text: "b", tone: "error" });
    toast({ text: "c" });
    assert.deepEqual(
      getToasts().map((item) => item.icon),
      ["info", "error", "check_circle"],
    );
  });

  it("times out after 5 s, except errors and sticky toasts", () => {
    assert.equal(toastDuration({ tone: "info" }), TOAST_MS);
    assert.equal(toastDuration({ tone: "success", durationMs: 2000 }), 2000);
    assert.equal(toastDuration({ tone: "error" }), null);
    assert.equal(toastDuration({ tone: "info", sticky: true }), null);
  });

  it("runs onClose only when closed, not when dismissed in code", () => {
    let closed = 0;
    const a = toast({ text: "a", onClose: () => closed++ });
    const b = toast({ text: "b", onClose: () => closed++ });
    dismissToast(a);
    dismissToast(b, { closed: true });
    assert.equal(closed, 1);
    assert.equal(getToasts().length, 0);
  });

  it("tells subscribers when the stack changes", () => {
    let calls = 0;
    const off = subscribeToasts(() => calls++);
    const id = toast({ text: "a" });
    dismissToast(id);
    off();
    toast({ text: "b" });
    assert.equal(calls, 2);
  });
});
