/**
 * Opening Live shows "Tuning in" while the guide loads. "Not on the air yet" is
 * only for a household whose server has said Live is off.
 */
import { expect, test, type Page } from "@playwright/test";
import {
  mockCuratorApis,
  mockFeatures,
  mockLiveChannelsHousehold,
  resetMockCertifications,
} from "./fixtures/api-mocks";

const GUIDE = "**/api/live-channels/guide**";

/** Hold every guide answer until the returned function is called. */
async function holdGuide(page: Page): Promise<() => void> {
  let release = () => {};
  const held = new Promise<void>((resolve) => {
    release = resolve;
  });
  await page.route(GUIDE, async (route) => {
    await held;
    await route.fallback();
  });
  return release;
}

test.describe("Live while it loads", () => {
  test.beforeEach(async ({ page }) => {
    resetMockCertifications();
    await mockCuratorApis(page);
    await mockFeatures(page, { live_channels_enabled: true, live_channels_ready: true });
    await mockLiveChannelsHousehold(page, { enabled: true, ready: true });
  });

  test("shows Tuning in, then the guide, and never the off-air card", async ({ page }) => {
    const release = await holdGuide(page);
    await page.goto("/live?mode=guide");
    await expect(page.getByTestId("live-tuning-in")).toContainText("Tuning in");
    await expect(page.getByTestId("live-empty-disabled")).toHaveCount(0);
    release();
    await expect(page.getByTestId("live-guide")).toBeVisible();
    await expect(page.getByTestId("live-tuning-in")).toHaveCount(0);
  });

  test("a guide from earlier in the visit shows at once", async ({ page }) => {
    await page.goto("/live?mode=guide");
    await expect(page.getByTestId("live-guide-cell").first()).toBeVisible();
    const release = await holdGuide(page);
    await page.reload();
    await expect(page.getByTestId("live-guide-cell").first()).toBeVisible();
    await expect(page.getByTestId("live-tuning-in")).toHaveCount(0);
    release();
  });

  test("a household with Live off gets the card, after the server says so", async ({ page }) => {
    await page.route(GUIDE, (route) => route.fulfill({ json: { enabled: false, ready: false, channels: [] } }));
    const release = await holdGuide(page);
    await page.goto("/live");
    await expect(page.getByTestId("live-tuning-in")).toBeVisible();
    release();
    await expect(page.getByTestId("live-empty-disabled")).toBeVisible();
    await expect(page.getByTestId("live-tuning-in")).toHaveCount(0);
  });

  test("a failed load says so and can be tried again", async ({ page }) => {
    let fail = true;
    await page.route(GUIDE, (route) =>
      fail ? route.fulfill({ status: 500, json: { detail: "The guide broke." } }) : route.fallback(),
    );
    await page.goto("/live?mode=guide");
    await expect(page.getByTestId("live-guide-error")).toBeVisible();
    await expect(page.getByTestId("live-empty-disabled")).toHaveCount(0);
    fail = false;
    await page.getByTestId("live-guide-retry").click();
    await expect(page.getByTestId("live-guide-cell").first()).toBeVisible();
    await expect(page.getByTestId("live-guide-error")).toHaveCount(0);
  });
});
