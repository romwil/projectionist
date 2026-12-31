import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import {
  mockAuthMe,
  mockCuratorApis,
  resetMockCertifications,
  setMockAccountUser,
} from "./fixtures/api-mocks";

/**
 * Watch Item 11 Part 1 — Subtitle timing in 0.1 s steps:
 *  - 0.1 s +/- clicks without float drift, plus Reset
 *  - Keyboard Enter/Space single step on focused buttons
 *  - Hold-to-repeat (400 ms delay, 80 ms interval) stopping cleanly on pointerup/pointerleave
 *  - Keyboard [ / ] while Audio & subtitles panel is open (and ignored when closed or typing)
 *  - Per-member, per-title persistence across reload, title switch, and member switch
 *  - WCAG 2 A/AA axe-core audit in lights_down and lights_up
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

00:00:01.000 --> 00:00:05.000
Sample caption line
`;

type StubOptions = {
  userId?: string;
  displayName?: string;
  theme?: "lights_down" | "lights_up";
  keepAccount?: boolean;
};

async function stubWatchWithSubtitles(page: Page, opts: StubOptions = {}) {
  if (!opts.keepAccount) resetMockCertifications();
  await mockCuratorApis(page);
  const userId = opts.userId ?? "u-member";
  const displayName = opts.displayName ?? "Sam";
  const theme = opts.theme ?? "lights_down";
  const user = {
    id: userId,
    display_name: displayName,
    role: "member",
    ui_theme: theme,
  };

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
  setMockAccountUser(userId);
  await mockAuthMe(page, user);
  await page.route("**/api/library/items/*/subtitles", (route) => {
    const url = new URL(route.request().url());
    const match = url.pathname.match(/\/api\/library\/items\/([^/]+)\/subtitles$/);
    const key = match ? match[1] : "rk-watch";
    return route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        ok: true,
        preferred_languages: ["en"],
        title_language: "en",
        household_language: "en",
        streams: [
          {
            id: "9001",
            label: "English (SRT)",
            language: "English",
            language_code: "eng",
            format: "srt",
            proxy_url: `/api/library/items/${key}/subtitles/9001/file`,
            renderable: true,
          },
        ],
      }),
    });
  });
  await page.route("**/api/library/items/*/subtitles/*/file", (route) =>
    route.fulfill({
      status: 200,
      contentType: "text/vtt; charset=utf-8",
      body: FIXTURE_VTT,
    }),
  );
  await page.route("**/api/library/playback/**", async (route) => {
    const req = route.request();
    const url = new URL(req.url());
    if (req.method() === "POST" && url.pathname.endsWith("/start")) {
      let body: Record<string, unknown> = {};
      try {
        body = JSON.parse(req.postData() || "{}");
      } catch {
        body = {};
      }
      const key = String(body.rating_key || "rk-watch");
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          session_id: `sess-${key}`,
          stream_url: `/api/library/playback/sess-${key}/index.m3u8`,
          duration_ms: 3_600_000,
          view_offset_ms: 0,
          title: key === "rk-other" ? "[Other movie]" : "[Movie title]",
          year: 1949,
          show_title: "",
          season: null,
          episode: null,
          media_type: "movie",
          can_resume: false,
          next_episode: null,
          poster_url: "",
          rating_key: key,
          plex_watch_url: `https://app.plex.tv/desktop/#!/server/mock/details?key=%2Flibrary%2Fmetadata%2F${key}`,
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

async function openWatchWithSubtitleSelected(page: Page, path = "/watch/rk-watch") {
  await page.setViewportSize({ width: 1440, height: 810 });
  await page.goto(path);
  await expect(page.getByTestId("library-player")).toBeVisible();
  // The stubbed 0-byte HLS fixture never decodes a real frame; mark picture on
  // so WarmupScreen (WARMUP_AFTER_MS = 800ms) does not mount over the subtitle
  // panel mid-hold on slower runners and dispatch pointerleave.
  await page.evaluate(() => {
    const video = document.querySelector("video");
    if (!video) return;
    Object.defineProperty(video, "videoWidth", { configurable: true, get: () => 1280 });
    Object.defineProperty(video, "videoHeight", { configurable: true, get: () => 720 });
    video.dispatchEvent(new Event("timeupdate"));
  });
  await page.getByTestId("library-cc").click();
  await expect(page.getByTestId("library-cc-picker")).toBeVisible();
  await page.getByTestId("library-cc-picker-track").first().click();
  await expect(page.getByTestId("library-cc-picker-sync")).toBeVisible();
  await expect(page.getByText("Loading subtitles…")).toHaveCount(0);
}

function parseDisplayedDelay(text: string): number {
  const cleaned = text.replace(/\u2212/g, "-").replace(/s$/i, "").trim();
  return Number(cleaned);
}

test.describe("Watch subtitle timing (0.1 s steps)", () => {
  test("clicks step by 0.1 s with no float drift, keyboard Enter/Space steps once, and Reset clears storage", async ({
    page,
  }) => {
    await stubWatchWithSubtitles(page);
    await openWatchWithSubtitleSelected(page);

    const value = page.getByTestId("pl-sync-value");
    const earlier = page.getByTestId("library-cc-picker-sync-earlier");
    const later = page.getByTestId("library-cc-picker-sync-later");
    const reset = page.getByTestId("pl-sync-reset");

    await expect(value).toHaveText("0.0 s");
    await expect(reset).toBeDisabled();

    // Three + clicks must land cleanly on +0.3 s (no 0.30000000000000004).
    await later.click();
    await expect(value).toHaveText("+0.1 s");
    await later.click();
    await expect(value).toHaveText("+0.2 s");
    await later.click();
    await expect(value).toHaveText("+0.3 s");
    await expect(reset).toBeEnabled();

    // Minus steps back cleanly through 0.0 s into negative.
    await earlier.click();
    await expect(value).toHaveText("+0.2 s");
    await earlier.click();
    await earlier.click();
    await expect(value).toHaveText("0.0 s");
    await earlier.click();
    await expect(value).toHaveText("−0.1 s");

    // Keyboard activation (Enter & Space) performs one clean 0.1 s step without double-firing.
    await later.focus();
    await page.keyboard.press("Enter");
    await expect(value).toHaveText("0.0 s");
    await page.keyboard.press("Space");
    await expect(value).toHaveText("+0.1 s");

    // Reset returns to 0.0 s and removes the stored entry cleanly.
    await expect
      .poll(async () =>
        page.evaluate(async () => {
          const payload = await fetch("/api/me/title-prefs/rk-watch").then((response) => response.json());
          return payload?.subtitle_delay_s;
        }),
      )
      .toBe(0.1);

    await reset.click();
    await expect(value).toHaveText("0.0 s");
    await expect(reset).toBeDisabled();
    await expect
      .poll(async () =>
        page.evaluate(async () => {
          const payload = await fetch("/api/me/title-prefs/rk-watch").then((response) => response.json());
          return payload?.subtitle_delay_s;
        }),
      )
      .toBe(0);
  });

  test("holding pointerdown on + advances multiple 0.1 s steps and stops cleanly on pointerup", async ({
    page,
  }) => {
    await stubWatchWithSubtitles(page);
    await openWatchWithSubtitleSelected(page);

    const value = page.getByTestId("pl-sync-value");
    const later = page.getByTestId("library-cc-picker-sync-later");
    await later.hover();
    await page.mouse.down();
    await expect
      .poll(async () => parseDisplayedDelay((await value.textContent()) || ""), { timeout: 3000 })
      .toBeGreaterThanOrEqual(0.3);
    await page.mouse.up();

    const afterReleaseText = (await value.textContent()) || "";
    const afterRelease = parseDisplayedDelay(afterReleaseText);
    expect(afterRelease).toBeGreaterThanOrEqual(0.3);
    expect(afterReleaseText).toMatch(/^\+\d+\.\d s$/);

    // Must stop cleanly after pointerup — no drift after waiting 300 ms more.
    await page.waitForTimeout(300);
    await expect(value).toHaveText(afterReleaseText);
  });

  test("holding pointerdown stops cleanly on pointerleave", async ({ page }) => {
    await stubWatchWithSubtitles(page);
    await openWatchWithSubtitleSelected(page);

    const value = page.getByTestId("pl-sync-value");
    const earlier = page.getByTestId("library-cc-picker-sync-earlier");
    await earlier.hover();
    const box = await earlier.boundingBox();
    expect(box).not.toBeNull();

    await page.mouse.down();
    await expect
      .poll(async () => parseDisplayedDelay((await value.textContent()) || ""), { timeout: 3000 })
      .toBeLessThanOrEqual(-0.2);
    // Drag off the button while still holding mouse button down.
    await page.mouse.move(box!.x - 60, box!.y - 60);
    const onLeaveText = (await value.textContent()) || "";
    expect(parseDisplayedDelay(onLeaveText)).toBeLessThanOrEqual(-0.2);

    await page.waitForTimeout(300);
    await expect(value).toHaveText(onLeaveText);
    await page.mouse.up();
  });

  test("[ and ] adjust timing by ±0.1 s only while Audio & subtitles panel is open and not typing", async ({
    page,
  }) => {
    await stubWatchWithSubtitles(page);
    await openWatchWithSubtitleSelected(page);

    const value = page.getByTestId("pl-sync-value");
    await page.getByTestId("library-player").focus();

    // Panel open: ] adds +0.1 s, [ subtracts 0.1 s.
    await page.keyboard.press("]");
    await expect(value).toHaveText("+0.1 s");
    await page.keyboard.press("]");
    await expect(value).toHaveText("+0.2 s");
    await page.keyboard.press("[");
    await expect(value).toHaveText("+0.1 s");

    // Editable input inside the page must block [ / ].
    await page.evaluate(() => {
      const input = document.createElement("input");
      input.setAttribute("data-testid", "temp-typing-input");
      document.body.appendChild(input);
      input.focus();
    });
    await page.keyboard.press("]");
    await page.keyboard.press("[");
    await expect(value).toHaveText("+0.1 s");
    await page.evaluate(() => {
      document.querySelector('[data-testid="temp-typing-input"]')?.remove();
    });

    // Close Audio & subtitles panel: [ and ] must NOT shift delay.
    await page.getByTestId("pl-subs-close").click();
    await expect(page.getByTestId("library-cc-picker")).toHaveCount(0);
    await page.getByTestId("library-player").focus();
    await page.keyboard.press("]");
    await page.keyboard.press("]");
    await page.keyboard.press("[");

    // Reopen panel: offset is still +0.1 s.
    await page.getByTestId("library-cc").click();
    await expect(value).toHaveText("+0.1 s");
  });

  test("remembers timing per member per title across reload, different title, and member switch", async ({
    page,
  }) => {
    await stubWatchWithSubtitles(page, { userId: "u-member", displayName: "Sam" });
    await openWatchWithSubtitleSelected(page, "/watch/rk-watch");

    const value = page.getByTestId("pl-sync-value");
    await page.getByTestId("library-cc-picker-sync-later").click();
    await page.getByTestId("library-cc-picker-sync-later").click();
    await expect(value).toHaveText("+0.2 s");

    // Reload same title as same member -> restored to +0.2 s.
    await page.reload();
    await expect(page.getByTestId("library-player")).toBeVisible();
    await page.getByTestId("library-cc").click();
    await page.getByTestId("library-cc-picker-track").first().click();
    await expect(value).toHaveText("+0.2 s");

    // Open a different title -> starts at 0.0 s.
    await openWatchWithSubtitleSelected(page, "/watch/rk-other");
    await expect(value).toHaveText("0.0 s");

    // Switch member on the original title -> starts at 0.0 s (no leak from u-member).
    await page.unrouteAll({ behavior: "ignoreErrors" });
    await stubWatchWithSubtitles(page, { userId: "u-other", displayName: "Alex", keepAccount: true });
    await openWatchWithSubtitleSelected(page, "/watch/rk-watch");
    await expect(value).toHaveText("0.0 s");

    // Set a distinct value for u-other, then switch back to u-member -> still +0.2 s.
    await page.getByTestId("library-cc-picker-sync-earlier").click();
    await expect(value).toHaveText("−0.1 s");

    await page.unrouteAll({ behavior: "ignoreErrors" });
    await stubWatchWithSubtitles(page, { userId: "u-member", displayName: "Sam", keepAccount: true });
    await openWatchWithSubtitleSelected(page, "/watch/rk-watch");
    await expect(value).toHaveText("+0.2 s");
  });

  test("? keyboard shortcuts dialog lists [ / ] subtitle timing", async ({ page }) => {
    await stubWatchWithSubtitles(page);
    await page.goto("/chat");
    await expect(page.getByTestId("composer-input")).toBeVisible();
    await page.evaluate(() => (document.activeElement as HTMLElement | null)?.blur());
    await page.keyboard.press("?");
    await expect(page.getByTestId("keyboard-help-player")).toContainText("Subtitle timing");
    await expect(page.getByTestId("keyboard-help-player")).toContainText("[");
    await expect(page.getByTestId("keyboard-help-player")).toContainText("]");
  });

  for (const theme of [
    { pref: "lights_down" as const, attr: "lights-down" },
    { pref: "lights_up" as const, attr: "lights-up" },
  ]) {
    test(`passes axe-core WCAG 2 A/AA audit on Audio & subtitles timing panel in ${theme.pref}`, async ({
      page,
    }) => {
      await page.emulateMedia({ reducedMotion: "reduce" });
      await stubWatchWithSubtitles(page, { theme: theme.pref });
      await openWatchWithSubtitleSelected(page);
      await expect(page.locator("html")).toHaveAttribute("data-theme", theme.attr);
      await page.getByTestId("library-cc-picker-sync-later").click();
      await expect(page.getByTestId("pl-sync-value")).toHaveText("+0.1 s");

      const results = await new AxeBuilder({ page })
        .include('[data-testid="library-cc-picker"]')
        .withTags(["wcag2a", "wcag2aa"])
        .analyze();
      expect(results.violations, JSON.stringify(results.violations, null, 2)).toEqual([]);
    });
  }
});
