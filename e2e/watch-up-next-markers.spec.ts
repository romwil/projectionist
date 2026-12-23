import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import { mockCuratorApis, resetMockCertifications } from "./fixtures/api-mocks";

/**
 * Watch Item 11 Part 3 — Up next with episode still, summary, credits trigger, and Skip intro pill:
 *  - Skip intro pill appears only while playhead is within [intro.start_ms, intro.end_ms)
 *  - Clicking Skip intro seeks to intro.end_ms / 1000 on both Plex and Engine playback paths
 *  - Up next card opens at credits.start_ms (earlier than the 30 s fallback) and renders still,
 *    S{season} · E{episode}, runtime, and 1-sentence summary
 *  - Without a credits marker, Up next card falls back to the last 30 s
 *  - WCAG 2 A/AA axe-core audit in both lights_down and lights_up
 */

const FIXTURE_M3U8 = `#EXTM3U
#EXT-X-VERSION:3
#EXT-X-TARGETDURATION:10
#EXT-X-PLAYLIST-TYPE:VOD
#EXTINF:10.0,
seg0.ts
#EXT-X-ENDLIST
`;

// 1x1 dark PNG for mocked episode still via authenticated art proxy.
const TINY_PNG = Buffer.from(
  "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=",
  "base64",
);

const NEXT_EPISODE = {
  rating_key: "ep-202",
  title: "[Next episode title]",
  season: 2,
  episode: 6,
  thumb: "/api/library/art/episode/ep-202?id_type=rating_key&kind=thumb",
  duration_ms: 2_520_000,
  summary: "The crew decodes the station archive before midnight.",
};

type StubOptions = {
  theme?: "lights_down" | "lights_up";
  engine?: boolean;
  markers?: {
    intro: { start_ms: number; end_ms: number } | null;
    credits: { start_ms: number; end_ms: number } | null;
  };
  nextEpisode?: Record<string, unknown> | null;
};

async function stubEpisodeWatch(page: Page, opts: StubOptions = {}) {
  resetMockCertifications();
  await mockCuratorApis(page);
  const theme = opts.theme ?? "lights_down";
  const useEngine = opts.engine ?? false;
  const markers = opts.markers ?? {
    intro: { start_ms: 15_000, end_ms: 75_000 },
    credits: { start_ms: 2_400_000, end_ms: 2_520_000 },
  };
  const nextEpisode = opts.nextEpisode === undefined ? NEXT_EPISODE : opts.nextEpisode;
  const seekRequests: number[] = [];

  const user = {
    id: "u-member",
    display_name: "Sam",
    role: "member",
    ui_theme: theme,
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
          play_through_projectionist: useEngine,
        },
        user,
        capabilities: { rooms: false, session_object: false, engine: useEngine },
      }),
    }),
  );
  await page.route("**/api/auth/me", (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ authenticated: true, multi_user_enabled: true, user }),
    }),
  );
  await page.route("**/api/library/items/*/subtitles", (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ ok: true, streams: [], preferred_languages: ["en"] }),
    }),
  );
  await page.route("**/api/library/art/episode/**", (route) =>
    route.fulfill({
      status: 200,
      contentType: "image/png",
      body: TINY_PNG,
    }),
  );

  const baseSession = {
    session_id: "sess-ep-201",
    duration_ms: 2_700_000,
    view_offset_ms: 0,
    title: "[Current episode]",
    show_title: "[Sample series]",
    season: 2,
    episode: 5,
    media_type: "episode",
    can_resume: false,
    next_episode: nextEpisode,
    markers,
    poster_url: "",
    rating_key: "ep-201",
    plex_watch_url: "https://app.plex.tv/desktop/#!/server/mock/details?key=%2Flibrary%2Fmetadata%2Fep-201",
  };

  if (useEngine) {
    await page.route("**/api/playback/sessions**", async (route) => {
      const req = route.request();
      const url = new URL(req.url());
      if (req.method() === "POST" && url.pathname.endsWith("/playback/sessions")) {
        await route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify({
            ...baseSession,
            playable: true,
            plan: "direct",
            state: "ready",
            master_url: "/api/playback/sessions/sess-ep-201/master.m3u8?token=tok",
            captions: [],
          }),
        });
        return;
      }
      if (url.pathname.endsWith(".m3u8")) {
        await route.fulfill({ status: 200, contentType: "application/vnd.apple.mpegurl", body: FIXTURE_M3U8 });
        return;
      }
      // Leave segments pending. A segment that isn't video makes the player give up on
      // this session and move to Plex, sometimes before the test has clicked anything.
      if (url.pathname.endsWith(".ts")) return;
      await route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ ok: true }) });
    });
  }

  await page.route("**/api/library/playback/**", async (route) => {
    const req = route.request();
    const url = new URL(req.url());
    if (req.method() === "POST" && url.pathname.endsWith("/start")) {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          ...baseSession,
          stream_url: "/api/library/playback/sess-ep-201/index.m3u8",
        }),
      });
      return;
    }
    if (req.method() === "POST" && url.pathname.endsWith("/seek")) {
      let body: Record<string, unknown> = {};
      try {
        body = JSON.parse(req.postData() || "{}");
      } catch {
        body = {};
      }
      const offsetMs = Number(body.offset_ms) || 0;
      seekRequests.push(offsetMs);
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          ...baseSession,
          view_offset_ms: offsetMs,
          stream_url: `/api/library/playback/sess-ep-201/index.m3u8?offset=${offsetMs}`,
        }),
      });
      return;
    }
    if (url.pathname.endsWith(".m3u8")) {
      await route.fulfill({ status: 200, contentType: "application/vnd.apple.mpegurl", body: FIXTURE_M3U8 });
      return;
    }
    if (req.method() === "POST") {
      await route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ ok: true }) });
      return;
    }
    await route.fulfill({ status: 200, contentType: "video/mp2t", body: Buffer.from([]) });
  });

  return { seekRequests };
}

