import assert from "node:assert/strict";
import test from "node:test";

import {
  activeCueText,
  clampSubtitleDelay,
  cleanCueText,
  cuePlainText,
  parseSubtitleCueSpans,
  createHoldRepeat,
  formatSubtitleDelay,
  formatSubtitleFpsNote,
  formatSubtitleSource,
  isOurSubtitleProxyUrl,
  liveCaptionElapsedSecAfterRemount,
  liveProgramClockSec,
  liveSubtitleLookupSec,
  liveSubtitleOriginMs,
  loadSubtitleDelay,
  needsTextSubtitleFetch,
  normalizeSubtitleFpsAdjusted,
  normalizeSubtitleSource,
  normalizeSubtitleTracks,
  parseCueTimestamp,
  parseVtt,
  persistSubtitleDelay,
  plexBurnInChipLabel,
  plexBurnInFallbackTracks,
  preferredPickableSubtitle,
  resolvePlaySubtitleTracks,
  resolveSubtitlePresentation,
  silenceNativeTextTracks,
  stepSubtitleDelay,
  SUBTITLE_DELAY_HOLD_DELAY_MS,
  SUBTITLE_DELAY_HOLD_INTERVAL_MS,
  SUBTITLE_DELAY_STEP_SEC,
  subtitleDelayKey,
  subtitleLookupTimeSec,
} from "./subtitleCues.ts";

const VTT = `WEBVTT

00:00:01.000 --> 00:00:03.000
Hello <i>there</i>

00:00:02.500 --> 00:00:04.000 align:middle
General Kenobi
second line

01:00:00.000 --> 01:00:02.000
42
`;

test("parseCueTimestamp handles hours, minutes-only and comma decimals", () => {
  assert.equal(parseCueTimestamp("01:02:03.500"), 3723.5);
  assert.equal(parseCueTimestamp("02:03.500"), 123.5);
  assert.equal(parseCueTimestamp("00:00:01,250"), 1.25);
  assert.ok(Number.isNaN(parseCueTimestamp("nope")));
});

test("parseVtt keeps formatting, ignores cue settings, keeps numeric-only text", () => {
  const cues = parseVtt(VTT);
  assert.equal(cues.length, 3);
  assert.equal(cues[0].text, "Hello <i>there</i>");
  assert.equal(cues[1].text, "General Kenobi\nsecond line");
  assert.equal(cues[2].text, "42");
  assert.equal(cues[2].start, 3600);
});

test("activeCueText finds cues and prefers the latest-started overlap", () => {
  const cues = parseVtt(VTT);
  assert.equal(activeCueText(cues, 0.5), "");
  assert.equal(activeCueText(cues, 1.5), "Hello <i>there</i>");
  assert.equal(activeCueText(cues, 2.75), "General Kenobi\nsecond line");
  assert.equal(activeCueText(cues, 3.5), "General Kenobi\nsecond line");
  assert.equal(activeCueText(cues, 4.0), "");
  assert.equal(activeCueText([], 1), "");
  assert.equal(activeCueText(cues, Number.NaN), "");
});

test("subtitleLookupTimeSec applies seek origin and sync delay", () => {
  assert.equal(subtitleLookupTimeSec({ currentTimeSec: 10, delaySec: 0 }), 10);
  assert.equal(subtitleLookupTimeSec({ currentTimeSec: 10, delaySec: 1.5 }), 8.5);
  assert.equal(subtitleLookupTimeSec({ currentTimeSec: 10, delaySec: -0.5 }), 10.5);
  // 0-based Plex restart: media clock is near 0 but title offset is 10 minutes.
  assert.equal(
    subtitleLookupTimeSec({ currentTimeSec: 0.4, originMs: 600_000, delaySec: 0 }),
    600.4,
  );
  assert.equal(
    subtitleLookupTimeSec({ currentTimeSec: 0.4, originMs: 600_000, delaySec: 1 }),
    599.4,
  );
  assert.ok(Number.isNaN(subtitleLookupTimeSec({ currentTimeSec: Number.NaN })));
});

