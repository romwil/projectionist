import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import { mockCuratorApis, resetMockCertifications } from "./fixtures/api-mocks";

/** Watch Part 4: per-profile autoplay preferences, custom countdown, and "Still watching?". */

const FIXTURE_M3U8 = `#EXTM3U
#EXT-X-VERSION:3
#EXT-X-TARGETDURATION:10
#EXT-X-PLAYLIST-TYPE:VOD
#EXTINF:10.0,
seg0.ts
#EXT-X-ENDLIST
`;

type PlaybackOverrides = {
  autoplay_next?: boolean;
  autoplay_countdown_s?: 5 | 8 | 15;
  still_watching_after?: number;
};

type EpisodeDef = {
  rating_key: string;
  title: string;
  season: number;
  episode: number;
  next_rating_key?: string;
};

const EPISODE_CHAIN: EpisodeDef[] = [
  { rating_key: "ep-1", title: "[Episode 1]", season: 1, episode: 1, next_rating_key: "ep-2" },
  { rating_key: "ep-2", title: "[Episode 2]", season: 1, episode: 2, next_rating_key: "ep-3" },
  { rating_key: "ep-3", title: "[Episode 3]", season: 1, episode: 3, next_rating_key: "ep-4" },
  { rating_key: "ep-4", title: "[Episode 4]", season: 1, episode: 4, next_rating_key: "ep-5" },
  { rating_key: "ep-5", title: "[Episode 5]", season: 1, episode: 5 },
];

