/**
 * SELECT ≠ TUNE: first activation focuses; Watch tunes.
 * Mocked e2e on :8799 — does not touch the maintainer host :8788/:8790.
 */
import { expect, test } from "@playwright/test";
import {
  mockCuratorApis,
  mockFeatures,
  mockLiveChannelsHousehold,
  resetMockCertifications,
} from "./fixtures/api-mocks";

test.describe("Live Guide select ≠ tune", () => {
  test.use({ viewport: { width: 1024, height: 768 } });

  test.beforeEach(async ({ page }) => {
    resetMockCertifications();
    await mockCuratorApis(page);
    await mockFeatures(page, { live_channels_enabled: true, live_channels_ready: true });
    await mockLiveChannelsHousehold(page, { enabled: true, ready: true });
  });

  test("first cell click focuses without leaving guide; Watch tunes", async ({ page }) => {
    await page.goto("/live?mode=guide");
    const guide = page.getByTestId("live-guide");
    await expect(guide).toBeVisible({ timeout: 20_000 });
    // Tuner strip stays hidden when no antenna tuner telemetry is present.
    await expect(page.getByTestId("live-tuner-strip")).toHaveCount(0);

    const cell = page.getByTestId("live-guide-cell").first();
    await expect(cell).toBeVisible();
    await cell.click();

    // Still on guide — selecting must not auto-tune.
    await expect(page.getByTestId("live-page")).toHaveAttribute("data-mode", "guide");
    await expect(cell).toHaveClass(/is-focused/);

    const watch = page.getByTestId("live-guide-preview-watch");
    await expect(watch).toBeVisible({ timeout: 5_000 });
    await watch.click();
    await expect(page.getByTestId("live-page")).toHaveAttribute("data-mode", "watch", {
      timeout: 10_000,
    });
  });

  test("Guide-from-Watch keeps the same video and allows preview unmute", async ({ page }) => {
    await page.goto("/live?mode=guide");
    const guide = page.getByTestId("live-guide");
    await expect(guide).toBeVisible({ timeout: 20_000 });

    await page.getByTestId("live-guide-preview-watch").click();
    await expect(page.getByTestId("live-page")).toHaveAttribute("data-mode", "watch", {
      timeout: 10_000,
    });

    const video = page.getByTestId("live-player-video");
    await expect(video).toBeAttached({ timeout: 15_000 });
    const videoId = await video.evaluate((el) => {
      const mark = `v-${Date.now()}`;
      (el as HTMLElement).dataset.e2eVideo = mark;
      return mark;
    });

    await page.getByTestId("live-mode-guide").click();
    const livePage = page.getByTestId("live-page");
    await expect(livePage).toHaveAttribute("data-mode", "guide");
    await expect(livePage).toHaveAttribute("data-guide-watching", "true");
    await expect(page.getByTestId("live-player-slot")).toHaveAttribute("data-preview", "true");

    const previewVideo = page.getByTestId("live-player-video");
    await expect(previewVideo).toHaveAttribute("data-e2e-video", videoId);
    await expect(previewVideo).toHaveJSProperty("muted", true);

    const muteBtn = page.getByTestId("live-preview-mute");
    await expect(muteBtn).toBeVisible();
    await muteBtn.click();
    await expect(previewVideo).toHaveJSProperty("muted", false);
    await expect(muteBtn).toHaveAttribute("aria-pressed", "true");

    await page.getByTestId("live-guide-preview-back").click();
    await expect(livePage).toHaveAttribute("data-mode", "watch");
    await expect(page.getByTestId("live-player-video")).toHaveAttribute("data-e2e-video", videoId);
    await expect(page.getByTestId("live-player-slot")).not.toHaveAttribute("data-preview", "true");
  });
});