test("resolveSubtitlePresentation never stacks soft overlay with native tracks", () => {
  assert.deepEqual(resolveSubtitlePresentation({ softTrackSelected: true, softTrackReady: true }), {
    mode: "soft",
    showOverlay: true,
    enableNativeTrack: false,
    disableAllNative: true,
  });
  assert.deepEqual(resolveSubtitlePresentation({ softTrackSelected: true, softTrackReady: false }), {
    mode: "soft-loading",
    showOverlay: false,
    enableNativeTrack: false,
    disableAllNative: true,
  });
  assert.deepEqual(resolveSubtitlePresentation({ nativeTrackIndex: 2 }), {
    mode: "native",
    showOverlay: false,
    enableNativeTrack: true,
    disableAllNative: false,
    nativeTrackIndex: 2,
  });
  assert.deepEqual(resolveSubtitlePresentation({}), {
    mode: "off",
    showOverlay: false,
    enableNativeTrack: false,
    disableAllNative: true,
  });
  // Soft selection wins even if a native index is also set.
  const stacked = resolveSubtitlePresentation({
    softTrackSelected: true,
    softTrackReady: true,
    nativeTrackIndex: 0,
  });
  assert.equal(stacked.mode, "soft");
  assert.equal(stacked.enableNativeTrack, false);
  assert.equal(stacked.disableAllNative, true);
  // Burn-in never keeps an overlay, even if a text track is also selected.
  const burned = resolveSubtitlePresentation({
    burnInSelected: true,
    softTrackSelected: true,
    softTrackReady: true,
  });
  assert.equal(burned.mode, "burn");
  assert.equal(burned.showOverlay, false);
  assert.equal(burned.enableNativeTrack, false);
  assert.equal(burned.disableAllNative, true);
});

test("silenceNativeTextTracks disables every TextTrack mode", () => {
  const tracks = [{ mode: "showing" }, { mode: "hidden" }, { mode: "disabled" }];
  assert.equal(silenceNativeTextTracks({ textTracks: tracks }), 2);
  assert.deepEqual(
    tracks.map((track) => track.mode),
    ["disabled", "disabled", "disabled"],
  );
  assert.equal(silenceNativeTextTracks(null), 0);
});

test("cleanCueText keeps formatting and never leaves other HTML or ASS overrides", () => {
  assert.equal(cleanCueText("<script>x</script>{\\an8}Hi &amp; bye"), "xHi &amp; bye");
  assert.equal(cleanCueText("a\\Nb"), "a\nb");
  // Older proxies escaped formatting tags: they become formatting again.
  assert.equal(cleanCueText("&lt;i&gt;Hi&lt;/i&gt; there"), "<i>Hi</i> there");
  // Escaped non-formatting stays literal text.
  assert.equal(
    cuePlainText(cleanCueText("&lt;script&gt;x&lt;/script&gt; 3 &lt; 4")),
    "<script>x</script> 3 < 4",
  );
  assert.equal(cleanCueText("{\\i1}Off screen{\\i0} on"), "<i>Off screen</i> on");
  assert.equal(cleanCueText('<font color="#fff"><b>Loud</b></font> <em>soft</em>'), "<b>Loud</b> <i>soft</i>");
  assert.equal(cleanCueText("<v Narrator>Long ago<br/>far away"), "Long ago\nfar away");
});

test("parseSubtitleCueSpans renders italics across lines, bold, and literal brackets safely", () => {
  assert.deepEqual(parseSubtitleCueSpans(cleanCueText("<i>off-screen voice\ncontinues</i>")), [
    { text: "off-screen voice", italic: true, bold: false, underline: false },
    { text: "", lineBreak: true },
    { text: "continues", italic: true, bold: false, underline: false },
  ]);
  assert.deepEqual(parseSubtitleCueSpans(cleanCueText("<b>3 &lt; 4</b> & <img src=x>")), [
    { text: "3 < 4", italic: false, bold: true, underline: false },
    { text: " &", italic: false, bold: false, underline: false },
  ]);
});

