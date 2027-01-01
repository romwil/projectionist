import { expect, test, type Page } from "@playwright/test";
import {
  mockAuthMe,
  mockCuratorApis,
  resetMockCertifications,
  seedMockTitlePrefs,
  setMockAccountUser,
} from "./fixtures/api-mocks";

/**
 * Native Play (capabilities.native_play = 1) on the web player:
 *  - one native session: POST /api/playback/sessions with client "web", no Plex start
 *  - a Plex-backed native session plays the same master URL
 *  - a failover inside the session (discontinuity) never makes the player leave it
 *  - Start over sends start_over; quality goes to the native session
 *  - the end of the chain shows the server's honest sentence
 *  - media this player can't parse or decode goes back to the session (/failed), which moves down its chain
 *  - a resume starts at the resume point inside its own playlist, never at the live edge
 *  - no picture though the server is ready: rebuild once, then /failed, then say what to do
 *  - a paused native session says it is still here, so the server keeps it
 * With the capability absent, the existing Watch specs cover today's paths.
 */

const MASTER = `#EXTM3U
#EXT-X-VERSION:7
#EXT-X-INDEPENDENT-SEGMENTS
#EXT-X-MEDIA:TYPE=AUDIO,GROUP-ID="aud",NAME="English",LANGUAGE="eng",DEFAULT=YES,AUTOSELECT=YES
#EXT-X-STREAM-INF:BANDWIDTH=8000000,CODECS="avc1.640029,mp4a.40.2",RESOLUTION=1920x1080,AUDIO="aud"
e1/media.m3u8
`;

const MEDIA_WITH_FAILOVER = `#EXTM3U
#EXT-X-VERSION:7
#EXT-X-TARGETDURATION:4
#EXT-X-PLAYLIST-TYPE:EVENT
#EXT-X-START:TIME-OFFSET=0.000,PRECISE=YES
#EXT-X-DISCONTINUITY
#EXT-X-MAP:URI="r0/init.mp4"
#EXTINF:4.0,
r0/seg_0000.m4s
#EXT-X-DISCONTINUITY
#EXT-X-MAP:URI="r1/init.mp4"
#EXTINF:4.0,
r1/seg_0000.m4s
`;

const QUALITY = {
  current: "original",
  source_summary: "1080p",
  delivery: "remux",
  summary: "Original · 1080p · remux",
  available: [
    { id: "original", label: "Original", short_label: "Original", height: null, bitrate_kbps: null, resolution: null },
    { id: "720p", label: "720p · 4 Mbps", short_label: "720p", height: 720, bitrate_kbps: 4000, resolution: "1280x720" },
  ],
};

/** Still being written (no ENDLIST): without a start position hls.js joins this near its end. */
const MEDIA_GROWING = `#EXTM3U
#EXT-X-VERSION:7
#EXT-X-TARGETDURATION:4
#EXT-X-PLAYLIST-TYPE:EVENT
#EXT-X-START:TIME-OFFSET=0.000,PRECISE=YES
#EXT-X-MAP:URI="r1/init.mp4"
${Array.from({ length: 20 }, (_, i) => `#EXTINF:4.0,\nr1/seg_${String(i).padStart(4, "0")}.m4s`).join("\n")}
`;

/** A prepared file's playlist: all 80 seconds, finished. */
const MEDIA_WHOLE = `${MEDIA_GROWING.replace("EVENT", "VOD")}#EXT-X-ENDLIST\n`;

/** A real init segment (synthetic 640x480 AV1 + AAC), so hls.js goes on to the first media segment. */
const INIT_MP4 = Buffer.from(
  "AAAAIGZ0eXBpc281AAACAGlzbzVpc282YXYwMW1wNDEAAAS7bW9vdgAAAGxtdmhkAAAAAAAAAAAAAAAAAAC7gAAAAAAAAQAAAQAAAAAAAAAAAAAAAAEAAAAAAAAAAAAAAAAAAAABAAAAAAAAAAAAAAAAAABAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAgAAAd90cmFrAAAAXHRraGQAAAADAAAAAAAAAAAAAAABAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAEAAAAAAAAAAAAAAAAAAAABAAAAAAAAAAAAAAAAAABAAAAAAoAAAAHgAAAAAAF7bWRpYQAAACBtZGhkAAAAAAAAAAAAAAAAAAA+gAAAAABVxAAAAAAALWhkbHIAAAAAAAAAAHZpZGUAAAAAAAAAAAAAAABWaWRlb0hhbmRsZXIAAAABJm1pbmYAAAAUdm1oZAAAAAEAAAAAAAAAAAAAACRkaW5mAAAAHGRyZWYAAAAAAAAAAQAAAAx1cmwgAAAAAQAAAOZzdGJsAAAAmnN0c2QAAAAAAAAAAQAAAIphdjAxAAAAAAAAAAEAAAAAAAAAAAAAAAAAAAAAAoAB4ABIAAAASAAAAAAAAAABFkxhdmM2My4xLjEwMSBsaWJzdnRhdjEAAAAAAAAAAAAAGP//AAAAGmF2MUOBBAwACgwCAAAlJif++AXwAIAAAAAKZmllbAEAAAAAEHBhc3AAAAABAAAAAQAAABBzdHRzAAAAAAAAAAAAAAAQc3RzYwAAAAAAAAAAAAAAFHN0c3oAAAAAAAAAAAAAAAAAAAAQc3RjbwAAAAAAAAAAAAABv3RyYWsAAABcdGtoZAAAAAMAAAAAAAAAAAAAAAIAAAAAAAAAAAAAAAAAAAAAAAAAAQEAAAAAAQAAAAAAAAAAAAAAAAAAAAEAAAAAAAAAAAAAAAAAAEAAAAAAAAAAAAAAAAAAAVttZGlhAAAAIG1kaGQAAAAAAAAAAAAAAAAAALuAAAAAAFXEAAAAAAAtaGRscgAAAAAAAAAAc291bgAAAAAAAAAAAAAAAFNvdW5kSGFuZGxlcgAAAAEGbWluZgAAABBzbWhkAAAAAAAAAAAAAAAkZGluZgAAABxkcmVmAAAAAAAAAAEAAAAMdXJsIAAAAAEAAADKc3RibAAAAH5zdHNkAAAAAAAAAAEAAABubXA0YQAAAAAAAAABAAAAAAAAAAAAAgAQAAAAALuAAAAAAAA2ZXNkcwAAAAADgICAJQACAASAgIAXQBUAAAAAA+gAAAPoAAWAgIAFEZBW5QAGgICAAQIAAAAUYnRydAAAAAAAA+gAAAPoAAAAABBzdHRzAAAAAAAAAAAAAAAQc3RzYwAAAAAAAAAAAAAAFHN0c3oAAAAAAAAAAAAAAAAAAAAQc3RjbwAAAAAAAAAAAAAASG12ZXgAAAAgdHJleAAAAAAAAAABAAAAAQAAAAAAAAAAAAAAAAAAACB0cmV4AAAAAAAAAAIAAAABAAAAAAAAAAAAAAAAAAAAYXVkdGEAAABZbWV0YQAAAAAAAAAhaGRscgAAAAAAAAAAbWRpcmFwcGwAAAAAAAAAAAAAAAAsaWxzdAAAACSpdG9vAAAAHGRhdGEAAAABAAAAAExhdmY2My4xLjEwMQ==",
  "base64",
);

