import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import { mockAuthMe, mockCuratorApis, resetMockCertifications } from "./fixtures/api-mocks";

/**
 * Item 11 Part 6 — Watch Quality menu & Auto step-down E2E coverage:
 *  - Quality menu summary ("Original · 4K HDR · remux") and resolution filtering
 *  - Manual quality switch on Plex & Engine paths preserving playhead (within 1 s) and subtitles + timing
 *  - Session-scoped manual choice vs persisted Auto preference
 *  - Auto mode step-down once after 2 stalls in 60 s + toast ("Lowered to … to keep playing")
 *  - Failed switch keeps playing current quality and renders inline error notice
 *  - WCAG 2 A/AA axe-core audit in lights_down and lights_up themes
 */

const FIXTURE_M3U8 = `#EXTM3U
#EXT-X-VERSION:3
#EXT-X-TARGETDURATION:10
#EXT-X-PLAYLIST-TYPE:VOD
#EXTINF:10.0,
seg0.ts
#EXT-X-ENDLIST
`;

const FIXTURE_VTT = `WEBVTT

00:00:00.000 --> 00:05:00.000
Sample caption line
`;

const QUALITY_4K_STEPS = [
  { id: "original", label: "Original", short_label: "Original", height: null, bitrate_kbps: null, resolution: null },
  { id: "1080p", label: "1080p · 8 Mbps", short_label: "1080p", height: 1080, bitrate_kbps: 8000, resolution: "1920x1080" },
  { id: "720p", label: "720p · 4 Mbps", short_label: "720p", height: 720, bitrate_kbps: 4000, resolution: "1280x720" },
  { id: "480p", label: "480p · 1.5 Mbps", short_label: "480p", height: 480, bitrate_kbps: 1500, resolution: "854x480" },
];

const QUALITY_1080P_STEPS = [
  { id: "original", label: "Original", short_label: "Original", height: null, bitrate_kbps: null, resolution: null },
  { id: "720p", label: "720p · 4 Mbps", short_label: "720p", height: 720, bitrate_kbps: 4000, resolution: "1280x720" },
  { id: "480p", label: "480p · 1.5 Mbps", short_label: "480p", height: 480, bitrate_kbps: 1500, resolution: "854x480" },
];

type QualityStubOpts = {
  mode?: "plex" | "engine";
  sourceResolution?: "4k" | "1080p";
  theme?: "lights_down" | "lights_up";
  failQualitySwitch?: boolean;
  withSubtitles?: boolean;
};

type QualityRequestRecord = {
  path: string;
  quality: string;
  offset_ms: number;
};

function makeQualityMeta(
  current: string,
  sourceResolution: "4k" | "1080p",
  delivery: string,
) {
  const available = sourceResolution === "4k" ? QUALITY_4K_STEPS : QUALITY_1080P_STEPS;
  const sourceSummary = sourceResolution === "4k" ? "4K HDR" : "1080p";
  const step = available.find((s) => s.id === current);
  const summary =
    current === "original"
      ? `Original · ${sourceSummary} · ${delivery}`
      : `${step ? step.label : current} · ${delivery}`;
  return {
    current,
    source_summary: sourceSummary,
    delivery,
    summary,
    available,
  };
}