test("subtitle delay steps in 0.1 s increments without float drift, clamps, and formats", () => {
  assert.equal(SUBTITLE_DELAY_STEP_SEC, 0.1);
  assert.equal(clampSubtitleDelay(99), 30);
  assert.equal(clampSubtitleDelay(-99), -30);
  assert.equal(clampSubtitleDelay("x"), 0);
  assert.ok(Object.is(clampSubtitleDelay(-0.04), 0));
  assert.equal(formatSubtitleDelay(0), "0.0 s");
  assert.equal(formatSubtitleDelay(-0), "0.0 s");
  assert.equal(formatSubtitleDelay(0.1), "+0.1 s");
  assert.equal(formatSubtitleDelay(1.5), "+1.5 s");
  assert.equal(formatSubtitleDelay(-0.2), "−0.2 s");
  assert.equal(formatSubtitleDelay(-0.5), "−0.5 s");

  // 0.1 + 0.1 + 0.1 must be cleanly 0.3, never 0.30000000000000004.
  let delay = 0;
  delay = stepSubtitleDelay(delay);
  assert.equal(delay, 0.1);
  delay = stepSubtitleDelay(delay);
  assert.equal(delay, 0.2);
  delay = stepSubtitleDelay(delay);
  assert.equal(delay, 0.3);
  assert.equal(formatSubtitleDelay(delay), "+0.3 s");

  delay = stepSubtitleDelay(delay, -SUBTITLE_DELAY_STEP_SEC);
  assert.equal(delay, 0.2);
  delay = stepSubtitleDelay(0, -SUBTITLE_DELAY_STEP_SEC);
  assert.equal(delay, -0.1);
  delay = stepSubtitleDelay(delay, SUBTITLE_DELAY_STEP_SEC);
  assert.ok(Object.is(delay, 0));
  assert.equal(stepSubtitleDelay(30, SUBTITLE_DELAY_STEP_SEC), 30);
  assert.equal(stepSubtitleDelay(-30, -SUBTITLE_DELAY_STEP_SEC), -30);
});

test("subtitle delay persists per member per title and clears on reset to 0", () => {
  const store = new Map();
  const storage = {
    getItem: (k) => (store.has(k) ? store.get(k) : null),
    setItem: (k, v) => store.set(k, String(v)),
    removeItem: (k) => store.delete(k),
  };

  assert.equal(subtitleDelayKey("u-1", "rk-10"), "projectionist.subtitle_delay.u-1:rk-10");
  assert.equal(subtitleDelayKey("", "rk-10"), "projectionist.subtitle_delay.device:rk-10");
  assert.equal(subtitleDelayKey("u-1", ""), "");
  assert.notEqual(subtitleDelayKey("a:b", "c"), subtitleDelayKey("a", "b:c"));

  assert.equal(loadSubtitleDelay("u-1", "rk-10", storage), 0);
  assert.equal(persistSubtitleDelay("u-1", "rk-10", 0.30000000000000004, storage), 0.3);
  assert.equal(store.get("projectionist.subtitle_delay.u-1:rk-10"), "0.3");
  assert.equal(loadSubtitleDelay("u-1", "rk-10", storage), 0.3);

  // Different title starts at 0.
  assert.equal(loadSubtitleDelay("u-1", "rk-11", storage), 0);
  // Different member on same title does not see u-1's offset.
  assert.equal(loadSubtitleDelay("u-2", "rk-10", storage), 0);
  persistSubtitleDelay("u-2", "rk-10", -0.4, storage);
  assert.equal(loadSubtitleDelay("u-2", "rk-10", storage), -0.4);
  assert.equal(loadSubtitleDelay("u-1", "rk-10", storage), 0.3);

  // Resetting to 0 removes the stored entry cleanly.
  assert.equal(persistSubtitleDelay("u-1", "rk-10", 0, storage), 0);
  assert.equal(store.has("projectionist.subtitle_delay.u-1:rk-10"), false);
  assert.equal(loadSubtitleDelay("u-1", "rk-10", storage), 0);
  // Other member's entry remains untouched.
  assert.equal(loadSubtitleDelay("u-2", "rk-10", storage), -0.4);
});

