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
    await mockFeatures(page, {
      live_channels_enabled: true,
      live_channels_ready: true,
    });
    await mockLiveChannelsHousehold(page, { enabled: true, ready: true });
  });

  test("first cell click focuses without leaving guide; Watch tunes", async ({
    page,
  }) => {
    await page.goto("/live?mode=guide");
    const guide = page.getByTestId("live-guide");
    await expect(guide).toBeVisible({ timeout: 20_000 });
    // Tuner strip stays hidden when no antenna tuner telemetry is present.
    await expect(page.getByTestId("live-tuner-strip")).toHaveCount(0);

    const cell = page.getByTestId("live-guide-cell").first();
    await expect(cell).toBeVisible();
    await cell.click();

    // Still on guide — selecting must not auto-tune.
    await expect(page.getByTestId("live-page")).toHaveAttribute(
      "data-mode",
      "guide",
    );
    await expect(cell).toHaveClass(/is-focused/);

    const watch = page.getByTestId("live-guide-preview-watch");
    await expect(watch).toBeVisible({ timeout: 5_000 });
    await watch.click();
    await expect(page.getByTestId("live-page")).toHaveAttribute(
      "data-mode",
      "watch",
      {
        timeout: 10_000,
      },
    );
  });

  test("Guide-from-Watch keeps the same video and its sound, and the button mutes it", async ({
    page,
  }) => {
    await page.goto("/live?mode=guide");
    const guide = page.getByTestId("live-guide");
    await expect(guide).toBeVisible({ timeout: 20_000 });

    await page.getByTestId("live-guide-preview-watch").click();
    await expect(page.getByTestId("live-page")).toHaveAttribute(
      "data-mode",
      "watch",
      {
        timeout: 10_000,
      },
    );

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
    await expect(page.getByTestId("live-player-slot")).toHaveAttribute(
      "data-preview",
      "true",
    );

    const previewVideo = page.getByTestId("live-player-video");
    await expect(previewVideo).toHaveAttribute("data-e2e-video", videoId);
    await expect(previewVideo).toHaveJSProperty("muted", false);

    const muteBtn = page.getByTestId("live-preview-mute");
    await expect(muteBtn).toBeVisible();
    await expect(muteBtn).toHaveAttribute("aria-pressed", "true");
    await muteBtn.click();
    await expect(previewVideo).toHaveJSProperty("muted", true);
    await expect(muteBtn).toHaveAttribute("aria-pressed", "false");

    await page.getByTestId("live-guide-preview-back").click();
    await expect(livePage).toHaveAttribute("data-mode", "watch");
    await expect(page.getByTestId("live-player-video")).toHaveAttribute(
      "data-e2e-video",
      videoId,
    );
    await expect(page.getByTestId("live-player-slot")).not.toHaveAttribute(
      "data-preview",
      "true",
    );
    // One setting: muted in the guide is muted full screen, and M turns it back on for both.
    await expect(page.getByTestId("live-player-video")).toHaveJSProperty("muted", true);
    await page.getByTestId("live-player").focus();
    await page.keyboard.press("m");
    await expect(page.getByTestId("live-player-video")).toHaveJSProperty("muted", false);
  });

  test("hover does not swap top pane, future mini-detail shows Tune + times, and station header tunes", async ({
    page,
  }) => {
    const now = Math.floor(Date.now() / 1000);
    const t0 = Math.floor(now / 1800) * 1800;
    await page.route("**/api/live-channels/guide**", async (route) => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          enabled: true,
          ready: true,
          generated_at: now,
          window_seconds: 6 * 3600,
          channels: [
            {
              id: "ch-101",
              name: "Sci-Fi",
              number: 101,
              programs: [
                { title: "Solaris", start: t0 - 600, stop: t0 + 3000 },
                { title: "Future Odyssey", start: t0 + 3000, stop: t0 + 7200 },
              ],
            },
            {
              id: "ch-102",
              name: "Noir",
              number: 102,
              programs: [
                { title: "The Third Man", start: t0 - 600, stop: t0 + 3000 },
              ],
            },
          ],
        }),
      });
    });

    await page.goto("/live?mode=guide");
    await expect(page.getByTestId("live-guide")).toBeVisible({
      timeout: 20_000,
    });
    const previewTitle = page.locator(".live-guide-preview-title");
    await expect(previewTitle).toContainText("Solaris");

    // Hovering another show must NOT change the top detail pane.
    const noirCell = page
      .getByTestId("live-guide-cell")
      .filter({ hasText: "The Third Man" });
    await noirCell.hover();
    await page.waitForTimeout(300);
    await expect(previewTitle).toContainText("Solaris");

    // Opening mini detail on a future show shows "Tune" (not "Watch") + start/end time range.
    const futureCell = page
      .getByTestId("live-guide-cell")
      .filter({ hasText: "Future Odyssey" });
    await futureCell.click();
    await page.keyboard.press("i");
    const sheet = page.getByTestId("live-program-sheet");
    await expect(sheet).toBeVisible();
    await expect(page.getByTestId("live-program-sheet-watch")).toHaveText(
      "Tune",
    );
    await expect(page.getByTestId("live-program-sheet-time")).toContainText(
      "–",
    );
    await page.keyboard.press("Escape");
    await expect(sheet).toHaveCount(0);

    // Clicking a channel header on the left tunes directly to that channel.
    const noirStation = page
      .getByTestId("live-guide-station")
      .filter({ hasText: "Noir" });
    await noirStation.click();
    await expect(page.getByTestId("live-page")).toHaveAttribute(
      "data-mode",
      "watch",
      {
        timeout: 10_000,
      },
    );
  });

  test("a Live Studio airing says why it's on and the curator expands it", async ({
    page,
  }) => {
    const now = Math.floor(Date.now() / 1000);
    const t0 = Math.floor(now / 1800) * 1800;
    const asked: string[] = [];
    await page.route("**/api/live-channels/guide**", async (route) => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          enabled: true,
          ready: true,
          generated_at: now,
          window_seconds: 6 * 3600,
          channels: [
            {
              id: "ch-201",
              name: "Example Studio",
              number: 201,
              programs: [
                {
                  title: "Example Film",
                  start: t0 - 600,
                  stop: t0 + 3000,
                  why: "Friday feature",
                  airing_id: "air-1",
                  special: true,
                },
              ],
            },
          ],
        }),
      });
    });
    await page.route(
      "**/api/live-studio/channels/*/airings/*/why",
      async (route) => {
        asked.push(new URL(route.request().url()).pathname);
        await route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify({
            airing_id: "air-1",
            why: "Friday feature",
            because:
              "Airing because Fridays here end on a film made for the big screen.",
            by: "curator",
          }),
        });
      },
    );
    await page.goto("/live?mode=guide");
    await expect(page.getByTestId("live-guide")).toBeVisible({
      timeout: 20_000,
    });
    await expect(page.getByTestId("live-guide-cell-special")).toHaveCount(1);
    const preview = page.getByTestId("live-program-sheet-why");
    await expect(preview).toContainText("Friday feature");
    await preview.getByTestId("live-program-sheet-ask-why").click();
    await expect(page.getByTestId("live-program-sheet-because")).toHaveText(
      "Airing because Fridays here end on a film made for the big screen.",
    );
    expect(asked).toEqual([
      "/api/live-studio/channels/ch-201/airings/air-1/why",
    ]);
  });
});
