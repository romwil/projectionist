import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page, type Route } from "@playwright/test";
import { mockCuratorApis, resetMockCertifications } from "./fixtures/api-mocks";

/**
 * "Find more subtitles…" in the player: lists files by name, even when a track in
 * the household language is attached, and switches to the one a person picks.
 */

const PLAYLIST = `#EXTM3U
#EXT-X-VERSION:3
#EXT-X-TARGETDURATION:10
#EXT-X-PLAYLIST-TYPE:VOD
#EXTINF:10.0,
seg0.ts
#EXT-X-ENDLIST
`;
const LONG_NAME = "The.Clockwork.Machine.1965.Restored.Anniversary.Edition.1080p.BluRay.x264-GRP";

const track = (id: string, source: string) => ({
  id,
  label: "English",
  language: "English",
  language_code: "en",
  format: "srt",
  proxy_url: `/api/library/items/rk-watch/subtitles/${id}/file`,
  renderable: true,
  source,
  hash_match: false,
  fps_adjusted: null,
});
const result = (id: string, name: string, extra = {}) => ({
  id,
  name,
  source: "opensubtitles",
  language: "English",
  language_code: "en",
  hearing_impaired: false,
  hash_match: false,
  ...extra,
});
const RESULTS = [
  result("r1", LONG_NAME, { hash_match: true }),
  result("r2", "The Clockwork Machine 1965 DVDRip", { source: "plex", hearing_impaired: true }),
];
const json = (route: Route, body: unknown, status = 200) =>
  route.fulfill({ status, contentType: "application/json", body: JSON.stringify(body) });

/** The mocked film has no picture: say it is playing, at 0:02, so the warm-up screen goes away. */
async function pretendPlaying(page: Page) {
  // The film has to be open first: opening it pauses and starts the video itself.
  // Until the pre-roll question is answered it is held, and carries no autoplay.
  await expect(page.getByTestId("library-player-video")).toHaveAttribute("src", /.+/);
  await expect(page.getByTestId("library-player-video")).toHaveAttribute("autoplay", /.*/);
  await page.evaluate(() => {
    const video = document.querySelector("video")!;
    const probe = { pauses: 0 };
    (window as unknown as { __probe: typeof probe }).__probe = probe;
    const own = (name: string, descriptor: PropertyDescriptor) =>
      Object.defineProperty(video, name, { configurable: true, ...descriptor });
    own("duration", { get: () => 3600 });
    own("currentTime", { get: () => 2, set: () => {} });
    own("paused", { get: () => false });
    own("play", { value: () => Promise.resolve() });
    own("pause", { value: () => (probe.pauses += 1) });
    // Said again on every tick: the player may not be listening yet.
    window.setInterval(() => {
      video.dispatchEvent(new Event("playing"));
      video.dispatchEvent(new Event("timeupdate"));
    }, 250);
  });
  await expect(page.getByTestId("library-play-toggle")).toHaveAttribute("aria-label", "Pause");
  await expect(page.getByTestId("warmup-screen")).toHaveCount(0);
}
const pauses = (page: Page) =>
  page.evaluate(() => (window as unknown as { __probe: { pauses: number } }).__probe.pauses);