type Stub = {
  backend?: "file" | "plex";
  /** The start dies: one 503, then a stopped session, until the film is opened again. */
  diesStarting?: boolean;
  endOfChain?: boolean;
  undecodable?: boolean;
  /** The next stream can't be read either. This is where the third one begins; it takes a while to open. */
  undecodableTwice?: { startMs: number };
  /** A prepared file: every stream is the whole film, beginning at 0:00. */
  wholeFilm?: boolean;
  /** How far before the place asked for a new stream begins (Plex cuts every ten seconds). */
  leadMs?: number;
  /** Plex takes over once the film plays: the old playlist is refused, and the session has a new one. */
  movesOn?: { at: number; startMs: number };
  /** ... and it does so before the first piece was made. */
  movedBeforeReady?: boolean;
  /** How many polls answer "starting" before the film is ready. */
  startingReads?: number;
  session?: Record<string, unknown>;
  media?: string;
};
type Calls = { opens: any[]; libraryStarts: number; stops: any[]; quality: any[]; audio: any[]; master: number; failed: any[]; segments: string[]; pings: number; reads: number[]; seeks: number[] };

function sessionBody(sid: string, version: number, extra: Record<string, unknown> = {}) {
  const master = `/api/playback/sessions/${sid}/tok-${sid}/master.m3u8`;
  return {
    session_id: sid,
    native: true,
    rating_key: "rk-native",
    client: "web",
    state: "ready",
    playable: true,
    position_ms: 0,
    start_offset_ms: 0,
    version,
    master_url: master,
    playlist_url: master,
    stream_url: master,
    backend: "file",
    plan: "remux",
    reason: "",
    swaps: [],
    quality: QUALITY,
    title: "[Sample Film]",
    media_type: "movie",
    duration_ms: 3_600_000,
    view_offset_ms: 0,
    can_resume: false,
    poster_url: "",
    audio_tracks: [],
    subtitle_tracks: [],
    ...extra,
  };
}

