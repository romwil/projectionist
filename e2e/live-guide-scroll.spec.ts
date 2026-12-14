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

  test("wheel scrolling up over a full guide gets back to the top of the page", async ({ page }) => {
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
    await expect(scroller).toBeVisible({ timeout: 15_000 });

    const box = (await scroller.boundingBox())!;
    await page.mouse.move(box.x + box.width / 2, Math.min(box.y + box.height / 2, 700));
    await page.evaluate(() => window.scrollTo(0, document.documentElement.scrollHeight));
    await expect.poll(() => page.evaluate(() => window.scrollY)).toBeGreaterThan(500);
    // A trackpad swipe is rarely pure vertical: a little sideways motion
    // latches the gesture onto the guide, which only scrolls sideways.
    for (let i = 0; i < 60; i += 1) await page.mouse.wheel(i % 2 ? 6 : -6, -300);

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
