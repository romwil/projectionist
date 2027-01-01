import assert from "node:assert/strict";
import test from "node:test";
import {
  chatFullSuggestions,
  extractMessageActions,
  formatPickMeta,
  formatThreadRelativeTime,
  pickTitlePath,
  resolveActionFollowUp,
  resolveChatCuratorProfile,
  threadDisplayTitle,
} from "./chatFull.ts";

test("threadDisplayTitle prefers title, then thread_title, then default", () => {
  assert.equal(threadDisplayTitle({ title: "Rainy picks", thread_title: "Old" }), "Rainy picks");
  assert.equal(threadDisplayTitle({ thread_title: "Weekend queue" }), "Weekend queue");
  assert.equal(threadDisplayTitle({}), "New conversation");
});

test("formatThreadRelativeTime formats Today, Yesterday, weekday, and month/day", () => {
  const now = new Date(2026, 11, 5, 14, 0, 0).getTime(); // Sat Dec 5, 2026
  const todaySec = Math.floor(new Date(2026, 11, 5, 9, 0, 0).getTime() / 1000);
  const yesterdaySec = Math.floor(new Date(2026, 11, 4, 20, 0, 0).getTime() / 1000);
  const threeDaysAgoSec = Math.floor(new Date(2026, 11, 2, 12, 0, 0).getTime() / 1000);
  const olderSec = Math.floor(new Date(2026, 10, 28, 12, 0, 0).getTime() / 1000);

  assert.equal(formatThreadRelativeTime(todaySec, now), "Today");
  assert.equal(formatThreadRelativeTime(yesterdaySec, now), "Yesterday");
  assert.equal(formatThreadRelativeTime(threeDaysAgoSec, now), "Wed");
  assert.equal(formatThreadRelativeTime(olderSec, now), "Nov 28");
});

test("extractMessageActions collects and deduplicates actions from message and blocks", () => {
  const action = {
    type: "add_to_watchlist",
    status: "ok",
    label: "Added Harbor Signal to Watchlist",
    target: { type: "watchlist", label: "Open list", url: "/lists?tab=watchlist" },
  };
  const msg = {
    id: "m1",
    role: "assistant",
    action,
    actions: [action],
    blocks: [
      { type: "text", content: "Done." },
      { type: "action_result", action },
    ],
  };
  const extracted = extractMessageActions(msg);
  assert.equal(extracted.length, 1);
  assert.equal(extracted[0].type, "add_to_watchlist");
});

test("resolveActionFollowUp builds safe internal follow-up links and rejects unsafe URLs", () => {
  const remote = resolveActionFollowUp({
    type: "play",
    status: "ok",
    label: "Playing on Living Room TV",
    target: { type: "remote", id: "sess-1", label: "Open remote", url: "/remote/sess-1" },
  });
  assert.equal(remote.label, "Playing on Living Room TV");
  assert.equal(remote.linkLabel, "Open remote");
  assert.equal(remote.to, "/remote/sess-1");

  const unsafe = resolveActionFollowUp({
    type: "play",
    status: "ok",
    label: "Playing",
    target: { type: "remote", id: "sess-2", url: "javascript:alert(1)" },
  });
  assert.equal(unsafe.to, "/remote/sess-2");
});

test("formatPickMeta and pickTitlePath format inline poster picks", () => {
  assert.equal(
    formatPickMeta({ title: "Harbor Signal", year: 1951, explanation: { sentence: "Same director" } }),
    "1951 · Same director",
  );
  // Library movie (with tmdb_id + rating_key prefers canonical numeric tmdb route)
  assert.equal(
    pickTitlePath({ media_type: "movie", tmdb_id: 401, rating_key: "rk-401", in_library: true }),
    "/title/movie/401",
  );
  // Library movie with rating_key only uses id_type=rating_key
  assert.equal(
    pickTitlePath({ media_type: "movie", rating_key: "rk-42", in_library: true }),
    "/title/movie/rk-42?id_type=rating_key",
  );
  assert.equal(
    pickTitlePath({ media_type: "movie", plex_rating_key: "plex-9", in_library: true }),
    "/title/movie/plex-9?id_type=rating_key",
  );
  // Library show (tmdb_id, rating_key, tvdb_id)
  assert.equal(
    pickTitlePath({ media_type: "show", tmdb_id: 901, rating_key: "rk-show-1", in_library: true }),
    "/title/show/901",
  );
  assert.equal(
    pickTitlePath({ media_type: "show", rating_key: "rk-show-2", in_library: true }),
    "/title/show/rk-show-2?id_type=rating_key",
  );
  assert.equal(
    pickTitlePath({ media_type: "show", tvdb_id: 12345, in_library: true }),
    "/title/show/12345?id_type=tvdb",
  );
  // TMDB-only movie and show (including tv alias and tmdb: prefix normalization)
  assert.equal(
    pickTitlePath({ media_type: "movie", tmdb_id: 550, in_library: false }),
    "/title/movie/550",
  );
  assert.equal(
    pickTitlePath({ media_type: "show", tmdb_id: 901, in_library: false }),
    "/title/show/901",
  );
  assert.equal(
    pickTitlePath({ media_type: "tv", tmdb_id: "tmdb:902", in_library: false }),
    "/title/show/902",
  );
  // Episode and person picks
  assert.equal(
    pickTitlePath({ media_type: "episode", rating_key: "ep-77" }),
    "/title/episode/ep-77",
  );
  assert.equal(
    pickTitlePath({ media_type: "person", tmdb_person_id: 287 }),
    "/person/287",
  );
  // Id-less picks return null (internal SQLite id alone is not a TMDB id)
  assert.equal(pickTitlePath({ title: "No Id Film" }), null);
  assert.equal(pickTitlePath({ media_type: "movie", id: 12, title: "Local Row Only" }), null);
  assert.equal(pickTitlePath(null), null);
});

test("resolveChatCuratorProfile prefers member curator from /api/curators context", () => {
  const profile = resolveChatCuratorProfile(
    {
      curators: [
        { id: "c-1", name: "Maren", tagline: "Quiet midnight programmer" },
        { id: "c-2", name: "Alden", tagline: "Classic cinema archivist" },
      ],
      defaultCuratorId: "c-1",
      defaultYouthCuratorId: "c-1",
      userCuratorId: "c-2",
      activeCuratorId: "c-2",
      isYouth: false,
      isOwner: false,
    },
    null,
    [],
  );
  assert.equal(profile.name, "Alden");
  assert.equal(profile.initial, "A");
  assert.equal(profile.tagline, "Classic cinema archivist");
  assert.equal(chatFullSuggestions(false).length, 3);
  assert.equal(chatFullSuggestions(true).length, 3);
});

test("resolveChatCuratorProfile names the member's curator as the server does", () => {
  const ctx = {
    curators: [{ id: "c-1", name: "Maren" }, { id: "c-2", name: "Alden" }],
    defaultCuratorId: "c-1",
    defaultYouthCuratorId: "c-1",
    userCuratorId: null,
    activeCuratorId: "c-1",
    curatorName: "Roger",
    isYouth: false,
    isOwner: false,
  };
  assert.equal(resolveChatCuratorProfile(ctx, null, []).name, "Roger");
  // A conversation held with another voice keeps that voice's name.
  assert.equal(resolveChatCuratorProfile(ctx, null, [], "c-2").name, "Alden");
});