async function openPanel(page: Page, theme = "lights_down", listReady: Promise<void> | null = null) {
  resetMockCertifications();
  await mockCuratorApis(page);
  const user = { id: "u-member", display_name: "Sam", role: "member", ui_theme: theme };
  await page.route("**/api/features", (route) =>
    json(route, {
      features: { multi_user_enabled: true, plex_enabled: true, llm_configured: true },
      user,
      capabilities: { rooms: false, session_object: false },
    }),
  );
  await page.route("**/api/auth/me", (route) =>
    json(route, { authenticated: true, multi_user_enabled: true, user }),
  );
  await page.route("**/api/library/items/*/subtitles", async (route) => {
    await listReady;
    await json(route, {
      ok: true,
      preferred_languages: ["en"],
      title_language: "en",
      household_language: "en",
      streams: [track("101", "embedded")],
    });
  });
  await page.route("**/api/library/playback/**", (route) => {
    const path = new URL(route.request().url()).pathname;
    if (path.endsWith("/start")) {
      return json(route, {
        session_id: "sess-1",
        stream_url: "/api/library/playback/sess-1/index.m3u8",
        duration_ms: 3_600_000,
        view_offset_ms: 0,
        title: "The Clockwork Machine",
        year: 1965,
        media_type: "movie",
        can_resume: false,
        next_episode: null,
        rating_key: "rk-watch",
      });
    }
    if (path.endsWith(".m3u8")) {
      return route.fulfill({ contentType: "application/vnd.apple.mpegurl", body: PLAYLIST });
    }
    if (path.endsWith(".ts")) return route.fulfill({ contentType: "video/mp2t", body: Buffer.alloc(16) });
    return json(route, { ok: true });
  });

  const calls = { files: [] as string[], choices: [] as unknown[] };
  await page.route(/\/subtitles\/[^/]+\/file/, (route) => {
    calls.files.push(route.request().url());
    const body = `WEBVTT\n\n00:00:01.000 --> 00:00:05.000\nCaption file ${calls.files.length}\n`;
    return route.fulfill({ contentType: "text/vtt; charset=utf-8", body });
  });
  await page.route("**/subtitles/search", (route) =>
    json(route, { ok: true, rating_key: "rk-watch", results: RESULTS, reason: "", message: "" }),
  );
  await page.route("**/subtitles/choose", (route) => {
    calls.choices.push(route.request().postDataJSON());
    return json(route, {
      ok: true,
      rating_key: "rk-watch",
      stream_id: "cached-en",
      streams: [track("cached-en", "opensubtitles"), track("101", "embedded")],
      preferred_languages: ["en"],
      reason: "",
      message: "",
    });
  });

  await page.goto("/watch/rk-watch");
  await expect(page.getByTestId("library-player")).toBeVisible();
  await pretendPlaying(page);
  await page.getByTestId("library-cc").click();
  const panel = page.getByTestId("library-cc-picker");
  await expect(panel.getByTestId("library-cc-picker-track")).toHaveCount(listReady ? 0 : 1);
  return { panel, calls, find: panel.getByTestId("pl-find-more"), rows: panel.getByTestId("pl-found-row") };
}