async function stubQualityWatch(page: Page, opts: QualityStubOpts = {}) {
  const mode = opts.mode ?? "plex";
  const sourceResolution = opts.sourceResolution ?? "4k";
  const theme = opts.theme ?? "lights_down";
  const qualityRequests: QualityRequestRecord[] = [];
  let engineVersion = 1;
  let activePlexQuality = "original";

  resetMockCertifications();
  await mockCuratorApis(page);

  await page.addInitScript((storedTheme) => {
    window.localStorage.setItem("projectionist.ui_theme", storedTheme);
  }, theme);

  const user = {
    id: "u-member",
    display_name: "Sam",
    role: "member",
    ui_theme: theme,
    play_through_just_for_me: mode === "engine",
  };

  await page.route("**/api/features", (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        features: {
          multi_user_enabled: true,
          plex_enabled: true,
          llm_configured: true,
          play_through_projectionist: mode === "engine",
          play_through_just_for_me: mode === "engine",
        },
        user,
        capabilities: { rooms: false, session_object: false },
      }),
    }),
  );

  await mockAuthMe(page, user);

  await page.route("**/api/library/items/*/subtitles", (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        ok: true,
        preferred_languages: ["en"],
        title_language: "en",
        household_language: "en",
        streams: opts.withSubtitles
          ? [
              {
                id: "9001",
                label: "English (SRT)",
                language: "English",
                language_code: "eng",
                format: "srt",
                proxy_url: "/api/library/items/rk-quality/subtitles/9001/file",
                renderable: true,
              },
            ]
          : [],
      }),
    }),
  );

  await page.route("**/api/library/items/*/subtitles/*/file", (route) =>
    route.fulfill({ status: 200, contentType: "text/vtt; charset=utf-8", body: FIXTURE_VTT }),
  );

  await page.route("**/api/library/items/*/subtitles/download", (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ ok: false, streams: [], message: "No subtitles found." }),
    }),
  );

  await page.route("**/api/playback/sessions**", async (route) => {
    const req = route.request();
    const url = new URL(req.url());
    if (req.method() === "POST" && url.pathname === "/api/playback/sessions") {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          session_id: "eng-quality-1",
          rating_key: "rk-quality",
          title: "[Sample Film]",
          year: 2024,
          media_type: "movie",
          plan: "remux",
          playable: true,
          state: "ready",
          version: 1,
          start_offset_ms: 0,
          view_offset_ms: 0,
          duration_ms: 3_600_000,
          can_resume: false,
          master_url: "/api/playback/sessions/eng-quality-1/master.m3u8",
          playlist_url: "/api/playback/sessions/eng-quality-1/master.m3u8",
          poster_url: "",
          quality: makeQualityMeta("original", sourceResolution, "remux"),
        }),
      });
      return;
    }
    if (req.method() === "POST" && url.pathname.endsWith("/quality")) {
      const body = req.postDataJSON() as { quality?: string; offset_ms?: number };
      const chosen = String(body.quality || "original");
      const offsetMs = Number(body.offset_ms || 0);
      qualityRequests.push({ path: url.pathname, quality: chosen, offset_ms: offsetMs });
      if (opts.failQualitySwitch) {
        await route.fulfill({
          status: 502,
          contentType: "application/json",
          body: JSON.stringify({ detail: "Could not switch engine stream quality." }),
        });
        return;
      }
      engineVersion += 1;
      const isOrig = chosen === "original";
      const playlistUrl = `/api/playback/sessions/eng-quality-1/v${engineVersion}/master.m3u8`;
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          session_id: "eng-quality-1",
          rating_key: "rk-quality",
          title: "[Sample Film]",
          year: 2024,
          media_type: "movie",
          plan: isOrig ? "remux" : "transcode",
          playable: true,
          state: "ready",
          version: engineVersion,
          start_offset_ms: offsetMs,
          view_offset_ms: 0,
          duration_ms: 3_600_000,
          can_resume: false,
          master_url: playlistUrl,
          playlist_url: playlistUrl,
          poster_url: "",
          quality: makeQualityMeta(chosen, sourceResolution, isOrig ? "remux" : "transcode"),
        }),
      });
      return;
    }
    if (url.pathname.endsWith(".m3u8")) {
      await route.fulfill({
        status: 200,
        contentType: "application/vnd.apple.mpegurl",
        body: FIXTURE_M3U8,
      });
      return;
    }
    if (req.method() === "POST") {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ ok: true }),
      });
      return;
    }
    if (url.pathname.endsWith(".ts")) {
      // Hold segment download briefly instead of returning an empty 0-byte TS,
      // which causes hls.js to exhaust fragParsingError retries and fall back to Plex on slower CI runners.
      await new Promise<void>((resolve) => {
        const timer = setTimeout(resolve, 6000);
        page.once("close", () => {
          clearTimeout(timer);
          resolve();
        });
      });
      if (page.isClosed()) return;
    }
    await route.fulfill({ status: 200, contentType: "video/mp2t", body: Buffer.from([]) });
  });

  await page.route("**/api/library/playback/**", async (route) => {
    const req = route.request();
    const url = new URL(req.url());
    if (req.method() === "POST" && url.pathname.endsWith("/start")) {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          session_id: "plex-quality-1",
          stream_url: "/api/library/playback/plex-quality-1/index.m3u8",
          duration_ms: 3_600_000,
          view_offset_ms: 0,
          title: "[Sample Film]",
          year: 2024,
          media_type: "movie",
          can_resume: false,
          poster_url: "",
          rating_key: "rk-quality",
          plex_watch_url: "https://app.plex.tv/desktop/#!/server/mock/details?key=%2Flibrary%2Fmetadata%2Frk-quality",
          quality: makeQualityMeta("original", sourceResolution, "remux"),
        }),
      });
      return;
    }
    if (req.method() === "POST" && url.pathname.endsWith("/quality")) {
      const body = req.postDataJSON() as { quality?: string; offset_ms?: number };
      const chosen = String(body.quality || "original");
      const offsetMs = Number(body.offset_ms || 0);
      qualityRequests.push({ path: url.pathname, quality: chosen, offset_ms: offsetMs });
      if (opts.failQualitySwitch) {
        await route.fulfill({
          status: 502,
          contentType: "application/json",
          body: JSON.stringify({ detail: "Plex rejected the quality switch." }),
        });
        return;
      }
      const delivery = chosen === "original" ? "remux" : "transcode";
      activePlexQuality = chosen;
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          session_id: "plex-quality-1",
          stream_url: "/api/library/playback/plex-quality-1/index.m3u8",
          duration_ms: 3_600_000,
          view_offset_ms: offsetMs,
          title: "[Sample Film]",
          year: 2024,
          media_type: "movie",
          can_resume: false,
          poster_url: "",
          rating_key: "rk-quality",
          quality: makeQualityMeta(chosen, sourceResolution, delivery),
        }),
      });
      return;
    }
    if (req.method() === "POST" && url.pathname.endsWith("/seek")) {
      const body = req.postDataJSON() as { offset_ms?: number };
      const offsetMs = Number(body.offset_ms || 0);
      const delivery = activePlexQuality === "original" ? "remux" : "transcode";
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          session_id: "plex-quality-1",
          stream_url: "/api/library/playback/plex-quality-1/index.m3u8",
          duration_ms: 3_600_000,
          view_offset_ms: offsetMs,
          title: "[Sample Film]",
          year: 2024,
          media_type: "movie",
          can_resume: false,
          poster_url: "",
          rating_key: "rk-quality",
          quality: makeQualityMeta(activePlexQuality, sourceResolution, delivery),
        }),
      });
      return;
    }
    if (url.pathname.endsWith(".m3u8")) {
      await route.fulfill({
        status: 200,
        contentType: "application/vnd.apple.mpegurl",
        body: FIXTURE_M3U8,
      });
      return;
    }
    if (req.method() === "POST") {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ ok: true }),
      });
      return;
    }
    await route.fulfill({ status: 200, contentType: "video/mp2t", body: Buffer.from([]) });
  });

  return { qualityRequests };
}

