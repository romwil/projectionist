import assert from "node:assert/strict";
import { describe, it } from "node:test";

import {
  activePinnedMessages,
  bellItemView,
  countBellUnread,
  filterOutPinnedNotifications,
  groupActivity,
  isUnread,
  ringShare,
  splitBellItems,
  taskToJob,
  workingLine,
} from "./bellPanel.ts";

describe("bell panel: For you", () => {
  it("shows an access request with Approve / Not now for the owner only", () => {
    const item = { id: "n1", kind: "access-request", title: "Placeholder wants to join", related_id: 7 };
    assert.deepEqual(bellItemView(item, { isOwner: true }).actions, ["approve-access", "decline-access"]);
    assert.deepEqual(bellItemView(item).actions, []);
    assert.deepEqual(bellItemView({ ...item, read_at: 5 }, { isOwner: true }).actions, []);
  });

  it("offers the owner one-tap Apply on a Live Studio tune-up until it's read", () => {
    const item = { id: "t1", kind: "live-studio", title: "Tune-up", payload: { suggestion_id: "sg", path: "/x" } };
    assert.deepEqual(bellItemView(item, { isOwner: true }).actions, ["apply-suggestion"]);
    assert.equal(bellItemView(item, { isOwner: true }).icon, "live_tv");
    assert.deepEqual(bellItemView(item).actions, []);
    assert.deepEqual(bellItemView({ ...item, read_at: 5 }, { isOwner: true }).actions, []);
    assert.deepEqual(bellItemView({ ...item, payload: { path: "/x" } }, { isOwner: true }).actions, []);
  });

  it("lets the owner answer a room knock with Let in / No", () => {
    const item = { id: "k1", kind: "approval", title: "Someone wants to join", related_id: "ap-1" };
    assert.deepEqual(bellItemView(item, { isOwner: true }).actions, ["let-in", "refuse"]);
    assert.deepEqual(bellItemView(item).actions, []);
    assert.deepEqual(bellItemView({ ...item, read_at: 5 }, { isOwner: true }).actions, []);
  });

  it("lets the owner send or decline a held request", () => {
    const item = {
      id: "h1",
      kind: "approval",
      title: "A request is waiting",
      related_id: "ap-h",
      payload: { approval_kind: "held_request", held_id: "held-1" },
    };
    assert.deepEqual(bellItemView(item, { isOwner: true }).actions, ["send-seerr", "decline-held"]);
    assert.deepEqual(bellItemView(item).actions, []);
  });

  it("uses a person's initial for shares and a poster whenever a title has one", () => {
    const share = bellItemView({ id: "a", kind: "recommendation", from_display_name: "avery", title: "Avery recommends" });
    assert.equal(share.initial, "A");
    const rec = bellItemView({
      id: "a2",
      kind: "recommendation",
      poster_url: "/rec.jpg",
      title: "Avery recommends",
    });
    assert.equal(rec.posterUrl, "/rec.jpg");
    const arrival = bellItemView({ id: "b", kind: "arrival", poster_url: "/p.jpg", title: "New" });
    assert.equal(arrival.posterUrl, "/p.jpg");
    assert.equal(arrival.icon, "movie");
    const newEp = bellItemView({
      id: "b2",
      kind: "new-episode",
      poster_url: "/ep.jpg",
      title: "New episode of Placeholder Show",
      body: "S1 E3 · Placeholder Episode",
      payload: { path: "/title/rk-show-1" },
    });
    assert.equal(newEp.posterUrl, "/ep.jpg");
    assert.equal(newEp.icon, "tv");
    assert.equal(newEp.href, "/title/rk-show-1");
  });

  it("is unread until read or dismissed, and only links to app paths", () => {
    assert.equal(isUnread({}), true);
    assert.equal(isUnread({ read_at: 1 }), false);
    assert.equal(isUnread({ seen_at: 1 }), false);
    assert.equal(bellItemView({ id: "c", kind: "account", payload: { path: "/settings/apple-tv" } }).href, "/settings/apple-tv");
    assert.equal(bellItemView({ id: "d", kind: "account", payload: { path: "https://example.com" } }).href, null);
    assert.equal(bellItemView({ id: "e", kind: "household-message", title: "From Owner" }).icon, "campaign");
  });

  it("filters and sorts active pinned household messages newest first", () => {
    const now = 2_000;
    const msgs = [
      { id: "old", notification_id: "n1", body: "First", from_name: "Owner", created_at: 1_000, expires_at: 5_000, read: false, banner: true },
      { id: "expired", notification_id: "n2", body: "Gone", from_name: "Owner", created_at: 1_900, expires_at: 1_999, read: false, banner: true },
      { id: "blank", notification_id: "n3", body: "   ", from_name: "Owner", created_at: 1_950, expires_at: 5_000, read: false, banner: true },
      { id: "new", notification_id: "n4", body: "Latest", from_name: "Owner", created_at: 1_500, expires_at: 5_000, read: false, banner: false },
    ];
    assert.deepEqual(
      activePinnedMessages(msgs, now).map((m) => m.id),
      ["new", "old"],
    );
  });

  it("omits regular inbox rows already shown as pinned household messages", () => {
    const pinned = [
      { id: "msg-1", notification_id: "n-msg-1" },
      { id: "msg-2", notification_id: "n-msg-2" },
    ];
    const items = [
      { id: "n-msg-1", kind: "household-message", related_id: "msg-1", title: "From Owner" },
      { id: "n-other-id", kind: "household-message", related_id: "msg-2", title: "From Owner" },
      { id: "n-expired", kind: "household-message", related_id: "msg-old", title: "From Owner" },
      { id: "n-share", kind: "recommendation", title: "Avery recommends" },
    ];
    assert.deepEqual(
      filterOutPinnedNotifications(items, pinned).map((i) => i.id),
      ["n-expired", "n-share"],
    );
  });

  it("counts unread pinned messages without double-counting inbox rows", () => {
    const pinned = [
      { id: "msg-1", notification_id: "n-msg-1", body: "Hi", from_name: "Owner", created_at: 100, expires_at: 9_999, read: false, banner: true },
    ];
    const items = [
      { id: "n-msg-1", kind: "household-message", related_id: "msg-1" },
      { id: "n-share", kind: "recommendation" },
    ];
    assert.deepEqual(
      countBellUnread({ items, pinned, serverUnread: 2, itemsLoaded: true }),
      { forYouUnread: 2, needsYouUnread: 0, bellUnread: 2 },
    );
    assert.deepEqual(
      countBellUnread({ items: [], pinned, serverUnread: 0, itemsLoaded: false }),
      { forYouUnread: 1, needsYouUnread: 0, bellUnread: 1 },
    );
    assert.deepEqual(
      countBellUnread({ items: [], pinned: [{ ...pinned[0], read: true }], serverUnread: 0, itemsLoaded: true }),
      { forYouUnread: 0, needsYouUnread: 0, bellUnread: 0 },
    );
    assert.deepEqual(
      countBellUnread({ items, pinned, serverUnread: 25, itemsLoaded: true }),
      { forYouUnread: 2, needsYouUnread: 0, bellUnread: 25 },
    );
  });

  it("splits access requests and alerts onto Needs you", () => {
    const split = splitBellItems([
      { id: "a", kind: "recommendation" },
      { id: "b", kind: "access-request" },
      { id: "c", kind: "owner-alert" },
      { id: "d", kind: "arrival" },
    ]);
    assert.deepEqual(split.forYou.map((item) => item.id), ["a", "d"]);
    assert.deepEqual(split.needsYou.map((item) => item.id), ["b", "c"]);
  });

  it("names the first running job as one quiet line", () => {
    assert.equal(workingLine([]), "");
    assert.equal(
      workingLine([{ label: "Library sync", percent: 64, state: "running" }]),
      "Library sync · 64%",
    );
    assert.equal(workingLine([{ label: "Fetch subtitles", percent: null, state: "running" }]), "Fetch subtitles");
  });
});

