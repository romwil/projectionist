import { expect, test, type Page } from "@playwright/test";
import fs from "node:fs";
import path from "node:path";

/**
 * Real clips, real Chrome, fixture media source. No Plex.
 * Duration is 48 seconds of generated media. After the first frame the
 * playhead runs at 4× so currentTime can pass 30 seconds; the assertion is
 * the playhead, and the file is long enough without that rate.
 */

const fixtureDir =
  process.env.PROJECTIONIST_FIXTURE_MEDIA_DIR ||
  path.join("e2e", ".playback-fixtures");

type CatalogTitle = {
  rating_key: string;
  title: string;
  kind: string;
};

type Catalog = {
  cue: string;
  duration_s: number;
  titles: CatalogTitle[];
};

type ChromeProfile = {
  video?: { codec?: string }[];
  audio?: string[];
};

function catalog(): Catalog {
  return JSON.parse(
    fs.readFileSync(path.join(fixtureDir, "catalog.json"), "utf8"),
  ) as Catalog;
}

/** Planner outcome for these generated clips on the profile Chrome just sent. */
function expectedTier(kind: string, profile: ChromeProfile): string {
  const video = new Set(
    (profile.video || []).map((row) => String(row.codec || "")),
  );
  const audio = new Set(profile.audio || []);
  if (kind === "mpeg2" || !video.has("h264")) return "source-transcode";
  if (kind === "mp4-aac") return "direct";
  if (kind === "mkv-aac") return "remux";
  if (kind === "flac") return audio.has("flac") ? "remux" : "audio";
  if (kind === "truehd" || kind === "dts") return "audio";
  if (kind === "eac3") return audio.has("eac3") ? "remux" : "audio";
  if (kind === "timecode") return "remux";
  if (kind === "prepared") return "remux";
  throw new Error(`unknown fixture kind ${kind}`);
}

async function paintedCue(page: Page, cue: string): Promise<boolean> {
  return page.evaluate((needle) => {
    const videos = [...document.querySelectorAll("video")];
    for (const video of videos) {
      const tracks = video.textTracks;
      if (!tracks) continue;
      for (let index = 0; index < tracks.length; index += 1) {
        const track = tracks[index];
        if (!track || track.mode !== "showing") continue;
        const cues = track.activeCues;
        if (!cues) continue;
        for (let cueIndex = 0; cueIndex < cues.length; cueIndex += 1) {
          const text = String((cues[cueIndex] as { text?: string }).text || "");
          if (text.includes(needle)) return true;
        }
      }
    }
    return false;
  }, cue);
}

test.describe.configure({ mode: "serial" });

let chromeProfile: ChromeProfile | null = null;