async function openWatch(page: Page) {
  await page.setViewportSize({ width: 1440, height: 810 });
  await page.goto("/watch/rk-quality");
  await expect(page.getByTestId("library-player")).toBeVisible();
}

async function setFakeClock(page: Page, seconds: number) {
  await page.evaluate((at) => {
    const video = document.querySelector("video");
    if (!video) return;
    Object.defineProperty(video, "duration", { configurable: true, get: () => 3600 });
    Object.defineProperty(video, "currentTime", { configurable: true, get: () => at, set: () => {} });
    Object.defineProperty(video, "paused", { configurable: true, get: () => false });
    video.dispatchEvent(new Event("timeupdate"));
    // A playing video reports its time several times a second; do the same, so a
    // player that is still mounting catches the next one.
    const ticking = video as HTMLVideoElement & { __ticker?: number };
    window.clearInterval(ticking.__ticker);
    ticking.__ticker = window.setInterval(() => video.dispatchEvent(new Event("timeupdate")), 250);
  }, seconds);
}

test.describe("Watch Settings → Quality menu & Auto step-down", () => {
  test("displays current quality summary and filters steps below source resolution", async ({ page }) => {
    await stubQualityWatch(page, { sourceResolution: "4k" });
    await openWatch(page);

    await page.getByTestId("pl-settings").click();
    await expect(page.getByTestId("pl-quality-section")).toBeVisible();
    await expect(page.getByTestId("pl-quality-summary")).toHaveText("Original · 4K HDR · remux");

    await expect(page.getByTestId("pl-quality-auto")).toBeVisible();
    await expect(page.getByTestId("pl-quality-original")).toBeVisible();
    await expect(page.getByTestId("pl-quality-1080p")).toContainText("1080p · 8 Mbps");
    await expect(page.getByTestId("pl-quality-720p")).toContainText("720p · 4 Mbps");
    await expect(page.getByTestId("pl-quality-480p")).toContainText("480p · 1.5 Mbps");

    // Verify 1080p source omits 1080p and only offers steps strictly below source.
    await stubQualityWatch(page, { sourceResolution: "1080p" });
    await openWatch(page);
    await page.getByTestId("pl-settings").click();
    await expect(page.getByTestId("pl-quality-summary")).toHaveText("Original · 1080p · remux");
    await expect(page.getByTestId("pl-quality-1080p")).toHaveCount(0);
    await expect(page.getByTestId("pl-quality-720p")).toBeVisible();
    await expect(page.getByTestId("pl-quality-480p")).toBeVisible();
  });

  test("manual Plex quality switch keeps position within 1 s, preserves subtitles/timing, and is session-scoped", async ({ page }) => {
    const { qualityRequests } = await stubQualityWatch(page, {
      mode: "plex",
      sourceResolution: "4k",
      withSubtitles: true,
    });
    await openWatch(page);

    // Enable subtitles and bump subtitle delay by +0.1 s.
    await page.getByTestId("library-cc").click();
    await expect(page.getByTestId("library-cc-picker")).toBeVisible();
    await page.getByTestId("library-cc-picker-track").first().click();
    await page.getByTestId("library-cc-picker-sync-later").click();
    await expect(page.getByTestId("pl-sync-value")).toHaveText("+0.1 s");
    await page.getByTestId("pl-subs-close").click();

    // Advance playhead to 125 s (02:05) and switch quality to 720p.
    await setFakeClock(page, 125);
    await page.getByTestId("pl-settings").click();
    await page.getByTestId("pl-quality-720p").click();

    await expect.poll(() => qualityRequests.length).toBe(1);
    expect(qualityRequests[0].path).toBe("/api/library/playback/plex-quality-1/quality");
    expect(qualityRequests[0].quality).toBe("720p");
    expect(Math.abs(qualityRequests[0].offset_ms - 125_000)).toBeLessThanOrEqual(1000);

    await expect(page.getByTestId("pl-quality-summary")).toHaveText("720p · 4 Mbps · transcode");
    await expect(page.getByTestId("pl-quality-720p")).toHaveAttribute("aria-checked", "true");

    // Subtitles and delay are preserved after switching quality.
    await page.getByTestId("library-cc").click();
    await expect(page.getByTestId("library-cc-picker-track").first()).toHaveAttribute("aria-checked", "true");
    await expect(page.getByTestId("pl-sync-value")).toHaveText("+0.1 s");

    // Manual selection is session-scoped: reloading starts back at Original.
    await openWatch(page);
    await page.getByTestId("pl-settings").click();
    await expect(page.getByTestId("pl-quality-summary")).toHaveText("Original · 4K HDR · remux");
    await expect(page.getByTestId("pl-quality-original")).toHaveAttribute("aria-checked", "true");
  });

  test("manual Engine quality switch calls engine route and keeps position within 1 s", async ({ page }) => {
    const { qualityRequests } = await stubQualityWatch(page, {
      mode: "engine",
      sourceResolution: "4k",
    });
    await openWatch(page);
    await setFakeClock(page, 92);

    await page.getByTestId("pl-settings").click();
    await expect(page.getByTestId("pl-quality-summary")).toHaveText("Original · 4K HDR · remux");
    await page.getByTestId("pl-quality-1080p").click();

    await expect.poll(() => qualityRequests.length).toBe(1);
    expect(qualityRequests[0].path).toBe("/api/playback/sessions/eng-quality-1/quality");
    expect(qualityRequests[0].quality).toBe("1080p");
    expect(Math.abs(qualityRequests[0].offset_ms - 92_000)).toBeLessThanOrEqual(1000);

    await expect(page.getByTestId("pl-quality-summary")).toHaveText("1080p · 8 Mbps · transcode");
    await expect(page.getByTestId("pl-quality-1080p")).toHaveAttribute("aria-checked", "true");
  });

  test("Auto mode persists, steps down once after two stalls in 60 s, and shows toast", async ({ page }) => {
    const { qualityRequests } = await stubQualityWatch(page, {
      mode: "plex",
      sourceResolution: "1080p",
    });
    await openWatch(page);

    // Enable Auto (persists on the member account).
    await page.getByTestId("pl-settings").click();
    await page.getByTestId("pl-quality-auto").click();
    await expect(page.getByTestId("pl-quality-auto")).toHaveAttribute("aria-checked", "true");
    await expect
      .poll(async () =>
        page.evaluate(async () => {
          const payload = await fetch("/api/auth/me").then((response) => response.json());
          return payload?.user?.playback?.default_quality;
        }),
      )
      .toBe("auto");

    // Advance playhead and fire two waiting (stall) events within 60 s.
    await setFakeClock(page, 45);
    await page.evaluate(() => {
      const video = document.querySelector("video");
      if (!video) return;
      video.dispatchEvent(new Event("waiting"));
      video.dispatchEvent(new Event("waiting"));
    });

    await expect.poll(() => qualityRequests.length).toBe(1);
    expect(qualityRequests[0].quality).toBe("720p");
    await expect(page.getByTestId("pl-quality-toast")).toContainText("Lowered to 720p to keep playing");
    await expect(page.getByTestId("pl-quality-summary")).toHaveText("720p · 4 Mbps · transcode");

    // Additional stalls in the same session do not step down a second time.
    await page.evaluate(() => {
      const video = document.querySelector("video");
      if (!video) return;
      video.dispatchEvent(new Event("waiting"));
      video.dispatchEvent(new Event("waiting"));
    });
    await page.waitForTimeout(200);
    expect(qualityRequests.length).toBe(1);
  });

  test("an account that never chose a quality stays at Original through stalls", async ({ page }) => {
    const { qualityRequests } = await stubQualityWatch(page, { mode: "plex", sourceResolution: "1080p" });
    await page.route("**/api/auth/me", async (route) => {
      if (route.request().method() !== "GET") return route.fallback();
      await route.fulfill({
        json: {
          authenticated: true,
          user: {
            id: "member-1",
            role: "member",
            display_name: "Household Member",
            playback: { default_quality: "auto", default_quality_set: false },
          },
        },
      });
    });
    const asked = page.waitForResponse("**/api/auth/me");
    await openWatch(page);
    await asked;
    await setFakeClock(page, 45);
    await page.evaluate(() => {
      const video = document.querySelector("video");
      video?.dispatchEvent(new Event("waiting"));
      video?.dispatchEvent(new Event("waiting"));
    });
    await page.getByTestId("pl-settings").click();
    await expect(page.getByTestId("pl-quality-original")).toHaveAttribute("aria-checked", "true");
    await expect(page.getByTestId("pl-quality-auto")).toHaveAttribute("aria-checked", "false");
    expect(qualityRequests).toHaveLength(0);
  });

  test("failed quality switch keeps playing current quality and shows inline error", async ({ page }) => {
    await stubQualityWatch(page, {
      mode: "plex",
      sourceResolution: "4k",
      failQualitySwitch: true,
    });
    await openWatch(page);
    await setFakeClock(page, 60);

    await page.getByTestId("pl-settings").click();
    await page.getByTestId("pl-quality-720p").click();

    await expect(page.getByTestId("pl-quality-error")).toBeVisible();
    await expect(page.getByTestId("pl-quality-error")).toContainText("Plex rejected the quality switch.");
    // Current quality stayed at Original and playback did not enter an error screen.
    await expect(page.getByTestId("pl-quality-summary")).toHaveText("Original · 4K HDR · remux");
    await expect(page.getByTestId("library-player-video")).toBeVisible();
  });

  for (const theme of ["lights_down", "lights_up"] as const) {
    test(`WCAG 2 A/AA axe-core audit passes in ${theme} with Quality menu open`, async ({ page }) => {
      await stubQualityWatch(page, { mode: "plex", sourceResolution: "4k", theme });
      await openWatch(page);
      await page.getByTestId("pl-settings").click();
      await expect(page.getByTestId("pl-quality-section")).toBeVisible();

      const results = await new AxeBuilder({ page })
        .include("[data-testid='library-player']")
        .withTags(["wcag2a", "wcag2aa"])
        .analyze();
      expect(results.violations).toEqual([]);
    });
  }
});
