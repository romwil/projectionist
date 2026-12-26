import { expect, test, type Page } from "@playwright/test";
import { mockCuratorApis, resetMockCertifications } from "./fixtures/api-mocks";

/** Watch controls redo (design/specs/watch.md), behind the New look switch. */

const FIXTURE_M3U8 = `#EXTM3U
#EXT-X-VERSION:3
#EXT-X-TARGETDURATION:10
#EXT-X-PLAYLIST-TYPE:VOD
#EXTINF:10.0,
seg0.ts
#EXT-X-ENDLIST
`;

type PlaybackExtras = {
  media_type?: string;
  view_offset_ms?: number;
  next_episode?: Record<string, unknown> | null;
  role?: "member" | "owner";
};

async function stubWatch(page: Page, extras: PlaybackExtras = {}) {
  resetMockCertifications();
  await mockCuratorApis(page);
  const user = { id: "u-member", display_name: "Sam", role: extras.role || "member" };
  await page.route("**/api/features", (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        features: { multi_user_enabled: true, plex_enabled: true, llm_configured: true },
        user,
        capabilities: { rooms: false, session_object: false },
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
  await page.route("**/api/library/items/*/subtitles/download", (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ ok: false, streams: [], message: "No subtitles found for this title." }),
    }),
  );
  const episode = extras.media_type === "episode";
  await page.route("**/api/library/playback/**", async (route) => {
    const req = route.request();
    const url = new URL(req.url());
    if (req.method() === "POST" && url.pathname.endsWith("/start")) {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          session_id: "sess-watch",
          stream_url: "/api/library/playback/sess-watch/index.m3u8",
          duration_ms: 3_600_000,
          view_offset_ms: extras.view_offset_ms ?? 0,
          title: episode ? "[Episode title]" : "[Movie title]",
          year: episode ? null : 1949,
          show_title: episode ? "[Show title]" : "",
          season: episode ? 2 : null,
          episode: episode ? 5 : null,
          media_type: extras.media_type ?? "movie",
          can_resume: false,
          next_episode: extras.next_episode ?? null,
          poster_url: "",
          rating_key: "rk-watch",
          plex_watch_url: "https://app.plex.tv/desktop/#!/server/mock/details?key=%2Flibrary%2Fmetadata%2Frk-watch",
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
}

async function openWatch(page: Page, path = "/watch/rk-watch") {
  await page.setViewportSize({ width: 1440, height: 810 });
  await page.goto(path);
  await expect(page.getByTestId("library-player")).toBeVisible();
}

/** Move the fixture's clock to a point in a one-hour title (the fixture stream never decodes). */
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

/** The fixture stream never decodes, so pretend the picture is playing where a test needs it. */
async function fakePlaying(page: Page) {
  await page.evaluate(() => {
    const video = document.querySelector("video");
    if (video) Object.defineProperty(video, "paused", { configurable: true, get: () => false });
  });
}

test.describe("Watch controls", () => {
  test("icon-led bar: title block, ±10, remaining time, every surviving test id", async ({ page }) => {
    await stubWatch(page);
    await openWatch(page);
    await expect(page.locator(".pl-osd")).toBeVisible();
    await expect(page.getByTestId("pl-title")).toHaveText("[Movie title] (1949)");
    await expect(page.getByTestId("library-skip-back")).toHaveAttribute("aria-label", "Skip back 10 seconds");
    await expect(page.getByTestId("library-skip-forward")).toHaveAttribute("aria-label", "Skip forward 10 seconds");
    await expect(page.getByTestId("pl-remaining")).toHaveText("−1:00:00");
    for (const id of ["library-play-toggle", "library-cc", "library-fullscreen", "library-osd-more", "library-close"]) {
      await expect(page.getByTestId(id)).toBeVisible();
    }
    await expect(page.getByTestId("pl-next-episode")).toHaveCount(0);
  });

  test("scrub preview shows the time under the pointer", async ({ page }) => {
    await stubWatch(page);
    await openWatch(page);
    const scrub = page.locator(".pl-scrub");
    const box = await scrub.boundingBox();
    expect(box).not.toBeNull();
    await page.mouse.move(box!.x + box!.width / 2, box!.y + box!.height / 2);
    await expect(page.getByTestId("pl-scrub-tip")).toHaveText("30:00");
  });

  test("Audio & subtitles: size and position persist per profile", async ({ page }) => {
    await stubWatch(page);
    await openWatch(page);
    await page.getByTestId("library-cc").click();
    const panel = page.getByTestId("library-cc-picker");
    await expect(panel).toBeVisible();
    await expect(page.getByTestId("library-osd-more")).toHaveCount(0);
    await page.getByTestId("pl-size-l").click();
    await page.getByTestId("pl-position-top").click();
    await expect(page.locator(".library-watch")).toHaveAttribute("data-sub-size", "l");
    await expect(page.locator(".library-watch")).toHaveAttribute("data-sub-position", "top");
    const saved = await page.evaluate(() => window.localStorage.getItem("projectionist.subtitle_style.u-member"));
    expect(JSON.parse(saved || "{}")).toEqual({
      size: "l",
      position: "top",
      color: "white",
      background: "box",
    });
    await page.getByTestId("pl-color-yellow").click();
    await page.getByTestId("pl-bg-outline").click();
    await expect(page.locator(".library-watch")).toHaveAttribute("data-sub-color", "yellow");
    await expect(page.locator(".library-watch")).toHaveAttribute("data-sub-bg", "outline");

    await page.getByTestId("pl-find-more").click();
    await expect(page.getByTestId("library-cc-picker-empty")).toContainText("No subtitles found");

    await page.reload();
    await expect(page.getByTestId("library-player")).toBeVisible();
    await expect(page.locator(".library-watch")).toHaveAttribute("data-sub-size", "l");
    await expect(page.locator(".library-watch")).toHaveAttribute("data-sub-position", "top");
  });

  test("Media info: owners see the file and live stats; members never see it", async ({ page }) => {
    await stubWatch(page, { role: "owner" });
    let detailsCalls = 0;
    await page.route("**/api/playback/media/rk-watch/details", (route) => {
      detailsCalls += 1;
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          rating_key: "rk-watch",
          container: "mkv",
          duration_s: 5400,
          file: {
            name: "Example Film (1999).mkv",
            path: "/media/movies/Example Film (1999)/Example Film (1999).mkv",
            size_bytes: 23_400_000_000,
            bitrate_bps: 34_052_000,
            format_name: "matroska,webm",
          },
          streams: [
            { index: 0, codec_type: "video", codec: "h264", width: 1920, height: 1080, frame_rate: 23.976, chroma: "4:2:0", bit_depth: 8, profile: "High", level: "41" },
            { index: 1, codec_type: "audio", codec: "pcm_s24le", language: "eng", channels: 1, channel_layout: "mono", sample_rate: 48000 },
            { index: 2, codec_type: "subtitle", codec: "subrip", language: "eng", subtitle_kind: "text" },
          ],
        }),
      });
    });
    await openWatch(page);
    await page.getByTestId("library-osd-more").click();
    await page.getByTestId("pl-media-info-open").click();
    const panel = page.getByTestId("pl-media-info");
    await expect(panel).toBeVisible();
    await expect(page.getByTestId("pl-media-info-file")).toContainText("Example Film (1999).mkv");
    await expect(page.getByTestId("pl-media-info-file")).toContainText("34.1 Mbps");
    await expect(panel).toContainText("23.976 fps");
    await expect(panel).toContainText("48.0 kHz");
    await expect(page.getByTestId("pl-media-info-live")).toContainText("Buffer ahead");
    expect(detailsCalls).toBe(1);
    await page.getByTestId("pl-media-info-close").click();
    await expect(panel).toHaveCount(0);
  });

  test("members get no Media info item", async ({ page }) => {
    await stubWatch(page);
    await openWatch(page);
    await page.getByTestId("library-osd-more").click();
    await expect(page.getByTestId("library-osd-menu")).toBeVisible();
    await expect(page.getByTestId("pl-media-info-open")).toHaveCount(0);
  });

  test("a panel keeps the controls up; Esc closes the panel first", async ({ page }) => {
    await stubWatch(page);
    await page.goto("/chat");
    await openWatch(page);
    await page.getByTestId("pl-settings").click();
    await expect(page.getByTestId("pl-settings-menu")).toBeVisible();
    await expect(page.getByTestId("library-player-osd")).toHaveClass(/is-visible/);
    await page.getByTestId("library-player").focus();
    await page.keyboard.press("Escape");
    await expect(page.getByTestId("pl-settings-menu")).toHaveCount(0);
    await expect(page).toHaveURL(/\/watch\/rk-watch/);
    await page.keyboard.press("Escape");
    await expect(page).toHaveURL(/\/chat/);
  });

  test("keys: 2 toggles 2×, > and < step speed, → skips 10 s", async ({ page }) => {
    await stubWatch(page);
    await openWatch(page);
    await page.getByTestId("library-player").focus();
    await page.keyboard.press("2");
    await expect(page.getByTestId("pl-speed-chip")).toHaveText("2×");
    await page.keyboard.press("2");
    await expect(page.getByTestId("pl-speed-chip")).toHaveCount(0);
    await page.keyboard.press("Shift+Period");
    await expect(page.getByTestId("pl-speed-chip")).toHaveText("1.25×");
    await page.keyboard.press("Shift+Comma");
    await expect(page.getByTestId("pl-speed-chip")).toHaveCount(0);
    expect(await page.evaluate(() => document.querySelector("video")?.playbackRate)).toBe(1);
  });

  test("holding Shift plays at 2× and release restores; Shift+→ never blips", async ({ page }) => {
    await stubWatch(page);
    await openWatch(page);
    await fakePlaying(page);
    await page.getByTestId("library-player").focus();

    await page.keyboard.down("Shift");
    await page.keyboard.press("ArrowRight");
    await page.waitForTimeout(400);
    await expect(page.getByTestId("pl-speed-chip")).toHaveCount(0);
    await page.keyboard.up("Shift");

    await page.keyboard.down("Shift");
    await expect(page.getByTestId("pl-speed-chip")).toHaveText("2×");
    expect(await page.evaluate(() => document.querySelector("video")?.playbackRate)).toBe(2);
    await page.keyboard.up("Shift");
    await expect(page.getByTestId("pl-speed-chip")).toHaveCount(0);
    expect(await page.evaluate(() => document.querySelector("video")?.playbackRate)).toBe(1);
  });

  test("double-click at the right edge skips 30 s with a flash", async ({ page }) => {
    await stubWatch(page);
    await openWatch(page);
    const box = await page.getByTestId("library-player").boundingBox();
    await page.mouse.dblclick(box!.x + box!.width * 0.85, box!.y + box!.height * 0.4);
    await expect(page.getByTestId("pl-skip-flash")).toContainText("forward_30");
  });

  test("episode near its end: Next episode pill and Up next card; Watch credits cancels", async ({ page }) => {
    await stubWatch(page, {
      media_type: "episode",
      next_episode: { rating_key: "rk-next", title: "[Next episode]", season: 2, episode: 6 },
    });
    await openWatch(page);
    await fakeClock(page, 3585);
    await expect(page.getByTestId("pl-kicker")).toHaveText("[Show title]");
    await expect(page.getByTestId("pl-title")).toHaveText("S2 E5 · [Episode title]");
    const card = page.getByTestId("pl-up-next");
    await expect(card).toBeVisible();
    await expect(card).toContainText("Up next · S2 · E6");
    await expect(card).toContainText("[Next episode]");
    await expect(page.locator(".library-watch")).toHaveAttribute("data-up-next", "card");
    await expect(page.getByTestId("pl-next-episode")).toBeVisible();
    await page.getByTestId("pl-watch-credits").click();
    await expect(card).toHaveCount(0);
    await fakeClock(page, 3590);
    await page.waitForTimeout(1200);
    await expect(page).toHaveURL(/\/watch\/rk-watch/);
  });

  test("Play now opens the next episode with one session", async ({ page }) => {
    await stubWatch(page, {
      media_type: "episode",
      next_episode: { rating_key: "rk-next", title: "[Next episode]", season: 2, episode: 6 },
    });
    const starts: string[] = [];
    const stops: string[] = [];
    page.on("request", (req) => {
      const path = new URL(req.url()).pathname;
      if (req.method() !== "POST") return;
      if (path.endsWith("/start")) starts.push(path);
      if (path.endsWith("/stop")) stops.push(path);
    });
    await openWatch(page);
    await fakeClock(page, 3585);
    await page.getByTestId("pl-play-now").click();
    await expect(page).toHaveURL(/\/watch\/rk-next/);
    await expect.poll(() => starts.length).toBe(2);
    await expect.poll(() => stops.length).toBe(1);
  });

  test("Back after the next episode started leaves the player", async ({ page }) => {
    await stubWatch(page, {
      media_type: "episode",
      next_episode: { rating_key: "rk-next", title: "[Next episode]", season: 2, episode: 6 },
    });
    const starts: string[] = [];
    page.on("request", (req) => {
      if (req.method() === "POST" && new URL(req.url()).pathname.endsWith("/start")) starts.push(req.url());
    });
    await page.goto("/chat");
    await openWatch(page);
    await fakeClock(page, 3585);
    await page.getByTestId("pl-play-now").click();
    await expect(page).toHaveURL(/\/watch\/rk-next/);
    await expect.poll(() => starts.length).toBe(2);
    await page.goBack();
    await expect(page).toHaveURL(/\/chat/);
    await expect(page.getByTestId("library-player")).toHaveCount(0);
    expect(starts).toHaveLength(2);
  });

  test("leaving while the server is still answering opens no session", async ({ page }) => {
    await stubWatch(page);
    const starts: string[] = [];
    page.on("request", (req) => {
      if (req.method() === "POST" && new URL(req.url()).pathname.endsWith("/start")) starts.push(req.url());
    });
    await page.goto("/chat");
    await expect(page.locator("main").first()).toBeVisible();
    let answer = () => {};
    const slow = new Promise<void>((resolve) => {
      answer = resolve;
    });
    let asked = 0;
    await page.route("**/api/features", async (route) => {
      asked += 1;
      await slow;
      await route.fallback();
    });
    await page.evaluate(() => {
      window.history.pushState({}, "", "/watch/rk-watch");
      window.dispatchEvent(new PopStateEvent("popstate"));
    });
    await expect(page.getByTestId("library-player")).toBeVisible();
    await expect.poll(() => asked).toBeGreaterThan(0);
    await page.goBack();
    await expect(page.getByTestId("library-player")).toHaveCount(0);
    answer();
    await page.waitForTimeout(1000);
    expect(starts).toHaveLength(0);
  });

  test("the countdown plays the next episode on its own", async ({ page }) => {
    await stubWatch(page, {
      media_type: "episode",
      next_episode: { rating_key: "rk-next", title: "[Next episode]", season: 2, episode: 6 },
    });
    await openWatch(page);
    await fakeClock(page, 3585);
    await expect(page.getByTestId("pl-up-next-count")).toBeVisible();
    await expect(page).toHaveURL(/\/watch\/rk-next/, { timeout: 12_000 });
  });

  test("the ? sheet lists the Player keys", async ({ page }) => {
    await stubWatch(page);
    await page.goto("/chat");
    await expect(page.getByTestId("composer-input")).toBeVisible();
    await page.evaluate(() => (document.activeElement as HTMLElement | null)?.blur());
    await page.keyboard.press("?");
    await expect(page.getByTestId("keyboard-help-player")).toContainText("Hold Shift");
  });
});