test("createHoldRepeat fires immediately, waits 400 ms, repeats every 80 ms, and cleans up", () => {
  assert.equal(SUBTITLE_DELAY_HOLD_DELAY_MS, 400);
  assert.equal(SUBTITLE_DELAY_HOLD_INTERVAL_MS, 80);

  let nextId = 0;
  const timeouts = new Map();
  const intervals = new Map();
  const timers = {
    setTimer(fn, ms) {
      nextId += 1;
      timeouts.set(nextId, { fn, ms });
      return nextId;
    },
    clearTimer(id) {
      timeouts.delete(id);
    },
    setRepeat(fn, ms) {
      nextId += 1;
      intervals.set(nextId, { fn, ms });
      return nextId;
    },
    clearRepeat(id) {
      intervals.delete(id);
    },
  };

  let steps = 0;
  const hold = createHoldRepeat({ onStep: () => { steps += 1; }, ...timers });

  // Short press: released before 400 ms → exactly 1 step, no leaked timers.
  hold.start();
  assert.equal(steps, 1);
  assert.equal(hold.isActive(), true);
  assert.equal(timeouts.size, 1);
  assert.equal([...timeouts.values()][0].ms, 400);
  hold.stop();
  assert.equal(hold.isActive(), false);
  assert.equal(timeouts.size, 0);
  assert.equal(intervals.size, 0);

  // Long press: immediate step, initial delay fires step 2 + schedules 80 ms interval.
  steps = 0;
  hold.start();
  assert.equal(steps, 1);
  const [timeoutEntry] = [...timeouts.values()];
  timeouts.clear();
  timeoutEntry.fn();
  assert.equal(steps, 2);
  assert.equal(intervals.size, 1);
  const [intervalEntry] = [...intervals.values()];
  assert.equal(intervalEntry.ms, 80);
  intervalEntry.fn();
  intervalEntry.fn();
  assert.equal(steps, 4);

  // Stop clears interval cleanly; no further steps fire.
  hold.stop();
  assert.equal(hold.isActive(), false);
  assert.equal(timeouts.size, 0);
  assert.equal(intervals.size, 0);
});

test("iPhone stepper taps change overlay cue offset", () => {
  let delay = 0;
  delay = stepSubtitleDelay(delay, 0.5);
  delay = stepSubtitleDelay(delay, 0.5);
  assert.equal(delay, 1);
  const cues = [{ start: 10, end: 12, text: "English line" }];
  assert.equal(activeCueText(cues, subtitleLookupTimeSec({ currentTimeSec: 10.2, delaySec: 0 })), "English line");
  assert.equal(activeCueText(cues, subtitleLookupTimeSec({ currentTimeSec: 10.2, delaySec: delay })), "");
});

test("overlay cue lookup shifts ±0.5s and ±1s including fetched title time", () => {
  const cues = parseVtt(`WEBVTT

00:00:10.000 --> 00:00:12.000
English line
`);
  const at = (delay) =>
    activeCueText(cues, subtitleLookupTimeSec({ currentTimeSec: 10.2, originMs: 0, delaySec: delay }));
  assert.equal(at(0), "English line");
  assert.equal(at(0.5), "");
  assert.equal(at(-0.5), "English line");
  assert.equal(
    activeCueText(cues, subtitleLookupTimeSec({ currentTimeSec: 0.4, originMs: 10_000, delaySec: 0 })),
    "English line",
  );
  assert.equal(
    activeCueText(cues, subtitleLookupTimeSec({ currentTimeSec: 0.4, originMs: 10_000, delaySec: 1 })),
    "",
  );
});

test("normalizeSubtitleTracks omits undrawable image tracks and keeps English text", () => {
  const tracks = normalizeSubtitleTracks([
    { id: "9001", label: "English (SRT)", language_code: "eng", proxy_url: "/api/library/items/1/subtitles/9001/file", renderable: true },
    { id: "9003", label: "Français", language_code: "fra", proxy_url: "", renderable: false, unavailable_reason: "picture-based" },
    { id: "9004", label: "English", language_code: "eng", proxy_url: "", renderable: false, unavailable_reason: "picture-based" },
  ]);
  assert.equal(tracks.length, 1);
  assert.equal(tracks[0].index, "plex-9001");
  assert.equal(tracks[0].renderable, true);
  assert.ok(!JSON.stringify(tracks).includes("X-Plex-Token"));
  assert.ok(!JSON.stringify(tracks).toLowerCase().includes("can't draw"));
  assert.deepEqual(normalizeSubtitleTracks(null), []);
});

