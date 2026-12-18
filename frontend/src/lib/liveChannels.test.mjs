import assert from "node:assert/strict";
import { describe, it } from "node:test";
import {
  adjacentChannelId,
  appendWeatherChannel,
  WEATHER_CHANNEL_ID,
  buildFlexLowerThird,
  buildOsdModel,
  formatGuideProgramTimeRange,
  formatProgramTimeRange,
  formatWallTime,
  guideProgramAccessibleName,
  separateOverlappingGuidePrograms,
  classifyLiveStreamHealth,
  formatClock,
  isHlsBufferStallDetail,
  liveHlsErrorPolicy,
  isLivePlayerChromeTarget,
  LIVE_CC_EMPTY_AIRING,
  LIVE_CC_EMPTY_STREAM,
  LIVE_STALL_ESCALATE_MS,
  LIVE_STALL_HOLD_MS,
  LIVE_STALL_NOTICE_MS,
  liveGuideHref,
  liveProgramKey,
  flexExpiredBackoffMs,
  flexPlaybackPlan,
  flexSlateCopy,
  livePadHandoff,
  stationIdentCard,
  liveFlexHoldMs,
  liveStartPositionSec,
  isFutureGuideProgram,
  BETWEEN_PROGRAMS_TITLE,
  liveStreamUrl,
  liveWatchHref,
  mergeLiveCcTracks,
  normalizeGuide,
  OSD_IDLE_MS,
  pickNowAndNext,
  popoutHandoff,
  programAiringBounds,
  programCellStyle,
  guideGridBounds,
  guideTimeScale,
  GUIDE_SLOT_SECONDS,
  recordLivePlaybackDiag,
  shouldBumpOsdFromPointerMove,
  stepLiveStreamHealthUi,
  summarizeLiveVideoBuffer,
  liveShowsTapHint,
  liveUiStatusFromTheater,
  commitLiveUserPlaybackStatus,
  toggleLiveVideoPlayback,
  tryPlayLiveVideo,
} from "./liveChannels.ts";