describe("bell panel: Activity", () => {
  const now = 1_000_000;
  it("groups running, needs you (failures in the last day) and done", () => {
    const jobs = [
      { id: "1", label: "Sync", detail: "", percent: 40, state: "running", finishedAt: null, taskName: null },
      { id: "2", label: "Subs", detail: "", percent: null, state: "failed", finishedAt: now - 60, taskName: "subs" },
      { id: "3", label: "Old", detail: "", percent: null, state: "failed", finishedAt: now - 3 * 86400, taskName: "old" },
      { id: "4", label: "Done", detail: "", percent: null, state: "done", finishedAt: now - 10, taskName: "d" },
    ];
    const groups = groupActivity(jobs, now);
    assert.deepEqual(groups.running.map((j) => j.id), ["1"]);
    assert.deepEqual(groups.needsYou.map((j) => j.id), ["2"]);
    assert.deepEqual(groups.done.map((j) => j.id), ["4"]);
  });

  it("turns scheduled tasks into rows", () => {
    const running = taskToJob({ name: "subtitle_fetch", running: true, progress: { current: 3, total: 12 } });
    assert.equal(running.state, "running");
    assert.equal(running.detail, "3 of 12");
    assert.equal(running.percent, 25);
    const failed = taskToJob({ name: "backup", last_status: "failed", last_finished_at: 5, quarantine: { last_error: "Disk full" } });
    assert.equal(failed.state, "failed");
    assert.equal(failed.detail, "Disk full");
    assert.equal(taskToJob({ name: "idle", last_status: "skipped" }), null);
  });

  it("rings the avatar only while something runs", () => {
    assert.equal(ringShare([]), null);
    assert.equal(ringShare([{ state: "done", percent: null }]), null);
    assert.equal(ringShare([{ state: "running", percent: null }]), 0.25);
    assert.equal(ringShare([{ state: "running", percent: 40 }, { state: "running", percent: 60 }]), 0.5);
  });
});