async function stubNative(page: Page, opts: Stub = {}): Promise<Calls> {
  const calls: Calls = { opens: [], libraryStarts: 0, stops: [], quality: [], audio: [], master: 0, failed: [], segments: [], pings: 0, reads: [], seeks: [] };
  resetMockCertifications();
  await mockCuratorApis(page);
  const user = { id: "u-member", display_name: "Sam", role: "member", ui_theme: "lights_down" };
  await page.route("**/api/features", (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        features: { multi_user_enabled: true, plex_enabled: true, llm_configured: true },
        user,
        capabilities: { rooms: false, session_object: false, native_play: 1 },
      }),
    }),
  );
  setMockAccountUser("u-member");
  await mockAuthMe(page, user);
  let version = 1;
  await page.route("**/api/library/playback/**", async (route) => {
    if (route.request().url().endsWith("/start")) calls.libraryStarts += 1;
    if (route.request().url().endsWith("/nat-1/ping")) calls.pings += 1;
    if (route.request().url().endsWith("/nat-1/seek")) {
      const at = Number(route.request().postDataJSON().offset_ms);
      calls.seeks.push(at);
      version += 1;
      await route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(sessionBody("nat-1", version, { start_offset_ms: at })) });
      return;
    }
    await route.fulfill({ status: 500, contentType: "application/json", body: JSON.stringify({ detail: "not here" }) });
  });
  await page.route("**/api/playback/sessions**", async (route) => {
    const req = route.request();
    const url = new URL(req.url());
    const json = (status: number, body: unknown) =>
      route.fulfill({ status, contentType: "application/json", body: JSON.stringify(body) });
    if (req.method() === "POST" && url.pathname === "/api/playback/sessions") {
      const body = req.postDataJSON();
      calls.opens.push(body);
      if (opts.endOfChain) {
        await json(503, { detail: "We can't play this right now. Try again in a moment." });
        return;
      }
      // The server answers "starting" until the first segment exists; the player polls.
      await json(200, sessionBody("nat-1", version, { backend: opts.backend ?? "file", state: "starting", ...opts.session }));
      return;
    }
    if (req.method() === "GET" && url.pathname === "/api/playback/sessions/nat-1") {
      if (opts.diesStarting && calls.opens.length === 1) {
        calls.reads.push(Date.now());
        const error = "We can't play this right now. Try again in a moment.";
        if (calls.reads.length === 1) await json(200, sessionBody("nat-1", version, { ...opts.session, state: "starting" }));
        else if (calls.reads.length === 2) await json(503, { detail: error });
        else await json(200, { ...sessionBody("nat-1", version, { ...opts.session, state: "stopped", error }), master_url: "", stream_url: "" });
        return;
      }
      if (calls.reads.length < (opts.startingReads ?? 0)) {
        calls.reads.push(Date.now());
        await json(200, sessionBody("nat-1", version, { backend: opts.backend ?? "file", ...opts.session, state: "starting" }));
        return;
      }
      if (opts.movedBeforeReady) version = 2;
      const moved = opts.movesOn && version > 1 ? { backend: "plex", plan: "transcode", start_offset_ms: opts.movesOn.startMs } : {};
      await json(200, sessionBody("nat-1", version, { backend: opts.backend ?? "file", ...opts.session, ...moved }));
      return;
    }
    if (req.method() === "POST" && url.pathname.endsWith("/quality")) {
      const body = req.postDataJSON();
      calls.quality.push({ path: url.pathname, ...body });
      version += 1;
      await json(
        200,
        sessionBody("nat-1", version, {
          backend: opts.backend ?? "file",
          start_offset_ms: opts.wholeFilm ? 0 : Math.max(0, Number(body.offset_ms || 0) - (opts.leadMs ?? 0)),
          plan: "transcode",
          quality: { ...QUALITY, current: body.quality, delivery: "transcode", summary: `720p · 4 Mbps · transcode` },
        }),
      );
      return;
    }
    if (req.method() === "POST" && url.pathname.endsWith("/audio")) {
      const body = req.postDataJSON();
      calls.audio.push({ path: url.pathname, ...body });
      version += 1;
      // The new stream begins at the keyframe before the playhead.
      await json(
        200,
        sessionBody("nat-1", version, {
          ...opts.session,
          start_offset_ms: Math.max(0, Number(body.offset_ms || 0) - 2_000),
          selected_audio_stream_id: body.audio_stream_id,
        }),
      );
      return;
    }
    if (req.method() === "POST" && url.pathname.endsWith("/failed")) {
      const body = req.postDataJSON();
      calls.failed.push(body);
      version += 1;
      const third = opts.undecodableTwice && calls.failed.length === 2 ? opts.undecodableTwice : null;
      if (third) await new Promise<void>((resolve) => setTimeout(resolve, 6_000));
      await json(
        200,
        sessionBody("nat-1", version, {
          backend: "plex",
          plan: "transcode",
          start_offset_ms: third ? third.startMs : Number(body.position_ms || 0),
          swaps: [{ from: "file:remux", to: "plex:transcode", at_ms: Number(body.position_ms || 0), reason: `player_${body.reason}` }],
        }),
      );
      return;
    }
    if (req.method() === "POST" && url.pathname.endsWith("/stop")) {
      calls.stops.push(req.postDataJSON());
      await json(200, { ok: true, stopped: true });
      return;
    }
    if (req.method() === "POST") {
      await json(200, { ok: true });
      return;
    }
    if (url.pathname.endsWith("/master.m3u8")) {
      calls.master += 1;
      await route.fulfill({ status: 200, contentType: "application/vnd.apple.mpegurl", body: opts.movesOn ? MASTER.replace("e1/", `e${version}/`) : MASTER });
      return;
    }
    if (url.pathname.endsWith("/media.m3u8") && opts.movesOn && version === 1 && Date.now() >= opts.movesOn.at) version += 1;
    if (url.pathname.endsWith("/e1/media.m3u8") && opts.movesOn && version > 1) {
      await json(404, { detail: "This playlist was replaced by a seek." });
      return;
    }
    const unreadable = opts.undecodableTwice ? 2 : opts.undecodable ? 1 : 0;
    if (url.pathname.endsWith("/media.m3u8") && calls.failed.length < unreadable) {
      if (calls.failed.length === 1) await new Promise<void>((resolve) => setTimeout(resolve, 8_000));
      // A media playlist this player can't parse: hls.js raises a fatal levelParsingError.
      await route.fulfill({ status: 200, contentType: "application/vnd.apple.mpegurl", body: "not a playlist\n" });
      return;
    }
    if (url.pathname.endsWith("/media.m3u8")) {
      await route.fulfill({ status: 200, contentType: "application/vnd.apple.mpegurl", body: opts.media ?? MEDIA_WITH_FAILOVER });
      return;
    }
    if (url.pathname.endsWith("/stats")) {
      await json(200, { backend: "file", swaps: [{ from: "file", to: "plex", at_ms: 4000, reason: "backend_dead" }] });
      return;
    }
    if (url.pathname.endsWith("/init.mp4") && opts.media) {
      await route.fulfill({ status: 200, contentType: "video/mp4", body: INIT_MP4 });
      return;
    }
    if (url.pathname.endsWith(".m4s")) calls.segments.push(url.pathname.split("/").pop() || "");
    // Segments: hold briefly, then an empty body (the player never decodes in this mock).
    await new Promise<void>((resolve) => setTimeout(resolve, 3000));
    if (page.isClosed()) return;
    await route.fulfill({ status: 200, contentType: "video/iso.segment", body: Buffer.from([]) });
  });
  return calls;
}

