/** Explore "See all" filters, the loading light, and the Live buttons on a phone. Mocked e2e. */
import { expect, test } from "@playwright/test";
import {
  mockCuratorApis,
  mockFeatures,
  mockLiveChannelsHousehold,
  resetMockCertifications,
} from "./fixtures/api-mocks";

const ITEMS = Array.from({ length: 45 }, (_, i) => ({
  id: i + 1,
  rating_key: String(9000 + i),
  title: `${i % 3 ? "Movie" : "Show"} ${i + 1}`,
  media_type: i % 3 ? "movie" : "show",
  year: 2001 + (i % 5),
  watch_state: "partial",
}));

test("a slow page flickers the lamp in the top bar's icon, and stops when it has loaded", async ({ page }) => {
  await mockCuratorApis(page);
  await mockFeatures(page, { user: { id: "owner-1", display_name: "Owner", role: "owner" } });
  let release = () => {};
  const held = new Promise<void>((resolve) => (release = resolve));
  await page.route("**/api/library/query**", async (route) => {
    await held;
    await route.fulfill({ json: { items: ITEMS, total: ITEMS.length } });
  });
  await page.goto("/library");
  const lamp = page.getByTestId("primary-topbar").locator(".fx-lamp");
  await expect(lamp).toHaveCSS("animation-name", "working-lamp");
  await page.emulateMedia({ reducedMotion: "reduce" });
  await expect(lamp).toHaveCSS("animation-name", "none");
  await expect(lamp).toHaveCSS("filter", /drop-shadow/);
  release();
  await expect(page.locator("html")).not.toHaveAttribute("data-working", "true");
});

test("Continue watching: Type filters the whole list and a slow load flickers the icon's lamp", async ({ page }) => {
  resetMockCertifications();
  await mockCuratorApis(page);
  await mockFeatures(page, { user: { id: "owner-1", display_name: "Owner", role: "owner" } });
  let release = () => {};
  const held = new Promise<void>((resolve) => (release = resolve));
  await page.route("**/api/library/feeds/continue-watching**", async (route) => {
    await held;
    await route.fulfill({ json: { items: ITEMS, total: ITEMS.length } });
  });
  await page.goto("/explore/section/continue-watching?view=list&offset=20");
  await expect(page.locator("html")).toHaveAttribute("data-working", "true");
  await expect(page.getByTestId("working-light").locator(".fx-lamp")).toHaveCSS(
    "animation-name",
    "working-lamp",
  );
  release();
  await expect(page.getByTestId("explore-section-page-summary")).toHaveText("Page 2 of 3 · 45 titles");
  await expect(page.locator("html")).not.toHaveAttribute("data-working", "true");

  await page.getByRole("combobox", { name: "Type" }).selectOption("show");
  await expect(page.getByTestId("explore-section-page-summary")).toHaveText("Page 1 of 1 · 15 titles");
  const results = page.getByTestId("explore-section-results");
  await expect(results.getByText(/^Show \d+$/)).toHaveCount(15);
  await expect(results.getByText(/^Movie \d+$/)).toHaveCount(0);

  // Switching the view keeps what was selected.
  await page.getByTestId("explore-section-select-all").click();
  await page.getByRole("button", { name: "Posters", exact: true }).click();
  await expect(page.getByTestId("explore-section-selection-summary")).toContainText("15 selected");

  const colours = await page
    .locator(".media-browse-view-toggle button")
    .evaluateAll((buttons) => buttons.map((button) => getComputedStyle(button).backgroundColor));
  expect(colours[0]).not.toBe(colours[1]);
});

for (const width of [360, 393, 430]) {
  test.describe(`Live Watch on a ${width} px phone`, () => {
    test.use({ viewport: { width, height: 780 }, hasTouch: true, isMobile: true });

    test("the buttons share one line above the tab bar", async ({ page }) => {
      resetMockCertifications();
      await mockCuratorApis(page);
      await mockFeatures(page, {
        live_channels_enabled: true,
        live_channels_ready: true,
        user: { id: "owner-1", display_name: "Owner", role: "owner" },
      });
      await mockLiveChannelsHousehold(page, { enabled: true, ready: true });
      // Still tuning: the moment the buttons matter most.
      await page.route("**/api/live-channels/tune", () => {});
      await page.goto("/live?mode=watch");
      const box = async (id: string) => (await page.getByTestId(id).boundingBox())!;
      await expect(page.getByTestId("live-osd-fs")).toBeVisible({ timeout: 15_000 });
      const guide = await box("live-osd-guide");
      const full = await box("live-osd-fs");
      expect(Math.abs(guide.y + guide.height / 2 - full.y - full.height / 2)).toBeLessThan(2);
      expect(full.x + full.width).toBeLessThanOrEqual(width);
      const nav = (await page.locator(".primary-bottom-nav").boundingBox())!;
      expect(full.y + full.height).toBeLessThanOrEqual(nav.y);
      const page_ = await page.evaluate(() => [document.documentElement.scrollHeight, window.innerHeight]);
      expect(page_[0]).toBeLessThanOrEqual(page_[1] + 1);
      const bell = page.getByTestId("topbar-inbox-button");
      expect(await bell.evaluate((el) => getComputedStyle(el).backgroundColor)).toBe("rgba(0, 0, 0, 0)");
    });
  });
}