test("H.264/AAC MP4 planned tier, first frame within 10 seconds, playhead past 30 seconds, and a seek far ahead plays", async ({
  page,
}) => {
  const plexStarts: string[] = [];
  page.on("request", (request) => {
    if (request.url().includes("/api/library/playback/start"))
      plexStarts.push(request.url());
  });
  const started = Date.now();
  const sessionResponse = page.waitForResponse(
    (response) =>
      response.request().method() === "POST" &&
      response.url().endsWith("/api/playback/sessions"),
  );
  const frameAt = page
    .waitForFunction(
      () => {
        const videos = [...document.querySelectorAll("video")];
        return videos.some(
          (video) => video.videoWidth > 0 && video.readyState >= 2,
        );
      },
      null,
      { timeout: 10_000 },
    )
    .then(() => Date.now());
  await page.goto("/watch/fx-h264-aac-mp4", { waitUntil: "commit" });
  const response = await sessionResponse;
  const body = await response.json();
  chromeProfile = response.request().postDataJSON().profile as ChromeProfile;
  const tier = expectedTier("mp4-aac", chromeProfile);
  expect(body.plan, `planned tier is ${tier} (${body.reason})`).toBe(tier);
  expect(tier, "planned tier is direct").toBe("direct");
  expect(body.playable, "planned tier direct is playable").toBe(true);
  const painted = await frameAt;
  expect(
    painted - started,
    "first frame within 10 seconds",
  ).toBeLessThanOrEqual(10_000);
  await page.evaluate(() => {
    const videos = [...document.querySelectorAll("video")];
    const video =
      videos.find((item) => item.videoWidth > 0) ||
      videos.find((item) => item.currentSrc || item.src);
    if (!video) return;
    video.playbackRate = 4;
    if (video.paused) void video.play();
  });
  await page.waitForFunction(
    () => {
      const videos = [...document.querySelectorAll("video")];
      const video = videos.find((item) => item.videoWidth > 0) || videos[0];
      return Boolean(video && video.currentTime > 30);
    },
    null,
    { timeout: 70_000 },
  );
  const target = await page.evaluate(() => {
    const videos = [...document.querySelectorAll("video")];
    const video = videos.find((item) => item.videoWidth > 0) || videos[0];
    if (!video) return 0;
    const duration = Number(video.duration);
    const next = Number.isFinite(duration) && duration > 36 ? duration - 4 : 40;
    video.currentTime = next;
    return next;
  });
  expect(target, "seek far ahead of the start").toBeGreaterThan(30);
  await page.waitForFunction(
    (mark) => {
      const videos = [...document.querySelectorAll("video")];
      const video = videos.find((item) => item.videoWidth > 0) || videos[0];
      if (!video || video.videoWidth <= 0) return false;
      return Math.abs(video.currentTime - Number(mark)) < 3;
    },
    target,
    { timeout: 10_000 },
  );
  const atSeek = await page.evaluate(() => {
    const videos = [...document.querySelectorAll("video")];
    const video = videos.find((item) => item.videoWidth > 0) || videos[0];
    return video ? video.currentTime : 0;
  });
  await page.waitForFunction(
    (mark) => {
      const videos = [...document.querySelectorAll("video")];
      const video = videos.find((item) => item.videoWidth > 0) || videos[0];
      return Boolean(
        video &&
        video.currentTime > Number(mark) + 0.2 &&
        video.videoWidth > 0 &&
        !video.paused,
      );
    },
    atSeek,
    { timeout: 10_000 },
  );
  expect(plexStarts, "playback stays on the fixture media source").toEqual([]);
});

test("each fixture reports its planned tier", async ({ page }) => {
  expect(
    chromeProfile,
    "Chrome profile captured while H.264/AAC played",
  ).toBeTruthy();
  const profile = chromeProfile as ChromeProfile;
  for (const title of catalog().titles) {
    const response = await page.request.post("/api/playback/sessions", {
      data: {
        rating_key: title.rating_key,
        profile,
        engine_opt_in: true,
        start_over: true,
      },
    });
    const body = await response.json();
    const tier = expectedTier(title.kind, profile);
    expect(
      response.ok(),
      `${title.title} session opened for planned tier ${tier} (${response.status()} ${body.detail || body.reason || ""})`,
    ).toBeTruthy();
    expect(
      body.plan,
      `${title.title} planned tier is ${tier} (${body.reason})`,
    ).toBe(tier);
    if (tier === "source-transcode") {
      expect(
        body.playable,
        `${title.title} planned tier source-transcode is not played here`,
      ).toBe(false);
      expect(
        body.provider,
        `${title.title} planned tier source-transcode uses the fixture source`,
      ).toBe("fixture");
    } else {
      expect(
        body.playable,
        `${title.title} planned tier ${tier} is playable`,
      ).toBe(true);
    }
    if (body.session_id) {
      await page.request.post(
        `/api/playback/sessions/${encodeURIComponent(body.session_id)}/stop`,
        {
          data: {},
        },
      );
    }
  }
});

test("H.264 FLAC SRT caption cue paints", async ({ page }) => {
  const listed = catalog();
  const title = listed.titles.find((item) => item.kind === "flac");
  expect(title, "catalog includes the SRT clip").toBeTruthy();
  const cue = listed.cue;
  expect(cue, "caption cue text").toBe("FIXTURE CUE NORTH WINDOW");
  const sessionResponse = page.waitForResponse(
    (response) =>
      response.request().method() === "POST" &&
      response.url().endsWith("/api/playback/sessions"),
  );
  await page.goto(`/watch/${title?.rating_key}`, { waitUntil: "commit" });
  const response = await sessionResponse;
  const body = await response.json();
  const profile = response.request().postDataJSON().profile as ChromeProfile;
  const tier = expectedTier("flac", profile);
  expect(
    body.plan,
    `${title?.title} planned tier is ${tier} (${body.reason})`,
  ).toBe(tier);
  expect(
    body.playable,
    `${title?.title} planned tier ${tier} can show the cue`,
  ).toBe(true);
  await expect
    .poll(() => paintedCue(page, cue), {
      timeout: 20_000,
      message: `caption cue ${cue} paints`,
    })
    .toBe(true);
});