test("undrawable-only title fetches a text track or stays honest Off", () => {
  const pgsOnly = [
    { id: "1", label: "English", language: "English", language_code: "eng", format: "pgs", proxy_url: "", renderable: false, image: true },
    { id: "2", label: "English", language: "English", language_code: "eng", format: "pgs", proxy_url: "", renderable: false, image: true },
  ];
  const listed = resolvePlaySubtitleTracks({ listedStreams: pgsOnly, preferredLanguages: ["en"] });
  assert.equal(listed.needsFetch, true);
  assert.equal(listed.empty, true);
  assert.equal(listed.autoSelectIndex, -1);
  assert.equal(listed.tracks.length, 0);
  assert.equal(listed.burnInTracks.length, 1);
  assert.equal(listed.burnInTracks[0].label, "English (from Plex)");
  assert.equal(listed.burnInTracks[0].burnIn, true);
  assert.ok(!JSON.stringify(listed.burnInTracks).toLowerCase().includes("can't draw"));
  assert.ok(!JSON.stringify(listed.burnInTracks).toLowerCase().includes("pgs"));

  const afterFail = resolvePlaySubtitleTracks({
    listedStreams: pgsOnly,
    downloadedStreams: pgsOnly,
    preferredLanguages: ["en"],
  });
  assert.equal(afterFail.empty, true);
  assert.equal(afterFail.autoSelectIndex, -1);
  assert.equal(afterFail.tracks.length, 0);
  assert.equal(afterFail.burnInTracks.length, 1);
  assert.equal(afterFail.burnInTracks[0].label, "English (from Plex)");

  const afterFetch = resolvePlaySubtitleTracks({
    listedStreams: pgsOnly,
    downloadedStreams: [
      ...pgsOnly,
      {
        id: "99",
        label: "English",
        language_code: "eng",
        proxy_url: "/api/library/items/1/subtitles/99/file",
        renderable: true,
      },
    ],
    preferredLanguages: ["en"],
  });
  assert.equal(afterFetch.empty, false);
  assert.equal(afterFetch.tracks.length, 1);
  assert.equal(afterFetch.tracks[0].label, "English");
  assert.equal(afterFetch.autoSelectIndex, "plex-99");
  assert.equal(afterFetch.burnInTracks.length, 0);
  assert.equal(needsTextSubtitleFetch(afterFetch.tracks, ["en"]), false);
  assert.equal(preferredPickableSubtitle(afterFetch.tracks, ["en"]).index, "plex-99");
});

test("text VTT present does not require a burn-in chip and never auto-picks burn-in", () => {
  const mixed = resolvePlaySubtitleTracks({
    listedStreams: [
      { id: "10", label: "English", language: "English", language_code: "eng", format: "srt", proxy_url: "/api/library/items/1/subtitles/10/file", renderable: true },
      { id: "11", label: "English", language: "English", language_code: "eng", format: "pgs", proxy_url: "", renderable: false, image: true },
    ],
    preferredLanguages: ["en"],
  });
  assert.equal(mixed.tracks.length, 1);
  assert.equal(mixed.burnInTracks.length, 0);
  assert.equal(mixed.autoSelectIndex, -1);
  assert.equal(mixed.needsFetch, false);
});

test("plex burn-in fallback is one chip per language without overlay text", () => {
  const chips = plexBurnInFallbackTracks(
    [
      { id: "1", language: "English", language_code: "eng", format: "pgs", forced: true, image: true },
      { id: "2", language: "English", language_code: "eng", format: "pgs", image: true },
      { id: "3", language: "Français", language_code: "fra", format: "vobsub", image: true },
    ],
    [{ index: "plex-99", language: "eng", renderable: true }],
  );
  assert.equal(chips.length, 1);
  assert.equal(chips[0].id, "3");
  assert.equal(chips[0].label, "Français (from Plex)");
  assert.equal(plexBurnInChipLabel({ language: "English" }), "English (from Plex)");
  assert.ok(!plexBurnInChipLabel({ language: "English", format: "pgs" }).toLowerCase().includes("can't draw"));
});

test("liveProgramClockSec is wall clock minus program start", () => {
  const osd = { nowProgram: { started_at: 1000 } };
  assert.equal(liveProgramClockSec(osd, 1_000_000 + 90_000), 90);
  assert.equal(liveProgramClockSec(osd, 500_000), 0);
  assert.equal(liveProgramClockSec({ nowProgram: null }, 1), null);
});

test("isOurSubtitleProxyUrl accepts only the cookie-authed VTT route", () => {
  assert.equal(isOurSubtitleProxyUrl("/api/library/items/55/subtitles/9001/file"), true);
  assert.equal(isOurSubtitleProxyUrl("plex://streams/9001"), false);
  assert.equal(isOurSubtitleProxyUrl("/library/streams/9001"), false);
  assert.equal(isOurSubtitleProxyUrl("http://192.168.1.202:32400/library/streams/9001"), false);
  assert.equal(isOurSubtitleProxyUrl(""), false);
});