async function stubAutoplayWatch(
  page: Page,
  opts: {
    isYouth?: boolean;
    theme?: "lights_down" | "lights_up";
    playback?: PlaybackOverrides;
  } = {},
) {
  resetMockCertifications();
  await mockCuratorApis(page);
  const isYouth = Boolean(opts.isYouth);
  const theme = opts.theme ?? "lights_down";
  const patches: Record<string, unknown>[] = [];

  await page.addInitScript((storedTheme) => {
    localStorage.setItem("projectionist.ui_theme", storedTheme);
  }, theme);

  let playback = {
    subtitles_default: false,
    subtitle_language: "en",
    subtitle_position: "bottom",
    subtitle_size: "medium",
    audio_language: "original",
    autoplay_next: !isYouth,
    autoplay_countdown_s: 8,
    still_watching_after: 3,
    default_quality: "auto",
    ...(opts.playback ?? {}),
  };

  const buildUser = () => ({
    id: isYouth ? "u-youth" : "u-member",
    display_name: isYouth ? "Youth Member" : "Member",
    role: "member",
    is_youth: isYouth,
    ui_theme: theme,
    ui_font_size: "medium",
    playback: { ...playback },
  });

  await page.route("**/api/features", (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        features: { multi_user_enabled: true, plex_enabled: true, llm_configured: true },
        auth_methods: ["plex"],
        auth: { mode: "plex", plex_login_enabled: true },
        authenticated: true,
        user: buildUser(),
        capabilities: { rooms: false, session_object: false },
      }),
    }),
  );

  await page.route("**/api/auth/me", async (route) => {
    if (route.request().method() === "PATCH") {
      const body = route.request().postDataJSON() as Record<string, unknown>;
      patches.push(body);
      if (body.playback && typeof body.playback === "object") {
        playback = { ...playback, ...(body.playback as Record<string, unknown>) } as typeof playback;
      }
    }
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ authenticated: true, multi_user_enabled: true, user: buildUser() }),
    });
  });

  await page.route("**/api/library/items/*/subtitles", (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ ok: true, streams: [], preferred_languages: ["en"] }),
    }),
  );

  const byKey = new Map(EPISODE_CHAIN.map((ep) => [ep.rating_key, ep]));

  await page.route("**/api/library/playback/**", async (route) => {
    const req = route.request();
    const url = new URL(req.url());
    if (req.method() === "POST" && url.pathname.endsWith("/start")) {
      const body = (req.postDataJSON() ?? {}) as { rating_key?: string };
      const rk = String(body.rating_key || "ep-1");
      const ep = byKey.get(rk) ?? EPISODE_CHAIN[0];
      const nextEp = ep.next_rating_key ? byKey.get(ep.next_rating_key) : null;
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          session_id: `sess-${ep.rating_key}`,
          stream_url: `/api/library/playback/sess-${ep.rating_key}/index.m3u8`,
          duration_ms: 3_600_000,
          view_offset_ms: 0,
          title: ep.title,
          year: null,
          show_title: "[Show title]",
          show_rating_key: "show-1",
          season: ep.season,
          episode: ep.episode,
          media_type: "episode",
          can_resume: false,
          next_episode: nextEp
            ? {
                rating_key: nextEp.rating_key,
                title: nextEp.title,
                season: nextEp.season,
                episode: nextEp.episode,
              }
            : null,
          poster_url: "",
          rating_key: ep.rating_key,
          plex_watch_url: `https://app.plex.tv/desktop/#!/server/mock/details?key=%2Flibrary%2Fmetadata%2F${ep.rating_key}`,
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

  return { patches };
}

async function openEpisode(page: Page, ratingKey = "ep-1") {
  await page.setViewportSize({ width: 1440, height: 810 });
  await page.goto(`/watch/${ratingKey}`);
  await expect(page.getByTestId("library-player")).toBeVisible();
  await expect(page.getByTestId("pl-title")).toContainText(`E${ratingKey.replace("ep-", "")}`);
}

async function fakeClock(page: Page, seconds: number) {
  await page.evaluate((at) => {
    const video = document.querySelector("video");
    if (!video) return;
    Object.defineProperty(video, "duration", { configurable: true, get: () => 3600 });
    Object.defineProperty(video, "currentTime", { configurable: true, get: () => at, set: () => {} });
    video.dispatchEvent(new Event("timeupdate"));
    // A playing video reports its time several times a second; do the same, so a
    // player that is still mounting catches the next one.
    const ticking = video as HTMLVideoElement & { __ticker?: number };
    window.clearInterval(ticking.__ticker);
    ticking.__ticker = window.setInterval(() => video.dispatchEvent(new Event("timeupdate")), 250);
  }, seconds);
}

test.describe("Watch autoplay preferences & Still watching?", () => {
  test("autoplay_next off shows Up next without countdown ring and does not auto-advance; Play now works", async ({
    page,
  }) => {
    await stubAutoplayWatch(page, {
      playback: { autoplay_next: false, autoplay_countdown_s: 5 },
    });
    await openEpisode(page, "ep-1");
    await fakeClock(page, 3585);

    const card = page.getByTestId("pl-up-next");
    await expect(card).toBeVisible();
    await expect(card).toContainText("[Episode 2]");
    await expect(page.getByTestId("pl-up-next-count")).toHaveCount(0);
    await expect(page.locator(".pl-ring")).toHaveCount(0);

    // Wait past the 5 s countdown window to prove it never auto-navigates.
    await page.waitForTimeout(5600);
    await expect(page).toHaveURL(/\/watch\/ep-1$/);

    // Play now still advances manually.
    await page.getByTestId("pl-play-now").click();
    await expect(page).toHaveURL(/\/watch\/ep-2$/);
  });

  test("Youth profile defaults autoplay_next off: no ring, no auto-advance, Play now works", async ({
    page,
  }) => {
    await stubAutoplayWatch(page, {
      isYouth: true,
      playback: { autoplay_countdown_s: 5 },
    });
    await openEpisode(page, "ep-1");
    await fakeClock(page, 3585);

    await expect(page.getByTestId("pl-up-next")).toBeVisible();
    await expect(page.getByTestId("pl-up-next-count")).toHaveCount(0);
    await page.waitForTimeout(5600);
    await expect(page).toHaveURL(/\/watch\/ep-1$/);

    await page.getByTestId("pl-play-now").click();
    await expect(page).toHaveURL(/\/watch\/ep-2$/);
  });

  test("autoplay_next on respects custom autoplay_countdown_s (5 s and 15 s)", async ({ page }) => {
    await stubAutoplayWatch(page, {
      playback: { autoplay_next: true, autoplay_countdown_s: 5 },
    });
    await openEpisode(page, "ep-1");
    await fakeClock(page, 3585);

    const ring = page.getByTestId("pl-up-next-count");
    await expect(ring).toBeVisible();
    const initialText = (await ring.textContent())?.trim();
    expect(Number(initialText)).toBeLessThanOrEqual(5);
    expect(Number(initialText)).toBeGreaterThanOrEqual(4);

    // Auto-advances well before the default 8 s countdown.
    await expect(page).toHaveURL(/\/watch\/ep-2$/, { timeout: 7_000 });

    // Verify 15 s option starts at 15.
    await stubAutoplayWatch(page, {
      playback: { autoplay_next: true, autoplay_countdown_s: 15 },
    });
    await openEpisode(page, "ep-1");
    await fakeClock(page, 3585);
    await expect(page.getByTestId("pl-up-next-count")).toContainText(/^(15|14)$/);
  });

  test("three autoplayed episodes in a row pause and ask Still watching? before the fourth; key continues and resets streak", async ({
    page,
  }) => {
    test.setTimeout(45_000);
    await stubAutoplayWatch(page, {
      playback: { autoplay_next: true, autoplay_countdown_s: 5, still_watching_after: 3 },
    });

    // Episode 1 -> autoplays to Episode 2 (streak 1).
    await openEpisode(page, "ep-1");
    await fakeClock(page, 3585);
    await expect(page.getByTestId("pl-up-next-count")).toBeVisible();
    await expect(page).toHaveURL(/\/watch\/ep-2$/, { timeout: 8_000 });
    await expect(page.getByTestId("pl-title")).toContainText("E2");

    // Episode 2 -> autoplays to Episode 3 (streak 2).
    await fakeClock(page, 3585);
    await expect(page.getByTestId("pl-up-next-count")).toBeVisible();
    await expect(page).toHaveURL(/\/watch\/ep-3$/, { timeout: 8_000 });
    await expect(page.getByTestId("pl-title")).toContainText("E3");

    // Episode 3 reaches end with no input -> pauses & asks "Still watching?" instead of autoplaying Ep 4.
    await fakeClock(page, 3585);
    const stillWatching = page.getByTestId("pl-still-watching");
    await expect(stillWatching).toBeVisible();
    await expect(stillWatching).toContainText("Still watching?");
    await expect(stillWatching).toContainText("[Episode 4]");
    await expect(page.getByTestId("pl-up-next")).toHaveCount(0);
    await expect(page.locator(".library-watch")).toHaveAttribute("data-up-next", "still-watching");
    expect(await page.evaluate(() => document.querySelector("video")?.paused)).toBe(true);

    // Stay paused — does not auto-navigate to Ep 4.
    await page.waitForTimeout(1500);
    await expect(page).toHaveURL(/\/watch\/ep-3$/);

    // Any key press continues to Episode 4 and resets the unattended streak to 0.
    await page.keyboard.press("Space");
    await expect(page).toHaveURL(/\/watch\/ep-4$/, { timeout: 5_000 });
    await expect(page.getByTestId("pl-title")).toContainText("E4");
    await expect(page.getByTestId("pl-still-watching")).toHaveCount(0);

    const storedStreak = await page.evaluate(() =>
      sessionStorage.getItem("projectionist.autoplay_streak.u-member.show-1"),
    );
    expect(storedStreak).toBe("0");

    // On Episode 4, normal Up next countdown appears again (streak reset).
    await fakeClock(page, 3585);
    await expect(page.getByTestId("pl-up-next-count")).toBeVisible();
    await expect(page.getByTestId("pl-still-watching")).toHaveCount(0);
  });

  test("user input during playback resets streak, and clicking Still watching? continues", async ({
    page,
  }) => {
    test.setTimeout(45_000);
    await stubAutoplayWatch(page, {
      playback: { autoplay_next: true, autoplay_countdown_s: 5, still_watching_after: 2 },
    });

    // Ep 1 -> autoplays to Ep 2 (streak 1).
    await openEpisode(page, "ep-1");
    await fakeClock(page, 3585);
    await expect(page).toHaveURL(/\/watch\/ep-2$/, { timeout: 8_000 });
    await expect(page.getByTestId("pl-title")).toContainText("E2");

    // User presses 'm' (mute) during Ep 2 -> resets streak to 0.
    await page.getByTestId("library-player").focus();
    await page.keyboard.press("m");

    // Ep 2 reaches end -> normal Up next countdown (NOT Still watching?), then autoplays Ep 3 (streak 1).
    await fakeClock(page, 3585);
    await expect(page.getByTestId("pl-up-next-count")).toBeVisible();
    await expect(page.getByTestId("pl-still-watching")).toHaveCount(0);
    await expect(page).toHaveURL(/\/watch\/ep-3$/, { timeout: 8_000 });
    await expect(page.getByTestId("pl-title")).toContainText("E3");

    // Ep 3 reaches end with no input (streak 1 -> completes run of 2) -> Still watching? shows.
    await fakeClock(page, 3585);
    await expect(page.getByTestId("pl-still-watching")).toBeVisible();

    // Clicking Continue watching advances to Ep 4 and resets streak.
    await page.getByTestId("pl-still-watching-continue").click();
    await expect(page).toHaveURL(/\/watch\/ep-4$/, { timeout: 5_000 });
    const storedStreak = await page.evaluate(() =>
      sessionStorage.getItem("projectionist.autoplay_streak.u-member.show-1"),
    );
    expect(storedStreak).toBe("0");
  });

  test("Settings → Playback persists autoplay_next and autoplay_countdown_s via PATCH /api/auth/me", async ({
    page,
  }) => {
    const { patches } = await stubAutoplayWatch(page);
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto("/settings/playback");

    await expect(page.getByTestId("playback-autoplay-next-row")).toContainText(
      "Play the next episode automatically",
    );
    await expect(page.getByTestId("playback-autoplay-next")).toBeChecked();
    await expect(page.getByTestId("playback-autoplay-countdown-8")).toBeChecked();

    await page.getByText("5 s", { exact: true }).click();
    await expect(page.getByTestId("settings-saved-toast")).toContainText("Saved");
    expect(patches).toContainEqual({ playback: { autoplay_countdown_s: 5 } });

    await page.getByTestId("playback-autoplay-next").click();
    await expect
      .poll(() =>
        patches.some((p) => (p.playback as Record<string, unknown> | undefined)?.autoplay_next === false),
      )
      .toBe(true);

    await page.reload();
    await expect(page.getByTestId("playback-autoplay-countdown-5")).toBeChecked();
    await expect(page.getByTestId("playback-autoplay-next")).not.toBeChecked();
  });

  for (const theme of [
    { pref: "lights_down" as const, attr: "lights-down" },
    { pref: "lights_up" as const, attr: "lights-up" },
  ]) {
    test(`Still watching? card passes axe-core WCAG 2 A/AA in ${theme.pref}`, async ({ page }) => {
      test.setTimeout(45_000);
      await page.emulateMedia({ reducedMotion: "reduce" });
      await stubAutoplayWatch(page, {
        theme: theme.pref,
        playback: { autoplay_next: true, autoplay_countdown_s: 5, still_watching_after: 2 },
      });

      await openEpisode(page, "ep-1");
      await expect(page.locator("html")).toHaveAttribute("data-theme", theme.attr);
      await fakeClock(page, 3585);
      await expect(page).toHaveURL(/\/watch\/ep-2$/, { timeout: 8_000 });
      await expect(page.getByTestId("pl-title")).toContainText("E2");

      await fakeClock(page, 3585);
      await expect(page.getByTestId("pl-still-watching")).toBeVisible();

      const results = await new AxeBuilder({ page })
        .include('[data-testid="pl-still-watching"]')
        .withTags(["wcag2a", "wcag2aa"])
        .analyze();
      expect(results.violations, JSON.stringify(results.violations, null, 2)).toEqual([]);
    });
  }
});