/**
 * Subtitle sync on the engine path (docs/roadmap/accepted/2026-12-02-subtitle-sync.md).
 * The timecode clip prints its frame number as a barcode and its cues print the
 * time they belong to. Paused, the picture time and the showing cue time must
 * agree within 150 ms: from the start, after seeks, and after a resume.
 */
type SyncSample = {
  pictureS: number;
  cueS: number;
  diffMs: number;
  currentTime: number;
  cue: string;
};

async function syncSample(page: Page): Promise<SyncSample | null> {
  return page.evaluate(async () => {
    const videos = [...document.querySelectorAll("video")];
    const video = videos.find((item) => item.videoWidth > 0);
    if (!video) return null;
    if (!video.paused) video.pause();
    await new Promise((resolve) => setTimeout(resolve, 400));
    const canvas = document.createElement("canvas");
    canvas.width = 320;
    canvas.height = 180;
    const ctx = canvas.getContext("2d");
    if (!ctx) return null;
    ctx.drawImage(video, 0, 0, 320, 180);
    const row = ctx.getImageData(0, 20, 320, 1).data;
    let frame = 0;
    for (let bit = 0; bit < 20; bit += 1) {
      const x = bit * 16 + 8;
      if (row[x * 4] > 160) frame |= 1 << bit;
    }
    // Read the cue that covers the picture's own time from the track's cue list,
    // not the track's activeCues. Chrome refreshes activeCues from timeupdate, and
    // with a 39,600-cue track on a slow shared runner it stays on a cue several
    // seconds old after a pause. That measures the browser, not the subtitle timing.
    let cue = "";
    const at = video.currentTime;
    const tracks = video.textTracks;
    for (let index = 0; tracks && index < tracks.length && !cue; index += 1) {
      const track = tracks[index];
      if (!track || track.mode !== "showing" || !track.cues) continue;
      for (let c = 0; c < track.cues.length; c += 1) {
        const item = track.cues[c] as { text?: string; startTime: number; endTime: number };
        if (item.startTime <= at && at < item.endTime) {
          const text = String(item.text || "");
          if (text.startsWith("TC ")) cue = text;
          break;
        }
      }
    }
    if (!cue) {
      const overlay = document.querySelector(".subtitle-overlay");
      const text = String(overlay?.textContent || "").trim();
      if (text.startsWith("TC ")) cue = text;
    }
    const match = /TC (\d{6})/.exec(cue);
    if (!match) return null;
    const pictureS = frame / 24;
    const cueS = Number(match[1]) / 10;
    return {
      pictureS,
      cueS,
      diffMs: Math.round((cueS - pictureS) * 1000),
      currentTime: video.currentTime,
      cue,
    };
  });
}

// The engine remuxes the 66-minute clip as a growing playlist, so a seek far ahead
// waits for the remux to reach it. A shared CI runner is several times slower than a
// laptop at that, so this wait is generous; the sync numbers are still held to 150 ms.
const REMUX_CATCH_UP_MS = 90_000;

