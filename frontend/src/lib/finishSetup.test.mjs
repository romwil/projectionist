import { describe, it } from "node:test";
import assert from "node:assert/strict";
import { finishSetupProgress, finishSetupVisible, orderedFinishSetupItems } from "./finishSetup.ts";

describe("finishSetup helpers", () => {
  it("writes the Home progress line and hides a finished or dismissed card", () => {
    assert.equal(finishSetupProgress({ done: 3, total: 9 }), "3 of 9 · the rest whenever you like");
    assert.equal(finishSetupProgress({ done: 9, total: 9 }), "9 of 9");
    const open = {
      items: [{ id: "plex", label: "Plex", detail: "", to: "/", button: "Open", status: "open" }],
      done: 0,
      total: 9,
      hidden: false,
      complete: false,
      fingerprint: "plex",
    };
    assert.equal(finishSetupVisible(open), true);
    assert.equal(finishSetupVisible({ ...open, hidden: true }), false);
    assert.equal(finishSetupVisible({ ...open, complete: true, items: [] }), false);
  });

  it("lists ticked items before the open ones", () => {
    const ordered = orderedFinishSetupItems([
      { id: "mail", label: "Mail", detail: "", to: "/", button: "Open", status: "open" },
      { id: "plex", label: "Plex", detail: "", to: "/", button: "Open", status: "done" },
    ]);
    assert.deepEqual(
      ordered.map((item) => item.id),
      ["plex", "mail"],
    );
  });
});
