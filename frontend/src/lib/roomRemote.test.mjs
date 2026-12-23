import assert from "node:assert/strict";
import test from "node:test";
import {
  applyCommandResultToRoom,
  formatClockMs,
  formatNowPlayingMeta,
  formatRemainingMs,
  friendlyCommandFeedback,
  mapRemoteKeyToCommand,
  normalizeRooms,
  pickInitialRoomId,
  roomStatusLabel,
  roomStatusTone,
  scrubberPercent,
} from "./roomRemote.ts";

test("normalizeRooms parses active and idle rooms safely", () => {
  const rooms = normalizeRooms({
    rooms: [
      {
        id: "room-living",
        name: "Living Room TV",
        kind: "tv",
        status: "playing",
        session_id: "sess-1",
        started_by: "Alex",
        can_control: true,
        now_playing: {
          title: "Harbor Light",
          rating_key: "movie-1",
          year: 1951,
          poster_url: "/api/library/art/movie/5151?id_type=tmdb&kind=poster",
          position_ms: 2_292_000,
          duration_ms: 5_452_000,
          subtitles_on: true,
          volume: 80,
          muted: false,
        },
      },
      {
        id: "room-den",
        name: "Den TV",
        kind: "tv",
        status: "idle",
        now_playing: null,
      },
      { id: "", name: "Ignored" },
    ],
  });
  assert.equal(rooms.length, 2);
  assert.equal(rooms[0].status, "playing");
  assert.equal(rooms[0].started_by, "Alex");
  assert.equal(rooms[0].now_playing?.title, "Harbor Light");
  assert.equal(rooms[0].now_playing?.subtitles_on, true);
  assert.equal(rooms[0].now_playing?.volume, 80);
  assert.equal(rooms[1].status, "idle");
  assert.equal(rooms[1].now_playing, null);
});

test("pickInitialRoomId prefers explicit room, then active room, then first", () => {
  const rooms = normalizeRooms({
    rooms: [
      { id: "r1", name: "Bedroom", kind: "tv", status: "idle" },
      { id: "r2", name: "Living Room", kind: "tv", status: "playing" },
    ],
  });
  assert.equal(pickInitialRoomId(rooms), "r2");
  assert.equal(pickInitialRoomId(rooms, "r1"), "r1");
  assert.equal(pickInitialRoomId(rooms, "missing"), "r2");
  assert.equal(pickInitialRoomId([]), "");
});

test("clock, remaining, scrubber, and metadata format to board style", () => {
  assert.equal(formatClockMs(2_292_000), "38:12");
  assert.equal(formatClockMs(3_661_000), "1:01:01");
  assert.equal(formatRemainingMs(2_292_000, 5_452_000), "-52:40");
  assert.equal(formatRemainingMs(10_000, 0), "");
  assert.equal(scrubberPercent(2_292_000, 5_452_000), 42);
  assert.equal(
    formatNowPlayingMeta({ title: "Harbor Light", rating_key: "m1", year: 1951, position_ms: 0, duration_ms: 0 }, "Alex"),
    "1951 · started by Alex",
  );
  assert.equal(
    formatNowPlayingMeta(
      {
        title: "Night Desk",
        rating_key: "ep1",
        subtitle: "S01E02 · Late Call",
        position_ms: 0,
        duration_ms: 0,
      },
      "Sam",
    ),
    "S01E02 · Late Call · started by Sam",
  );
});

test("status labels, tones, keyboard map, and command result reducer", () => {
  assert.equal(roomStatusLabel("playing"), "Playing");
  assert.equal(roomStatusTone("playing"), "ok");
  assert.equal(roomStatusLabel("paused"), "Paused");
  assert.equal(roomStatusTone("paused"), "warn");
  assert.equal(roomStatusLabel("offline"), "Offline");
  assert.equal(roomStatusTone("offline"), "err");
  assert.equal(roomStatusLabel("idle"), "Idle");
  assert.equal(roomStatusTone("idle"), "mut");

  assert.equal(mapRemoteKeyToCommand("ArrowUp"), "up");
  assert.equal(mapRemoteKeyToCommand("Enter"), "ok");
  assert.equal(mapRemoteKeyToCommand(" "), "toggle");
  assert.equal(mapRemoteKeyToCommand("x"), null);

  const [room] = normalizeRooms({
    rooms: [
      {
        id: "r1",
        name: "Living Room",
        kind: "tv",
        status: "playing",
        now_playing: {
          title: "Harbor Light",
          rating_key: "m1",
          position_ms: 30_000,
          duration_ms: 100_000,
          subtitles_on: false,
          volume: 100,
          muted: false,
        },
      },
    ],
  });
  const paused = applyCommandResultToRoom(room, {
    ok: true,
    status: "paused",
    state: "paused",
    position_ms: 40_000,
    subtitles_on: true,
    volume: 70,
    muted: false,
  });
  assert.equal(paused.status, "paused");
  assert.equal(paused.now_playing?.position_ms, 40_000);
  assert.equal(paused.now_playing?.subtitles_on, true);
  assert.equal(paused.now_playing?.volume, 70);
  assert.equal(friendlyCommandFeedback("subtitles", { ok: true, subtitles_on: true }), "Subtitles on");
});