async function seekAndSample(page: Page, targetS: number): Promise<SyncSample> {
  // On a growing EVENT playlist, assigning currentTime past seekable.end clamps
  // immediately to the current end and never seeks again once remux catches up.
  // Wait for seekable to cover the target first, then seek and wait for a frame.
  await page.waitForFunction(
    (target) => {
      const video = [...document.querySelectorAll("video")].find(
        (item) => item.videoWidth > 0,
      );
      if (!video) return false;
      const ranges = video.seekable;
      return Boolean(
        ranges && ranges.length && ranges.end(ranges.length - 1) >= target,
      );
    },
    targetS,
    { timeout: REMUX_CATCH_UP_MS },
  );
  await page.evaluate((target) => {
    const video = [...document.querySelectorAll("video")].find(
      (item) => item.videoWidth > 0,
    );
    if (!video) return;
    video.currentTime = target;
  }, targetS);
  await page.waitForFunction(
    (target) => {
      const video = [...document.querySelectorAll("video")].find(
        (item) => item.videoWidth > 0,
      );
      return Boolean(
        video &&
        Math.abs(video.currentTime - target) < 2 &&
        video.readyState >= 2,
      );
    },
    targetS,
    { timeout: 30_000 },
  );
  let sample: SyncSample | null = null;
  await expect
    .poll(async () => (sample = await syncSample(page)), {
      timeout: 15_000,
      message: `a cue shows at ${targetS}s`,
    })
    .not.toBeNull();
  return sample as unknown as SyncSample;
}

test("subtitle sync on the engine path: within 150 ms from the start, after seeks and after a resume", async ({
  page,
}) => {
  // Multiple seek/resume steps can each wait up to REMUX_CATCH_UP_MS on slower
  // runners, exceeding the 180 s project default.
  test.setTimeout(420_000);
  const title = catalog().titles.find((item) => item.kind === "timecode");
  expect(title, "catalog includes the timecode clip").toBeTruthy();
  const rows: Record<string, number> = {};
  const sessionResponse = page.waitForResponse(
    (response) =>
      response.request().method() === "POST" &&
      response.url().endsWith("/api/playback/sessions"),
  );
  await page.goto(`/watch/${title?.rating_key}`, { waitUntil: "commit" });
  const firstSessionResponse = await sessionResponse;
  const firstSessionBody = firstSessionResponse.request().postDataJSON();
  const session = await firstSessionResponse.json();
  // On a retry after a mid-test failure, clear any leftover resume gate cleanly.
  if ((session.view_offset_ms || 0) >= 1500 && session.can_resume) {
    const gateAtStart = page.getByTestId("library-resume-gate");
    await expect(gateAtStart).toBeVisible({ timeout: 20_000 });
    await gateAtStart.getByRole("button", { name: "Start over" }).click();
  }
  await page.waitForFunction(
    () =>
      [...document.querySelectorAll("video")].some(
        (v) => v.videoWidth > 0 && v.readyState >= 2,
      ),
    null,
    { timeout: REMUX_CATCH_UP_MS },
  );
  await page.waitForTimeout(3000);
  let sample: SyncSample | null = null;
  await expect
    .poll(async () => (sample = await syncSample(page)), { timeout: 15_000 })
    .not.toBeNull();
  rows["from start"] = (sample as unknown as SyncSample).diffMs;
  rows["seek forward 20 min"] = (await seekAndSample(page, 3.0 + 1200)).diffMs;
  rows["seek back 5 min"] = (
    await seekAndSample(page, 3.0 + 1200 - 300)
  ).diffMs;
  let last: SyncSample | null = null;
  for (const target of [1500, 1510.5, 700.25, 3000, 2999])
    last = await seekAndSample(page, target);
  rows["after five seeks"] = (last as unknown as SyncSample).diffMs;

  // Resume at 40 minutes: stop the first session on the server first so the
  // leaving page's pagehide teardown cannot race or overwrite the saved offset,
  // then record 40:00 through a fresh session and stop it before reopening.
  await page.request
    .post(`/api/playback/sessions/${session.session_id}/stop`)
    .catch(() => {});
  await page.goto("about:blank");
  const saveSessionResp = await page.request.post("/api/playback/sessions", {
    data: { ...(firstSessionBody || {}), start_over: false },
  });
  expect(saveSessionResp.ok(), await saveSessionResp.text()).toBe(true);
  const saveSession = await saveSessionResp.json();
  const progress = await page.request.post(
    `/api/playback/sessions/${saveSession.session_id}/progress`,
    {
      data: { time_ms: 2_400_000, duration_ms: 3_960_000 },
    },
  );
  expect(progress.ok(), await progress.text()).toBe(true);
  await page.request
    .post(`/api/playback/sessions/${saveSession.session_id}/stop`)
    .catch(() => {});
  const resumeSession = page.waitForResponse(
    (response) =>
      response.request().method() === "POST" &&
      response.url().endsWith("/api/playback/sessions"),
  );
  await page.goto(`/watch/${title?.rating_key}`, { waitUntil: "commit" });
  const resumed = await (await resumeSession).json();
  expect(resumed.view_offset_ms, "the server offers the saved position").toBe(
    2_400_000,
  );
  const gate = page.getByTestId("library-resume-gate");
  await expect(gate).toBeVisible({ timeout: 20_000 });
  await gate.getByRole("button", { name: "Resume" }).click();
  // Wait until the resumed stream is rendering frames (either started directly
  // at the resume offset with currentTime near 0, or seeked after a 0-based hold).
  await page.waitForFunction(
    () =>
      [...document.querySelectorAll("video")].some(
        (v) => v.videoWidth > 0 && v.readyState >= 2 && !v.paused && v.currentTime >= 0.2,
      ),
    null,
    { timeout: REMUX_CATCH_UP_MS },
  );
  await page.waitForTimeout(2000);
  await expect
    .poll(async () => (sample = await syncSample(page)), { timeout: 15_000 })
    .not.toBeNull();
  rows["resume at 40 min"] = (sample as unknown as SyncSample).diffMs;
  console.log(
    "ENGINE SUBTITLE SYNC (cue minus picture, ms)",
    JSON.stringify(rows),
  );
  expect(
    (sample as unknown as SyncSample).pictureS,
    "resumed near 40 minutes",
  ).toBeGreaterThan(2390);
  for (const [label, diff] of Object.entries(rows)) {
    expect(
      Math.abs(diff),
      `${label}: subtitle is ${diff} ms off the picture`,
    ).toBeLessThanOrEqual(150);
  }
});

