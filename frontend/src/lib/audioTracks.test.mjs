import assert from "node:assert/strict";
import test from "node:test";

import {
  audioTrackStorageKey,
  formatAudioChannelLabel,
  formatAudioTrackLabel,
  isCommentaryTrack,
  loadSavedAudioTrack,
  matchHlsAudioTrackIndex,
  normalizeAudioTracks,
  persistSavedAudioTrack,
} from "./audioTracks.ts";

function makeMemoryStorage() {
  const map = new Map();
  return {
    getItem: (k) => (map.has(k) ? map.get(k) : null),
    setItem: (k, v) => map.set(k, String(v)),
    removeItem: (k) => map.delete(k),
  };
}

test("formatAudioChannelLabel formats mono, stereo, 5.1, 7.1, and layout fallbacks", () => {
  assert.equal(formatAudioChannelLabel(1), "Mono");
  assert.equal(formatAudioChannelLabel(2), "Stereo");
  assert.equal(formatAudioChannelLabel(6), "5.1");
  assert.equal(formatAudioChannelLabel(8), "7.1");
  assert.equal(formatAudioChannelLabel(4), "4 ch");
  assert.equal(formatAudioChannelLabel(0, "5.1(side)"), "5.1");
  assert.equal(formatAudioChannelLabel(0, "stereo"), "Stereo");
});

test("formatAudioTrackLabel formats language, channels, and commentary", () => {
  assert.equal(
    formatAudioTrackLabel({ id: "1", language: "English", channels: 6 }),
    "English · 5.1",
  );
  assert.equal(
    formatAudioTrackLabel({ id: "2", language_code: "jpn", channels: 2 }),
    "Japanese · Stereo",
  );
  assert.equal(
    formatAudioTrackLabel({
      id: "3",
      language: "English",
      channels: 2,
      title: "Director Commentary",
    }),
    "English · Stereo · Commentary",
  );
  assert.equal(
    formatAudioTrackLabel({ id: "4", language: "English", channels: 8 }),
    "English · 7.1",
  );
  assert.equal(isCommentaryTrack({ title: "Cast Commentary" }), true);
  assert.equal(isCommentaryTrack({ title: "Main Audio" }), false);
});

test("audio track storage keys and persistence are scoped per member and title", () => {
  assert.equal(audioTrackStorageKey("m-1", "rk-5"), "projectionist.audio_track.m-1:rk-5");
  assert.equal(audioTrackStorageKey("", "rk-5"), "projectionist.audio_track.device:rk-5");
  assert.equal(audioTrackStorageKey("m-1", ""), "");
  assert.notEqual(audioTrackStorageKey("a:b", "c"), audioTrackStorageKey("a", "b:c"));

  const storage = makeMemoryStorage();
  assert.equal(loadSavedAudioTrack("m-1", "rk-5", storage), "");
  persistSavedAudioTrack("m-1", "rk-5", "202", storage);
  assert.equal(loadSavedAudioTrack("m-1", "rk-5", storage), "202");
  assert.equal(loadSavedAudioTrack("m-2", "rk-5", storage), "");
  assert.equal(loadSavedAudioTrack("m-1", "rk-9", storage), "");
  persistSavedAudioTrack("m-1", "rk-5", "", storage);
  assert.equal(loadSavedAudioTrack("m-1", "rk-5", storage), "");
});

test("normalizeAudioTracks preserves selected track or falls back to default", () => {
  const tracks = normalizeAudioTracks(
    [
      { id: "201", language: "English", channels: 6, default: true },
      { id: "202", language: "Japanese", channels: 2, default: false },
    ],
    "202",
  );
  assert.equal(tracks.length, 2);
  assert.equal(tracks[0].selected, false);
  assert.equal(tracks[1].selected, true);
});

test("matchHlsAudioTrackIndex matches by audio URL or position", () => {
  const serverTracks = [
    { id: "1", language: "English", language_code: "eng", channels: 6 },
    { id: "2", language: "Japanese", language_code: "jpn", channels: 2 },
  ];
  const hlsTracks = [
    { name: "English · 5.1", lang: "eng", url: "/api/playback/sessions/s/t/audio/1/stream.m3u8" },
    { name: "Japanese · Stereo", lang: "jpn", url: "/api/playback/sessions/s/t/audio/2/stream.m3u8" },
  ];
  assert.equal(matchHlsAudioTrackIndex(hlsTracks, serverTracks[1], serverTracks), 1);
  assert.equal(matchHlsAudioTrackIndex(hlsTracks, serverTracks[0], serverTracks), 0);
});