describe("liveChannels helpers", () => {
  it("merges stream + Plex CC tracks with honest empty copy", () => {
    const empty = mergeLiveCcTracks([], null);
    assert.equal(empty.hasAny, false);
    assert.equal(empty.emptyMessage, LIVE_CC_EMPTY_STREAM);

    const airing = mergeLiveCcTracks([], {
      plex_streams: [],
      plex_rating_key: null,
      empty_message: LIVE_CC_EMPTY_AIRING,
      can_download: false,
    });
    assert.equal(airing.emptyMessage, LIVE_CC_EMPTY_AIRING);

    const merged = mergeLiveCcTracks(
      [{ index: 0, label: "English", language: "en" }],
      {
        plex_streams: [
          {
            id: "9",
            label: "English (SDH)",
            language_code: "en",
            proxy_url: "/api/library/items/1/subtitles/9/file",
          },
        ],
        can_download: false,
        plex_rating_key: "1",
      },
    );
    assert.equal(merged.hasAny, true);
    assert.equal(merged.streamTracks.length, 1);
    assert.equal(merged.plexTracks.length, 1);
    assert.equal(merged.plexTracks[0].proxyUrl.includes("/subtitles/9/file"), true);
    assert.ok(merged.plexTracks[0].proxyUrl.startsWith("/api/"));
    assert.equal(merged.emptyMessage, "");
    assert.equal(merged.needsFetch, false);

    const overlayOnly = mergeLiveCcTracks([], {
      plex_streams: [
        {
          id: "1",
          label: "English (PGS Overlay)",
          display_title: "English (PGS Overlay)",
          format: "pgs",
          key: "/library/streams/1",
          proxy_url: "/api/library/items/55/subtitles/1/file",
          renderable: true,
          image: true,
        },
        {
          id: "2",
          label: "English",
          proxy_url: "plex://streams/2",
          renderable: true,
        },
      ],
      can_download: true,
      plex_rating_key: "55",
    });
    assert.equal(overlayOnly.plexTracks.length, 0);
    assert.equal(overlayOnly.needsFetch, true);
    assert.ok(!JSON.stringify(overlayOnly.plexTracks).includes("plex://"));
  });

  it("builds auth’d stream + watch hrefs", () => {
    assert.equal(liveStreamUrl("ch-1"), "/api/live-channels/stream/ch-1/index.m3u8");
    assert.equal(liveWatchHref("ch-1"), "/live?channel=ch-1");
    assert.equal(liveWatchHref("ch-1", { popout: true }), "/live/watch?channel=ch-1");
    assert.equal(liveGuideHref("ch-1"), "/live?channel=ch-1&mode=guide");
    assert.deepEqual(popoutHandoff("ch-1"), {
      popoutHref: "/live/watch?channel=ch-1",
      guideHref: "/live?channel=ch-1&mode=guide",
    });
  });

  it("ignores OSD chrome clicks for stage play/pause", () => {
    const button = { closest: (sel) => (String(sel).includes("button") ? button : null) };
    const video = { closest: () => null };
    assert.equal(isLivePlayerChromeTarget(button), true);
    assert.equal(isLivePlayerChromeTarget(video), false);
    assert.equal(isLivePlayerChromeTarget(null), false);
  });

  it("ignores zero-delta pointer moves so OSD can auto-hide", () => {
    assert.ok(OSD_IDLE_MS >= 2000);
    const first = shouldBumpOsdFromPointerMove(null, { clientX: 120, clientY: 80 });
    assert.equal(first.bump, true);
    assert.deepEqual(first.pos, { x: 120, y: 80 });

    // Same coords as when an overlay vanishes under a still cursor.
    const stuck = shouldBumpOsdFromPointerMove(first.pos, { clientX: 120, clientY: 80 });
    assert.equal(stuck.bump, false);
    assert.deepEqual(stuck.pos, { x: 120, y: 80 });

    const moved = shouldBumpOsdFromPointerMove(stuck.pos, { clientX: 121, clientY: 80 });
    assert.equal(moved.bump, true);
    assert.deepEqual(moved.pos, { x: 121, y: 80 });
  });

  it("classifies mid-watch buffering vs stalled without masking tune/pause", () => {
    assert.equal(
      classifyLiveStreamHealth({ playbackStatus: "loading", waiting: true }),
      "ok",
    );
    assert.equal(
      classifyLiveStreamHealth({ playbackStatus: "paused", waiting: true }),
      "ok",
    );
    // Brief underruns stay silent — below notice threshold.
    assert.equal(
      classifyLiveStreamHealth({ playbackStatus: "playing", waiting: true, waitingMs: 500 }),
      "ok",
    );
    assert.equal(
      classifyLiveStreamHealth({
        playbackStatus: "playing",
        hlsBufferStalled: true,
        waitingMs: 200,
      }),
      "ok",
    );
    assert.equal(
      classifyLiveStreamHealth({
        playbackStatus: "playing",
        waiting: true,
        waitingMs: LIVE_STALL_NOTICE_MS,
      }),
      "buffering",
    );
    assert.equal(
      classifyLiveStreamHealth({
        playbackStatus: "playing",
        hlsBufferStalled: true,
        waitingMs: LIVE_STALL_NOTICE_MS,
      }),
      "buffering",
    );
    assert.equal(
      classifyLiveStreamHealth({
        playbackStatus: "playing",
        waiting: true,
        waitingMs: LIVE_STALL_ESCALATE_MS,
      }),
      "stalled",
    );
    assert.equal(
      classifyLiveStreamHealth({
        playbackStatus: "playing",
        playheadFrozen: true,
      }),
      "stalled",
    );
    assert.ok(isHlsBufferStallDetail("bufferStalledError"));
    assert.ok(isHlsBufferStallDetail("bufferNudgeOnStall"));
    assert.equal(isHlsBufferStallDetail("fragLoadError"), false);
  });

  it("recovers live HLS errors without retuning", () => {
    assert.equal(liveHlsErrorPolicy(null).action, "ignore");
    assert.equal(
      liveHlsErrorPolicy({ fatal: false, details: "bufferStalledError" }).action,
      "stall-nudge",
    );
    assert.equal(liveHlsErrorPolicy({ fatal: false, details: "fragParsingError" }).action, "ignore");

    const first = liveHlsErrorPolicy({ fatal: true, type: "networkError" }, { networkRetries: 0 });
    assert.equal(first.action, "startLoad");
    assert.equal(first.networkRetries, 1);
    assert.equal(first.keepPlaying, true);

    const third = liveHlsErrorPolicy({ fatal: true, type: "networkError" }, { networkRetries: 2 });
    assert.equal(third.action, "startLoad");
    assert.equal(third.networkRetries, 3);

    const remount = liveHlsErrorPolicy({ fatal: true, type: "networkError" }, { networkRetries: 3 });
    assert.equal(remount.action, "remount");
    assert.equal(remount.networkRetries, 4);
    assert.equal(remount.remountDelayMs, 1500 * 4);

    const media = liveHlsErrorPolicy({ fatal: true, type: "mediaError" }, { networkRetries: 1 });
    assert.equal(media.action, "recoverMedia");
    assert.equal(media.networkRetries, 1);

    const fatal = liveHlsErrorPolicy({ fatal: true, type: "networkError" }, { networkRetries: 5 });
    assert.equal(fatal.action, "fatal");
    assert.equal(fatal.error, true);

    const subFatal = liveHlsErrorPolicy(
      { fatal: true, type: "networkError", details: "subtitleTrackLoadError" },
      { networkRetries: 0 },
    );
    assert.equal(subFatal.action, "ignore");
    assert.equal(subFatal.keepPlaying, true);
    const subFrag = liveHlsErrorPolicy({
      fatal: true,
      type: "networkError",
      details: "subtitleFragLoadError",
    });
    assert.equal(subFrag.action, "ignore");
    assert.equal(subFrag.keepPlaying, true);
  });

  it("holds soft-stall UI briefly after recovery to avoid clear→flash loops", () => {
    const t0 = 1_000_000;
    let ui = stepLiveStreamHealthUi(
      { displayed: "ok", stickyUntil: null },
      { rawHealth: "buffering", nowMs: t0 },
    );
    assert.deepEqual(ui, { displayed: "buffering", stickyUntil: null });

    // Raw recovers — keep chip sticky through the hold window.
    ui = stepLiveStreamHealthUi(ui, { rawHealth: "ok", nowMs: t0 + 10 });
    assert.equal(ui.displayed, "buffering");
    assert.equal(ui.stickyUntil, t0 + 10 + LIVE_STALL_HOLD_MS);

    // A follow-on micro-stall that is still raw-ok must not clear the sticky chip.
    ui = stepLiveStreamHealthUi(ui, { rawHealth: "ok", nowMs: t0 + 10 + 200 });
    assert.equal(ui.displayed, "buffering");

    // After hold elapses, chrome/chip may clear.
    ui = stepLiveStreamHealthUi(ui, {
      rawHealth: "ok",
      nowMs: t0 + 10 + LIVE_STALL_HOLD_MS,
    });
    assert.deepEqual(ui, { displayed: "ok", stickyUntil: null });

    // Escalation while sticky is still active should refresh displayed health.
    ui = stepLiveStreamHealthUi(
      { displayed: "buffering", stickyUntil: t0 + 9999 },
      { rawHealth: "stalled", nowMs: t0 + 50 },
    );
    assert.deepEqual(ui, { displayed: "stalled", stickyUntil: null });
  });

  it("summarizes buffered ranges and records a diag ring", () => {
    const video = {
      readyState: 2,
      networkState: 2,
      currentTime: 12.3456,
      paused: false,
      ended: false,
      muted: false,
      buffered: {
        length: 1,
        start: () => 10,
        end: () => 14.5,
      },
    };
    assert.deepEqual(summarizeLiveVideoBuffer(video), {
      readyState: 2,
      networkState: 2,
      currentTime: 12.346,
      paused: false,
      ended: false,
      muted: false,
      buffered: [{ start: 10, end: 14.5 }],
    });

    globalThis.__projectionistLiveDiag = [];
    const logs = [];
    const entry = recordLivePlaybackDiag(
      "video-waiting",
      { channelId: "c1", mediaUrl: "/api/live-channels/stream/c1/index.m3u8" },
      { sink: { info: (...args) => logs.push(args) }, ringMax: 2 },
    );
    assert.equal(entry.event, "video-waiting");
    assert.equal(entry.channelId, "c1");
    assert.match(logs[0][0], /live-playback/);
    recordLivePlaybackDiag("a", {}, { sink: null, ringMax: 2 });
    recordLivePlaybackDiag("b", {}, { sink: null, ringMax: 2 });
    recordLivePlaybackDiag("c", {}, { sink: null, ringMax: 2 });
    assert.equal(globalThis.__projectionistLiveDiag.length, 2);
    assert.equal(globalThis.__projectionistLiveDiag[1].event, "c");
  });

  it("toggles live playback and muted-first autoplay recovery", async () => {
    const playing = {
      paused: false,
      muted: false,
      pause() {
        this.paused = true;
      },
      async play() {
        this.paused = false;
      },
    };
    assert.equal(await toggleLiveVideoPlayback(playing), "paused");
    assert.equal(playing.paused, true);

    const blocked = {
      paused: true,
      muted: false,
      calls: 0,
      pause() {
        this.paused = true;
      },
      async play() {
        this.calls += 1;
        if (this.calls === 1 && !this.muted) throw new Error("autoplay");
        this.paused = false;
      },
    };
    assert.equal(await tryPlayLiveVideo(blocked), "playing");
    assert.equal(blocked.muted, false);
    assert.equal(blocked.paused, false);

    assert.equal(await toggleLiveVideoPlayback(null), "idle");
  });

  it("maps Theater lifecycle events without a false Live pause tap-hint", () => {
    // HLS recover / Rejoin: a later playing must clear a false paused.
    assert.equal(liveUiStatusFromTheater("paused", "playing"), "playing");
    assert.equal(liveShowsTapHint(liveUiStatusFromTheater("paused", "playing")), false);

    // Remount / video.load() pause must not paint “Paused · tap to play”.
    assert.equal(liveUiStatusFromTheater("playing", "paused"), "playing");
    assert.equal(liveShowsTapHint(liveUiStatusFromTheater("playing", "paused")), false);
    assert.equal(liveUiStatusFromTheater("loading", "paused"), "loading");
    assert.equal(liveShowsTapHint(liveUiStatusFromTheater("loading", "paused")), false);

    // Manifest parsed is not blocked autoplay; stay Tuning until play() settles.
    assert.equal(liveUiStatusFromTheater("loading", "loading"), "loading");
    assert.equal(liveShowsTapHint("loading"), false);

    // Blocked autoplay still needs a gesture.
    assert.equal(liveUiStatusFromTheater("loading", "ready"), "ready");
    assert.equal(liveShowsTapHint("ready"), true);

    // User pause still pauses; remount while paused keeps pause chrome.
    assert.equal(liveShowsTapHint("paused"), true);
    assert.equal(liveUiStatusFromTheater("paused", "paused"), "paused");
    assert.equal(liveUiStatusFromTheater("paused", "loading"), "paused");
    assert.equal(liveShowsTapHint(liveUiStatusFromTheater("paused", "paused")), true);

    // Stale Rejoin ready must not overlay a playing stream.
    assert.equal(liveUiStatusFromTheater("playing", "ready"), "playing");
  });

  it("user pause wins over a later Theater paused while statusRef was still playing", () => {
    // Theater remount/load pause is not Live user-pause chrome.
    assert.equal(liveUiStatusFromTheater("playing", "paused"), "playing");
    assert.equal(liveShowsTapHint(liveUiStatusFromTheater("playing", "paused")), false);

    // The race: togglePlayback setStatus("paused") after await without writing
    // statusRef. Native onPause then maps playing+paused → playing and hides
    // “Paused · tap to play” while the video is paused.
    const stale = { current: "playing" };
    const snapped = liveUiStatusFromTheater(stale.current, "paused");
    assert.equal(snapped, "playing");
    assert.equal(liveShowsTapHint(snapped), false);

    const statusRef = { current: "playing" };
    assert.equal(commitLiveUserPlaybackStatus(statusRef, "paused"), "paused");
    assert.equal(statusRef.current, "paused");
    const mapped = liveUiStatusFromTheater(statusRef.current, "paused");
    assert.equal(mapped, "paused");
    assert.equal(liveShowsTapHint(mapped), true);

    // Resume still lets Theater false-pause stay off the overlay.
    assert.equal(commitLiveUserPlaybackStatus(statusRef, "playing"), "playing");
    assert.equal(liveUiStatusFromTheater(statusRef.current, "paused"), "playing");
    assert.equal(liveShowsTapHint(liveUiStatusFromTheater(statusRef.current, "paused")), false);
  });

  it("formats clocks and OSD progress", () => {
    assert.equal(formatClock(65), "1:05");
    assert.equal(formatClock(3725), "1:02:05");
    const osd = buildOsdModel(
      {
        id: "c1",
        number: 101,
        name: "Chaos",
        now: {
          title: "Heat",
          episode_title: "Director’s cut",
          content_rating: "R",
          started_at: 1000,
          ends_at: 4600,
        },
        next: { title: "Ronin", start: 4600 },
      },
      1600 * 1000,
    );
    assert.equal(osd.title, "Heat");
    assert.equal(osd.episode, "Director’s cut");
    assert.equal(osd.secondsElapsed, 600);
    assert.equal(osd.secondsRemaining, 3000);
    assert.ok(osd.percent > 0);
  });

  it("an engine pad clip plays and the pad's end time is the hard cut", () => {
    const nowMs = 1_700_000_000_000;
    const plan = flexPlaybackPlan(
      {
        is_flex: true,
        ends_at: nowMs / 1000 + 12,
        stream_url: "/api/playback/sessions/sess-1/tok/master.m3u8",
        playback_kind: "hls",
        engine_session: true,
        session_id: "sess-1",
      },
      nowMs,
    );
    assert.equal(plan.play, true);
    assert.equal(plan.slate, false);
    assert.equal(plan.progressive, false);
    assert.equal(plan.holdMs, 12_000);
  });

  it("flex tune with a filler URL plays instead of leaving a black video", () => {
    const nowMs = 1_700_000_000_000;
    const plan = flexPlaybackPlan(
      {
        is_flex: true,
        ends_at: nowMs / 1000 + 50,
        stream_url: "/api/library/playback/sess-filler/index.m3u8",
        playback_kind: "hls",
        rating_key: "filler-88",
      },
      nowMs,
    );
    assert.equal(plan.play, true);
    assert.equal(plan.progressive, false);
    assert.equal(plan.url, "/api/library/playback/sess-filler/index.m3u8");
    assert.equal(plan.holdMs, 50_000);

    const bumper = flexPlaybackPlan(
      {
        is_flex: true,
        ends_at: nowMs / 1000 + 20,
        stream_url: "/api/preroll/asset/abc",
        playback_kind: "progressive",
      },
      nowMs,
    );
    assert.equal(bumper.play, false);
    assert.equal(bumper.slate, true);
    assert.equal(bumper.progressive, true);
    assert.match(bumper.slateCopy, /Between programs/);

    const black = flexPlaybackPlan({ is_flex: true, ends_at: nowMs / 1000 + 20, stream_url: "" }, nowMs);
    assert.equal(black.play, false);
    assert.equal(black.slate, true);
    assert.match(black.slateCopy, /Between programs/);
    assert.equal(black.holdMs, 20_000);
    assert.equal(
      flexSlateCopy({ nextTitle: "Heat" }),
      "Between programs — up next: Heat",
    );
  });

  it("liveStartPositionSec pins Projectionist channels to playlist start and leaves OTA at live edge", () => {
    assert.equal(liveStartPositionSec("6de1cfec-2ed0-412b-af5a-b55ecc77d4db"), 0);
    assert.equal(liveStartPositionSec("6de1cfec-2ed0-412b-af5a-b55ecc77d4db", 420), 420);
    assert.equal(liveStartPositionSec("holiday-winter-solstice"), 0);
    assert.equal(liveStartPositionSec("ota:6-1-wpvi-hd"), undefined);
    assert.equal(liveStartPositionSec(""), undefined);
  });

  it("isFutureGuideProgram distinguishes airing-now from upcoming shows", () => {
    const nowSec = 1_700_000_000;
    assert.equal(isFutureGuideProgram({ start: nowSec - 600, stop: nowSec + 1200 }, nowSec), false);
    assert.equal(isFutureGuideProgram({ start: nowSec, stop: nowSec + 1800 }, nowSec), false);
    assert.equal(isFutureGuideProgram({ start: nowSec + 300, stop: nowSec + 3600 }, nowSec), true);
  });

  it("appendWeatherChannel skips Weather while Projectionist channels are still warming", () => {
    const warming = {
      ready: true,
      projectionistWarming: true,
      windowStart: 1_700_000_000,
      windowEnd: 1_700_021_600,
      channels: [{ id: "ota:6-1", source: "ota", name: "WPVI", number: 6, programs: [] }],
    };
    const out = appendWeatherChannel(warming);
    assert.equal(out.channels.length, 1);
    assert.equal(out.channels[0].id, "ota:6-1");
  });

  it("flexPlaybackPlan backs off expired ends_at instead of looping every second", () => {
    const nowMs = 1_700_000_000_000;
    const stale = {
      is_flex: true,
      ends_at: nowMs / 1000 - 4,
      stream_url: "/api/playback/sessions/sess-1/tok/master.m3u8",
      playback_kind: "hls",
    };
    const first = flexPlaybackPlan(stale, nowMs, { consecutiveExpired: 0 });
    const second = flexPlaybackPlan(stale, nowMs, { consecutiveExpired: 1 });
    const third = flexPlaybackPlan(stale, nowMs, { consecutiveExpired: 2 });
    const capped = flexPlaybackPlan(stale, nowMs, { consecutiveExpired: 10 });
    assert.equal(first.expired, true);
    assert.equal(first.holdMs, flexExpiredBackoffMs(0));
    assert.equal(first.holdMs, 5_000);
    assert.equal(second.holdMs, 10_000);
    assert.equal(third.holdMs, 20_000);
    assert.equal(capped.holdMs, 30_000);
  });

  it("live pad handoff never flashes a bumper over slate, then attaches the next movie", () => {
    const pad = livePadHandoff({
      isFlex: true,
      secondsRemaining: 90,
      tunedIsFlex: true,
      tunedHasFiller: false,
      prerollActive: false,
    });
    assert.equal(pad.stage, "slate");
    const unknownLeft = livePadHandoff({
      isFlex: true,
      secondsRemaining: null,
      tunedIsFlex: true,
    });
    assert.equal(unknownLeft.stage, "slate");
    assert.equal(unknownLeft.attachProgram, false);
    assert.equal(pad.allowBumper, false);
    assert.equal(pad.showSlate, true);
    assert.equal(pad.attachProgram, false);

    const filler = livePadHandoff({
      isFlex: true,
      secondsRemaining: 90,
      tunedIsFlex: true,
      tunedHasFiller: true,
    });
    assert.equal(filler.stage, "filler");
    assert.equal(filler.allowBumper, false);
    assert.equal(filler.showSlate, false);

    const bumperFlash = livePadHandoff({
      isFlex: true,
      secondsRemaining: 90,
      tunedIsFlex: true,
      tunedHasFiller: false,
      prerollActive: true,
    });
    assert.equal(bumperFlash.allowBumper, false);
    assert.equal(bumperFlash.showSlate, true);
    assert.equal(bumperFlash.attachProgram, false);

    const due = livePadHandoff({
      isFlex: false,
      secondsRemaining: 0,
      tunedIsFlex: true,
      tunedHasFiller: false,
      prerollActive: true,
    });
    assert.equal(due.stage, "program");
    assert.equal(due.allowBumper, false);
    assert.equal(due.showSlate, false);
    assert.equal(due.attachProgram, true);

    const clampedFlex = livePadHandoff({
      isFlex: true,
      secondsRemaining: 0,
      tunedIsFlex: true,
      prerollActive: false,
    });
    assert.equal(clampedFlex.stage, "program");
    assert.equal(clampedFlex.showSlate, false);
    assert.equal(clampedFlex.attachProgram, true);

    const joinMovie = livePadHandoff({
      isFlex: false,
      tunedIsFlex: false,
      prerollActive: false,
    });
    assert.equal(joinMovie.allowBumper, true);
    assert.equal(joinMovie.attachProgram, true);
    assert.equal(joinMovie.showSlate, false);

    const joinBumper = livePadHandoff({
      isFlex: false,
      tunedIsFlex: false,
      prerollActive: true,
    });
    assert.equal(joinBumper.stage, "bumper");
    assert.equal(joinBumper.allowBumper, true);
    assert.equal(joinBumper.attachProgram, false);

    const nowMs = 1_700_000_000_000;
    assert.equal(liveFlexHoldMs({ secondsRemaining: 90, nowMs }), 90_000);
    assert.equal(liveFlexHoldMs({ nextStart: nowMs / 1000 + 30, secondsRemaining: 90, nowMs }), 30_000);
    assert.equal(liveFlexHoldMs({ nextStart: nowMs / 1000 - 5, secondsRemaining: 0, nowMs }), 250);
  });

  it("OSD keeps flex honest and surfaces next episode as Up next", () => {
    const osd = buildOsdModel(
      {
        id: "59bc2df4-eca9-4ab8-9012-c42ffec358be",
        number: 105,
        name: "Gilligan's Island",
        now: {
          title: "Gilligan's Island · Up next",
          episode_title: "The Big Gold Strike", // stolen label must not win
          content_rating: "TV-G",
          is_flex: true,
          started_at: 1000,
          ends_at: 2800,
        },
        next: {
          title: "Gilligan's Island",
          episode_title: "The Big Gold Strike",
          start: 2800,
        },
      },
      2000 * 1000,
    );
    assert.equal(osd.isFlex, true);
    assert.equal(osd.title, BETWEEN_PROGRAMS_TITLE);
    assert.equal(osd.episode, "Up next: Gilligan's Island — The Big Gold Strike");
    assert.equal(osd.rating, "");
    assert.equal(osd.nextTitle, "Gilligan's Island");
    assert.equal(osd.nextDisplay, "Gilligan's Island — The Big Gold Strike");
  });

  it("buildOsdModel clamps flex 6h guideFlexTitle block to next movie start", () => {
    const nowMs = 1_700_000_100_000;
    const nowSec = nowMs / 1000;
    const osd = buildOsdModel(
      {
        id: "sci-fi",
        number: 101,
        name: "SCI-FI",
        programs: [
          {
            title: "Sci-Fi · Up next",
            is_flex: true,
            start: nowSec - 2183,
            stop: nowSec - 2183 + 21600,
          },
          {
            title: "Sci-Fi · Up next",
            is_flex: true,
            start: nowSec - 2183 + 21600,
            stop: nowSec - 2183 + 43200,
          },
          {
            title: "Blade Runner",
            is_flex: false,
            start: nowSec + 900,
            stop: nowSec + 900 + 7200,
          },
        ],
      },
      nowMs,
    );
    assert.equal(osd.isFlex, true);
    assert.equal(osd.nextTitle, "Blade Runner");
    assert.equal(osd.secondsRemaining, 900);
    assert.ok(osd.secondsRemaining < 3600);
    const l3 = buildFlexLowerThird(osd);
    assert.ok(l3);
    assert.equal(l3.eyebrow, "Up next");
    assert.equal(l3.title, "Blade Runner");
    assert.equal(l3.time, formatWallTime(nowSec + 900));
    assert.equal(l3.sentence, `Up next: Blade Runner at ${formatWallTime(nowSec + 900)}`);
  });

  it("buildFlexLowerThird names the next title and its quarter-hour start", () => {
    const flexOsd = buildOsdModel(
      {
        id: "flex-ch",
        number: 105,
        name: "Gilligan's Island",
        now: {
          title: "Continuity",
          is_flex: true,
          started_at: 1000,
          ends_at: 2800,
        },
        next: {
          title: "Gilligan's Island",
          episode_title: "The Big Gold Strike",
          start: 2800,
        },
      },
      2000 * 1000,
    );
    const l3 = buildFlexLowerThird(flexOsd);
    assert.ok(l3);
    assert.equal(l3.eyebrow, "Up next");
    assert.equal(l3.title, "Gilligan's Island — The Big Gold Strike");
    assert.equal(l3.time, formatWallTime(2800));
    assert.equal(
      l3.sentence,
      `Up next: Gilligan's Island — The Big Gold Strike at ${formatWallTime(2800)}`,
    );

    const programOsd = buildOsdModel(
      {
        id: "c1",
        number: 101,
        name: "Chaos",
        now: {
          title: "Heat",
          started_at: 1000,
          ends_at: 4600,
        },
        next: { title: "Ronin", start: 4600 },
      },
      1600 * 1000,
    );
    assert.equal(buildFlexLowerThird(programOsd), null);
    assert.equal(buildFlexLowerThird(null), null);
    assert.equal(buildFlexLowerThird({ isFlex: false, name: "X" }), null);
  });

  it("separateOverlappingGuidePrograms trims a padded stop at the next start", () => {
    const start = 1_700_000_000;
    const separated = separateOverlappingGuidePrograms([
      { title: "Alien", start, stop: start + 3 * 3600 },
      { title: "Alien³", start: start + 45 * 60, stop: start + 45 * 60 + 2 * 3600 },
    ]);
    assert.equal(separated[0].stop, start + 45 * 60);
    assert.equal(separated[1].start, start + 45 * 60);
    assert.ok(separated[0].stop <= separated[1].start);
  });

  it("pickNowAndNext advances past EOF Dora to MythBusters", () => {
    const nowSec = 1_700_000_100;
    const dora = {
      title: "Dora the Explorer",
      episode: "Dora Saves the Prince",
      start: nowSec - 1800,
      stop: nowSec + 600,
      durationSeconds: 1800,
      rating: "TV-Y",
    };
    const myth = {
      title: "MythBusters",
      start: nowSec - 60,
      stop: nowSec + 3600,
      durationSeconds: 3600,
    };
    const bounds = programAiringBounds(dora);
    assert.equal(bounds.stop, nowSec);
    const slots = pickNowAndNext([dora, myth], nowSec);
    assert.equal(slots.now.title, "MythBusters");
    assert.equal(slots.next, null);

    const osd = buildOsdModel(
      {
        id: "chaos",
        number: 102,
        name: "CHAOS",
        // Stale snapshot still claims Dora is now.
        now: {
          title: "Dora the Explorer",
          episode_title: "Dora Saves the Prince",
          started_at: dora.start,
          ends_at: dora.stop,
          content_rating: "TV-Y",
        },
        next: { title: "MythBusters", start: myth.start },
        programs: [dora, myth],
      },
      nowSec * 1000,
    );
    assert.equal(osd.title, "MythBusters");
    assert.ok(osd.secondsRemaining > 0);
    assert.notEqual(osd.title, "Dora the Explorer");
  });

  it("guide click selects MythBusters for OSD when prior slot is dead", () => {
    const nowSec = 1_700_000_100;
    const dora = {
      title: "Dora the Explorer",
      episode: "Dora Saves the Prince",
      start: nowSec - 1800,
      stop: nowSec + 600,
      durationSeconds: 1800,
    };
    const myth = {
      title: "MythBusters",
      start: nowSec + 30,
      stop: nowSec + 3630,
    };
    const slots = pickNowAndNext([dora, myth], nowSec, { selectedProgram: myth });
    assert.equal(slots.now.title, "MythBusters");
    assert.equal(liveProgramKey("chaos", myth), `chaos:${myth.start}:MythBusters`);

    const osd = buildOsdModel(
      {
        id: "chaos",
        number: 102,
        name: "CHAOS",
        now: {
          title: "Dora the Explorer",
          episode_title: "Dora Saves the Prince",
          started_at: dora.start,
          ends_at: dora.stop,
        },
        next: { title: "MythBusters", start: myth.start },
        programs: [dora, myth],
      },
      nowSec * 1000,
      { selectedProgram: myth },
    );
    assert.equal(osd.title, "MythBusters");
    assert.equal(osd.secondsElapsed, 0);
    assert.equal(osd.nextTitle, "");
  });

  it("normalizes guide rows with programs", () => {
    const model = normalizeGuide({
      enabled: true,
      ready: true,
      generated_at: 1_700_000_000,
      window_seconds: 7200,
      channels: [
        {
          id: "c1",
          name: "Chaos",
          number: 100,
          programs: [
            { title: "Heat", start: 1_700_000_000, stop: 1_700_003_600, content_rating: "R" },
          ],
        },
      ],
    });
    assert.equal(model.channels.length, 1);
    assert.equal(model.channels[0].programs[0].title, "Heat");
    assert.equal(adjacentChannelId(model.channels, "c1", 1), "c1");
  });

  it("appends Weather as the last guide row with one all-day forecast block", () => {
    const model = normalizeGuide({
      enabled: true,
      ready: true,
      generated_at: 1_700_000_000,
      window_seconds: 7200,
      channels: [
        {
          id: "c1",
          name: "Mystery",
          number: 100,
          programs: [{ title: "Heat", start: 1_700_000_000, stop: 1_700_003_600 }],
        },
        { id: "c2", name: "Sci-Fi", number: 108, programs: [] },
      ],
    });
    const withWeather = appendWeatherChannel(model);
    assert.equal(withWeather.channels.length, 3);
    const weather = withWeather.channels[2];
    assert.equal(weather.id, WEATHER_CHANNEL_ID);
    assert.equal(weather.kind, "weather");
    assert.equal(weather.name, "Weather");
    assert.equal(weather.number, 109);
    assert.equal(weather.programs.length, 1);
    assert.equal(weather.programs[0].title, "Local forecast");
    // Weather spans the half-hour-aligned grid, same edges as the header ticks.
    const { gridStart, gridEnd } = guideGridBounds(model.windowStart, model.windowEnd);
    assert.equal(weather.programs[0].start, gridStart);
    assert.equal(weather.programs[0].stop, gridEnd);
    assert.ok(weather.programs[0].start <= model.windowStart);
    assert.ok(weather.programs[0].stop >= model.windowEnd);
    assert.equal(appendWeatherChannel(withWeather).channels.length, 3);
    assert.equal(appendWeatherChannel(null), null);
  });

  it("lays out EPG cells inside the window", () => {
    const style = programCellStyle(
      { start: 100, stop: 1900 },
      0,
      3600,
      220,
    );
    assert.match(String(style.left), /px$/);
    assert.match(String(style.width), /px$/);
  });

  describe("guide time scale (header / cells / now-line share one x)", () => {
    const PX = 220;
    // 00:19:37 local-ish: deliberately NOT on a half hour.
    const generatedAt = 1_700_000_000 + 1177;
    const windowEnd = generatedAt + 6 * 3600;

    it("snaps the grid out to equal half-hour columns", () => {
      const { gridStart, gridEnd, slotCount } = guideGridBounds(generatedAt, windowEnd);
      assert.equal(gridStart % GUIDE_SLOT_SECONDS, 0);
      assert.equal(gridEnd % GUIDE_SLOT_SECONDS, 0);
      assert.ok(gridStart <= generatedAt && gridEnd >= windowEnd);
      assert.equal((gridEnd - gridStart) / GUIDE_SLOT_SECONDS, slotCount);
      assert.ok(Number.isInteger(slotCount));
    });

    it("places every tick on an exact multiple of the column width (no drift)", () => {
      const scale = guideTimeScale(generatedAt, windowEnd, PX);
      assert.equal(scale.pxPerSlot, PX / 2);
      assert.equal(scale.marks.length, scale.slotCount);
      scale.marks.forEach((mark, i) => {
        assert.equal(scale.xForTime(mark), i * scale.pxPerSlot);
      });
      assert.equal(scale.width, scale.slotCount * scale.pxPerSlot);
      assert.equal(scale.xForTime(scale.gridEnd), scale.width);
    });

    it("puts a program starting on a tick exactly at that tick's x", () => {
      const scale = guideTimeScale(generatedAt, windowEnd, PX);
      const tick = scale.marks[4]; // e.g. the "1:00" column
      const style = programCellStyle(
        { start: tick, stop: tick + 1800 },
        scale.gridStart,
        scale.gridEnd,
        PX,
      );
      assert.equal(style.left, `${scale.xForTime(tick)}px`);
      assert.equal(style.width, `${scale.pxPerSlot}px`);
    });

    it("sizes width to duration: a 2h film spans four half-hour columns", () => {
      const scale = guideTimeScale(generatedAt, windowEnd, PX);
      const tick = scale.marks[2];
      const style = programCellStyle(
        { start: tick, stop: tick + 7200 },
        scale.gridStart,
        scale.gridEnd,
        PX,
      );
      assert.equal(parseFloat(style.width), 4 * scale.pxPerSlot);
    });

    it("never inflates short blocks (no 48px minimum) so neighbours do not overlap", () => {
      const scale = guideTimeScale(generatedAt, windowEnd, PX);
      const t = scale.marks[1];
      const short = programCellStyle(
        { start: t, stop: t + 300 }, // 5 min
        scale.gridStart,
        scale.gridEnd,
        PX,
      );
      assert.ok(Math.abs(parseFloat(short.width) - (300 / 3600) * PX) < 1e-6);
      const next = programCellStyle(
        { start: t + 300, stop: t + 900 },
        scale.gridStart,
        scale.gridEnd,
        PX,
      );
      assert.ok(Math.abs(parseFloat(short.left) + parseFloat(short.width) - parseFloat(next.left)) < 1e-6);
    });

    it("keeps back-to-back programs flush across the whole window", () => {
      const scale = guideTimeScale(generatedAt, windowEnd, PX);
      const durations = [1500, 2700, 5400, 600, 1800, 3600];
      let t = scale.gridStart;
      let prevRight = 0;
      for (const d of durations) {
        const style = programCellStyle({ start: t, stop: t + d }, scale.gridStart, scale.gridEnd, PX);
        assert.ok(Math.abs(parseFloat(style.left) - prevRight) < 1e-6);
        prevRight = parseFloat(style.left) + parseFloat(style.width);
        t += d;
      }
      assert.ok(Math.abs(prevRight - scale.xForTime(t)) < 1e-6);
    });

    it("clamps a program that began before the grid to x=0 and one running past it to the right edge", () => {
      const scale = guideTimeScale(generatedAt, windowEnd, PX);
      const early = programCellStyle(
        { start: scale.gridStart - 3600, stop: scale.gridStart + 1800 },
        scale.gridStart,
        scale.gridEnd,
        PX,
      );
      assert.equal(early.left, "0px");
      assert.equal(parseFloat(early.width), scale.pxPerSlot);
      const late = programCellStyle(
        { start: scale.gridEnd - 1800, stop: scale.gridEnd + 7200 },
        scale.gridStart,
        scale.gridEnd,
        PX,
      );
      assert.ok(Math.abs(parseFloat(late.left) + parseFloat(late.width) - scale.width) < 1e-6);
    });

    it("puts the now-line on the same scale as the header (now = fraction through its column)", () => {
      const scale = guideTimeScale(generatedAt, windowEnd, PX);
      const now = generatedAt; // 19m37s past the half hour boundary
      const col = Math.floor((now - scale.gridStart) / GUIDE_SLOT_SECONDS);
      const intoCol = (now - scale.marks[col]) / GUIDE_SLOT_SECONDS;
      assert.ok(Math.abs(scale.xForTime(now) - (col + intoCol) * scale.pxPerSlot) < 1e-6);
      assert.ok(scale.xForTime(now) >= 0 && scale.xForTime(now) <= scale.width);
    });

    it("draws a lineup programme across the visible window when its file already ended", () => {
      const scale = guideTimeScale(generatedAt, windowEnd, PX);
      // Started hours before the grid. File length would end before the first
      // column; the published stop still covers the window (Kung Fu / Emergency).
      const program = {
        title: "Drunken Master",
        start: scale.gridStart - 4 * 3600,
        stop: scale.gridEnd + 3600,
        duration_seconds: 111 * 60,
      };
      const guide = normalizeGuide({
        enabled: true,
        ready: true,
        generated_at: generatedAt,
        window_seconds: windowEnd - generatedAt,
        channels: [
          {
            id: "kungfu",
            name: "Kung Fu Theater",
            number: 104,
            programs: [program],
          },
        ],
      });
      const cell = guide.channels[0].programs[0];
      assert.equal(cell.title, "Drunken Master");
      const style = programCellStyle(cell, scale.gridStart, scale.gridEnd, PX);
      assert.equal(style.display, undefined);
      assert.equal(parseFloat(style.left), 0);
      assert.ok(parseFloat(style.width) > 0);
      assert.ok(Math.abs(parseFloat(style.width) - scale.width) < 1e-6);
    });

    it("labels flex cells Between programs and keeps a one-title pool notice", () => {
      const model = normalizeGuide({
        enabled: true,
        ready: true,
        generated_at: 1_700_000_000,
        window_seconds: 7200,
        channels: [
          {
            id: "c1",
            name: "Night Crime",
            number: 101,
            pool_notice: "This station has one playable title in the library — it will repeat.",
            programs: [
              {
                title: "Night Crime · Up next",
                is_flex: true,
                start: 1_700_000_000,
                stop: 1_700_000_720,
              },
              {
                title: "Heat",
                is_flex: false,
                start: 1_700_000_720,
                stop: 1_700_007_920,
              },
            ],
          },
        ],
      });
      assert.equal(model.channels[0].poolNotice, "This station has one playable title in the library — it will repeat.");
      assert.equal(model.channels[0].programs[0].title, BETWEEN_PROGRAMS_TITLE);
      assert.equal(model.channels[0].programs[0].isFlex, true);
      assert.equal(model.channels[0].programs[1].title, "Heat");
      const osd = buildOsdModel(model.channels[0], 1_700_000_100_000);
      assert.equal(osd.title, BETWEEN_PROGRAMS_TITLE);
      assert.equal(osd.poolNotice, model.channels[0].poolNotice);
    });

    it("rejects hostile input without NaN geometry", () => {
      for (const bad of [null, undefined, NaN, "x", Infinity]) {
        const { gridStart, gridEnd, slotCount } = guideGridBounds(bad, bad);
        assert.ok(Number.isFinite(gridStart) && Number.isFinite(gridEnd));
        assert.ok(slotCount >= 1);
      }
      assert.deepEqual(programCellStyle({ start: "x", stop: 5 }, 0, 100, PX), { display: "none" });
      assert.deepEqual(programCellStyle({ start: 10, stop: 10 }, 0, 100, PX), { display: "none" });
    });
  });
});

