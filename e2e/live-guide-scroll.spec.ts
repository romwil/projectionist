import { expect, test, type Route } from "@playwright/test";
import {
  mockCuratorApis,
  mockFeatures,
  mockLiveChannelsHousehold,
  resetMockCertifications,
} from "./fixtures/api-mocks";

/**
 * A guide taller than the window must not trap a trackpad: scrolling up over
 * the grid reaches the grid's top, then the page's top.
 */
test.describe("Live Guide scroll (mocked)", () => {
  test.beforeEach(async ({ page }) => {
    resetMockCertifications();
    await mockCuratorApis(page);
    await mockFeatures(page, { live_channels_enabled: true, live_channels_ready: true });
    await mockLiveChannelsHousehold(page, { enabled: true, ready: true });
  });

  test("scrolling a full guide keeps preview and time headers sticky, and wheel up returns to top", async ({ page }) => {
    const now = Math.floor(Date.now() / 1000);
    const t0 = Math.floor(now / 1800) * 1800;
    const channels = Array.from({ length: 30 }, (_, i) => ({
      id: `c${100 + i}`,
      name: `Station ${i + 1}`,
      number: 100 + i,
      programs: [
        { title: `Programme ${i + 1}A`, start: t0 - 600, stop: t0 + 3600 },
        { title: `Programme ${i + 1}B`, start: t0 + 3600, stop: t0 + 7200 },
      ],
    }));
    await page.route("**/api/live-channels/guide**", async (route: Route) => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ enabled: true, ready: true, generated_at: now, window_seconds: 6 * 3600, channels }),
      });
    });
    await page.setViewportSize({ width: 1280, height: 800 });
    await page.goto("/live?mode=guide");
    const scroller = page.locator(".live-guide-scroll");
    const preview = page.locator(".live-guide-preview");
    const timeline = page.locator(".live-guide-timeline");
    const corner = page.locator(".live-guide-rail-corner");
    await expect(scroller).toBeVisible({ timeout: 15_000 });
    await expect(preview).toBeVisible();
    await expect(timeline).toBeVisible();

    const previewBefore = (await preview.boundingBox())!;
    const timelineBefore = (await timeline.boundingBox())!;
    const cornerBefore = (await corner.boundingBox())!;

    // Scroll the grid vertically deep into the 30-channel lineup.
    await scroller.evaluate((el) => {
      el.scrollTop = 700;
    });
    await expect.poll(() => scroller.evaluate((el) => el.scrollTop)).toBeGreaterThan(500);

    // The page itself never scrolls, and preview + time headers stay pinned on screen.
    expect(await page.evaluate(() => window.scrollY)).toBe(0);
    const previewAfter = (await preview.boundingBox())!;
    const timelineAfter = (await timeline.boundingBox())!;
    const cornerAfter = (await corner.boundingBox())!;
    expect(Math.abs(previewAfter.y - previewBefore.y)).toBeLessThanOrEqual(2);
    expect(Math.abs(timelineAfter.y - timelineBefore.y)).toBeLessThanOrEqual(2);
    expect(Math.abs(cornerAfter.y - cornerBefore.y)).toBeLessThanOrEqual(2);

    // A trackpad swipe with slight sideways wobble still wheels cleanly back to row 0.
    const box = (await scroller.boundingBox())!;
    await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
    for (let i = 0; i < 40; i += 1) await page.mouse.wheel(i % 2 ? 4 : -4, -300);

    await expect
      .poll(() =>
        page.evaluate(() => {
          const grid = document.querySelector(".live-guide-scroll") as HTMLElement;
          return { grid: grid.scrollTop, page: window.scrollY };
        }),
      )
      .toEqual({ grid: 0, page: 0 });
  });
});
