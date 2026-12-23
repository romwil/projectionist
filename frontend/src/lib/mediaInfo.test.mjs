import assert from "node:assert/strict";
import test from "node:test";
import {
  bufferAheadSec,
  describeAudioStream,
  describeVideoStream,
  formatBitrate,
  formatBytes,
  formatLevel,
} from "./mediaInfo.ts";

test("bytes and bitrates read like Plex", () => {
  assert.equal(formatBytes(0), "");
  assert.equal(formatBytes(23_400_000_000), "21.79 GB");
  assert.equal(formatBitrate(34_052_000), "34.1 Mbps");
  assert.equal(formatBitrate(640_000), "640 kbps");
});

test("levels: H.264 41 → 4.1, HEVC 153 → 5.1", () => {
  assert.equal(formatLevel("h264", "41"), "4.1");
  assert.equal(formatLevel("hevc", 153), "5.1");
  assert.equal(formatLevel("h264", ""), "");
});

test("video rows include frame rate, chroma and coded size when it differs", () => {
  const rows = Object.fromEntries(
    describeVideoStream({
      index: 0, codec_type: "video", codec: "h264", width: 1920, height: 1080,
      coded_width: 1920, coded_height: 1088, frame_rate: 23.976, chroma: "4:2:0",
      bit_depth: 8, profile: "High", level: "41",
    }),
  );
  assert.equal(rows.Codec, "H264");
  assert.equal(rows.Level, "4.1");
  assert.equal(rows["Coded size"], "1920×1088");
  assert.equal(rows["Frame rate"], "23.976 fps");
  assert.equal(rows.Chroma, "4:2:0");
});

test("audio rows name the track, channels and sample rate", () => {
  const rows = Object.fromEntries(
    describeAudioStream({
      index: 1, codec_type: "audio", codec: "pcm_s24le", language: "eng",
      channels: 1, channel_layout: "mono", sample_rate: 48000, default: true,
    }),
  );
  assert.equal(rows.Track, "ENG · default");
  assert.equal(rows.Channels, "mono");
  assert.equal(rows["Sample rate"], "48.0 kHz");
});

test("buffer ahead reads the range under the playhead", () => {
  const ranges = [[0, 10], [30, 55]];
  const video = {
    currentTime: 32,
    buffered: { length: 2, start: (i) => ranges[i][0], end: (i) => ranges[i][1] },
  };
  assert.equal(bufferAheadSec(video), 23);
  assert.equal(bufferAheadSec({ ...video, currentTime: 20 }), 0);
});