async function nativePlay(page: Page, on: boolean) {
  const settings = await (await page.request.get("/api/settings")).json();
  const saved = await page.request.put("/api/settings", {
    data: { ...settings, features: { ...settings.features, native_play: on } },
  });
  expect(saved.ok(), await saved.text()).toBe(true);
}

/**
 * A prepared file (docs/PLAYBACK_ENGINE.md, "Prepared files play without ffmpeg"): the
 * 66-minute clip with a ready copy beside it, on a Native Play session. Its picture says
 * which frame it is, so a skip is checked for the right place as well as for its speed.
 */
test("a prepared film starts and skips at once, at the right picture, with no process", async ({ page }) => {
  await nativePlay(page, true);
  try {
    // The browser and the app are loaded, as when Play is pressed.
    await page.goto("/explore");
    await page.waitForTimeout(1000);
    const opened = page.waitForResponse(
      (response) => response.request().method() === "POST" && response.url().endsWith("/api/playback/sessions"),
    );
    const startMs = await page.evaluate(async () => {
      const from = performance.now();
      history.pushState({}, "", "/watch/fx-prepared");
      dispatchEvent(new PopStateEvent("popstate"));
      while (performance.now() - from < 20_000) {
        if ([...document.querySelectorAll("video")].some((v) => v.videoWidth > 0 && v.currentTime > 0.1)) break;
        await new Promise((resolve) => setTimeout(resolve, 20));
      }
      return performance.now() - from;
    });
    const session = await (await opened).json();
    expect(session.backend, session.reason).toBe("copy");

    const seeks: { target: number; ms: number; pictureS: number }[] = [];
    for (const target of [2400.5, 300.25, 3900, 1500.75]) {
      seeks.push(
        await page.evaluate(async (to) => {
          const video = [...document.querySelectorAll("video")].find((v) => v.videoWidth > 0) as HTMLVideoElement;
          video.pause();
          const canvas = document.createElement("canvas");
          canvas.width = 320;
          canvas.height = 180;
          const ctx = canvas.getContext("2d") as CanvasRenderingContext2D;
          const from = performance.now();
          const painted = new Promise<void>((resolve) => {
            const look = (_now: number, frame: { mediaTime: number }) =>
              Math.abs(frame.mediaTime - to) < 0.2 ? resolve() : void video.requestVideoFrameCallback(look);
            video.requestVideoFrameCallback(look);
          });
          video.currentTime = to;
          await Promise.race([painted, new Promise((resolve) => setTimeout(resolve, 15_000))]);
          const ms = performance.now() - from;
          ctx.drawImage(video, 0, 0, 320, 180);
          const row = ctx.getImageData(0, 20, 320, 1).data;
          let frame = 0;
          for (let bit = 0; bit < 20; bit += 1) if (row[(bit * 16 + 8) * 4] > 160) frame |= 1 << bit;
          return { target: to, ms, pictureS: frame / 24 };
        }, target),
      );
    }
    const stats = await (await page.request.get(`/api/playback/sessions/${session.session_id}/stats`)).json();
    console.log(`prepared: start ${Math.round(startMs)} ms; ${JSON.stringify(seeks)}`);
    expect(stats).toMatchObject({ backend: "copy", processes: 0, swaps: [] });
    for (const seek of seeks) {
      expect(Math.abs(seek.pictureS - seek.target), JSON.stringify(seek)).toBeLessThanOrEqual(0.15);
      // Half a second on a home server; a shared CI runner is several times slower.
      expect(seek.ms, JSON.stringify(seek)).toBeLessThanOrEqual(process.env.CI ? 3_000 : 500);
    }
    expect(startMs, "first moving picture").toBeLessThanOrEqual(process.env.CI ? 6_000 : 1_000);
  } finally {
    await nativePlay(page, false);
  }
});