async function openWatch(page: Page) {
  await page.setViewportSize({ width: 1440, height: 810 });
  await page.goto("/watch/ep-201");
  await expect(page.getByTestId("library-player")).toBeVisible();
  await expect(page.locator("video")).toBeAttached();
}

async function setFakeClock(page: Page, seconds: number) {
  await page.evaluate((at) => {
    const video = document.querySelector("video") as (HTMLVideoElement & { __fakeTime?: number }) | null;
    if (!video) return;
    video.__fakeTime = at;
    Object.defineProperty(video, "duration", { configurable: true, get: () => 2700 });
    Object.defineProperty(video, "currentTime", {
      configurable: true,
      get: () => video.__fakeTime ?? 0,
      set: (val: number) => {
        video.__fakeTime = Number(val) || 0;
        video.dispatchEvent(new Event("timeupdate"));
        // A playing video reports its time several times a second; do the same, so a
        // player that is still mounting catches the next one.
        const ticking = video as HTMLVideoElement & { __ticker?: number };
        window.clearInterval(ticking.__ticker);
        ticking.__ticker = window.setInterval(() => video.dispatchEvent(new Event("timeupdate")), 250);
      },
    });
    video.dispatchEvent(new Event("timeupdate"));
    // A playing video reports its time several times a second; do the same, so a
    // player that is still mounting catches the next one.
    const ticking = video as HTMLVideoElement & { __ticker?: number };
    window.clearInterval(ticking.__ticker);
    ticking.__ticker = window.setInterval(() => video.dispatchEvent(new Event("timeupdate")), 250);
  }, seconds);
}

