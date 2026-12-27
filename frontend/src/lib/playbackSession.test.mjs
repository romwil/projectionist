import assert from "node:assert/strict";
import test from "node:test";

import { chooseWebPlayback } from "./enginePlayback";
import { nativePlayOn, nativeSessionForPlayer, openSession } from "./playbackSession";

const OPENED = {
  session_id: "s-1",
  native: true,
  master_url: "/api/playback/sessions/s-1/tok/master.m3u8",
  start_offset_ms: 0,
  plan: "remux",
  backend: "file",
  playable: true,
};

function fakeTransport(answers = {}) {
  const calls = [];
  return {
    calls,
    async post(path, body) {
      calls.push(["POST", path, body]);
      if (path === "/playback/sessions") return answers.open ?? OPENED;
      if (path.endsWith("/seek")) return { ...OPENED, start_offset_ms: body.position_ms, version: 2 };
      if (path.endsWith("/quality")) return { ...OPENED, quality: { current: body.quality } };
      return { ok: true };
    },
    async get(path) {
      calls.push(["GET", path]);
      return { backend: "file", swaps: [] };
    },
  };
}

test("nativePlayOn follows the capability only", () => {
  assert.equal(nativePlayOn({ capabilities: { native_play: 1 } }), true);
  assert.equal(nativePlayOn({ capabilities: {} }), false);
  assert.equal(nativePlayOn({ features: { native_play: true } }), false);
  assert.equal(nativePlayOn(null), false);
});

test("the open answer plays as an engine session on its master URL", () => {
  const shaped = nativeSessionForPlayer(OPENED);
  assert.equal(shaped.engine, true);
  assert.equal(shaped.native, true);
  assert.equal(shaped.stream_url, OPENED.master_url);
  assert.equal(nativeSessionForPlayer({ session_id: "", master_url: "" }), null);
  const direct = nativeSessionForPlayer({ ...OPENED, plan: "direct" });
  assert.equal(direct.plan, "remux");
  assert.equal(direct.native_plan, "direct");
});

test("openSession names the pick a play came from, only when there is one", async () => {
  const transport = fakeTransport();
  await openSession("rk-1", { rec: "chat:m1" }, transport);
  await openSession("rk-1", { rec: "" }, transport);
  assert.equal(transport.calls[0][2].rec, "chat:m1");
  assert.equal("rec" in transport.calls[1][2], false);
});

test("openSession sends the web client, profile and Start over", async () => {
  const transport = fakeTransport();
  const handle = await openSession("rk-1", { startOver: true, profile: { id: "web" } }, transport);
  assert.equal(handle.masterUrl, OPENED.master_url);
  const [, path, body] = transport.calls[0];
  assert.equal(path, "/playback/sessions");
  assert.deepEqual(body, {
    rating_key: "rk-1",
    client: "web",
    start_over: true,
    preroll: false,
    profile: { id: "web" },
  });
});

test("a resume offset is sent as whole milliseconds", async () => {
  const transport = fakeTransport();
  await openSession("rk-1", { offsetMs: 61_234.7 }, transport);
  assert.equal(transport.calls[0][2].offset_ms, 61_234);
});

test("an open with no master is an honest error", async () => {
  const transport = fakeTransport({ open: { session_id: "", master_url: "" } });
  await assert.rejects(openSession("rk-1", {}, transport), /can't play this right now/);
});

test("seeks inside the debounce window send only the last one", async () => {
  const transport = fakeTransport();
  const handle = await openSession("rk-1", {}, transport, { debounceMs: 5 });
  const first = handle.seek(10_000);
  const second = handle.seek(20_000);
  const third = handle.seek(30_000);
  const answers = await Promise.all([first, second, third]);
  const seeks = transport.calls.filter(([, path]) => path.endsWith("/seek"));
  assert.equal(seeks.length, 1);
  assert.deepEqual(seeks[0][2], { position_ms: 30_000 });
  for (const answer of answers) assert.equal(answer.start_offset_ms, 30_000);
  assert.equal(handle.session.start_offset_ms, 30_000);
});

test("stop posts once, cancels a pending seek and silences progress", async () => {
  const transport = fakeTransport();
  const handle = await openSession("rk-1", {}, transport, { debounceMs: 50 });
  const pending = handle.seek(5_000);
  await Promise.all([handle.stop(), handle.stop()]);
  await pending;
  assert.equal(await handle.progress({ timeMs: 1 }), null);
  const stops = transport.calls.filter(([, path]) => path.endsWith("/stop"));
  assert.equal(stops.length, 1);
  assert.equal(transport.calls.filter(([, path]) => path.endsWith("/seek")).length, 0);
});

test("quality, audio, subtitles, progress and stats use the session routes", async () => {
  const transport = fakeTransport();
  const handle = await openSession("rk-1", {}, transport);
  await handle.setQuality("720p", 90_000);
  await handle.setAudio("2", 91_000);
  await handle.setSubtitles(null);
  await handle.progress({ timeMs: 1_500.9, durationMs: 6_000_000, state: "paused" });
  await handle.stats();
  const tail = transport.calls.slice(1).map(([method, path, body]) => [method, path, body]);
  assert.deepEqual(tail, [
    ["POST", "/playback/sessions/s-1/quality", { quality: "720p", offset_ms: 90_000 }],
    ["POST", "/playback/sessions/s-1/audio", { audio_stream_id: "2", offset_ms: 91_000 }],
    ["POST", "/playback/sessions/s-1/subtitles", { subtitle_id: null }],
    ["POST", "/playback/sessions/s-1/progress", { time_ms: 1_500, duration_ms: 6_000_000, state: "paused" }],
    ["GET", "/playback/sessions/s-1/stats", undefined],
  ]);
});

test("chooseWebPlayback opens a native session when the capability is on", async () => {
  let plex = 0;
  let engine = 0;
  const chosen = await chooseWebPlayback({
    features: { capabilities: { native_play: 1 } },
    openEngine: async () => {
      engine += 1;
      return null;
    },
    startPlex: async () => {
      plex += 1;
      return { session_id: "plex" };
    },
    openNative: async () => nativeSessionForPlayer(OPENED),
  });
  assert.equal(chosen.native, true);
  assert.equal(plex, 0);
  assert.equal(engine, 0);
});

test("chooseWebPlayback is unchanged when the capability is absent", async () => {
  let native = 0;
  const chosen = await chooseWebPlayback({
    features: { capabilities: {} },
    openEngine: async () => null,
    startPlex: async () => ({ session_id: "plex" }),
    openNative: async () => {
      native += 1;
      return OPENED;
    },
  });
  assert.equal(chosen.session_id, "plex");
  assert.equal(native, 0);
});
