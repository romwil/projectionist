import assert from "node:assert/strict";
import { describe, it } from "node:test";
import {
  DRAFT_STORAGE_KEY,
  MESSAGE_MAX_BODY,
  clearDraft,
  defaultDraft,
  durationHint,
  eligibleMembers,
  formatAudienceSummary,
  formatChannelSummary,
  formatExpirySummary,
  formatMessageDate,
  loadDraft,
  messageStatus,
  previewBodyText,
  resolveRecipientCount,
  saveDraft,
  sendButtonLabel,
  statusLabel,
  statusTone,
} from "./adminMessages.ts";

function makeMemoryStorage() {
  const map = new Map();
  return {
    getItem(key) {
      return map.has(key) ? map.get(key) : null;
    },
    setItem(key, value) {
      map.set(key, String(value));
    },
    removeItem(key) {
      map.delete(key);
    },
  };
}

const MEMBERS = [
  { id: "owner-1", display_name: "Owner", role: "owner", is_youth: false, disabled: false },
  { id: "adult-1", display_name: "Adult One", role: "member", is_youth: false, disabled: false },
  { id: "adult-2", display_name: "Adult Two", role: "member", is_youth: false, disabled: false },
  { id: "youth-1", display_name: "Young One", role: "member", is_youth: true, disabled: false },
  { id: "gone-1", display_name: "Gone", role: "member", is_youth: false, disabled: true },
];

describe("adminMessages", () => {
  it("filters eligible members excluding disabled accounts and the sender", () => {
    const pool = eligibleMembers(MEMBERS, "owner-1");
    assert.deepEqual(
      pool.map((m) => m.id),
      ["adult-1", "adult-2", "youth-1"],
    );
  });

  it("matches server recipient rules for everyone, adults, and chosen members", () => {
    assert.equal(
      resolveRecipientCount(MEMBERS, {
        audience: "everyone",
        memberIds: [],
        currentUserId: "owner-1",
      }),
      2,
    );
    assert.equal(
      resolveRecipientCount(MEMBERS, {
        audience: "adults",
        memberIds: [],
        currentUserId: "owner-1",
      }),
      2,
    );
    assert.equal(
      resolveRecipientCount(MEMBERS, {
        audience: "members",
        memberIds: ["youth-1", "gone-1", "owner-1"],
        currentUserId: "owner-1",
      }),
      1,
    );
    assert.equal(
      resolveRecipientCount(MEMBERS, {
        audience: "members",
        memberIds: ["adult-1", "youth-1"],
        currentUserId: "owner-1",
      }),
      2,
    );
  });

  it("formats send button labels and duration hints", () => {
    assert.equal(sendButtonLabel(0), "Send");
    assert.equal(sendButtonLabel(1), "Send to 1 person");
    assert.equal(sendButtonLabel(4), "Send to 4 people");
    assert.equal(sendButtonLabel(4, true), "Sending…");
    assert.equal(durationHint(1), "Shows for 1 day, or until you withdraw it");
    assert.equal(durationHint(7), "Shows for 7 days, or until you withdraw it");
  });

  it("formats previews, dates, channels, audiences, and statuses", () => {
    assert.equal(previewBodyText("   "), "Your note appears here as you type.");
    assert.equal(previewBodyText("  Movie   night  "), "Movie night");

    const nov20 = Date.UTC(2026, 10, 20, 12, 0, 0) / 1000;
    assert.equal(formatMessageDate(nov20), "Nov 20");
    assert.equal(formatMessageDate(0), "");

    assert.equal(formatAudienceSummary({ audience: "everyone" }), "Everyone");
    assert.equal(formatAudienceSummary({ audience: "adults" }), "Adults");
    assert.equal(
      formatAudienceSummary({ audience: "members", member_ids: ["adult-1"] }),
      "1 member",
    );
    assert.equal(
      formatAudienceSummary({ audience: "members", member_ids: ["adult-1", "youth-1"] }),
      "2 members",
    );

    assert.equal(
      formatChannelSummary({ banner: true, email: false, push: true }),
      "Bell · Banner · Push",
    );
    assert.equal(formatChannelSummary({ banner: false, email: false, push: false }), "Bell");

    const now = 10_000;
    assert.equal(messageStatus({ expires_at: now + 86400 * 3, withdrawn_at: null }, now), "live");
    assert.equal(messageStatus({ expires_at: now - 10, withdrawn_at: null }, now), "expired");
    assert.equal(messageStatus({ expires_at: now + 86400, withdrawn_at: now - 5 }, now), "withdrawn");
    assert.equal(statusTone("live"), "ok");
    assert.equal(statusTone("withdrawn"), "mut");
    assert.equal(statusLabel("live"), "Live");
    assert.equal(statusLabel("expired"), "Expired");
    assert.equal(statusLabel("withdrawn"), "Withdrawn");
    assert.equal(
      formatExpirySummary({ expires_at: now + 86400 * 6, withdrawn_at: null }, now),
      "Expires in 6 days",
    );
    assert.equal(
      formatExpirySummary({ expires_at: now + 3600, withdrawn_at: null }, now),
      "Expires in 1 day",
    );
  });

  it("persists, clamps, validates, and clears drafts safely", () => {
    const storage = makeMemoryStorage();
    assert.equal(loadDraft(storage), null);

    const longBody = "x".repeat(MESSAGE_MAX_BODY + 40);
    assert.equal(
      saveDraft(
        {
          ...defaultDraft(),
          body: longBody,
          audience: "members",
          memberIds: ["adult-1"],
          banner: false,
          email: true,
          push: true,
          days: 14,
        },
        storage,
      ),
      true,
    );

    const loaded = loadDraft(storage);
    assert.ok(loaded);
    assert.equal(loaded.body.length, MESSAGE_MAX_BODY);
    assert.equal(loaded.audience, "members");
    assert.deepEqual(loaded.memberIds, ["adult-1"]);
    assert.equal(loaded.banner, false);
    assert.equal(loaded.email, true);
    assert.equal(loaded.push, true);
    assert.equal(loaded.days, 14);

    clearDraft(storage);
    assert.equal(loadDraft(storage), null);

    storage.setItem(DRAFT_STORAGE_KEY, "{not-valid-json");
    assert.equal(loadDraft(storage), null);
  });
});