test.describe("Watch: find more subtitles", () => {
  test("lists files by name beside an attached track, then switches to the chosen one", async ({ page }) => {
    const { panel, calls, find, rows } = await openPanel(page);
    await find.click();

    await expect(rows).toHaveCount(2);
    await expect(rows.nth(0)).toContainText(LONG_NAME);
    await expect(rows.nth(0)).toContainText("OpenSubtitles");
    await expect(rows.nth(1)).toContainText("Plex");
    await expect(rows.nth(1)).toContainText("English · SDH");
    await expect(panel.getByText("Matched to your file")).toBeVisible();
    await expect(panel.getByText("Other files")).toBeVisible();
    expect(calls.choices).toEqual([]);

    await rows.nth(0).click();
    await expect(panel.getByTestId("library-cc-picker-track").first()).toHaveAttribute("aria-checked", "true");
    await expect(rows.nth(0)).toHaveAttribute("aria-checked", "true");
    expect(calls.choices).toEqual([{ result_id: "r1" }]);
    await expect(page.getByText("Caption file 1")).toBeVisible();

    // A second choice lands at the same address and still has to be loaded.
    await rows.nth(1).click();
    await expect(rows.nth(1)).toHaveAttribute("aria-checked", "true");
    await expect(page.getByText("Caption file 2")).toBeVisible();

    await panel.getByTestId("library-cc-picker-off").click();
    await expect(rows.nth(1)).toHaveAttribute("aria-checked", "false");
  });

  test("a file chosen before the track list has loaded stays chosen", async ({ page }) => {
    let finishList = () => {};
    const listReady = new Promise<void>((resolve) => (finishList = resolve));
    const { panel, find, rows } = await openPanel(page, "lights_down", listReady);
    await find.click();
    await rows.nth(0).click();
    await expect(rows.nth(0)).toHaveAttribute("aria-checked", "true");
    await expect(panel.getByTestId("library-cc-picker-track")).toHaveCount(2);

    const listed = page.waitForResponse(/\/items\/[^/]+\/subtitles$/);
    finishList();
    await (await listed).finished();
    // Give the page time to act on the late list before looking.
    await page.waitForTimeout(500);
    await expect(panel.getByTestId("library-cc-picker-track")).toHaveCount(2);
    await expect(rows.nth(0)).toHaveAttribute("aria-checked", "true");
  });

  test("says when it is searching, when nothing was found and when it failed", async ({ page }) => {
    const { panel, find, rows } = await openPanel(page);
    let release = () => {};
    const held = new Promise<void>((resolve) => (release = resolve));
    await page.route("**/subtitles/search", async (route) => {
      await held;
      await json(route, { ok: true, results: [], reason: "none_found", message: "No subtitle files for this title were found." });
    });
    await find.click();
    await expect(panel.getByRole("status")).toContainText("Searching by name");
    release();
    await expect(panel.getByTestId("pl-found-note")).toHaveText("No subtitle files for this title were found.");

    await page.route("**/subtitles/search", (route) => json(route, { detail: "boom" }, 500));
    await find.click();
    await expect(panel.getByRole("alert")).toContainText("Couldn’t search for subtitles");
    await expect(rows).toHaveCount(0);
    await expect(panel.getByTestId("library-cc-picker-track")).toHaveCount(1);
  });

  test("a file that can't be fetched leaves the current track on", async ({ page }) => {
    const { panel, find, rows } = await openPanel(page);
    const attached = panel.getByTestId("library-cc-picker-track").first();
    await attached.click();
    await page.route("**/subtitles/choose", (route) =>
      json(route, { ok: false, stream_id: "", streams: [], reason: "quota", message: "OpenSubtitles’ download limit is reached." }),
    );
    await find.click();
    await rows.nth(0).click();
    await expect(panel.getByRole("alert")).toContainText("download limit");
    await expect(attached).toHaveAttribute("aria-checked", "true");
    await expect(rows.nth(0)).toHaveAttribute("aria-checked", "false");
  });

  test("works from the keyboard without pausing the film", async ({ page }) => {
    const { calls, find, rows } = await openPanel(page);
    await find.focus();
    await page.keyboard.press("Space");
    await expect(rows).toHaveCount(2);
    await expect(find).toBeFocused();
    await page.keyboard.press("Tab");
    await expect(rows.nth(0)).toBeFocused();
    await page.keyboard.press("Space");
    await expect(rows.nth(0)).toHaveAttribute("aria-checked", "true");
    await expect(rows.nth(0)).toBeFocused();
    await page.keyboard.press("Tab");
    await page.keyboard.press("Enter");
    await expect(rows.nth(1)).toHaveAttribute("aria-checked", "true");
    expect(calls.choices).toHaveLength(2);
    expect(await pauses(page)).toBe(0);
  });

  for (const theme of ["lights_down", "lights_up"]) {
    test(`the results pass WCAG 2 A/AA in ${theme}`, async ({ page }) => {
      const { find, rows } = await openPanel(page, theme);
      await find.click();
      await rows.nth(0).click();
      await expect(rows.nth(0)).toHaveAttribute("aria-checked", "true");
      const audit = await new AxeBuilder({ page })
        .include("[data-testid='library-cc-picker']")
        .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"])
        .analyze();
      expect(audit.violations, JSON.stringify(audit.violations, null, 2)).toEqual([]);
    });
  }
});

test.describe("Watch: find more subtitles by touch", () => {
  test.use({ hasTouch: true });
  for (const [device, width, height] of [
    ["a phone", 390, 844],
    ["an iPad", 820, 1180],
  ] as const) {
    test(`long names fit and rows can be tapped on ${device}`, async ({ page }) => {
      await page.setViewportSize({ width, height });
      const { panel, find, rows } = await openPanel(page);
      await find.tap();
      await expect(rows).toHaveCount(2);
      await expect(rows.nth(0)).toBeInViewport();
      const fits = await panel.evaluate((node) => node.scrollWidth <= node.clientWidth);
      expect(fits).toBe(true);
      expect((await rows.nth(1).boundingBox())!.height).toBeGreaterThanOrEqual(40);
      await rows.nth(0).tap();
      await expect(rows.nth(0)).toHaveAttribute("aria-checked", "true");
    });
  }
});