async function openWatch(page: Page) {
  await page.setViewportSize({ width: 1440, height: 810 });
  await page.goto("/watch/rk-native");
  await expect(page.getByTestId("library-player")).toBeVisible();
}

test.describe("Watch → Native Play session", () => {
  test("opens one native session for the web and never starts Plex itself", async ({ page }) => {
    const calls = await stubNative(page);
    await openWatch(page);
    await expect.poll(() => calls.opens.length).toBe(1);
    const opened = calls.opens[0];
    expect(opened.client).toBe("web");
    expect(opened.rating_key).toBe("rk-native");
    expect(opened.engine_opt_in).toBeUndefined();
    expect(typeof opened.profile).toBe("object");
    await expect.poll(() => calls.master).toBeGreaterThan(0);
    expect(calls.libraryStarts).toBe(0);
  });

  test("a film that is still being made is asked for several times a second", async ({ page }) => {
    const calls = await stubNative(page, { startingReads: 6 });
    await openWatch(page);
    await expect.poll(() => calls.reads.length).toBe(6);
    const gaps = calls.reads.slice(1).map((at, i) => at - calls.reads[i]).sort((a, b) => a - b);
    // The middle gap: one slow answer on a busy machine does not decide this.
    expect(gaps[2]).toBeLessThan(400);
    await expect.poll(() => calls.master).toBeGreaterThan(0);
  });

  test("a Plex-backed native session plays the same master", async ({ page }) => {
    const calls = await stubNative(page, { backend: "plex" });
    await openWatch(page);
    await expect.poll(() => calls.master).toBeGreaterThan(0);
    expect(calls.libraryStarts).toBe(0);
  });

  test("a failover inside the session keeps the player in it, with no error", async ({ page }) => {
    const calls = await stubNative(page);
    await openWatch(page);
    await expect.poll(() => calls.master).toBeGreaterThan(0);
    // Segments in this mock never decode, so the engine clock would fall back on a
    // legacy session. A native session stays: no stop with a reason, no Plex start.
    await page.waitForTimeout(12_000);
    expect(calls.libraryStarts).toBe(0);
    expect(calls.stops.filter((body) => body && body.reason)).toEqual([]);
    expect(calls.opens.length).toBe(1);
  });

  test("quality goes to the native session at the playhead", async ({ page }) => {
    const calls = await stubNative(page);
    await openWatch(page);
    await expect.poll(() => calls.master).toBeGreaterThan(0);
    await page.evaluate(() => {
      const video = document.querySelector("video");
      if (!video) return;
      Object.defineProperty(video, "duration", { configurable: true, get: () => 3600 });
      Object.defineProperty(video, "currentTime", { configurable: true, get: () => 92, set: () => {} });
      Object.defineProperty(video, "paused", { configurable: true, get: () => false });
      video.dispatchEvent(new Event("timeupdate"));
    });
    await page.getByTestId("pl-settings").click();
    await page.getByTestId("pl-quality-720p").click();
    await expect.poll(() => calls.quality.length).toBe(1);
    expect(calls.quality[0].path).toBe("/api/playback/sessions/nat-1/quality");
    expect(calls.quality[0].quality).toBe("720p");
    expect(Math.abs(Number(calls.quality[0].offset_ms) - 92_000)).toBeLessThanOrEqual(1000);
    expect(calls.libraryStarts).toBe(0);
  });

  test("a stream that holds the whole film carries on at the playhead, not at 0:00", async ({ page }) => {
    const calls = await stubNative(page, { media: MEDIA_WHOLE, wholeFilm: true, session: { duration_ms: 80_000 } });
    await openWatch(page);
    await expect.poll(() => calls.segments.length).toBeGreaterThan(0);
    await page.evaluate(() => {
      const video = document.querySelector("video");
      if (!video) return;
      let at = 41;
      Object.defineProperty(video, "currentTime", { configurable: true, get: () => at, set: (value) => { at = value; } });
      Object.defineProperty(video, "paused", { configurable: true, get: () => false });
      video.dispatchEvent(new Event("timeupdate"));
    });
    const loaded = calls.master;
    calls.segments.length = 0;
    await page.getByTestId("pl-settings").click();
    await page.getByTestId("pl-quality-720p").click();
    await expect.poll(() => calls.quality.length).toBe(1);
    await expect.poll(() => calls.master).toBeGreaterThan(loaded);
    // 41 s is in the eleventh four-second piece.
    await expect.poll(() => calls.segments[0]).toBe("seg_0010.m4s");
  });

  test("a stream Plex began ten seconds early is played from the place asked for", async ({ page }) => {
    const calls = await stubNative(page, { backend: "plex", media: MEDIA_GROWING, leadMs: 10_000 });
    await openWatch(page);
    await expect.poll(() => calls.segments.length).toBeGreaterThan(0);
    await page.evaluate(() => {
      const video = document.querySelector("video");
      if (!video) return;
      let at = 41;
      Object.defineProperty(video, "currentTime", { configurable: true, get: () => at, set: (value) => { at = value; } });
      Object.defineProperty(video, "paused", { configurable: true, get: () => false });
      video.dispatchEvent(new Event("timeupdate"));
    });
    const loaded = calls.master;
    calls.segments.length = 0;
    await page.getByTestId("pl-settings").click();
    await page.getByTestId("pl-quality-720p").click();
    await expect.poll(() => calls.quality.length).toBe(1);
    await expect.poll(() => calls.master).toBeGreaterThan(loaded);
    // Ten seconds in is the third four-second piece.
    await expect.poll(() => calls.segments[0]).toBe("seg_0002.m4s");
  });

  test("an audio change sends the playhead and loads the new stream there", async ({ page }) => {
    const track = (id: string, label: string, selected: boolean) => ({ id, label, language: label, selected });
    const calls = await stubNative(page, {
      session: { audio_tracks: [track("1", "English", true), track("2", "Japanese", false)], selected_audio_stream_id: "1" },
    });
    await openWatch(page);
    await expect.poll(() => calls.master).toBeGreaterThan(0);
    const loaded = calls.master;
    await page.evaluate(() => {
      const video = document.querySelector("video");
      if (!video) return;
      Object.defineProperty(video, "duration", { configurable: true, get: () => 3600 });
      Object.defineProperty(video, "currentTime", { configurable: true, get: () => 92, set: () => {} });
      Object.defineProperty(video, "paused", { configurable: true, get: () => false });
      video.dispatchEvent(new Event("timeupdate"));
    });
    await page.getByTestId("library-cc").click();
    await page.getByTestId("library-audio-track").nth(1).click();
    await expect.poll(() => calls.audio.length).toBe(1);
    expect(calls.audio[0]).toMatchObject({ path: "/api/playback/sessions/nat-1/audio", audio_stream_id: "2" });
    expect(Math.abs(Number(calls.audio[0].offset_ms) - 92_000)).toBeLessThanOrEqual(1000);
    await expect.poll(() => calls.master).toBeGreaterThan(loaded);
    await expect(page.getByTestId("library-audio-track").nth(1)).toHaveAttribute("aria-checked", "true");
    expect(calls.failed).toEqual([]);
    expect(calls.libraryStarts).toBe(0);
  });

  // Two sound tracks, and a list of what the player asked the media element to do.
  async function openTwoTracks(page: Page, savedTrack = "", before = async () => {}) {
    const track = (id: string, label: string, selected: boolean) => ({ id, label, language: label, selected });
    const calls = await stubNative(page, {
      backend: "plex",
      session: { audio_tracks: [track("1", "English", true), track("2", "Japanese", false)], selected_audio_stream_id: "1" },
    });
    if (savedTrack) seedMockTitlePrefs("u-member", "rk-native", { audio_track: savedTrack });
    await page.addInitScript(() => {
      const asked: string[] = [];
      (window as any).__asked = asked;
      HTMLMediaElement.prototype.play = function () {
        asked.push("play");
        return Promise.resolve();
      };
      HTMLMediaElement.prototype.pause = function () {
        asked.push("pause");
      };
    });
    await before();
    await openWatch(page);
    return calls;
  }
  // The media element of this mock never decodes, so say what a real one would.
  async function pictureArrives(page: Page) {
    return page.evaluate(() => {
      const video = document.querySelector("video") as HTMLVideoElement;
      Object.defineProperty(video, "readyState", { configurable: true, get: () => 4 });
      Object.defineProperty(video, "videoWidth", { configurable: true, get: () => 1920 });
      const asked = (window as any).__asked as string[];
      asked.length = 0;
      video.dispatchEvent(new Event("playing"));
      return [...asked];
    });
  }

  test("a sound track saved earlier is put back without pausing the film at the start", async ({ page }) => {
    const calls = await openTwoTracks(page, "2");
    await expect.poll(() => calls.audio.length).toBe(1);
    await expect.poll(() => calls.master).toBeGreaterThan(0);
    await page.waitForTimeout(500);
    expect(await pictureArrives(page)).not.toContain("pause");
  });

  test("closing the curator on a phone does not start a film that is still waiting for its saved place", async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    const calls = await stubNative(page, {
      session: { view_offset_ms: 2_400_000, start_offset_ms: 0, position_ms: 2_400_000, can_resume: true },
    });
    await page.addInitScript(() => {
      const asked: string[] = [];
      (window as any).__asked = asked;
      HTMLMediaElement.prototype.play = function () {
        asked.push("play");
        return Promise.resolve();
      };
    });
    // The stream has not reached the saved place yet.
    await page.route("**/master.m3u8*", () => {});
    await page.goto("/watch/rk-native?resume=1");
    await expect.poll(() => calls.opens.length).toBe(1);
    await expect(page.locator("video.theater-player-video")).toHaveAttribute("src", /.+/);
    await page.getByTestId("pl-ask-curator").evaluate((button: HTMLElement) => button.click());
    await expect(page.getByTestId("pl-curator-panel")).toBeVisible();
    await page.evaluate(() => ((window as any).__asked.length = 0));
    await page.getByTestId("pl-curator-close").click();
    await expect(page.getByTestId("pl-curator-panel")).toHaveCount(0);
    await page.waitForTimeout(300);
    expect(await page.evaluate(() => (window as any).__asked)).toEqual([]);
  });

  test("a sound track put back during a pre-roll does not start the film under it", async ({ page }) => {
    const calls = await openTwoTracks(page, "2", async () => {
      await page.route("**/api/preroll/next**", (route) =>
        route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ id: "b1", url: "/bumper-b1.mp4", title: "[Bumper]" }) }),
      );
      await page.route("**/bumper-b1.mp4", () => {});
    });
    await expect.poll(() => calls.audio.length).toBe(1);
    // The film loads during the pre-roll, and the browser must not start it by itself.
    const filmVideo = page.locator("video.theater-player-video");
    await expect(filmVideo).toHaveAttribute("src", /^blob:/);
    expect(await filmVideo.evaluate((v: HTMLVideoElement) => v.autoplay)).toBe(false);
    await page.waitForTimeout(500);
    const asked = await page.evaluate(() => {
      const film = document.querySelector("video.theater-player-video") as HTMLVideoElement;
      const bumper = document.querySelectorAll("video.preroll-stage-video").length;
      Object.defineProperty(film, "readyState", { configurable: true, get: () => 4 });
      Object.defineProperty(film, "videoWidth", { configurable: true, get: () => 1920 });
      const list = (window as any).__asked as string[];
      list.length = 0;
      film.dispatchEvent(new Event("loadeddata"));
      return { bumper, list: [...list] };
    });
    expect(asked).toEqual({ bumper: 1, list: [] });
  });

  test("the film loads during a pre-roll and waits for its end", async ({ page }) => {
    await page.route("**/bumper-b1.mp4", () => {});
    const calls = await openTwoTracks(page, "", async () => {
      await page.route("**/api/preroll/next**", (route) =>
        route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ id: "b1", url: "/bumper-b1.mp4", title: "[Bumper]" }) }),
      );
    });
    const filmVideo = page.locator("video.theater-player-video");
    await expect(filmVideo).toHaveAttribute("src", /^blob:/);
    await expect.poll(() => calls.segments.length).toBeGreaterThan(0);
    await expect(page.locator("video.preroll-stage-video")).toHaveCount(1);
    expect(await filmVideo.evaluate((v: HTMLVideoElement) => v.autoplay)).toBe(false);
    await page.evaluate(() => ((window as any).__asked.length = 0));
    await page.locator("video.preroll-stage-video").evaluate((v) => v.dispatchEvent(new Event("ended")));
    await expect(page.locator("video.preroll-stage-video")).toHaveCount(0);
    await expect.poll(() => page.evaluate(() => (window as any).__asked)).toContain("play");
  });

  test("the film waits while the pre-roll is being looked up, and starts if there is none", async ({ page }) => {
    let answer = () => {};
    const answered = new Promise<void>((resolve) => (answer = resolve));
    const calls = await openTwoTracks(page, "2", async () => {
      await page.route("**/api/preroll/next**", async (route) => {
        await answered;
        await route.fulfill({ status: 204, body: "" });
      });
    });
    await expect.poll(() => calls.audio.length).toBe(1);
    const filmVideo = page.locator("video.theater-player-video");
    await expect(filmVideo).toHaveAttribute("src", /^blob:/);
    await page.waitForTimeout(400);
    expect(await page.evaluate(() => (window as any).__asked)).not.toContain("play");
    answer();
    await expect.poll(() => page.evaluate(() => (window as any).__asked)).toContain("play");
  });

  test("Safari's own player waits for the pre-roll too", async ({ page }) => {
    // No Media Source here, so the player hands the playlist to the video element, as on an iPhone.
    await page.addInitScript(() => {
      for (const name of ["MediaSource", "ManagedMediaSource", "WebKitMediaSource"]) delete (window as any)[name];
      const real = HTMLMediaElement.prototype.canPlayType;
      HTMLMediaElement.prototype.canPlayType = function (type: string) {
        return /mpegurl/i.test(type) ? "maybe" : real.call(this, type);
      };
    });
    let answer = () => {};
    const answered = new Promise<void>((resolve) => (answer = resolve));
    await openTwoTracks(page, "", async () => {
      await page.route("**/api/preroll/next**", async (route) => {
        await answered;
        await route.fulfill({ status: 204, body: "" });
      });
    });
    const filmVideo = page.locator("video.theater-player-video");
    await expect(filmVideo).toHaveAttribute("src", /master\.m3u8/);
    await filmVideo.evaluate((v) => v.dispatchEvent(new Event("loadedmetadata")));
    expect(await page.evaluate(() => (window as any).__asked)).not.toContain("play");
    answer();
    await expect.poll(() => page.evaluate(() => (window as any).__asked)).toContain("play");
  });

  test("a film the browser won't start after its pre-roll can be started with Play", async ({ page }) => {
    await page.route("**/bumper-b1.mp4", () => {});
    await openTwoTracks(page, "", async () => {
      await page.route("**/api/preroll/next**", (route) =>
        route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ id: "b1", url: "/bumper-b1.mp4", title: "[Bumper]" }) }),
      );
    });
    await expect(page.locator("video.theater-player-video")).toHaveAttribute("src", /^blob:/);
    await page.waitForTimeout(500);
    await page.evaluate(() => {
      HTMLMediaElement.prototype.play = function () {
        (window as any).__asked.push("play");
        return Promise.reject(new DOMException("blocked", "NotAllowedError"));
      };
    });
    await page.locator("video.preroll-stage-video").evaluate((v) => v.dispatchEvent(new Event("ended")));
    await expect(page.locator("video.preroll-stage-video")).toHaveCount(0);
    await page.waitForTimeout(300);
    await page.evaluate(() => ((window as any).__asked.length = 0));
    await page.keyboard.press("Space");
    await expect.poll(() => page.evaluate(() => (window as any).__asked)).toContain("play");
  });

  test("a film you paused stays paused after another sound track is chosen", async ({ page }) => {
    const calls = await openTwoTracks(page);
    await expect.poll(() => calls.master).toBeGreaterThan(0);
    await page.evaluate(() => {
      const video = document.querySelector("video") as HTMLVideoElement;
      let paused = false;
      Object.defineProperty(video, "paused", { configurable: true, get: () => paused });
      Object.defineProperty(video, "videoWidth", { configurable: true, get: () => 1920 });
      Object.defineProperty(video, "currentTime", { configurable: true, get: () => 92, set: () => {} });
      video.dispatchEvent(new Event("timeupdate"));
      paused = true;
    });
    const loaded = calls.master;
    await page.getByTestId("library-cc").click();
    await page.getByTestId("library-audio-track").nth(1).click();
    await expect.poll(() => calls.audio.length).toBe(1);
    await expect.poll(() => calls.master).toBeGreaterThan(loaded);
    await page.waitForTimeout(500);
    expect(await pictureArrives(page)).toContain("pause");
  });

  /** A film on screen at ``seconds``: this mock never decodes a picture itself. */
  async function showPictureAt(page: Page, seconds: number) {
    await page.evaluate((start) => {
      const video = document.querySelector("video");
      if (!video) return;
      let at = start;
      Object.defineProperty(video, "currentTime", { configurable: true, get: () => at, set: (value) => { at = value; } });
      Object.defineProperty(video, "paused", { configurable: true, get: () => false });
      Object.defineProperty(video, "videoWidth", { configurable: true, get: () => 640 });
      Object.defineProperty(video, "readyState", { configurable: true, get: () => 4 });
      video.dispatchEvent(new Event("timeupdate"));
    }, seconds);
  }

  test("when Plex takes over mid-film the player loads its stream and stays at the same place", async ({ page }) => {
    const movesOn = { at: Infinity, startMs: 31_000 };
    const calls = await stubNative(page, { media: MEDIA_GROWING, movesOn });
    await openWatch(page);
    await expect.poll(() => calls.segments.length).toBeGreaterThan(0);
    await showPictureAt(page, 41);
    const loaded = calls.master;
    calls.segments.length = 0;
    movesOn.at = 0;
    await expect.poll(() => calls.master, { timeout: 8_000 }).toBeGreaterThan(loaded);
    // The new stream begins at 0:31, so 0:41 is in its third four-second piece.
    await expect.poll(() => calls.segments.at(-1)).toBe("seg_0002.m4s");
    expect(calls.opens.length).toBe(1);
    expect(calls.failed.length).toBe(0);
    expect(calls.seeks).toEqual([]);
  });

  test("a place before the new stream's beginning is asked for", async ({ page }) => {
    const movesOn = { at: Infinity, startMs: 31_000 };
    const calls = await stubNative(page, { media: MEDIA_GROWING, movesOn });
    await openWatch(page);
    await expect.poll(() => calls.segments.length).toBeGreaterThan(0);
    await showPictureAt(page, 12);
    movesOn.at = 0;
    await expect.poll(() => calls.seeks.length, { timeout: 8_000 }).toBeGreaterThan(0);
    expect(calls.seeks[0]).toBe(12_000);
  });

  test("Plex taking over while the film starts brings its own beginning", async ({ page }) => {
    // Our own stream would have begun 2 s before the saved place. Plex's begins 11 s before it.
    const calls = await stubNative(page, {
      media: MEDIA_GROWING,
      movesOn: { at: 0, startMs: 2_399_000 },
      movedBeforeReady: true,
      session: { view_offset_ms: 2_410_000, start_offset_ms: 2_408_000, position_ms: 2_410_000, can_resume: true },
    });
    await openWatch(page);
    await page.getByRole("button", { name: /^resume/i }).first().click();
    await expect.poll(() => calls.segments[0], { timeout: 15_000 }).toBe("seg_0002.m4s");
    expect(calls.opens.length).toBe(1);
  });

  test("media the player can't parse or decode moves the session down its chain", async ({ page }) => {
    const calls = await stubNative(page, { undecodable: true });
    await openWatch(page);
    await expect.poll(() => calls.failed.length, { timeout: 20_000 }).toBeGreaterThan(0);
    expect(String(calls.failed[0].reason || "")).not.toBe("");
    expect(Number(calls.failed[0].position_ms)).toBeGreaterThanOrEqual(0);
    // The player reloads the same master (new version) and stays in the one session.
    await expect.poll(() => calls.master, { timeout: 15_000 }).toBeGreaterThan(1);
    expect(calls.opens.length).toBe(1);
    expect(calls.libraryStarts).toBe(0);
  });

  test("two takeovers in a row: the clock counts from where the last stream begins", async ({ page }) => {
    test.setTimeout(60_000);
    // The wait for the first new stream's picture runs out while the server opens the second.
    const calls = await stubNative(page, {
      media: MEDIA_GROWING,
      undecodableTwice: { startMs: 2_399_000 },
      session: { view_offset_ms: 2_410_000, start_offset_ms: 2_408_000, position_ms: 2_410_000, can_resume: true },
    });
    await openWatch(page);
    await page.getByRole("button", { name: /^resume/i }).first().click();
    await expect.poll(() => calls.segments.length, { timeout: 40_000 }).toBeGreaterThan(0);
    expect(calls.failed.length).toBe(2);
    await showPictureAt(page, 11);
    await page.evaluate(() => {
      const video = document.querySelector("video");
      video?.dispatchEvent(new Event("playing"));
      video?.dispatchEvent(new Event("timeupdate"));
    });
    await expect(page.getByTestId("pl-elapsed")).toHaveText("40:10");
  });

  test("a ready session with no picture is rebuilt, then moved on, then explained", async ({ page }) => {
    test.setTimeout(90_000);
    // Segments arrive but never become a picture, and nothing raises an error.
    const calls = await stubNative(page);
    const logged: any[] = [];
    await page.route("**/api/playback/events", async (route) => {
      logged.push(...(route.request().postDataJSON()?.events ?? []));
      await route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ ok: true }) });
    });
    await openWatch(page);
    await expect.poll(() => calls.master).toBe(1);
    // Rebuild: the same master again, before the session is asked for anything else.
    await expect.poll(() => calls.master, { timeout: 25_000 }).toBe(2);
    expect(calls.failed).toEqual([]);
    await expect.poll(() => calls.failed.length, { timeout: 25_000 }).toBe(1);
    expect(calls.failed[0].reason).toBe("no_picture");
    await expect(page.getByText(/open it again, then press Play/)).toBeVisible({ timeout: 25_000 });
    await expect
      .poll(() => logged.filter((e) => e.detail?.reason === "no_picture").map((e) => e.detail.step), { timeout: 20_000 })
      .toEqual(["rebuild", "next_method", "give_up"]);
    expect(calls.opens.length).toBe(1);
    expect(calls.libraryStarts).toBe(0);
  });

  test("a resume starts at the resume point in its playlist, not at the live edge", async ({ page }) => {
    // The playlist begins on the keyframe at 40:00; the member left off 5 s later, in the second segment.
    const calls = await stubNative(page, {
      media: MEDIA_GROWING,
      session: { view_offset_ms: 2_405_000, start_offset_ms: 2_400_000, position_ms: 2_405_000, can_resume: true },
    });
    await openWatch(page);
    await page.getByRole("button", { name: /^resume/i }).first().click();
    await expect.poll(() => calls.segments[0] ?? "", { timeout: 15_000 }).not.toBe("");
    expect(["seg_0000.m4s", "seg_0001.m4s"]).toContain(calls.segments[0]);
  });

  test("a paused native session keeps telling the server it is still here", async ({ page }) => {
    await page.clock.install();
    const calls = await stubNative(page, {
      session: { view_offset_ms: 2_405_000, start_offset_ms: 2_400_000, can_resume: true },
    });
    await openWatch(page);
    await expect.poll(() => calls.opens.length).toBe(1);
    await expect.poll(async () => {
      await page.clock.runFor(26_000);
      return calls.pings;
    }).toBeGreaterThan(1);
    expect(calls.stops).toEqual([]);
  });

  test("a start that dies says so at once, and Try again opens the film at the same place", async ({ page }) => {
    const calls = await stubNative(page, {
      diesStarting: true,
      session: { view_offset_ms: 2_405_000, start_offset_ms: 2_400_000, position_ms: 2_405_000, can_resume: true },
    });
    await page.goto("/watch/rk-native?resume=1");
    const trouble = page.getByTestId("library-player-error");
    await expect(trouble).toContainText("We can't play this right now", { timeout: 8_000 });
    await expect(page.getByTestId("warmup-screen")).toHaveCount(0);
    await trouble.getByRole("button", { name: "Try again" }).click();
    await expect.poll(() => calls.opens.length).toBe(2);
    expect(calls.opens[1].start_over).toBe(false);
    await expect(trouble).toHaveCount(0);
    await expect.poll(() => calls.segments.length, { timeout: 15_000 }).toBeGreaterThan(0);
  });

  test("a start that dies behind the curator panel is explained when the panel closes", async ({ page }) => {
    const calls = await stubNative(page, { diesStarting: true });
    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto("/watch/rk-native?start_over=1");
    await page.getByTestId("pl-ask-curator").click();
    await expect.poll(() => calls.reads.length, { timeout: 10_000 }).toBeGreaterThan(2);
    await expect(page.getByTestId("library-player-error")).toHaveCount(0);
    await page.getByTestId("pl-curator-close").click();
    await expect(page.getByTestId("library-player-error")).toBeVisible({ timeout: 3_000 });
  });

  test("Try again after a start from the beginning begins there again", async ({ page }) => {
    const calls = await stubNative(page, { diesStarting: true });
    await page.goto("/watch/rk-native?start_over=1");
    await page.getByTestId("library-player-error").getByRole("button", { name: "Try again" }).click({ timeout: 8_000 });
    await expect.poll(() => calls.opens.length).toBe(2);
    expect(calls.opens[1].start_over).toBe(true);
  });

  test("Try again on the next film keeps its saved place, whatever happened to the one before", async ({ page }) => {
    await stubNative(page, { diesStarting: true });
    await page.goto("/watch/rk-native?start_over=1");
    const trouble = page.getByTestId("library-player-error");
    await expect(trouble).toBeVisible({ timeout: 8_000 });
    const opens: any[] = [];
    await page.route("**/api/playback/sessions", async (route) => {
      opens.push(route.request().postDataJSON());
      await route.fulfill({ status: 503, contentType: "application/json", body: JSON.stringify({ detail: "Not just now." }) });
    });
    await page.evaluate(() => {
      history.pushState({}, "", "/watch/rk-second?resume=1");
      dispatchEvent(new PopStateEvent("popstate"));
    });
    await expect(trouble).toContainText("Not just now.");
    await trouble.getByRole("button", { name: "Try again" }).click();
    await expect.poll(() => opens.length).toBe(2);
    expect(opens.map((open) => [open.rating_key, open.start_over])).toEqual([["rk-second", false], ["rk-second", false]]);
  });

  test("the end of the chain shows the server's sentence", async ({ page }) => {
    const calls = await stubNative(page, { endOfChain: true });
    await openWatch(page);
    await expect(page.getByText("We can't play this right now. Try again in a moment.")).toBeVisible();
    await page.waitForTimeout(1_500);
    await expect(page.getByTestId("warmup-screen")).toHaveCount(0);
    await page.getByTestId("library-player-error").getByRole("button", { name: "Try again" }).click();
    await expect.poll(() => calls.opens.length).toBe(2);
    expect(calls.libraryStarts).toBe(0);
  });
});