test.describe("Watch Item 11 Part 3 — Up next with picture, credits trigger, and Skip intro", () => {
  test("Skip intro pill appears during intro and seeks to intro.end_ms on Plex playback", async ({ page }) => {
    const { seekRequests } = await stubEpisodeWatch(page);
    await openWatch(page);

    // Before intro (10 s < 15 s): pill hidden.
    await setFakeClock(page, 10);
    await expect(page.getByTestId("pl-skip-intro")).toHaveCount(0);

    // Inside intro (30 s in [15 s, 75 s)): pill visible.
    await setFakeClock(page, 30);
    const pill = page.getByTestId("pl-skip-intro");
    await expect(pill).toBeVisible();
    await expect(pill).toContainText("Skip intro");

    // Clicking Skip intro seeks to intro.end_ms (75_000 ms).
    await pill.click();
    await expect.poll(() => seekRequests[seekRequests.length - 1]).toBe(75_000);

    // Once past intro.end_ms (75 s): pill hides.
    await setFakeClock(page, 75);
    await expect(page.getByTestId("pl-skip-intro")).toHaveCount(0);
  });

  test("Skip intro seeks video.currentTime directly to intro.end_ms / 1000 on Engine playback", async ({ page }) => {
    await stubEpisodeWatch(page, { engine: true });
    await openWatch(page);

    await setFakeClock(page, 25);
    const pill = page.getByTestId("pl-skip-intro");
    await expect(pill).toBeVisible();
    await pill.click();

    const afterSec = await page.evaluate(() => {
      const video = document.querySelector("video");
      return video ? video.currentTime : -1;
    });
    expect(afterSec).toBe(75);
    await expect(page.getByTestId("pl-skip-intro")).toHaveCount(0);
  });

  test("Up next opens at credits.start_ms with still, S·E badge, runtime, and summary", async ({ page }) => {
    await stubEpisodeWatch(page);
    await openWatch(page);

    // Before credits (2350 s < 2400 s): card hidden.
    await setFakeClock(page, 2350);
    await expect(page.getByTestId("pl-up-next")).toHaveCount(0);

    // At credits.start_ms (2400 s — 5 min before end, well before 30 s fallback): card opens.
    await setFakeClock(page, 2400);
    const card = page.getByTestId("pl-up-next");
    await expect(card).toBeVisible();
    await expect(page.getByTestId("pl-up-next-still")).toHaveAttribute(
      "src",
      "/api/library/art/episode/ep-202?id_type=rating_key&kind=thumb",
    );
    await expect(page.getByTestId("pl-up-next-kicker")).toHaveText("Up next · S2 · E6");
    await expect(page.getByTestId("pl-up-next-runtime")).toHaveText("42 min");
    await expect(card).toContainText("[Next episode title]");
    await expect(page.getByTestId("pl-up-next-summary")).toHaveText(
      "The crew decodes the station archive before midnight.",
    );
  });

  test("Without a credits marker, Up next falls back to last 30 s", async ({ page }) => {
    await stubEpisodeWatch(page, { markers: { intro: null, credits: null } });
    await openWatch(page);

    await setFakeClock(page, 2660);
    await expect(page.getByTestId("pl-up-next")).toHaveCount(0);

    await setFakeClock(page, 2675);
    await expect(page.getByTestId("pl-up-next")).toBeVisible();
  });

  for (const theme of ["lights_down", "lights_up"] as const) {
    test(`WCAG 2 A/AA axe-core audit passes in ${theme} for Skip intro and Up next`, async ({ page }) => {
      await stubEpisodeWatch(page, { theme });
      await openWatch(page);

      // Audit with Skip intro pill visible.
      await setFakeClock(page, 30);
      await expect(page.getByTestId("pl-skip-intro")).toBeVisible();
      const introResults = await new AxeBuilder({ page })
        .include("[data-testid='library-player']")
        .withTags(["wcag2a", "wcag2aa"])
        .analyze();
      expect(introResults.violations).toEqual([]);

      // Audit with Up next card visible (still + kicker + runtime + summary + actions).
      await setFakeClock(page, 2400);
      await expect(page.getByTestId("pl-up-next")).toBeVisible();
      const upNextResults = await new AxeBuilder({ page })
        .include("[data-testid='library-player']")
        .withTags(["wcag2a", "wcag2aa"])
        .analyze();
      expect(upNextResults.violations).toEqual([]);
    });
  }
});