function localEpoch(year, month, day, hour, minute) {
  return new Date(year, month - 1, day, hour, minute, 0, 0).getTime() / 1000;
}

function dayPeriod(epoch, locale) {
  const parts = new Intl.DateTimeFormat(locale, {
    hour: "numeric",
    minute: "2-digit",
  }).formatToParts(new Date(epoch * 1000));
  const periodIndex = parts.findIndex((part) => part.type === "dayPeriod");
  const hourIndex = parts.findIndex((part) => part.type === "hour");
  return {
    period: periodIndex >= 0 ? parts[periodIndex].value.trim() : "",
    periodFirst: periodIndex >= 0 && (hourIndex < 0 || periodIndex < hourIndex),
  };
}

describe("guide programme from–to labels", () => {
  const eightPm = localEpoch(2026, 11, 1, 20, 0);
  const eightThirtyPm = localEpoch(2026, 11, 1, 20, 30);
  const nineThirtyPm = localEpoch(2026, 11, 1, 21, 30);
  const eightAm = localEpoch(2026, 11, 1, 8, 0);
  const eightThirtyAm = localEpoch(2026, 11, 1, 8, 30);
  const elevenThirtyPm = localEpoch(2026, 11, 1, 23, 30);
  const oneAm = localEpoch(2026, 11, 2, 1, 0);

  it("collapses a shared meridiem in the viewer's local clock", () => {
    assert.equal(formatProgramTimeRange(eightPm, nineThirtyPm, "en-US"), "8:00–9:30 PM");
    assert.equal(formatProgramTimeRange(eightThirtyPm, nineThirtyPm, "en-US"), "8:30–9:30 PM");
    assert.equal(formatProgramTimeRange(eightAm, eightThirtyAm, "en-US"), "8:00–8:30 AM");
  });

  it("keeps both meridiems when the range crosses them", () => {
    assert.equal(formatProgramTimeRange(elevenThirtyPm, oneAm, "en-US"), "11:30 PM–1:00 AM");
  });

  it("uses a 24-hour clock when the locale has no meridiem", () => {
    assert.equal(formatProgramTimeRange(eightPm, nineThirtyPm, "en-GB"), "20:00–21:30");
  });

  it("puts a leading day period once when the locale prints it first", () => {
    // Day-period words depend on the runtime's ICU data (오후 on a full ICU,
    // PM on GitHub's Node). Read them from Intl and check the shape.
    const start = dayPeriod(eightPm, "ko-KR");
    const stop = dayPeriod(nineThirtyPm, "ko-KR");
    assert.ok(start.period);
    assert.equal(start.periodFirst, true);
    assert.equal(start.period, stop.period);
    const same = formatProgramTimeRange(eightPm, nineThirtyPm, "ko-KR");
    assert.equal(same, `${start.period} 8:00–9:30`);
    assert.equal(same.split(start.period).length - 1, 1);

    const late = dayPeriod(elevenThirtyPm, "ko-KR");
    const early = dayPeriod(oneAm, "ko-KR");
    assert.notEqual(late.period, early.period);
    const crossed = formatProgramTimeRange(elevenThirtyPm, oneAm, "ko-KR");
    const expected = late.periodFirst
      ? `${late.period} 11:30–${early.period} 1:00`
      : `11:30 ${late.period}–1:00 ${early.period}`;
    assert.equal(crossed, expected);
  });

  it("reads schedule start and stop and does not invent a missing end", () => {
    assert.equal(
      formatGuideProgramTimeRange({ title: "Heat", start: eightPm, stop: nineThirtyPm }, "en-US"),
      "8:00–9:30 PM",
    );
    assert.equal(
      formatGuideProgramTimeRange({ title: "Heat", started_at: eightPm, ends_at: nineThirtyPm }, "en-US"),
      "8:00–9:30 PM",
    );
    assert.equal(formatGuideProgramTimeRange({ title: "Heat", start: eightPm }, "en-US"), "");
    assert.equal(
      formatGuideProgramTimeRange({ title: "Heat", start: eightPm, durationSeconds: 5400 }, "en-US"),
      "",
    );
    assert.equal(formatGuideProgramTimeRange({ title: "Heat", start: eightPm, stop: eightPm }, "en-US"), "");
    assert.equal(formatProgramTimeRange(null, nineThirtyPm, "en-US"), "");
    assert.equal(formatProgramTimeRange(eightPm, undefined, "en-US"), "");
    assert.equal(formatGuideProgramTimeRange(null, "en-US"), "");
    const label = formatProgramTimeRange(eightPm, nineThirtyPm, "en-US");
    assert.doesNotMatch(label, /2026|T\d{2}:/);
  });

  it("includes the title and the from–to time in the accessible name", () => {
    assert.equal(
      guideProgramAccessibleName("Heat", "8:00–9:30 PM", "The heist", "R"),
      "Heat, 8:00–9:30 PM, The heist, R",
    );
    assert.equal(guideProgramAccessibleName("Heat", "", "  "), "Heat");
  });
});