test("a prepared film whose file is deleted goes on from the original at the same spot", async ({ page }) => {
  await nativePlay(page, true);
  try {
    const opened = page.waitForResponse(
      (response) => response.request().method() === "POST" && response.url().endsWith("/api/playback/sessions"),
    );
    await page.goto("/watch/fx-prepared", { waitUntil: "commit" });
    const session = await (await opened).json();
    expect(session.backend, session.reason).toBe("copy");
    const gate = page.getByTestId("library-resume-gate");
    if (session.can_resume) await gate.getByRole("button", { name: "Start over" }).click();
    await page.waitForFunction(
      () => [...document.querySelectorAll("video")].some((v) => v.videoWidth > 0 && v.currentTime > 0.5),
      null,
      { timeout: 20_000 },
    );
    // Reading ahead would find the file gone before the skip does, and carry on from there.
    // Hold those requests: the skip cancels them.
    await page.route(/\/seg_00\d\d\.m4s/, (route) => {
      setTimeout(() => route.continue().catch(() => {}), 5_000);
    });
    await page.waitForTimeout(200);
    const removed = await page.request.delete("/api/playback/copies/fx-prepared");
    expect(removed.ok(), await removed.text()).toBe(true);
    // Far past anything loaded or asked for, so the next piece has to come from the file.
    await page.evaluate(() => {
      const video = [...document.querySelectorAll("video")].find((v) => v.videoWidth > 0);
      if (video) video.currentTime = 2000;
    });
    let stats: { backend: string; position_ms: number; swaps: { reason: string }[] } | null = null;
    await expect
      .poll(async () => {
        stats = await (await page.request.get(`/api/playback/sessions/${session.session_id}/stats`)).json();
        return stats?.backend;
      }, { timeout: 30_000 })
      .toBe("file");
    const pictureS = () =>
      page.evaluate(() => {
        const video = [...document.querySelectorAll("video")].find((v) => v.videoWidth > 0 && v.readyState >= 2);
        const ctx = Object.assign(document.createElement("canvas"), { width: 320, height: 180 }).getContext("2d");
        if (!video || !ctx || video.paused) return 0;
        ctx.drawImage(video, 0, 0, 320, 180);
        const row = ctx.getImageData(0, 20, 320, 1).data;
        let frame = 0;
        for (let bit = 0; bit < 20; bit += 1) if (row[(bit * 16 + 8) * 4] > 160) frame |= 1 << bit;
        return frame / 24;
      });
    await expect.poll(pictureS, { timeout: 60_000, message: "the film plays on from 2000 s" }).toBeGreaterThan(2000.5);
    expect(await pictureS()).toBeLessThan(2060);
  } finally {
    await nativePlay(page, false);
  }
});