test("overlay-only Plex streams are not advertised as loadable text", () => {
  const tracks = normalizeSubtitleTracks([
    {
      id: "1",
      label: "English (PGS Overlay)",
      display_title: "English (PGS Overlay)",
      language_code: "eng",
      format: "pgs",
      key: "/library/streams/1",
      proxy_url: "/api/library/items/55/subtitles/1/file",
      renderable: true,
      image: true,
    },
    {
      id: "2",
      label: "English",
      language_code: "eng",
      proxy_url: "plex://streams/2",
      renderable: true,
    },
    {
      id: "3",
      label: "English (SRT)",
      language_code: "eng",
      proxy_url: "/api/library/items/55/subtitles/3/file",
      renderable: true,
    },
  ]);
  assert.equal(tracks.length, 1);
  assert.equal(tracks[0].id, "3");
  assert.equal(tracks[0].proxyUrl, "/api/library/items/55/subtitles/3/file");
  assert.ok(!JSON.stringify(tracks).includes("plex://"));
});

test("mid-program Live tune shifts file-relative cues to program elapsed", () => {
  assert.equal(liveSubtitleLookupSec({ currentTimeSec: 2, programElapsedSec: 2700 }), 2702);
  assert.equal(liveSubtitleOriginMs({ currentTimeSec: 0, programElapsedSec: 1800 }), 1_800_000);
  assert.equal(liveSubtitleLookupSec({ currentTimeSec: 0, programElapsedSec: 1800 }), 1800);
});

test("cue timeline 0 maps to program elapsed at a 0-based HLS attach", () => {
  const cues = parseVtt(`WEBVTT

00:00:00.000 --> 00:00:02.000
Opening line

00:30:00.000 --> 00:30:02.000
Mid-title line
`);
  const lookup = liveSubtitleLookupSec({ currentTimeSec: 1, programElapsedSec: 1800 });
  assert.equal(lookup, 1801);
  assert.equal(activeCueText(cues, lookup), "Mid-title line");
  assert.equal(activeCueText(cues, 1), "Opening line");
});

test("missing Live timing does not invent a huge caption offset", () => {
  assert.equal(liveSubtitleLookupSec({ currentTimeSec: 12, programElapsedSec: null }), 12);
  assert.equal(liveSubtitleLookupSec({ currentTimeSec: 12 }), 12);
  assert.equal(liveSubtitleOriginMs({ currentTimeSec: 5, programElapsedSec: 99_999 }), 0);
  assert.equal(liveSubtitleLookupSec({ currentTimeSec: 5, programElapsedSec: 99_999 }), 5);
  assert.equal(liveSubtitleLookupSec({ currentTimeSec: 2700, programElapsedSec: 2700 }), 2700);
  assert.ok(Number.isNaN(liveSubtitleLookupSec({ currentTimeSec: Number.NaN, programElapsedSec: 1800 })));
});

test("HLS remount rebases caption origin to last file position, not join offset", () => {
  const joinElapsed = 2700;
  const lastFile = liveSubtitleLookupSec({
    currentTimeSec: 120,
    programElapsedSec: joinElapsed,
  });
  assert.equal(lastFile, 2820);

  // attachKey copied lastFilePosition; remountLiveRef recover/Rejoin did not.
  const rebased = liveCaptionElapsedSecAfterRemount(lastFile);
  assert.equal(rebased, 2820);
  assert.equal(
    liveSubtitleLookupSec({ currentTimeSec: 0, programElapsedSec: rebased }),
    2820,
  );
  assert.equal(
    liveSubtitleLookupSec({ currentTimeSec: 10, programElapsedSec: rebased }),
    2830,
  );

  // Stale join offset on a 0-based remount timeline jumps cues back to tune-in.
  assert.equal(
    liveSubtitleLookupSec({ currentTimeSec: 0, programElapsedSec: joinElapsed }),
    2700,
  );

  assert.equal(Number.isNaN(liveCaptionElapsedSecAfterRemount(null)), true);
  assert.equal(Number.isNaN(liveCaptionElapsedSecAfterRemount(undefined)), true);
  assert.equal(Number.isNaN(liveCaptionElapsedSecAfterRemount(Number.NaN)), true);
  assert.equal(liveCaptionElapsedSecAfterRemount(0), 0);
});

