import assert from "node:assert/strict";
import { describe, it } from "node:test";
import {
  DEFAULT_NOTIFICATION_PREFS,
  NOTIFICATION_CHANNELS,
  NOTIFICATION_MATRIX_ROWS,
  describeTestPushResult,
  isLockedNotificationPref,
  normalizeNotificationPrefs,
  toggleNotificationPref,
} from "./notificationPrefs.ts";

describe("notificationPrefs", () => {
  it("matches the board's six kinds and three channels", () => {
    assert.deepEqual(
      NOTIFICATION_MATRIX_ROWS.map((r) => r.kind),
      [
        "curator_note",
        "weekly_letter",
        "arrival",
        "new_in_collection",
        "household_message",
        "security",
      ],
    );
    assert.deepEqual(
      NOTIFICATION_CHANNELS.map((c) => c.id),
      ["app", "email", "push"],
    );
  });

  it("keeps security app and email locked true on normalize and toggle", () => {
    assert.equal(isLockedNotificationPref("security", "app"), true);
    assert.equal(isLockedNotificationPref("security", "email"), true);
    assert.equal(isLockedNotificationPref("security", "push"), false);

    const normalized = normalizeNotificationPrefs({
      security: { app: false, email: false, push: true },
      weekly_letter: { email: false },
    });
    assert.equal(normalized.security.app, true);
    assert.equal(normalized.security.email, true);
    assert.equal(normalized.security.push, true);
    assert.equal(normalized.weekly_letter.email, false);
    assert.equal(normalized.weekly_letter.app, false);

    assert.equal(toggleNotificationPref(normalized, "security", "app"), null);
    assert.equal(toggleNotificationPref(normalized, "security", "email"), null);

    const toggledPush = toggleNotificationPref(normalized, "security", "push");
    assert.ok(toggledPush);
    assert.equal(toggledPush.security.push, false);
  });

  it("toggles unlocked cells immutably", () => {
    const next = toggleNotificationPref(DEFAULT_NOTIFICATION_PREFS, "curator_note", "email");
    assert.ok(next);
    assert.equal(next.curator_note.email, true);
    assert.equal(DEFAULT_NOTIFICATION_PREFS.curator_note.email, false);
    assert.equal(next.curator_note.app, true);
  });

  it("maps test push outcomes to clean toast tones", () => {
    assert.deepEqual(
      describeTestPushResult({ ok: true, status: "sent", notified: 1, detail: "Test push sent." }),
      { tone: "success", text: "Test push sent." },
    );
    assert.equal(
      describeTestPushResult({
        ok: false,
        status: "not_configured",
        detail: "No push destinations configured.",
      }).tone,
      "info",
    );
    assert.equal(
      describeTestPushResult({
        ok: false,
        status: "unavailable",
        detail: "Push transport unavailable.",
      }).tone,
      "info",
    );
    assert.equal(describeTestPushResult(null).tone, "error");
  });
});