describe("Live Studio station IDs and breaks (phase 4)", () => {
  it("holds a programme until its break (cut_at) so the player retunes there", () => {
    const now = 1_000_000_000;
    const plan = flexPlaybackPlan({ stream_url: "/s.m3u8", is_flex: false, cut_at: now / 1000 + 90 }, now);
    assert.equal(plan.play, true);
    assert.equal(plan.holdMs, 90_000);
    const past = flexPlaybackPlan({ stream_url: "/s.m3u8", is_flex: false, cut_at: now / 1000 }, now);
    assert.equal(past.holdMs, 0);
  });

  it("an ident or a break opens the pad even though the guide row is the programme", () => {
    const pad = livePadHandoff({ isFlex: false, tunedIsFlex: true, tunedHasFiller: false, tunedInProgramme: true });
    assert.equal(pad.showSlate, true);
    assert.equal(pad.attachProgram, false);
    const clip = livePadHandoff({ isFlex: false, tunedIsFlex: true, tunedHasFiller: true, tunedInProgramme: true });
    assert.equal(clip.stage, "filler");
  });

  it("builds the station ID card", () => {
    const at = new Date(2026, 2, 2, 20, 27).getTime() / 1000;
    const card = stationIdentCard({ name: "Friday Noir", number: 104, logo_url: "", up_next: "Show A", starts_at: at });
    assert.deepEqual(card, { name: "Friday Noir", initials: "FN", logoUrl: "", line: "104 · Up next 8:27 · Show A" });
    assert.equal(stationIdentCard({}).name, "Station");
  });
});
