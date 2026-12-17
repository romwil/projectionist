import assert from "node:assert/strict";
import { describe, it } from "node:test";
import {
  filterListsBySource,
  formatCourseProgress,
  formatListCardSubtitle,
  formatListDetailEyebrow,
  formatListRuntime,
  formatSharedWithSummary,
  moveListItem,
  pickCourseInProgress,
  pickShuffleItem,
} from "./listsFormat.ts";

describe("listsFormat", () => {
  it("formats list runtimes into hours and minutes", () => {
    assert.equal(formatListRuntime(0, 0), "");
    assert.equal(formatListRuntime(48), "48m");
    assert.equal(formatListRuntime(120), "2h");
    assert.equal(formatListRuntime(672), "11h 12m");
    assert.equal(formatListRuntime(undefined, 95 * 60000), "1h 35m");
  });

  it("formats card subtitles by source and sharing", () => {
    assert.equal(
      formatListCardSubtitle({
        id: "1",
        user_id: "u1",
        name: "Autumn picks",
        description: "",
        list_kind: "playlist",
        visibility: "private",
        source: "mine",
        item_count: 1,
      }),
      "1 title · Made by you",
    );
    assert.equal(
      formatListCardSubtitle({
        id: "2",
        user_id: "u2",
        name: "Friday picks",
        description: "",
        list_kind: "playlist",
        visibility: "private",
        source: "shared",
        owner: { id: "u2", name: "Maya" },
        item_count: 4,
      }),
      "4 titles · Shared by Maya",
    );
    assert.equal(
      formatListCardSubtitle({
        id: "3",
        user_id: "u1",
        name: "Studio essentials",
        description: "",
        list_kind: "playlist",
        visibility: "private",
        source: "curator",
        curator_name: "Sam",
        item_count: 8,
      }),
      "8 titles · From Sam",
    );
  });

  it("formats detail eyebrow and shared summary", () => {
    const eyebrow = formatListDetailEyebrow({
      id: "1",
      user_id: "u1",
      name: "Weekend marathon",
      description: "",
      list_kind: "playlist",
      visibility: "private",
      item_count: 3,
      total_runtime_min: 315,
    });
    assert.equal(eyebrow, "List · 3 titles · 5h 15m");

    assert.equal(
      formatSharedWithSummary([
        { member_id: "u2", name: "Maya", can_edit: true },
        { member_id: "u3", name: "Jordan", can_edit: false },
      ]),
      "Shared with Maya (can edit), Jordan",
    );
    assert.equal(formatSharedWithSummary([]), "");
  });

  it("filters lists by source and reorders items immutably", () => {
    const lists = [
      { id: "a", user_id: "u1", name: "Mine", description: "", list_kind: "playlist", visibility: "private", source: "mine" },
      { id: "b", user_id: "u2", name: "Shared", description: "", list_kind: "playlist", visibility: "private", source: "shared" },
      { id: "c", user_id: "u1", name: "Curator", description: "", list_kind: "playlist", visibility: "private", source: "curator" },
    ];
    assert.equal(filterListsBySource(lists, "all").length, 3);
    assert.deepEqual(filterListsBySource(lists, "mine").map((x) => x.id), ["a"]);
    assert.deepEqual(filterListsBySource(lists, "shared").map((x) => x.id), ["b"]);
    assert.deepEqual(filterListsBySource(lists, "curator").map((x) => x.id), ["c"]);

    const initial = ["a", "b", "c"];
    assert.deepEqual(moveListItem(initial, 0, 2), ["b", "c", "a"]);
    assert.deepEqual(moveListItem(initial, 2, 0), ["c", "a", "b"]);
    assert.deepEqual(initial, ["a", "b", "c"]);
  });

  it("picks shuffle item only from playable library titles", () => {
    const picked = pickShuffleItem(
      [
        { id: "1", list_id: "l", media_type: "movie", title: "Unowned", position: 0, note: "", in_library: false, rating_key: null },
        { id: "2", list_id: "l", media_type: "movie", title: "Playable A", position: 1, note: "", in_library: true, rating_key: "rk-1" },
        { id: "3", list_id: "l", media_type: "movie", title: "Playable B", position: 2, note: "", in_library: true, rating_key: "rk-2" },
      ],
      () => 0.75,
    );
    assert.equal(picked?.id, "3");
    assert.equal(pickShuffleItem([]), null);
  });
});

describe("courses", () => {
  const course = (over = {}) => ({
    id: "c1",
    list_kind: "course",
    item_count: 5,
    watched_count: 2,
    in_progress_count: 0,
    updated_at: 10,
    next_item: { id: "i3", title: "Title C", rating_key: "rk-c", in_library: true },
    ...over,
  });

  it("filters to courses only", () => {
    const lists = [course(), { id: "l1", list_kind: "list", source: "mine" }];
    assert.deepEqual(filterListsBySource(lists, "courses").map((l) => l.id), ["c1"]);
  });

  it("formats course progress and clamps it", () => {
    assert.equal(formatCourseProgress(course()), "2 of 5 watched");
    assert.equal(formatCourseProgress(course({ watched_count: 9 })), "5 of 5 watched");
    assert.equal(formatCourseProgress(course({ item_count: 0 })), "");
    assert.equal(formatCourseProgress({ list_kind: "list", item_count: 5, watched_count: 2 }), "");
  });

  it("offers the most recent started course with a playable next title", () => {
    const older = course({ id: "old", updated_at: 1 });
    const newer = course({ id: "new", updated_at: 20 });
    assert.equal(pickCourseInProgress([older, newer]).id, "new");
    assert.equal(pickCourseInProgress([course({ watched_count: 0 })]), null);
    assert.equal(
      pickCourseInProgress([course({ next_item: { id: "x", title: "X", rating_key: "rk", in_library: false } })]),
      null,
    );
    assert.equal(pickCourseInProgress([course({ list_kind: "list" })]), null);
    assert.equal(pickCourseInProgress([course({ watched_count: 0, in_progress_count: 1 })]).id, "c1");
  });
});