test("formatSubtitleSource maps every source kind, hash_match, and fps_adjusted", () => {
  assert.equal(normalizeSubtitleSource("embedded"), "embedded");
  assert.equal(normalizeSubtitleSource("sidecar"), "sidecar");
  assert.equal(normalizeSubtitleSource("opensubtitles"), "opensubtitles");
  assert.equal(normalizeSubtitleSource("OpenSubtitles.com"), "opensubtitles");
  assert.equal(normalizeSubtitleSource("plex"), "plex");
  assert.equal(normalizeSubtitleSource(""), "");
  assert.equal(normalizeSubtitleSource("unknown-origin"), "");

  assert.equal(normalizeSubtitleFpsAdjusted(25), 25);
  assert.equal(normalizeSubtitleFpsAdjusted("23.976"), 23.976);
  assert.equal(normalizeSubtitleFpsAdjusted(null), null);
  assert.equal(normalizeSubtitleFpsAdjusted(false), null);
  assert.equal(normalizeSubtitleFpsAdjusted(0), null);

  assert.equal(formatSubtitleFpsNote(25), "Adjusted for 25 fps");
  assert.equal(formatSubtitleFpsNote(23.976), "Adjusted for 23.976 fps");
  assert.equal(formatSubtitleFpsNote(null), "");

  assert.deepEqual(formatSubtitleSource({ source: "embedded", hash_match: false, fps_adjusted: null }), {
    primary: "In the file",
    secondary: "",
    fpsNote: "",
    label: "In the file",
    title: "In the file",
  });
  assert.deepEqual(formatSubtitleSource({ source: "sidecar", hash_match: false, fps_adjusted: null }), {
    primary: "Next to the file",
    secondary: "",
    fpsNote: "",
    label: "Next to the file",
    title: "Next to the file",
  });
  assert.deepEqual(
    formatSubtitleSource({ source: "opensubtitles", hash_match: false, fps_adjusted: null }),
    {
      primary: "OpenSubtitles",
      secondary: "",
      fpsNote: "",
      label: "OpenSubtitles",
      title: "OpenSubtitles",
    },
  );
  assert.deepEqual(
    formatSubtitleSource({ source: "opensubtitles", hash_match: true, fps_adjusted: null }),
    {
      primary: "OpenSubtitles",
      secondary: "Matched to your file",
      fpsNote: "",
      label: "OpenSubtitles · Matched to your file",
      title: "OpenSubtitles · Matched to your file",
    },
  );
  assert.deepEqual(formatSubtitleSource({ source: "plex", hash_match: false, fps_adjusted: 25 }), {
    primary: "Plex",
    secondary: "",
    fpsNote: "Adjusted for 25 fps",
    label: "Plex",
    title: "Plex · Adjusted for 25 fps",
  });
  assert.deepEqual(formatSubtitleSource({}), {
    primary: "",
    secondary: "",
    fpsNote: "",
    label: "",
    title: "",
  });
});

test("normalizeSubtitleTracks preserves source, hash_match, and fps_adjusted", () => {
  const tracks = normalizeSubtitleTracks([
    {
      id: "101",
      label: "English (SDH)",
      language_code: "eng",
      proxy_url: "/api/library/items/55/subtitles/101/file",
      renderable: true,
      source: "embedded",
      hash_match: false,
      fps_adjusted: null,
    },
    {
      id: "cached-es",
      label: "Spanish",
      language_code: "es",
      proxy_url: "/api/library/items/55/subtitles/cached-es/file",
      renderable: true,
      source: "opensubtitles",
      hash_match: true,
      fps_adjusted: 25,
    },
  ]);
  assert.equal(tracks.length, 2);
  assert.equal(tracks[0].source, "embedded");
  assert.equal(tracks[0].hashMatch, false);
  assert.equal(tracks[0].fpsAdjusted, null);
  assert.equal(tracks[1].source, "opensubtitles");
  assert.equal(tracks[1].hashMatch, true);
  assert.equal(tracks[1].hash_match, true);
  assert.equal(tracks[1].fpsAdjusted, 25);
  assert.equal(tracks[1].fps_adjusted, 25);
});
